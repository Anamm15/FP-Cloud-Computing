# python3 test_meter.py   - vdc_meter.py and portal.py's /addon/ against a stand-in API (standard library only)
import json, os, socket, subprocess, sys, tempfile, threading, time, unittest, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import vdc_meter as M

USERS = {"meter": ("meter-pass-1", {"username": "meter", "role": "provider", "tenant": None}),
         "alice": ("alice-pass-1", {"username": "alice", "role": "consumer", "tenant": "tenant-a"}),
         "tari": ("tari-pass-1", {"username": "tari", "role": "auditor", "tenant": None})}
DATA = {
    "/provider/flavors": [{"name": "tiny", "vcpus": 1, "mem_mb": 256, "disk_gb": 2, "price_per_hour": 5}],
    "/provider/vms?state=true": [
        {"name": "a1", "tenant": "tenant-a", "flavor": "lab-micro", "vcpus": 1, "mem_mb": 512, "status": "active", "state": "running"},
        {"name": "a2", "tenant": "tenant-a", "flavor": "lab-basic", "vcpus": 1, "mem_mb": 1024, "status": "active", "state": "shut off"},
        {"name": "a3", "tenant": "tenant-a", "flavor": "lab-standard", "vcpus": 2, "mem_mb": 2048, "status": "creating", "state": None},
        {"name": "a4", "tenant": "tenant-a", "flavor": "tiny", "vcpus": 1, "mem_mb": 256, "status": "active", "state": "running"},
        {"name": "b1", "tenant": "tenant-b", "flavor": "lab-container", "vcpus": 2, "mem_mb": 1536, "status": "active", "state": "running"}],
    "/provider/tenants": [{"name": "tenant-a", "internet": True}, {"name": "tenant-b", "internet": False}],
    "/provider/tunnels": [{"id": "t1", "vm": "a1", "protocol": "http", "tenant": "tenant-a"},
                          {"id": "t2", "vm": "a1", "protocol": "ssh", "tenant": "tenant-a"},
                          {"id": "t3", "vm": "b1", "protocol": "http"}],
    "/addon/containers?state=true": [
        {"tenant": "tenant-a", "name": "web", "cpus": 0.25, "mem_mb": 128, "status": "running", "state": "running"},
        {"tenant": "tenant-a", "name": "done", "cpus": 1, "mem_mb": 512, "status": "running", "state": "exited"},
        {"tenant": "tenant-a", "name": "lost", "cpus": 1, "mem_mb": 512, "status": "running", "state": "unknown"},
        {"tenant": "tenant-a", "name": "powered-off", "host": "a2", "cpus": 1, "mem_mb": 512,
         "status": "running", "state": "unknown"},
        {"tenant": "tenant-a", "name": "stopped", "host": "a2", "cpus": 1, "mem_mb": 512,
         "status": "stopped", "state": "unknown"},
        {"tenant": "tenant-a", "name": "new", "cpus": 1, "mem_mb": 512, "status": "creating", "state": "running"},
        {"tenant": "tenant-b", "name": "web", "cpus": 0.5, "mem_mb": 256, "status": "stopped", "state": "running"}],
    "/provider/users": [{"username": "alice", "tenant": "tenant-a"}, {"username": "al2", "tenant": "tenant-a"},
                        {"username": "bob", "tenant": "tenant-b"}, {"username": "meter", "tenant": None}],
}


