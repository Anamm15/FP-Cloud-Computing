"""Tests for failover.py and the recovery fields of vdc.py, against a fake cloud.

    python -m unittest iac-lab/recovery/test_failover.py

The fake speaks the parts of the Cloud API and the Container API (through the portal) that the
recovery uses. A spoke is "lost" by setting its node NotReady; guests on it answer
state=unreachable, like hubctl does when the spoke can't be reached.
"""
import contextlib
import io
import json
import os
import stat
import tempfile
import threading
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

import yaml

HERE = Path(__file__).resolve().parent
import sys  # noqa: E402

sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import failover  # noqa: E402


class Cloud:
    """the state behind the fake API"""

    def __init__(self):
        self.lock = threading.Lock()
        self.nodes = {"hub": "Ready", "hv101": "Ready", "hv102": "Ready", "hv103": "Ready"}
        self.vms = {}            # name -> dict(tenant, flavor, image, ip, node, floating_ip, status)
        self.ports = []          # dict(campus_port, protocol, tenant, target, address, port)
        self.fips = {}           # ip -> dict(tenant, target)
        self.hosts = {}          # container host name -> tenant
        self.containers = {}     # (tenant, name) -> spec dict with host
        self.stacks = {}         # (tenant, name) -> host
        self.calls = []
        self.recovery_available = True
        self.next_port = 47100
        self.place_on = "hv103"  # where new VMs go

    def vm(self, name, tenant, node, ip, flavor="lab-micro", image="alpine-322", fip=None):
        self.vms[name] = dict(tenant=tenant, flavor=flavor, image=image, ip=ip, node=node, floating_ip=fip,
                              status="active")
        if fip:
            self.fips[fip] = dict(tenant=tenant, target=name)

    def port(self, tenant, target, port, campus_port, address=None):
        self.ports.append(dict(campus_port=campus_port, protocol="tcp", tenant=tenant, target=target,
                               address=address or self.vms[target]["ip"], port=port))

    def view(self, name, with_node):
        v = self.vms[name]
        state = "unreachable" if self.nodes.get(v["node"]) != "Ready" else "running"
        out = dict(name=name, tenant=v["tenant"], flavor=v["flavor"], image=v["image"], status=v["status"],
                   ip=v["ip"], floating_ip=v["floating_ip"], vcpus=1, mem_mb=512, state=state)
        if with_node:
            out["node"] = v["node"]
        return out

    def delete_vm(self, name):
        self.vms.pop(name, None)
        self.ports = [p for p in self.ports if p["target"] != name]
        for f in self.fips.values():
            if f["target"] == name:
                f["target"] = None


