"""Exercise the customer CLI, provider scheduler, and reconciler through HTTP."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs
from urllib.request import urlopen

from controller import Paas, arguments, execute
from server import Server
from test_paas import FakeCaas

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "vdc-portal"))
from portal import Handler as Portal

CLI = Path(__file__).with_name("client") / "paas"


class StandIn(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, code, value):
        payload = json.dumps(value).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def route(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        if self.path == "/auth/token":
            form = parse_qs(body.decode())
            user = form["username"][0]
            if user in self.server.users and form["password"] == [self.server.users[user]["password"]]:
                self.server.logins.append(user)
                return self.reply(200, {"access_token": user})
            return self.reply(401, {})
        if self.path == "/":
            self.server.apis["tenant-a"].request_count += 1
            return self.reply(200, {"ok": True})
        user = self.headers.get("Authorization", "").removeprefix("Bearer ")
        if user not in self.server.users:
            return self.reply(401, {})
        account = self.server.users[user]
        tenant = account["tenant"]
        if self.path == "/auth/me":
            return self.reply(200, {"role": "consumer", "username": user, "tenant": tenant,
                                    "tenant_admin": account["admin"]})
        if self.path == "/tenant/users":
            if not account["admin"]:
                return self.reply(403, {})
            credentials = json.loads(body)
            username = credentials["username"]
            if username in self.server.users:
                return self.reply(409, {})
            self.server.users[username] = {"tenant": tenant, "admin": False, "password": credentials["password"]}
            # Model Cloud writing the new user but losing the success response.
            return self.reply(503, {})
        path = self.path.removeprefix("/addon/containers")
        api = self.server.apis[tenant]
        if self.command == "GET":
            if path.startswith("/jobs/"):
                return self.reply(200, {"state": "finished"})
            result = api.call("GET", path, missing=True)
            return self.reply(404 if result is None else 200, result)
        if path.endswith("/exec"):
            name = path.split("/")[1]
            code, text = api.exec(name, json.loads(body)["command"])
            return self.reply(200, {"exit_code": code, "output": text})
        api.job(self.command, path, json.loads(body) if body else None)
        return self.reply(202, {"job": "local"})

    do_GET = do_POST = do_DELETE = route


def start(server):
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
    thread.start()
    return thread, f"http://127.0.0.1:{server.server_port}"


def stop(server, thread):
    server.shutdown()
    thread.join()
    server.server_close()


class ManagedAutoscaleTest(unittest.TestCase):
    def test_client_policy_survives_restart_and_scales_without_client_token(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cloud = ThreadingHTTPServer(("127.0.0.1", 0), StandIn)
            cloud.logins = []
            cloud.users = {"customer": {"tenant": "tenant-a", "admin": True, "password": "test-pass"},
                           "member": {"tenant": "tenant-a", "admin": False, "password": "test-pass"},
                           "other": {"tenant": "tenant-b", "admin": False, "password": "test-pass"}}
            cloud.apis = {"tenant-a": FakeCaas(), "tenant-b": FakeCaas()}
            thread, origin = start(cloud)
            self.addCleanup(stop, cloud, thread)
            state = root / "state.json"
            config = root / "autoscale.json"
            policy = {"min_replicas": 1, "max_replicas": 2, "interval": 1, "up_windows": 1,
                      "down_windows": 1, "up_rps": 4, "down_rps": 1, "cooldown": 0}
            config.write_text(json.dumps(policy))
            settings = SimpleNamespace(api=origin, caas=origin, public_url=origin,
                                       autoscale_state=state, autoscale_config=config)
            env = {**os.environ, "XDG_CONFIG_HOME": str(root / "customer")}
            other_env = {**os.environ, "XDG_CONFIG_HOME": str(root / "other")}

            def cli(*args, input=None, profile=env, warning=None):
                proc = subprocess.run([sys.executable, str(CLI), *args], env=profile, input=input,
                                      text=True, capture_output=True, timeout=10)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                if warning:
                    self.assertIn(warning, proc.stderr)
                return json.loads(proc.stdout) if proc.stdout else None

            def run_playbook(argv, *, env, **kwargs):
                self.assertEqual(Path(argv[0]).name, "ansible-playbook")
                tenant = cloud.users[env["PAAS_TENANT_TOKEN"]]["tenant"]
                command = json.loads(Path(env["PAAS_REQUEST_FILE"]).read_text())
                result = execute(Paas(cloud.apis[tenant]), arguments(command))
                Path(env["PAAS_RESULT_FILE"]).write_text(json.dumps({"result": result}))
                return SimpleNamespace(returncode=0)

            @contextmanager
            def serve():
                provider = Server(("127.0.0.1", 0), settings)
                worker, provider_url = start(provider)
                class Gateway(Portal):
                    api = origin
                    addons = {"paas": provider_url}

                portal = ThreadingHTTPServer(("127.0.0.1", 0), Gateway)
                portal.quiet = True
                proxy, portal_url = start(portal)
                try:
                    with patch("server.subprocess", SimpleNamespace(run=run_playbook,
                                                                    TimeoutExpired=subprocess.TimeoutExpired)):
                        yield portal_url
                finally:
                    stop(portal, proxy)
                    stop(provider, worker)

            with serve() as first_url:
                cli("login", first_url, "member", "--password-stdin", input="test-pass\n")
                cli("deploy", "demo", "nginx:alpine", warning="A tenant admin must deploy")
                self.assertFalse(state.with_suffix(".accounts.json").exists())
                cli("login", first_url, "customer", "--password-stdin", input="test-pass\n")
                cli("deploy", "demo", "nginx:alpine", warning="Cloud API could not create")
                stored_account = json.loads(state.with_suffix(".accounts.json").read_text())["tenant-a"]
                self.assertFalse(stored_account["ready"])
                self.assertEqual(state.with_suffix(".accounts.json").stat().st_mode & 0o777, 0o600)
                cli("deploy", "demo", "nginx:alpine")
                result = cli("autoscale", "status", "demo")
                self.assertTrue(result["enabled"])
                self.assertEqual(result["policy"], policy)
                self.assertTrue(json.loads(state.with_suffix(".accounts.json").read_text())["tenant-a"]["ready"])
                self.assertNotIn(stored_account["password"], state.read_text())
                cli("logout")

            # Migrate a legacy per-app override and use the new provider policy on restart.
            state.write_text(json.dumps({"tenant-a": {"demo": {**policy, "max_replicas": 9}}}))
            policy["down_rps"] = 0.5
            config.write_text(json.dumps(policy))
            with serve() as second_url:
                cli("login", second_url, "other", "--password-stdin", input="test-pass\n", profile=other_env)
                self.assertFalse(cli("autoscale", "status", "demo", profile=other_env)["enabled"])
                self.assertEqual(cli("autoscale", "events", "demo", profile=other_env), [])

                # Drive traffic before logging back in as the app owner.
                until = time.monotonic() + 8
                while len(cloud.apis["tenant-a"].hosts) < 2 and time.monotonic() < until:
                    with urlopen(origin + "/", timeout=2):
                        pass
                    time.sleep(0.05)
                self.assertEqual(len(cloud.apis["tenant-a"].hosts), 2)
                self.assertIn(stored_account["username"], cloud.logins)
                cli("login", second_url, "customer", "--password-stdin", input="test-pass\n")
                self.assertEqual(cli("autoscale", "status", "demo")["policy"], policy)
                until = time.monotonic() + 8
                events = cli("autoscale", "events", "demo")
                while not any(e["event"] == "host-removal-complete" for e in events) and time.monotonic() < until:
                    time.sleep(0.25)
                    events = cli("autoscale", "events", "demo")
                self.assertEqual([e["replicas"] for e in events if e["event"] == "scaled"], [2, 1], events)
                self.assertTrue(any(e["event"] == "host-removal-complete" and e["container_hosts"] == 1
                                    for e in events), events)
                self.assertFalse(cli("autoscale", "disable", "demo")["enabled"])
                cli("deploy", "demo", "nginx:alpine")
                self.assertFalse(cli("autoscale", "status", "demo")["enabled"])
                self.assertEqual(json.loads(state.read_text()), {"tenant-a": {"demo": False}})

            with serve() as third_url:
                cli("login", third_url, "customer", "--password-stdin", input="test-pass\n")
                self.assertFalse(cli("autoscale", "status", "demo")["enabled"])
                self.assertTrue(cli("autoscale", "enable", "demo")["enabled"])
                cli("delete", "demo")
                self.assertEqual(json.loads(state.read_text()), {})
