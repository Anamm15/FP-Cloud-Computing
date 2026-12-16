"""Run customer PaaS commands on the provider using the caller's tenant token."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit
import uuid

import requests

HERE = Path(__file__).resolve().parent
PREFIX = "/addon/paas"
OPERATIONS = {"deploy", "scale", "logs", "env", "delete", "list"}
MAX_JOBS = 128
JOB_RETENTION = 3600


class Server(ThreadingHTTPServer):
    def __init__(self, address, settings):
        super().__init__(address, Handler)
        self.settings = settings
        self.jobs = {}
        self.lock = threading.Lock()
        self.workers = ThreadPoolExecutor(max_workers=4)

    def run_command(self, job, argv, token):
        result = {"error": "The provider could not run the Ansible playbook"}
        try:
            with tempfile.TemporaryDirectory(prefix="vdc-paas-") as temp:
                source = Path(temp) / "request.json"
                output = Path(temp) / "result.json"
                source.write_text(json.dumps(argv))
                env = {**os.environ, "VDC_API": self.settings.api, "VDC_PORTAL": self.settings.caas,
                       "PAAS_PUBLIC_URL": self.settings.public_url,
                       "PAAS_TENANT_TOKEN": token, "PAAS_REQUEST_FILE": str(source),
                       "PAAS_RESULT_FILE": str(output)}
                env.pop("VDC_USER", None)
                env.pop("VDC_PASS", None)
                status = subprocess.run(
                    [str(Path(sys.executable).with_name("ansible-playbook")),
                     "-i", "localhost,", str(HERE / "customer-command.yml")],
                    cwd=HERE, env=env, timeout=7200, capture_output=True, check=False,
                )
                if output.exists():
                    result = json.loads(output.read_text())
                elif status.returncode:
                    print(f"PaaS job {job['id']} exited with status {status.returncode}", file=sys.stderr)
        except subprocess.TimeoutExpired:
            result = {"error": "The provider operation timed out. Check tenant jobs before retrying."}
        except (OSError, ValueError) as exc:
            print(f"PaaS job {job['id']} failed: {type(exc).__name__}", file=sys.stderr)
        finally:
            with self.lock:
                job.update(result, state="failed" if "error" in result else "finished",
                           finished=time.monotonic())


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, value):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def tenant(self):
        token = self.headers.get("Authorization", "")
        if not token.startswith("Bearer ") or not token[7:]:
            self.reply(401, {"error": "Run paas login to obtain a tenant session"})
            return None
        try:
            response = requests.get(self.server.settings.api + "/auth/me",
                                    headers={"Authorization": token}, timeout=10, allow_redirects=False)
            if response.status_code in (401, 403):
                self.reply(response.status_code, {"error": "Tenant login expired or was refused"})
                return None
            response.raise_for_status()
            person = response.json()
        except (requests.RequestException, ValueError):
            self.reply(502, {"error": "The provider authentication API is unavailable"})
            return None
        if person.get("role") != "consumer" or not person.get("tenant"):
            self.reply(403, {"error": "A customer tenant account is required"})
            return None
        return (person["tenant"], person["username"]), token[7:]

    def do_GET(self):
        if self.path == f"{PREFIX}/client":
            body = (HERE / "client" / "paas").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == f"{PREFIX}/health":
            self.reply(200, {"status": "ok"})
            return
        if not self.path.startswith(f"{PREFIX}/jobs/"):
            self.reply(404, {"error": "Unknown endpoint"})
            return
        identity = self.tenant()
        if identity is None:
            return
        owner, _ = identity
        with self.server.lock:
            job = self.server.jobs.get(self.path.rsplit("/", 1)[1])
            result = {k: v for k, v in job.items() if k not in ("owner", "finished")} if job and job["owner"] == owner else None
        self.reply(200, result) if result else self.reply(404, {"error": "Unknown job"})

    def do_POST(self):
        if self.path != f"{PREFIX}/jobs":
            self.reply(404, {"error": "Unknown endpoint"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 32768:
                raise ValueError
            argv = json.loads(self.rfile.read(length))
            if (not isinstance(argv, list) or not 1 <= len(argv) <= 5
                    or not all(isinstance(arg, str) and "\0" not in arg for arg in argv)
                    or argv[0] not in OPERATIONS):
                raise ValueError
        except (ValueError, UnicodeError):
            self.reply(400, {"error": "Invalid PaaS operation"})
            return
        identity = self.tenant()
        if identity is None:
            return
        owner, token = identity
        with self.server.lock:
            cutoff = time.monotonic() - JOB_RETENTION
            expired = [key for key, job in self.server.jobs.items() if job.get("finished", cutoff) < cutoff]
            for key in expired:
                del self.server.jobs[key]
            if any(job["owner"][0] == owner[0] and job["state"] == "pending"
                   for job in self.server.jobs.values()):
                status, value = 409, {"error": "A PaaS operation is already pending for this tenant"}
            elif len(self.server.jobs) >= MAX_JOBS:
                status, value = 503, {"error": "The provider job queue is full"}
            else:
                key = uuid.uuid4().hex
                job = {"id": key, "owner": owner, "state": "pending"}
                self.server.jobs[key] = job
                self.server.workers.submit(self.server.run_command, job, argv, token)
                status, value = 202, {"id": key}
        self.reply(status, value)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:36100")
    parser.add_argument("--caas", default="http://127.0.0.1:8091")
    parser.add_argument("--public-url", required=True, help="the provider portal URL customers use")
    parser.add_argument("--port", type=int, default=8093)
    args = parser.parse_args()
    for name in ("api", "caas", "public_url"):
        value = getattr(args, name).rstrip("/")
        parsed = urlsplit(value)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.path or parsed.query or parsed.fragment:
            parser.error(f"{name} must be an HTTP or HTTPS origin")
        setattr(args, name, value)
    if not Path(sys.executable).with_name("ansible-playbook").is_file():
        parser.error("Install the PaaS requirements in the server's Python environment")
    with Server(("127.0.0.1", args.port), args) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