class FakeApi(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def reply(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def who(self):
        tok = self.headers.get("Authorization", "")[7:]
        return USERS[tok.split(":")[1]][1] if tok.startswith("tok:") and tok.split(":")[1] in USERS else None

    def do_POST(self):
        f = urllib.parse.parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        u, p = f["username"][0], f["password"][0]
        if u in USERS and USERS[u][0] == p:
            return self.reply(200, {"access_token": f"tok:{u}", "token_type": "bearer"})
        self.reply(401, {"detail": "bad login"})

    def do_GET(self):
        me = self.who()
        if not me:
            return self.reply(401, {"detail": "not logged in"})
        if self.path == "/auth/me":
            return self.reply(200, me)
        parsed = urllib.parse.urlsplit(self.path)
        params = urllib.parse.parse_qs(parsed.query)
        if parsed.path == "/provider/usage" and params.get("tenant") == ["tenant-b"]:
            return self.reply(200 if me["role"] == "provider" else 403, {"total_cost": 64.1667})
        if parsed.path in ("/addon/containers", "/provider/vms") and params.get("state") == ["true"] and "tenant" in params:
            rows = [row for row in DATA[parsed.path + "?state=true"] if row["tenant"] in params["tenant"]]
            return self.reply(200 if me["role"] == "provider" else 403, rows)
        if parsed.path in ("/provider/tunnels/usage", "/addon/containers/usage") and parsed.path in DATA:
            return self.reply(200 if me["role"] == "provider" else 403, DATA[parsed.path])
        if self.path == "/api/metrics/usage" and self.path in DATA:
            return self.reply(200 if me["tenant"] == "tenant-a" else 403, DATA[self.path])
        if self.path in DATA:
            return self.reply(200 if me["role"] == "provider" else 403, DATA[self.path])
        self.reply(404, {"detail": "nope"})


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


class MeterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeApi)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.tmp = tempfile.mkdtemp()
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "metrics.json")) as f:
            cfg = json.load(f)
        cfg["api"] = f"http://127.0.0.1:{cls.srv.server_port}"
        cfg["db"] = os.path.join(cls.tmp, "meter.db")
        for m in cfg["metrics"]:
            m["enabled"] = True                                    # the example command too
            # Keep coverage for deployments still using the original sampled metrics.
            if m["name"] == "tunnels":
                m["kind"] = "gauge"
            if m["name"] == "container-vcpu":
                m["kind"] = "gauge"
                m["command"] = f"VDC_CONTAINERS={cfg['api']} python3 ../../cloud2023/vdc-containers/examples/containers.py cpus"
        cfg["metrics"] += [
            {"name": "vcpu", "source": "vm", "value": "vcpus", "when": "running", "per": "hour", "price": 0.004},
            {"name": "volume", "source": "command", "kind": "amount", "unit": "GB", "price": 0.05,
             "command": "echo 'tenant-a a1 2.5'; echo '# a comment'; echo 'tenant-b b1 1'"},
            {"name": "broken", "source": "command", "command": "exit 3"}]
        cls.cfg_path = os.path.join(cls.tmp, "metrics.json")
        with open(cls.cfg_path, "w") as f:
            json.dump(cfg, f)
        cls.cfg = M.load_config(cls.cfg_path)
        cls.api = M.Api(cls.cfg["api"], "meter", "meter-pass-1")
        cls.api.login()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close()

    def test_1_config_is_checked(self):
        bad = os.path.join(self.tmp, "bad.json")
        for metric in ({"name": "x", "source": "nope"}, {"name": "x", "source": "vm", "value": "gpus"},
                       {"name": "x", "source": "vm", "when": "sometimes"}, {"name": "x y", "source": "tunnels"},
                       {"name": "x", "source": "command"}, {"name": "x", "source": "vm", "price": "free"}):
            with open(bad, "w") as f:
                json.dump({"metrics": [metric]}, f)
            with self.assertRaises(SystemExit):
                M.load_config(bad)

    def test_2_only_a_provider_may_meter(self):
        with self.assertRaises(SystemExit):
            M.Api(self.cfg["api"], "tari", "tari-pass-1").login()
        with self.assertRaises(SystemExit):
            M.Api(self.cfg["api"], "meter", "wrong").login()

    def test_3_one_round(self):
        logs = []
        rows = M.sample_once(self.cfg, self.api, save=False, log=logs.append)
        got = {(r[0], r[4], r[5]): (r[6], r[7], r[9]) for r in rows}
        h = 5 / 60
        # disk: every active VM, running or stopped (a3 is still being created), GB-month
        self.assertEqual(got[("disk", "tenant-a", "a1")][0], 5)
        self.assertEqual(got[("disk", "tenant-a", "a2")][0], 10)
        self.assertNotIn(("disk", "tenant-a", "a3"), got)
        self.assertNotIn(("disk", "tenant-a", "a4"), got)
        self.assertAlmostEqual(got[("disk", "tenant-a", "a1")][1], 5 * h / 730)
        self.assertAlmostEqual(got[("disk", "tenant-a", "a1")][2], 5 * h / 730 * 100)
        # vcpu: running only
        self.assertIn(("vcpu", "tenant-a", "a1"), got)
        self.assertNotIn(("vcpu", "tenant-a", "a2"), got)
        self.assertNotIn(("vcpu", "tenant-a", "a4"), got)
        # tunnels: counted per VM and given the VM's tenant
        self.assertEqual(got[("tunnels", "tenant-a", "a1")][0], 2)
        self.assertEqual(got[("tunnels", "tenant-b", "b1")][0], 1)
        self.assertAlmostEqual(got[("tunnels", "tenant-b", "b1")][2], h * 10)
        containers = {(tenant, resource): values for (metric, tenant, resource), values in got.items()
                      if metric == "container-vcpu"}
        self.assertEqual(containers, {("tenant-a", "ctr:web"): (0.25, 0.25 * h, 0.25 * h * 25),
                                      ("tenant-b", "ctr:web"): (0.5, 0.5 * h, 0.5 * h * 25)})
        self.assertTrue(any("container-vcpu: Docker state unknown for 1 container" in line for line in logs))
        # internet: tenant-wide, only where it is on
        self.assertEqual(got[("internet", "tenant-a", "-")], (1, h, h * 2))
        self.assertNotIn(("internet", "tenant-b", "-"), got)
        # the example command (accounts through the API)
        self.assertEqual(got[("accounts", "tenant-a", "-")][0], 2)
        self.assertEqual(got[("accounts", "tenant-b", "-")][0], 1)
        # an amount is charged as it is, not over time
        self.assertEqual(got[("volume", "tenant-a", "a1")], (2.5, 2.5, 2.5 * 0.05))
        # a failing metric is logged and the rest still counted
        self.assertTrue(any("broken" in x for x in logs))

    def test_4_report_and_periods(self):
        M.sample_once(self.cfg, self.api, log=lambda *_: None)
        M.sample_once(self.cfg, self.api, log=lambda *_: None)
        now = datetime.now(timezone.utc)
        r = M.report(self.cfg, now - timedelta(hours=1), now + timedelta(minutes=1))
        disk_a1 = next(l for l in r["lines"] if (l["metric"], l["vm"]) == ("disk", "a1"))
        self.assertAlmostEqual(disk_a1["cost"], round(2 * 5 * (5 / 60) / 730 * 100, 4))
        internet = next(m for m in r["metrics"] if m["metric"] == "internet")
        self.assertEqual(internet["cost"], 0.3333)
        traffic = next(m for m in r["metrics"] if m["metric"] == "volume")
        self.assertEqual((traffic["quantity"], traffic["unit"]), (7.0, "GB"))
        containers = next(m for m in r["metrics"] if m["metric"] == "container-vcpu")
        self.assertEqual((containers["quantity"], containers["unit"], containers["cost"]), (0.125, "vCPU-hour", 3.125))
        self.assertAlmostEqual(r["total_cost"], round(sum(l["cost"] for l in r["lines"]), 4), places=3)
        hourly = 3 * 10 + 0.75 * 25 + 2 + 3 / 730 + 0.012 + 30 * 100 / 730
        self.assertAlmostEqual(r["rate_per_hour"], hourly, places=5)
        self.assertEqual(r["currency"], "IDR")
        ra = M.report(self.cfg, now - timedelta(hours=1), now + timedelta(minutes=1), "tenant-a")
        self.assertEqual({l["tenant"] for l in ra["lines"]}, {"tenant-a"})
        self.assertEqual(M.report(self.cfg, now + timedelta(minutes=2))["lines"], [])     # nothing after now
        self.assertEqual(r["days"][-1]["date"], now.strftime("%Y-%m-%d"))

    def test_container_rate_applies_to_fractional_vcpu_hours(self):
        metric = next(m for m in self.cfg["metrics"] if m["name"] == "container-vcpu")
        cfg = {**self.cfg, "interval_minutes": 30, "metrics": [{**metric, "price": 20}]}
        rows = M.sample_once(cfg, self.api, save=False, log=lambda _: None)
        self.assertEqual({row[4]: (row[7], row[9]) for row in rows},
                         {"tenant-a": (0.125, 2.5), "tenant-b": (0.25, 5.0)})

    def test_tunnel_owner_comes_from_the_tunnel_and_fetch_failures_are_isolated(self):
        metrics = [m for m in self.cfg["metrics"] if m["name"] in {"tunnels", "container-vcpu"}]
        cfg = {**self.cfg, "metrics": metrics}
        with patch.dict(DATA, {"/provider/tunnels": [
            {"id": "t4", "vm": "absent-vm", "protocol": "http", "tenant": "tenant-a"},
            {"id": "t5", "vm": "a4", "protocol": "http"},
        ]}):
            rows = M.sample_once(cfg, self.api, save=False, log=lambda _: None)
        self.assertEqual({(r[4], r[5]) for r in rows if r[0] == "tunnels"},
                         {("tenant-a", "absent-vm"), ("tenant-a", "a4")})

        get = self.api.get
        def unavailable(path):
            if path == "/provider/tunnels":
                raise OSError("tunnel API unavailable")
            return get(path)

        logs = []
        with patch.object(self.api, "get", side_effect=unavailable):
            rows = M.sample_once(cfg, self.api, save=False, log=logs.append)
        self.assertEqual({r[0] for r in rows}, {"container-vcpu"})
        self.assertTrue(any("metric tunnels: tunnel API unavailable" in log for log in logs))

    def test_application_and_customer_command_metrics(self):
        def container(tenant, name, **extra):
            return dict(tenant=tenant, name=name, state="running", status="running", **extra)

        inventory = [
            container("tenant-a", "paas-notes-router", image="nginx:alpine", expose="ports"),
            container("tenant-a", "paas-notes-r01-123456789"),
            container("tenant-a", "paas-notes-r02-123456789"),
            container("tenant-b", "paas-notes-router", image="nginx:alpine", expose="ports"),
        ]
        router_a = "/addon/containers/paas-notes-router/paas-requests?tenant=tenant-a"
        router_b = "/addon/containers/paas-notes-router/paas-requests?tenant=tenant-b"
        customers = [
            {"customer_id": 1, "customer": "alice@example.test", "notes": 2, "storage_bytes": 12, "api_requests": 10},
            {"customer_id": 2, "customer": "bob@example.test", "notes": 1, "storage_bytes": 4, "api_requests": 6},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            metrics = [m for m in self.cfg["metrics"] if m["name"].startswith(("paas-", "saas-"))]
            cfg = {**self.cfg, "db": os.path.join(tmp, "meter.db"), "metrics": metrics, "interval_minutes": 30}
            source = os.path.join(tmp, "saas.json")
            with open(source, "w") as f:
                json.dump([{"tenant": "tenant-a", "app": "notes", "url": cfg["api"], "token_file": "token"}], f)
            with open(os.path.join(tmp, "token"), "w") as f:
                f.write("tok:alice\n")
            with patch.dict(os.environ, VDC_CONTAINERS=cfg["api"], VDC_SAAS_METER_CONFIG=source), patch.dict(DATA, {
                "/addon/containers?state=true": inventory,
                router_a: {"requests": 30, "epoch": "boot-a"},
                router_b: {"requests": 70, "epoch": "boot-b"},
                "/api/metrics/usage": {"customers": customers},
            }):
                def quantities(rows):
                    return {(m, tenant, vm): qty for m, _, _, _, tenant, vm, _, qty, _, _ in rows}

                app = ("paas-requests", "tenant-a", "paas:notes")
                alice = ("saas-customer-requests", "tenant-a", "saas:notes/customer:1")
                bob = ("saas-customer-requests", "tenant-a", "saas:notes/customer:2")
                initial = quantities(M.sample_once(cfg, self.api))
                self.assertEqual((initial[app], initial[alice], initial[bob]), (0, 0, 0))
                self.assertEqual(initial[("paas-app-hours", "tenant-a", "paas:notes")], 0.5)
                self.assertNotIn(("paas-app-hours", "tenant-b", "paas:notes"), initial)
                DATA[router_a]["requests"] += 12
                DATA[router_b]["requests"] += 4
                customers[0]["api_requests"] += 5
                customers[1]["api_requests"] += 2
                for save in (False, False, True):
                    amounts = quantities(M.sample_once(cfg, self.api, save=save))
                    self.assertEqual((amounts[app], amounts[alice], amounts[bob]), (12, 5, 2))
                    self.assertEqual(amounts[("paas-requests", "tenant-b", "paas:notes")], 4)
                    self.assertEqual(amounts[("saas-customer-storage", "tenant-a", "saas:notes/customer:1")], 6)
                    self.assertEqual(amounts[("saas-customer-notes", "tenant-a", "saas:notes/customer:2")], 0.5)
                self.assertEqual(quantities(M.sample_once(cfg, self.api))[app], 0)
                DATA[router_a] = {"requests": 500, "epoch": "boot-a-new"}
                self.assertEqual(quantities(M.sample_once(cfg, self.api))[app], 0)
                DATA[router_a]["requests"] += 3
                self.assertEqual(quantities(M.sample_once(cfg, self.api))[app], 3)
                report = M.report(cfg, tenant="tenant-a")
                self.assertEqual({line["tenant"] for line in report["lines"]}, {"tenant-a"})
                self.assertEqual(next(line["quantity"] for line in report["lines"] if line["metric"] == app[0]), 15)
                self.assertNotIn("alice@example.test", json.dumps(report))

    def test_duration_metrics_read_provider_and_container_lifecycle_endpoints(self):
        cfg = M.load_config("metrics.json")
        cfg["interval_minutes"] = 99  # irrelevant to lifecycle duration
        metrics = {m["name"]: m for m in cfg["metrics"] if m["kind"] == "duration"}
        window = (100, 130)
        path = "/provider/tunnels/usage"
        cpu_path = "/addon/containers/usage"
        with patch.dict(DATA, {path: [{"tenant": "tenant-a", "resource": "vm1", "protocol": "http", "seconds": 7}],
                               cpu_path: [{"tenant": "tenant-a", "resource": "ctr:web", "seconds": 3.5}]}), \
             patch.dict(os.environ, {"VDC_CONTAINERS": self.api.base}):
            for name, seconds in (("tunnels", 7), ("container-vcpu", 3.5)):
                metric = metrics[name]
                values = M.measure(metric, None, self.api, cfg, window=window)
                self.assertEqual(len(values), 1)
                quantity, cost = M.charge(metric, values[0][2], cfg["interval_minutes"])
                self.assertAlmostEqual(quantity, seconds / 3600)
                self.assertAlmostEqual(cost, seconds / 3600 * metric["price"])

    def test_lifecycle_charges_use_elapsed_seconds_and_retry_independently(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "metrics.json")
            with open("metrics.json") as f:
                cfg = json.load(f)
            cfg["db"] = os.path.join(tmp, "meter.db")
            cfg["metrics"] = [m for m in cfg["metrics"] if m["kind"] == "duration"]
            with open(path, "w") as f:
                json.dump(cfg, f)
            cfg = M.load_config(path)
            self.assertEqual({m["name"] for m in cfg["metrics"]}, {"tunnels", "container-vcpu"})
            boundary = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp())
            def duration(metric, _snapshot, _api, _cfg, *, window, **_):
                start, stop = window
                if metric["name"] == "tunnels":
                    active = max(0, min(stop, boundary + 7) - max(start, boundary - 3))
                    return [("tenant-a", "vm1", active)]
                active = max(0, min(stop, boundary + 2) - max(start, boundary - 6))
                return [("tenant-a", "ctr:web", active * 0.5)]
            logs = []
            with patch.object(M, "measure", side_effect=duration):
                self.assertTrue(M.collect_durations(cfg, self.api, save=False, end=boundary + 10))
                self.assertFalse(os.path.exists(cfg["db"]))
                self.assertEqual(M.collect_durations(cfg, self.api, end=boundary - 10), [])
                def intermittent(metric, *args, **kwargs):
                    if metric["name"] == "tunnels":
                        raise RuntimeError("tunnel API offline")
                    return duration(metric, *args, **kwargs)
                with patch.object(M, "measure", side_effect=intermittent):
                    rows = M.collect_durations(cfg, self.api, end=boundary + 10, log=logs.append)
                self.assertEqual({r[0] for r in rows}, {"container-vcpu"})
                self.assertAlmostEqual(sum(r[7] for r in rows), 4 / 3600)
                self.assertTrue(any("tunnel API offline" in line for line in logs))
                rows = M.collect_durations(cfg, self.api, end=boundary + 10)
                self.assertEqual({r[0] for r in rows}, {"tunnels"})
                self.assertAlmostEqual(sum(r[7] for r in rows), 10 / 3600)
                self.assertEqual(M.collect_durations(cfg, self.api, end=boundary + 10), [])
            billed = M.report(cfg, "2026-12-01", "2026-12-02", "tenant-a")
            actual = {m["metric"]: m["cost"] for m in billed["metrics"]}
            self.assertEqual(actual, {"tunnels": round(7 / 3600 * 10, 4),
                                      "container-vcpu": round(1 / 3600 * 25, 4)})

    def test_cli_preview_and_report_in_idr(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "meter-idr.db")
            path = os.path.join(tmp, "metrics.json")
            metrics = [m for m in self.cfg["metrics"] if m["name"] in {"tunnels", "container-vcpu"}]
            with open(path, "w") as f:
                json.dump({**self.cfg, "db": db, "metrics": metrics}, f)
            cmd = [sys.executable, "vdc_meter.py", "--config", path]
            env = {**os.environ, "VDC_METER_USER": "meter", "VDC_METER_PASSWORD": USERS["meter"][0]}
            checked = subprocess.check_output(cmd + ["--check", "--tenant", "tenant-b"], text=True, env=env)
            self.assertIn("COST (IDR)", checked)
            self.assertIn("one round of 5 min: 1.875000 IDR", checked)
            self.assertNotIn("tenant-a", checked)
            self.assertNotIn("Docker state unknown", checked)
            self.assertIn("64.17 IDR", checked)
            self.assertIn("No additional samples saved this month", checked)
            self.assertFalse(os.path.exists(db))

            for _ in range(6):
                subprocess.check_output(cmd + ["--once"], text=True, env=env)
            usage = json.loads(subprocess.check_output(cmd + ["--report", "--tenant", "tenant-b"], text=True))
            self.assertEqual((usage["currency"], usage["total_cost"]), ("IDR", 11.25))
            self.assertEqual({m["metric"]: (m["quantity"], m["cost"]) for m in usage["metrics"]},
                             {"container-vcpu": (0.25, 6.25), "tunnels": (0.5, 5)})
            with open(db, "rb") as f:
                recorded = f.read()
            checked = subprocess.check_output(cmd + ["--check", "--tenant", "tenant-b"], text=True, env=env)
            self.assertIn("75.42 IDR", checked)
            self.assertIn("Last saved additional sample", checked)
            with open(db, "rb") as f:
                self.assertEqual(f.read(), recorded)

            with patch.dict(DATA, {"/provider/tunnels": [], "/addon/containers?state=true": [
                {"tenant": "tenant-b", "name": "web", "cpus": 0.5, "mem_mb": 256,
                 "status": "stopped", "state": "exited"}]}):
                checked = subprocess.check_output(cmd + ["--check", "--tenant", "tenant-b"], text=True, env=env)
                self.assertIn("one round of 5 min: 0.000000 IDR", checked)
                subprocess.check_output(cmd + ["--once"], text=True, env=env)
            usage = json.loads(subprocess.check_output(cmd + ["--report", "--tenant", "tenant-b"], text=True))
            self.assertEqual(usage["total_cost"], 11.25)

    def test_5_portal_addon_endpoints(self):
        port = free_port()
        p = subprocess.Popen([sys.executable, "../../cloud2023/vdc-portal/portal.py", "--api", self.cfg["api"], "--meter-config", self.cfg_path,
                              "--bind", "127.0.0.1", "--port", str(port), "--quiet"])
        try:
            for _ in range(50):
                try: socket.create_connection(("127.0.0.1", port), 0.2).close(); break
                except OSError: time.sleep(0.1)
            def get(path, user=None):
                h = {"Authorization": f"Bearer tok:{user}"} if user else {}
                try:
                    with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=h)) as r:
                        return r.status, json.loads(r.read())
                except urllib.error.HTTPError as e:
                    return e.code, json.loads(e.read())
            self.assertEqual(get("/addon/usage")[0], 401)
            code, m = get("/addon/metrics", "alice")
            self.assertEqual(code, 200)
            self.assertEqual(m["currency"], "IDR")
            self.assertEqual({x["name"]: x["price"] for x in m["metrics"] if x["name"] in {"tunnels", "container-vcpu"}},
                             {"tunnels": 10, "container-vcpu": 25})
            self.assertTrue(all("command" not in x for x in m["metrics"]))   # commands are not shown
            self.assertNotIn("echo", json.dumps(m))
            code, r = get("/addon/usage?tenant=tenant-b", "alice")      # a consumer sees only her tenant
            self.assertEqual(code, 200)
            self.assertEqual({l["tenant"] for l in r["lines"]}, {"tenant-a"})
            self.assertEqual({l["metric"]: l["unit_price"] for l in r["lines"]
                              if l["metric"] in {"tunnels", "container-vcpu"}},
                             {"tunnels": 10, "container-vcpu": 25})
            self.assertTrue(r["last_sample_at"])
            code, r = get("/addon/usage?tenant=tenant-b", "meter")
            self.assertEqual(r["currency"], "IDR")
            self.assertEqual({l["tenant"] for l in r["lines"]}, {"tenant-b"})
            code, r = get("/addon/usage", "tari")                       # the auditor sees all
            self.assertEqual({l["tenant"] for l in r["lines"]}, {"tenant-a", "tenant-b"})
            self.assertEqual(get("/addon/usage?since=yesterday", "meter")[0], 422)
        finally:
            p.terminate(); p.wait()
        port2 = free_port()                                              # without --meter-config: 404
        p = subprocess.Popen([sys.executable, "../../cloud2023/vdc-portal/portal.py", "--api", self.cfg["api"], "--bind", "127.0.0.1",
                              "--port", str(port2), "--quiet"])
        try:
            for _ in range(50):
                try: socket.create_connection(("127.0.0.1", port2), 0.2).close(); break
                except OSError: time.sleep(0.1)
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port2}/addon/metrics",
                                                              headers={"Authorization": "Bearer tok:meter"}))
            self.assertEqual(e.exception.code, 404)
        finally:
            p.terminate(); p.wait()


if __name__ == "__main__":
    unittest.main()