CLOUD = None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, body=None):
        data = b"" if body is None else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def who(self):
        return self.headers.get("Authorization", "").removeprefix("Bearer ")

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        if self.headers.get("Content-Type", "").startswith("application/x-www-form-urlencoded"):
            return {k: v[0] for k, v in parse_qs(raw.decode()).items()}
        return json.loads(raw) if raw else {}

    def job(self, prefix):
        return self.reply(202, dict(job="j1", status_url=f"{prefix}/jobs/j1"))

    def route(self):
        c = CLOUD
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        p = u.path
        m = self.command
        tok = self.who()
        with c.lock:
            c.calls.append((m, p, tok))
            if p == "/auth/token":
                return self.reply(200, dict(access_token=self.body()["username"]))
            tenant = None if tok == "admin" else tok.removesuffix("-admin").removeprefix("recovery:")
            if p.startswith("/provider/") and tok != "admin":
                return self.reply(403, dict(detail="providers only"))
            if p.startswith("/tenant/") and (not tok or not tenant):
                return self.reply(403, dict(detail="consumers only"))
            if p.startswith("/provider/tenants/") and p.endswith("/recovery-token") and m == "POST":
                if not c.recovery_available:
                    return self.reply(503, dict(detail="recovery token temporarily unavailable"))
                name = p.split("/")[3]
                return self.reply(200, dict(access_token=f"recovery:{name}"))
            # ---------------- jobs
            if p.endswith("/jobs/j1"):
                return self.reply(200, dict(state="finished", kind="x", target="y"))
            # ---------------- provider
            if p == "/provider/nodes":
                return self.reply(200, [dict(name=n, ip="", mac="", status=s, guests=sum(
                    1 for v in c.vms.values() if v["node"] == n)) for n, s in c.nodes.items()])
            if p == "/provider/vms" and m == "GET":
                return self.reply(200, [c.view(n, True) for n in sorted(c.vms)])
            if p == "/provider/ports":
                return self.reply(200, c.ports)
            if p.startswith("/provider/vms/") and m == "DELETE":
                c.delete_vm(p.rsplit("/", 1)[1])
                return self.job("/provider")
            # ---------------- tenant
            if p == "/tenant/keys":
                return self.reply(200, [])
            if p == "/tenant/vms" and m == "GET":
                return self.reply(200, [c.view(n, False) for n in sorted(c.vms) if c.vms[n]["tenant"] == tenant])
            if p == "/tenant/vms" and m == "POST":
                b = self.body()
                if b["name"] in c.vms:
                    return self.reply(409, dict(detail=f"VM name {b['name']} is taken"))
                ip = b.get("ip") or f"10.0.0.{len(c.vms) + 50}"
                c.vm(b["name"], tenant, c.place_on, ip, b["flavor"], b["image"])
                return self.job("/tenant")
            if p == "/tenant/ports" and m == "GET":
                return self.reply(200, [x for x in c.ports if x["tenant"] == tenant])
            if p == "/tenant/ports" and m == "POST":
                b = self.body()
                cp = b.get("campus_port")
                if cp and any(x["campus_port"] == cp for x in c.ports):
                    return self.reply(409, dict(detail=f"campus port {cp} is taken"))
                if not cp:
                    cp, c.next_port = c.next_port, c.next_port + 1
                c.port(tenant, b["target"], b["port"], cp)
                return self.reply(201, dict(c.ports[-1], connect=f"lab:{cp}"))
            if p.startswith("/tenant/floating-ips/") and p.endswith("/associate"):
                fip = p.split("/")[3]
                target = self.body()["target"]
                c.fips[fip]["target"] = target
                c.vms[target]["floating_ip"] = fip
                return self.reply(200, dict(ip=fip, tenant=tenant, target=target))
            # ---------------- Container API through the portal
            if p.startswith("/addon/containers"):
                rest = p[len("/addon/containers"):]
                scope = tenant or q.get("tenant")
                if rest == "/hosts" and m == "GET":
                    return self.reply(200, [dict(name=h, tenant=t, status="ready", spoke=c.vms[h]["node"], free_mb=2048,
                                                 containers=[n for (tt, n), s in c.containers.items() if s["host"] == h],
                                                 stacks=[n for (tt, n), hh in c.stacks.items() if hh == h])
                                            for h, t in c.hosts.items() if not scope or t == scope])
                if rest == "/hosts" and m == "POST":
                    h = f"ctr-{uuid.uuid4().hex[:4]}"
                    c.hosts[h] = tenant
                    c.vm(h, tenant, c.place_on, f"10.0.0.{len(c.vms) + 80}", "lab-container", "dock-alpine-322")
                    return self.job("/addon/containers")
                if rest.startswith("/hosts/") and m == "DELETE":
                    h = rest.split("/")[2]
                    if any(s["host"] == h for s in c.containers.values()) or h in c.stacks.values():
                        return self.reply(409, dict(detail=f"{h} has containers"))
                    c.hosts.pop(h)
                    c.delete_vm(h)
                    return self.job("/addon/containers")
                if rest.startswith("/stacks/") and m == "DELETE":
                    c.stacks.pop((scope, rest.split("/")[2]))
                    return self.job("/addon/containers")
                if rest == "" and m == "GET":
                    return self.reply(200, [dict(s, name=n, tenant=t) for (t, n), s in c.containers.items()
                                            if not scope or t == scope])
                if rest == "" and m == "POST":
                    b = self.body()
                    host = b.get("host") or next((h for h, t in c.hosts.items() if t == tenant), None)
                    if host is None:
                        host = f"ctr-{uuid.uuid4().hex[:4]}"
                        c.hosts[host] = tenant
                        c.vm(host, tenant, c.place_on, f"10.0.0.{len(c.vms) + 80}", "lab-container", "dock-alpine-322")
                    c.containers[(tenant, b["name"])] = dict(b, host=host, status="running")
                    return self.job("/addon/containers")
                if rest.count("/") == 1 and m == "DELETE":
                    c.containers.pop((scope, rest[1:]))
                    return self.job("/addon/containers")
            return self.reply(404, dict(detail=f"fake: no {m} {p}"))

    do_GET = do_POST = do_DELETE = route


