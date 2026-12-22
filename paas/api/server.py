"""Run customer PaaS commands on the provider using the caller's tenant token."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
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
PAAS = HERE.parent
sys.path[:0] = [str(PAAS / "autoscaler"), str(PAAS / "controller")]
from autoscaler import DEFAULT_CONFIG, Policy
from controller import Api, Error, OPERATIONS, SessionExpired, arguments, router_name
from managed_autoscale import Busy, ManagedAutoscaling, create_worker_key

PREFIX = "/addon/paas"
MAX_JOBS = 128
JOB_RETENTION = 3600
AUTOSCALE = f"{PREFIX}/autoscale/"
AUTOSCALE_STATE = PAAS / ".autoscale-state.json"
AUTOSCALE_KEY_FILE = PAAS / ".autoscale-worker.key"


class Server(ThreadingHTTPServer):
    def __init__(self, address, settings):
        policy = Policy.from_file(getattr(settings, "autoscale_config", DEFAULT_CONFIG))
        super().__init__(address, Handler)
        self.settings = settings
        self.jobs = {}
        self.lock = threading.RLock()
        self.mutating = set()
        self.workers = ThreadPoolExecutor(max_workers=4)
        self.autoscaling = ManagedAutoscaling(
            self, getattr(settings, "autoscale_accounts", None),
            getattr(settings, "autoscale_state", AUTOSCALE_STATE),
            policy,
        )

    def server_close(self):
        super().server_close()
        if hasattr(self, "autoscaling"):
            self.autoscaling.close()
        if hasattr(self, "workers"):
            self.workers.shutdown()

    def tenant_busy(self, tenant):
        return tenant in self.mutating or any(
            job["owner"][0] == tenant and job["state"] == "pending" for job in self.jobs.values()
        )

    @contextmanager
    def tenant_mutation(self, tenant):
        with self.lock:
            if self.tenant_busy(tenant):
                raise Busy("A PaaS operation is already pending for this tenant")
            self.mutating.add(tenant)
        try:
            yield
        finally:
            with self.lock:
                self.mutating.remove(tenant)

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
                    if "error" not in result:
                        tenant = job["owner"][0]
                        if argv[0] == "delete":
                            self.autoscaling.update(tenant, argv[1], None)
                        elif argv[0] == "deploy":
                            app = arguments(argv).app
                            try:
                                self.autoscaling.enable_on_deploy(tenant, app)
                            except OSError:
                                result["warning"] = f"Autoscaling for {app} could not be initialized; retry deploy"
                elif status.returncode:
                    print(f"PaaS job {job['id']} exited with status {status.returncode}", file=sys.stderr)
        except subprocess.TimeoutExpired:
            result = {"error": "The provider operation timed out. Check tenant jobs before retrying."}
        except (OSError, ValueError) as exc:
            print(f"PaaS job {job['id']} failed: {type(exc).__name__}", file=sys.stderr)
            result = {"error": "The provider could not finish the PaaS operation"}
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
        return person, token[7:]

    def do_GET(self):
        if self.path == f"{PREFIX}/client":
            body = (PAAS / "client" / "paas").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == f"{PREFIX}/health":
            self.reply(200, {"status": "ok"})
            return
        if self.path.startswith(AUTOSCALE):
            return self.autoscale()
        if not self.path.startswith(f"{PREFIX}/jobs/"):
            self.reply(404, {"error": "Unknown endpoint"})
            return
        identity = self.tenant()
        if identity is None:
            return
        person, _ = identity
        owner = person["tenant"], person["username"]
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
            if (not isinstance(argv, list) or not 1 <= len(argv) <= 11
                    or not all(isinstance(arg, str) and "\0" not in arg for arg in argv)
                    or argv[0] not in OPERATIONS):
                raise ValueError
        except (ValueError, UnicodeError):
            self.reply(400, {"error": "Invalid PaaS operation"})
            return
        identity = self.tenant()
        if identity is None:
            return
        person, token = identity
        owner = person["tenant"], person["username"]
        with self.server.lock:
            cutoff = time.monotonic() - JOB_RETENTION
            expired = [key for key, job in self.server.jobs.items() if job.get("finished", cutoff) < cutoff]
            for key in expired:
                del self.server.jobs[key]
            if self.server.tenant_busy(owner[0]):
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

    def autoscale(self):
        if not self.path.startswith(AUTOSCALE):
            return self.reply(404, {"error": "Unknown endpoint"})
        app, slash, tail = self.path[len(AUTOSCALE):].partition("/")
        history = self.command == "GET" and slash and tail == "events"
        if slash and not history:
            return self.reply(404, {"error": "Unknown endpoint"})
        try:
            name = router_name(app)
        except Error as exc:
            return self.reply(400, {"error": str(exc)})
        identity = self.tenant()
        if identity is None:
            return
        person, token = identity
        tenant = person["tenant"]
        managed = self.server.autoscaling
        if self.command == "GET":
            return self.reply(200, managed.view(tenant, app, history=history))
        enable = self.command == "PUT"
        if enable:
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 4096:
                    raise ValueError("Invalid autoscaling policy size")
                body = json.loads(self.rfile.read(length))
                if body != {}:
                    raise ValueError("Autoscaling parameters come from the provider configuration")
            except (TypeError, ValueError) as exc:
                return self.reply(400, {"error": str(exc)})
        try:
            with self.server.tenant_mutation(tenant):
                if enable:
                    api = Api(portal=self.server.settings.caas, token=token)
                    with api.session as session:
                        response = session.get(f"{api.url}/{name}", timeout=10, allow_redirects=False)
                        if response.status_code == 404:
                            return self.reply(404, {"error": "Deploy the application before enabling autoscaling"})
                        response.raise_for_status()
                managed.update(tenant, app, enable)
        except Busy as exc:
            return self.reply(409, {"error": str(exc)})
        except SessionExpired as exc:
            return self.reply(401, {"error": str(exc)})
        except Error as exc:
            return self.reply(400, {"error": str(exc)})
        except (OSError, requests.RequestException):
            return self.reply(502, {"error": "The provider could not update the autoscaling policy"})
        self.reply(200, managed.view(tenant, app))

    do_PUT = do_DELETE = autoscale


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:36100")
    parser.add_argument("--caas", default="http://127.0.0.1:8091")
    parser.add_argument("--public-url", required=True, help="the provider portal URL customers use")
    parser.add_argument("--port", type=int, default=8093)
    parser.add_argument("--autoscale-accounts", type=Path, default=os.environ.get("PAAS_AUTOSCALE_ACCOUNTS"),
                        help="JSON with dedicated consumer accounts by tenant")
    parser.add_argument("--autoscale-state", type=Path, default=AUTOSCALE_STATE,
                        help="path for persisted autoscaling policies")
    parser.add_argument("--autoscale-config", type=Path, default=DEFAULT_CONFIG,
                        help="JSON with the autoscaling policy used for all apps")
    parser.add_argument("--autoscale-key-file", type=Path, default=os.environ.get("VDC_PAAS_AUTOSCALE_KEY_FILE"),
                        help="provider worker key shared with the Cloud API")
    args = parser.parse_args()
    for name in ("api", "caas", "public_url"):
        value = getattr(args, name).rstrip("/")
        parsed = urlsplit(value)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.path or parsed.query or parsed.fragment:
            parser.error(f"{name} must be an HTTP or HTTPS origin")
        setattr(args, name, value)
    if not Path(sys.executable).with_name("ansible-playbook").is_file():
        parser.error("Install the PaaS requirements in the server's Python environment")
    if args.autoscale_key_file is None:
        args.autoscale_key_file = AUTOSCALE_KEY_FILE
        create_worker_key(args.autoscale_key_file)
    with Server(("127.0.0.1", args.port), args) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