class FenceGuestTest(unittest.TestCase):
    """Exercise the spoke fencing protocol without a Cloud API or SSH server."""

    def test_fence_guest_queries_and_verifies_spoke(self):
        f = failover.Failover.__new__(failover.Failover)
        f.hubctl = lambda *args: list(args)
        completed = failover.subprocess.CompletedProcess
        responses = [completed([], 0, "guest\nother\n", ""),
                     completed([], 0, "", ""),
                     completed([], 0, "guest\nother\n", ""),
                     completed([], 0, "Domain destroyed\n", ""),
                     completed([], 0, "other\n", "")]
        with mock.patch.object(failover.subprocess, "run", side_effect=responses) as run:
            self.assertEqual(f.fence_guest("hv301", "guest"), (True, "stopped; autostart disabled"))
        self.assertEqual([c.args[0] for c in run.call_args_list], [
            ["exec", "hv301", "virsh list --all --name"],
            ["exec", "hv301", "virsh autostart --disable guest"],
            ["exec", "hv301", "virsh list --name"],
            ["exec", "hv301", "virsh destroy guest"],
            ["exec", "hv301", "virsh list --name"],
        ])

    def test_missing_or_stopped_guest_is_success_but_ssh_failure_is_not(self):
        f = failover.Failover.__new__(failover.Failover)
        f.hubctl = lambda *args: list(args)
        completed = failover.subprocess.CompletedProcess
        for responses, ok, calls in [
            ([completed([], 0, "other\n", "")], True, 1),
            ([completed([], 255, "", "connection failed")], False, 1),
            ([completed([], 0, "guest\n", ""), completed([], 1, "", "autostart failed")], False, 2),
            ([completed([], 0, "guest\n", ""), completed([], 0, "", ""),
              completed([], 0, "", "")], True, 3),
            ([completed([], 0, "guest\n", ""), completed([], 0, "", ""),
              completed([], 0, "guest\n", ""), completed([], 0, "", ""),
              completed([], 0, "guest\n", "")], False, 5),
            ([completed([], 0, "guest\n", ""), completed([], 0, "", ""),
              completed([], 0, "guest\n", ""), completed([], 0, "", ""),
              completed([], 255, "", "connection failed")], False, 5),
        ]:
            with self.subTest(responses=responses), \
                    mock.patch.object(failover.subprocess, "run", side_effect=responses) as run:
                self.assertEqual(f.fence_guest("hv301", "guest")[0], ok)
                self.assertEqual(run.call_count, calls)


class FailoverTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        global CLOUD
        CLOUD = Cloud()
        self.c = CLOUD
        self.tmp = Path(tempfile.mkdtemp())
        self.hublog = self.tmp / "hubctl.log"
        hub = self.tmp / "hubctl"
        hub.write_text(f"""#!/bin/sh
echo "$@" >> {self.hublog}
case "$*" in
  *'virsh list --all --name') printf 'web1\\nctr-a1\\nb1\\n' ;;
  *'virsh list --name')
    for guest in web1 ctr-a1 b1; do
      if ! grep -Fxq "exec $2 virsh destroy $guest" {self.hublog}; then printf '%s\\n' "$guest"; fi
    done ;;
esac
exit 0
""")
        hub.chmod(0o755)
        self.env = mock.patch.dict(os.environ, VDC_API=self.url, VDC_USER="admin", VDC_PASS="x")
        self.env.start()
        # tenant-a: a web VM with a campus port and a floating IP, on hv102 (the one we lose)
        self.c.vm("web1", "tenant-a", "hv102", "10.199.20.30", fip="10.21.0.40")
        self.c.port("tenant-a", "web1", 80, 47010)
        self.c.vm("db1", "tenant-a", "hv101", "10.199.20.31")
        # tenant-a also has a container host on hv102 with nginx and a PaaS replica
        self.c.vm("ctr-a1", "tenant-a", "hv102", "10.199.20.40", "lab-container", "dock-alpine-322")
        self.c.hosts["ctr-a1"] = "tenant-a"
        self.c.containers[("tenant-a", "web")] = dict(host="ctr-a1", image="nginx:alpine", flavor="ctr-micro",
                                                     command=[], env={}, expose="ports",
                                                     ports=[dict(port=80, protocol="tcp", host_port=20000,
                                                                 campus_port=47020)])
        self.c.containers[("tenant-a", "paas-demo-1")] = dict(host="ctr-a1", image="nginx:alpine",
                                                             flavor=None, cpus=0.25, mem_mb=128, command=[],
                                                             env={}, expose="internal", ports=[])
        # tenant-b can be opted out even though automatic rebuild is the default
        self.c.vm("b1", "tenant-b", "hv102", "10.199.30.10")

    def tearDown(self):
        self.env.stop()

    def config(self, **over):
        cfg = dict(grace_seconds=60, interval_seconds=1, portal=self.url, hubctl=[str(self.tmp / "hubctl")],
                   state_dir=str(self.tmp / "state"),
                   tenants={"tenant-a": dict(after=['test -n "$VDC_TOKEN" && test -z "$VDC_PASS" '
                                                     '&& test -z "$VDC_USER" && echo "after $RECOVERY_TENANT"']),
                            "tenant-b": dict(vms="wait", containers="wait")})
        cfg.update(over)
        path = self.tmp / "recovery.yaml"
        path.write_text(yaml.safe_dump(cfg))
        return failover.load_config(path)

    def make(self, cfg, dry=False):
        return failover.Failover(cfg, failover.Clouds(cfg), dry_run=dry)

    def quiet(self, fn, *a):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            r = fn(*a)
        return r, out.getvalue()

    # ------------------------------------------------------------------ the tests
    def test_grace_then_rebuild_then_fence(self):
        cfg = self.config()
        f = self.make(cfg)
        clock = [1000.0]
        with mock.patch.object(failover, "now", lambda: clock[0]):
            self.c.nodes["hv102"] = "NotReady"
            self.quiet(f.step)
            self.assertIn("web1", self.c.vms)                       # inside the grace period: nothing moves
            self.assertEqual(self.c.vms["web1"]["node"], "hv102")
            clock[0] += 61
            _, out = self.quiet(f.step)
        # web1 is back on another spoke, the way it was
        w = self.c.vms["web1"]
        self.assertEqual((w["node"], w["ip"], w["flavor"], w["image"]), ("hv103", "10.199.20.30", "lab-micro", "alpine-322"))
        self.assertEqual([p["campus_port"] for p in self.c.ports if p["target"] == "web1"], [47010])
        self.assertEqual(self.c.fips["10.21.0.40"]["target"], "web1")
        self.assertEqual(self.c.vms["db1"]["node"], "hv101")         # not on the lost spoke: untouched
        # the lost container host is gone, nginx runs again, the PaaS replica is left to its manifest
        self.assertNotIn("ctr-a1", self.c.hosts)
        self.assertIn(("tenant-a", "web"), self.c.containers)
        self.assertNotIn(("tenant-a", "paas-demo-1"), self.c.containers)
        self.assertEqual(self.c.vms[self.c.containers[("tenant-a", "web")]["host"]]["node"], "hv103")
        # tenant-b explicitly waits for the spoke
        self.assertEqual(self.c.vms["b1"]["node"], "hv102")
        self.assertIn("vms: wait", out)
        self.assertIn("after tenant-a", out)
        self.assertIn(("POST", "/addon/containers", "recovery:tenant-a"), self.c.calls)
        # the incident and the generated IaC file
        st = json.loads((cfg["state"] / "nodes.json").read_text())
        iid = st["hv102"]["evacuated"]
        inc = json.loads((cfg["state"] / "incidents" / iid / "incident.json").read_text())
        self.assertEqual(inc["recovery_seconds"], 61)
        doc = yaml.safe_load((cfg["state"] / "incidents" / iid / "tenant-a.yaml").read_text())
        self.assertEqual(doc["vms"][0]["ports"][0]["campus_port"], 47010)
        # a second round changes nothing
        calls = len(self.c.calls)
        with mock.patch.object(failover, "now", lambda: clock[0] + 30):
            self.quiet(f.step)
        self.assertFalse([c for c in self.c.calls[calls:] if c[0] != "GET"])
        # the spoke comes back: the stale copies of the rebuilt guests are stopped, not b1
        self.c.nodes["hv102"] = "Ready"
        self.c.vms["b1"]["node"] = "hv102"
        with mock.patch.object(failover, "now", lambda: clock[0] + 60), \
                mock.patch.object(failover.os, "geteuid", return_value=0):
            self.quiet(f.step)
        fenced = self.hublog.read_text()
        self.assertIn("exec hv102 virsh destroy web1", fenced)
        self.assertIn("exec hv102 virsh destroy ctr-a1", fenced)
        self.assertNotIn("destroy b1", fenced)
        st = json.loads((cfg["state"] / "nodes.json").read_text())
        self.assertIsNone(st["hv102"]["evacuated"])
        self.assertEqual(st["hv102"]["fenced"], iid)

    def test_back_within_grace_keeps_the_original(self):
        f = self.make(self.config())
        clock = [1000.0]
        with mock.patch.object(failover, "now", lambda: clock[0]):
            self.c.nodes["hv102"] = "NotReady"
            self.quiet(f.step)
            clock[0] += 30
            self.c.nodes["hv102"] = "Ready"
            _, out = self.quiet(f.step)
            clock[0] += 120
            self.quiet(f.step)
        self.assertIn("Ready again after 30s", out)
        self.assertFalse([c for c in self.c.calls if c[0] == "DELETE"])
        self.assertFalse(self.hublog.exists())

    def test_too_many_spokes_down_holds(self):
        f = self.make(self.config())
        clock = [1000.0]
        with mock.patch.object(failover, "now", lambda: clock[0]):
            self.c.nodes.update(hv101="NotReady", hv102="NotReady")
            self.quiet(f.step)
            clock[0] += 120
            _, out = self.quiet(f.step)
        self.assertIn("check the hub and the underlay", out)
        self.assertFalse([c for c in self.c.calls if c[0] == "DELETE"])

    def test_dry_run_changes_nothing(self):
        cfg = self.config()
        f = self.make(cfg, dry=True)
        self.c.nodes["hv102"] = "NotReady"
        _, out = self.quiet(f.evacuate, "hv102")
        self.assertIn("vdc.py apply -f tenant-a.yaml: planned", out)
        self.assertFalse([c for c in self.c.calls if c[0] != "GET" and c[1] != "/auth/token"])
        self.assertFalse(cfg["state"].exists())

    def test_campus_port_taken_falls_back(self):
        f = self.make(self.config())
        self.c.nodes["hv102"] = "NotReady"
        orig = Cloud.delete_vm

        def steal(cloud, name):               # someone grabs 47010 while web1 is rebuilt
            orig(cloud, name)
            if name == "web1":
                cloud.port("tenant-b", "b1", 22, 47010)
        with mock.patch.object(Cloud, "delete_vm", steal):
            _, out = self.quiet(f.evacuate, "hv102")
        mine = [p["campus_port"] for p in self.c.ports if p["target"] == "web1"]
        self.assertEqual(len(mine), 1)
        self.assertNotEqual(mine[0], 47010)
        self.assertIn("taking the next free one", out)

    def test_manifest_policy_and_vdc_plan(self):
        man = self.tmp / "tenant.yaml"
        man.write_text(yaml.safe_dump({"vms": [dict(name="web1", flavor="lab-micro", image="alpine-322",
                                                    ip="10.199.20.30", ports=[dict(port=80, campus_port=47010)]),
                                               dict(name="db1", flavor="lab-micro", image="alpine-322")]}))
        credentials = self.tmp / "tenant-a.env"
        credentials.write_text("VDC_USER=tenant-a-admin\nVDC_PASS=secret\n")
        credentials.chmod(stat.S_IRUSR | stat.S_IWUSR)
        cfg = self.config(tenants={"tenant-a": dict(credentials=str(credentials), vms="manifest",
                                                     manifest=str(man), containers="wait")})
        self.c.nodes["hv102"] = "NotReady"
        # vdc.py sees the lost VM and leaves it alone
        import subprocess
        env = dict(os.environ, VDC_USER="tenant-a-admin", VDC_PASS="x")
        r = subprocess.run([sys.executable, cfg["vdc"], "plan", "-f", str(man)], env=env, capture_output=True,
                           text=True)
        self.assertIn("node unreachable, left alone: web1", r.stdout)
        self.assertIn("no changes", r.stdout)
        self.quiet(self.make(cfg).evacuate, "hv102")
        self.assertEqual((self.c.vms["web1"]["node"], self.c.vms["web1"]["ip"]), ("hv103", "10.199.20.30"))
        self.assertEqual(self.c.vms["db1"]["node"], "hv101")
        self.assertIn("ctr-a1", self.c.hosts)
        self.assertIn(("POST", "/tenant/vms", "tenant-a-admin"), self.c.calls)

    def test_vdc_adds_a_missing_port_to_a_running_vm(self):
        man = self.tmp / "tenant.yaml"
        man.write_text(yaml.safe_dump({"vms": [dict(name="db1", flavor="lab-micro", image="alpine-322",
                                                    ports=[dict(port=5432, campus_port=47030)])]}))
        import subprocess
        env = dict(os.environ, VDC_USER="tenant-a-admin", VDC_PASS="x")
        run = lambda *a: subprocess.run([sys.executable, str(HERE.parent / "vdc.py"), *a, "-f", str(man)],
                                        env=env, capture_output=True, text=True)
        self.assertIn("+ port db1:5432/tcp", run("plan").stdout)
        self.assertEqual(run("apply", "-y").returncode, 0)
        self.assertIn(47030, [p["campus_port"] for p in self.c.ports if p["target"] == "db1"])
        self.assertIn("no changes", run("plan").stdout)

    def test_status_shows_the_plan(self):
        f = self.make(self.config())
        self.c.nodes["hv102"] = "NotReady"
        with mock.patch.object(failover, "now", lambda: 1000.0):
            self.quiet(f.step)
        with mock.patch.object(failover, "now", lambda: 1020.0):
            _, out = self.quiet(f.status)
        self.assertIn("rebuild elsewhere in 40s", out)
        self.assertIn("web1", out)
        self.assertIn("vms: wait", out)                              # b1 of tenant-b
        self.assertIn("containers: rebuild", out)                    # ctr-a1

    def test_container_api_down_waits(self):
        f = self.make(self.config(portal="http://127.0.0.1:9"))
        self.c.nodes["hv102"] = "NotReady"
        with mock.patch.object(failover, "now", lambda: 1000.0):
            self.quiet(f.step)
        with mock.patch.object(failover, "now", lambda: 1100.0):
            _, out = self.quiet(f.step)
        self.assertIn("cannot evacuate yet", out)
        self.assertFalse([c for c in self.c.calls if c[0] == "DELETE"])
        self.assertFalse(f.state["hv102"].get("evacuated"))

    def test_unlisted_tenants_recover_with_no_credentials_files(self):
        f = self.make(self.config(tenants={}))
        self.c.nodes["hv102"] = "NotReady"
        del self.c.containers[("tenant-a", "paas-demo-1")]
        self.quiet(f.evacuate, "hv102")
        for tenant, vm in [("tenant-a", "web1"), ("tenant-b", "b1")]:
            self.assertEqual(self.c.vms[vm]["node"], "hv103")
            self.assertIn(("POST", f"/provider/tenants/{tenant}/recovery-token", "admin"), self.c.calls)
            self.assertIn(("POST", "/tenant/vms", f"recovery:{tenant}"), self.c.calls)
        self.assertIn(("POST", "/addon/containers", "recovery:tenant-a"), self.c.calls)

    def test_temporary_token_failure_retries_without_releasing_guests(self):
        f = self.make(self.config(grace_seconds=0, tenants={}))
        self.c.nodes["hv102"] = "NotReady"
        self.c.recovery_available = False
        _, out = self.quiet(f.step)
        self.assertIn("trying again next round", out)
        self.assertFalse([c for c in self.c.calls if c[0] == "DELETE"])
        self.assertFalse(f.state["hv102"].get("evacuated"))
        self.c.recovery_available = True
        self.quiet(f.step)
        self.assertEqual(self.c.vms["b1"]["node"], "hv103")

    def test_default_policy_keeps_container_hosts_with_unrecoverable_workloads(self):
        f = self.make(self.config(tenants={}))
        self.c.nodes["hv102"] = "NotReady"
        self.c.vm("ctr-b1", "tenant-b", "hv102", "10.199.30.40", "lab-container", "dock-alpine-322")
        self.c.hosts["ctr-b1"] = "tenant-b"
        self.c.stacks[("tenant-b", "compose-demo")] = "ctr-b1"
        _, out = self.quiet(f.evacuate, "hv102")
        self.assertIn("Unknown PaaS container naming", out)
        self.assertIn("Compose stacks need manual recovery", out)
        self.assertIn(("tenant-a", "paas-demo-1"), self.c.containers)
        self.assertIn(("tenant-b", "compose-demo"), self.c.stacks)
        self.assertEqual(self.c.vms["web1"]["node"], "hv103")


if __name__ == "__main__":
    unittest.main()
