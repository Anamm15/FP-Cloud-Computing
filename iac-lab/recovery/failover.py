#!/usr/bin/env python3
"""failover.py - bring back the guests of a spoke that lost the hub, on the spokes that are left.

    python failover.py status   [-c recovery.yaml]              nodes, how long they are down, what would move
    python failover.py watch    [-c recovery.yaml] [--dry-run]   the loop: detect, wait, fence, rebuild, fence again
    python failover.py evacuate NODE [-c ...] [--yes|--dry-run]  rebuild the guests of NODE now (no grace period)
    python failover.py fence    NODE [-c ...]                    stop the stale copies on NODE after it came back

Why: every guest reaches its tenant network through the hub (Geneve to the hub, DHCP, gateway,
NAT and campus ports live there), and its disk lives on the spoke. A spoke that loses the hub
therefore takes all its guests down with it, even if the laptop still runs them. Nothing else
can start a copy: there is no shared storage, so "migration" here means a rebuild, like
OpenStack's evacuate without shared disks or Kubernetes rescheduling a pod.

What the loop does, for every spoke the hub reports NotReady (3 missed heartbeats, 30 s):
  1. detect   note when the spoke went NotReady (kept in STATE_DIR/nodes.json across restarts)
  2. wait     grace_seconds (default 300): a Wi-Fi drop or a reboot usually comes back by itself,
              and then the original guests, with their disks, return untouched (runbook 5)
  3. guard    don't evacuate when too many spokes are down at once (max_down_fraction): that
              points at the hub or the underlay, and rebuilding would only make it worse
  4. record   write an incident (STATE_DIR/incidents/ID/) with every guest on the spoke: tenant,
              flavor, image, address, campus ports, floating IP, containers on container hosts
  5. rebuild  by default, or as overridden for a tenant in recovery.yaml:
                vms: rebuild   delete the lost registration (provider), write an IaC manifest of
                               the VMs with the same name, flavor, image, address, campus ports
                               and floating IP, and apply it with vdc.py as the tenant
                vms: manifest  same delete, then apply the tenant's own tenant.yaml with vdc.py
                vms: wait      only report; the tenant's guests wait for the spoke
                containers: rebuild   release recoverable container hosts and their containers (CaaS),
                               then run the plain containers again as the tenant;
                               PaaS apps (paas-*) are brought back by an `after:` command
                after: [...]   commands run as the tenant afterwards: Ansible, restore a backup,
                               `controller.py apply -f apps.yml` for PaaS apps
  6. fence    when the old spoke answers again, stop (virsh destroy) the stale copies of the
              rebuilt guests on it before they clash with the new ones (same name, same address).
              Their disks stay on the spoke for salvage.

Settings: VDC_API, VDC_USER, VDC_PASS of a provider account (as for vdc.py), and recovery.yaml
(see recovery.example.yaml). Run it on the main PC from the root of the repository.
"""
import argparse
import json
import os
import shlex
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from vdc_api import ApiError, Vdc  # noqa: E402

ADDON = "/addon/containers"
PAAS_PREFIX = "paas-"
DEFAULT_POLICY = dict(vms="rebuild", containers="rebuild", manifest=None, credentials=None, after=())


# ---------------------------------------------------------------- settings
def load_config(path):
    path = Path(path).expanduser()
    with open(path) as f:
        cfg = yaml.safe_load(f) or {}
    base = path.resolve().parent
    out = dict(
        grace=int(cfg.get("grace_seconds", 300)),
        interval=int(cfg.get("interval_seconds", 15)),
        max_down_fraction=float(cfg.get("max_down_fraction", 0.5)),
        fence=bool(cfg.get("fence", True)),
        portal=(cfg.get("portal") or os.environ.get("VDC_PORTAL") or "").rstrip("/") or None,
        hubctl=cfg.get("hubctl") or ["./vdc-cluster/cluster.sh", "hubctl"],
        vdc=str(Path(cfg.get("vdc_py") or HERE.parent / "vdc.py")),
        state=(base / cfg.get("state_dir", "state")).resolve(),
        tenants={},
    )
    if isinstance(out["hubctl"], str):
        out["hubctl"] = shlex.split(out["hubctl"])
    for name, t in (cfg.get("tenants") or {}).items():
        t = t or {}
        vms = t.get("vms", DEFAULT_POLICY["vms"])
        containers = t.get("containers", DEFAULT_POLICY["containers"])
        if vms not in ("rebuild", "manifest", "wait"):
            sys.exit(f"tenant {name}: vms must be rebuild, manifest or wait")
        if containers not in ("rebuild", "wait"):
            sys.exit(f"tenant {name}: containers must be rebuild or wait")
        if vms == "manifest" and not t.get("manifest"):
            sys.exit(f"tenant {name}: vms: manifest needs manifest: PATH")
        out["tenants"][name] = dict(
            vms=vms, containers=containers,
            manifest=str((base / Path(t["manifest"]).expanduser()).resolve()) if t.get("manifest") else None,
            credentials=str(Path(t["credentials"]).expanduser()) if t.get("credentials") else None,
            after=list(t.get("after") or []),
        )
    return out


def tenant_env(path):
    """KEY=VALUE lines (VDC_USER, VDC_PASS, ...) of a file only its owner can read"""
    p = Path(path)
    if p.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        log(f"warning: {p} can be read by others: chmod 600 {p}")
    env = {}
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip().removeprefix("export ").strip()] = v.strip().strip("'\"")
    if not env.get("VDC_USER") or not env.get("VDC_PASS"):
        raise ApiError(f"{p}: needs VDC_USER= and VDC_PASS=")
    return env


# ---------------------------------------------------------------- output
LOGFILE = None


def now():
    return time.time()


def stamp(t=None):
    return datetime.fromtimestamp(t or now(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(msg):
    line = f"{stamp()} {msg}"
    print(line, flush=True)
    if LOGFILE:
        with open(LOGFILE, "a") as f:
            f.write(line + "\n")


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True))
    tmp.replace(path)


def read_json(path, default):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return default


# ---------------------------------------------------------------- the clouds
class Clouds:
    """the provider's view (Cloud API + Container API) and, on demand, a tenant's"""

    RELOGIN = 1200   # seconds: log in again before the API's tokens run out on a long watch

    def __init__(self, cfg, provider=None):
        self.cfg = cfg
        self.p = provider or Vdc(token="")
        self._tenants = {}
        self.since = time.monotonic()

    def fresh(self):
        if time.monotonic() - self.since > self.RELOGIN:
            self.p = Vdc(api=self.p.api, token="")
            self._tenants.clear()
            self.since = time.monotonic()

    # ---- Cloud API, as the provider
    def nodes(self):
        return self.p.get("/provider/nodes")

    def vms(self):
        return self.p.get("/provider/vms")

    def ports(self):
        return self.p.get("/provider/ports")

    def delete_vm(self, name):
        self.p.job("DELETE", f"/provider/vms/{name}")

    # ---- Container API through the portal, as the provider or a tenant
    def caas(self, session, method, path="", body=None, params=None, missing=False):
        if not self.cfg["portal"]:
            raise ApiError("portal: is not set in recovery.yaml (needed for container hosts)")
        r = session.request(method, self.cfg["portal"] + ADDON + path, json=body, params=params, timeout=65)
        if missing and r.status_code == 404:
            return None
        if r.status_code >= 400:
            raise ApiError(f"CaaS {method} {path or '/'}: {Vdc._detail(r)}")
        return r.json() if r.content else None

    def caas_job(self, session, method, path, body=None, params=None, timeout=2700):
        reply = self.caas(session, method, path, body, params, missing=method == "DELETE")
        if not reply or not reply.get("job"):
            return None
        deadline = now() + timeout
        while now() < deadline:
            j = self.caas(session, "GET", f"/jobs/{reply['job']}", params=params)
            if j["state"] == "finished":
                return j
            if j["state"] in ("failed", "unknown"):
                raise ApiError(f"CaaS job {reply['job']} {j['state']}: {j.get('error') or ''}".strip())
            time.sleep(2)
        raise ApiError(f"CaaS job {reply['job']} still pending after {timeout}s")

    def hosts(self):
        try:
            return self.caas(self.p.s, "GET", "/hosts")
        except (ApiError, requests.RequestException) as e:
            raise ApiError(f"Container API not reachable ({e}): cannot tell container hosts from plain VMs")

    def containers(self):
        return self.caas(self.p.s, "GET", "") if self.cfg["portal"] else []

    # ---- a temporary tenant session, or a legacy explicitly configured account
    def tenant(self, name, credentials):
        try:
            self.fresh()
            if name in self._tenants:
                return self._tenants[name]
            if credentials:
                env = tenant_env(credentials)
                api = Vdc(api=self.p.api, user=env["VDC_USER"], password=env["VDC_PASS"])
            else:
                reply = self.p.call("POST", f"/provider/tenants/{name}/recovery-token")
                token = reply["access_token"]
                api, env = Vdc(api=self.p.api, token=token), {"VDC_TOKEN": token}
        except (OSError, SystemExit) as e:
            raise ApiError(f"{name}: {e}") from e
        self._tenants[name] = (api, env)
        return api, env


# ---------------------------------------------------------------- what is on a node
def victims_of(clouds, node):
    """every guest the registry places on NODE, with what clients use to reach it"""
    vms = [v for v in clouds.vms() if v.get("node") == node]
    if not vms:
        return []
    ports = clouds.ports()
    hosts = clouds.hosts()
    host_names = {h["name"] for h in hosts}
    containers = clouds.containers() if host_names & {v["name"] for v in vms} else []
    out = []
    for v in vms:
        mine = [dict(port=p["port"], protocol=p["protocol"], campus_port=p["campus_port"])
                for p in ports
                if p["tenant"] == v["tenant"] and (p["target"] == v["name"] or (v.get("ip") and p.get("address") == v["ip"]))]
        rec = dict(name=v["name"], tenant=v["tenant"], flavor=v["flavor"], image=v["image"], ip=v.get("ip"),
                   floating_ip=v.get("floating_ip"), ports=mine, status=v.get("status"),
                   container_host=v["name"] in host_names or str(v["image"]).startswith("dock-"))
        if rec["container_host"]:
            if v["name"] not in host_names:          # a Docker host image, but CaaS does not know it
                containers = containers or []
            rec["containers"] = [c for c in containers if c.get("host") == v["name"]]
            rec["stacks"] = next((h.get("stacks") or [] for h in hosts if h["name"] == v["name"]), [])
            # the ports belong to the containers: CaaS opens them again when it runs them
            rec["ports"] = []
        out.append(rec)
    return out


def manifest_for(vms):
    """the tenant.yaml (vdc.py) that rebuilds these VMs the way they were"""
    out = []
    for v in vms:
        e = {"name": v["name"], "flavor": v["flavor"], "image": v["image"]}
        if v.get("ip"):
            e["ip"] = v["ip"]
        if v.get("ports"):
            e["ports"] = [{"port": p["port"], "protocol": p["protocol"], "campus_port": p["campus_port"]}
                          for p in v["ports"]]
        if v.get("floating_ip"):
            e["floating_ip"] = v["floating_ip"]
        out.append(e)
    return {"vms": out}


def container_spec(c):
    """the body of POST /addon/containers that runs container C again"""
    body = {"name": c["name"], "image": c["image"], "command": c.get("command") or [], "env": c.get("env") or {},
            "expose": c.get("expose") or "internal",
            "ports": [{"port": p["port"], "protocol": p.get("protocol", "tcp")} for p in c.get("ports") or []]}
    if c.get("flavor"):
        body["flavor"] = c["flavor"]
    else:
        body["cpus"], body["mem_mb"] = c["cpus"], c["mem_mb"]
    return body


def container_hold(host, policy):
    if policy["containers"] == "wait":
        return "containers: wait"
    if host["stacks"]:
        return "Compose stacks need manual recovery"
    if not policy["after"] and any(c["name"].startswith(PAAS_PREFIX) for c in host["containers"]):
        return "PaaS recovery needs an after hook"
    return None


# ---------------------------------------------------------------- the steps
class Failover:
    def __init__(self, cfg, clouds, dry_run=False):
        self.cfg, self.c, self.dry = cfg, clouds, dry_run
        self.nodes_file = cfg["state"] / "nodes.json"
        self.state = read_json(self.nodes_file, {})

    def save(self):
        if not self.dry:
            save_json(self.nodes_file, self.state)

    def policy(self, tenant):
        return self.cfg["tenants"].get(tenant, DEFAULT_POLICY)

    # ---- one round of the loop
    def step(self):
        try:
            self.c.fresh()
            nodes = {n["name"]: n for n in self.c.nodes()}
        except (ApiError, requests.RequestException, SystemExit) as e:
            log(f"cloud API not reachable ({e}): nothing decided this round")
            return
        spokes = [n for n in nodes if n != "hub"]
        down = [n for n in spokes if nodes[n]["status"] != "Ready"]
        t = now()
        for name in spokes:
            rec = self.state.setdefault(name, {})
            if nodes[name]["status"] == "Ready":
                if rec.get("down_since"):
                    log(f"{name}: Ready again after {int(t - rec['down_since'])}s")
                rec["down_since"] = None
                if rec.get("evacuated"):
                    if self.cfg["fence"]:
                        self.fence(name, rec["evacuated"])
                    rec["fenced"], rec["evacuated"] = rec["evacuated"], None
                continue
            if not rec.get("down_since"):
                rec["down_since"] = t
                log(f"{name}: {nodes[name]['status']} ({nodes[name].get('guests', '?')} guest(s)); "
                    f"waiting {self.cfg['grace']}s before rebuilding them elsewhere")
            if rec.get("evacuated") or t - rec["down_since"] < self.cfg["grace"]:
                continue
            if spokes and len(down) / len(spokes) > self.cfg["max_down_fraction"]:
                if not rec.get("held"):
                    log(f"{name}: not evacuating: {len(down)} of {len(spokes)} spokes are down at once - "
                        "check the hub and the underlay first (runbook 5)")
                rec["held"] = True
                continue
            rec["held"] = False
            try:
                rec["evacuated"] = self.evacuate(name, rec["down_since"])
            except (ApiError, requests.RequestException) as e:
                log(f"{name}: cannot evacuate yet ({e}); trying again next round")
        self.save()

    # ---- rebuild everything of NODE somewhere else
    def evacuate(self, node, down_since=None):
        started = now()
        victims = victims_of(self.c, node)
        by_tenant = {}
        for victim in victims:
            by_tenant.setdefault(victim["tenant"], []).append(victim)
        plans = []
        for tenant, guests in sorted(by_tenant.items()):
            pol = self.policy(tenant)
            needs_session = pol["after"] or any(
                container_hold(guest, pol) is None if guest["container_host"] else pol["vms"] != "wait"
                for guest in guests)
            # A failed token request must leave the registrations intact so the watch can retry.
            if needs_session and not self.dry:
                self.c.tenant(tenant, pol["credentials"])
            plans.append((tenant, guests, pol))
        iid = f"{datetime.fromtimestamp(started, timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{node}"
        idir = self.cfg["state"] / "incidents" / iid
        incident = dict(id=iid, node=node, down_since=down_since, started=started, victims=victims, actions=[],
                        dry_run=self.dry)
        log(f"{node}: declared lost, incident {iid}: {len(victims)} guest(s) "
            f"{', '.join(v['name'] for v in victims) or '-'}")

        def note(tenant, what, result="ok", detail=""):
            incident["actions"].append(dict(at=stamp(), tenant=tenant, what=what, result=result, detail=detail))
            log(f"  [{tenant}] {what}: {result}{(' - ' + detail) if detail else ''}")
            if not self.dry:
                save_json(idir / "incident.json", incident)

        if not self.dry:
            save_json(idir / "incident.json", incident)
        for tenant, guests, pol in plans:
            try:
                self.rebuild_tenant(tenant, guests, pol, idir, note)
            except (ApiError, requests.RequestException, subprocess.CalledProcessError, OSError) as e:
                note(tenant, "rebuild", "failed", f"{e} - finish by hand (runbook 5), then rerun the step")
        incident["finished"] = now()
        took = int(incident["finished"] - (down_since or started))
        incident["recovery_seconds"] = took
        if not self.dry:
            save_json(idir / "incident.json", incident)
        log(f"{node}: incident {iid} done, {took}s after the spoke went down"
            + (" (dry run: nothing was changed)" if self.dry else ""))
        return iid

    def rebuild_tenant(self, tenant, vms, pol, idir, note):
        plain = [v for v in vms if not v["container_host"]]
        hosts = [v for v in vms if v["container_host"]]
        if pol["vms"] == "wait" and pol["containers"] == "wait" and not pol["after"]:
            note(tenant, "policy wait", "skipped",
                 f"{len(vms)} guest(s) stay registered on the lost spoke until it returns")
            return

        # 1. container hosts: let CaaS forget what ran there, keep the specs to run them again
        rerun = []
        for h in hosts:
            if reason := container_hold(h, pol):
                note(tenant, f"container host {h['name']}", "skipped", reason)
                continue
            for c in h["containers"]:
                if not self.dry:
                    self.c.caas_job(self.c.p.s, "DELETE", f"/{c['name']}", params={"tenant": tenant})
                note(tenant, f"forget container {c['name']} (was on {h['name']})")
                if not c["name"].startswith(PAAS_PREFIX):
                    rerun.append(c)
            if not self.dry:
                self.c.caas_job(self.c.p.s, "DELETE", f"/hosts/{h['name']}", params={"tenant": tenant})
                if h["name"] in {v["name"] for v in self.c.vms()}:    # not a CaaS host: drop the VM itself
                    self.c.delete_vm(h["name"])
            note(tenant, f"remove container host {h['name']}")

        # 2. plain VMs: free the name and address, then let the IaC file create them again
        if plain and pol["vms"] != "wait":
            env = None if self.dry else self.c.tenant(tenant, pol["credentials"])[1]
            for v in plain:
                if not self.dry:
                    self.c.delete_vm(v["name"])
                note(tenant, f"release lost registration {v['name']} ({v.get('ip') or '-'})")
            if pol["vms"] == "rebuild":
                path = idir / f"{tenant}.yaml"
                doc = manifest_for(plain)
                if not self.dry:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text("# written by failover.py: the VMs lost with the spoke, as they were\n"
                                    + yaml.safe_dump(doc, sort_keys=False))
            else:
                path = Path(pol["manifest"])
            self.run(tenant, env, [sys.executable, self.cfg["vdc"], "apply", "-y", "-f", str(path)],
                     note, f"vdc.py apply -f {path.name}")
        elif plain:
            note(tenant, f"VM(s) {', '.join(v['name'] for v in plain)}", "skipped", "vms: wait")

        # 3. plain containers again (CaaS adds a container host when it needs one)
        for c in rerun:
            if not self.dry:
                api, _ = self.c.tenant(tenant, pol["credentials"])
                self.c.caas_job(api.s, "POST", "", container_spec(c))
            note(tenant, f"run container {c['name']} again ({c['image']})")

        # 4. the tenant's own steps: configuration, data, PaaS apps
        for cmd in pol["after"]:
            env = None if self.dry else self.c.tenant(tenant, pol["credentials"])[1]
            self.run(tenant, env, cmd, note, cmd if isinstance(cmd, str) else " ".join(cmd), shell=isinstance(cmd, str))

    def run(self, tenant, env, cmd, note, label, shell=False):
        if self.dry:
            note(tenant, label, "planned")
            return
        e = os.environ.copy()
        for key in ("VDC_USER", "VDC_PASS", "VDC_TOKEN", "PAAS_TENANT_TOKEN"):
            e.pop(key, None)
        e.update(env, VDC_API=self.c.p.api, RECOVERY_TENANT=tenant)
        if self.cfg["portal"]:
            e["VDC_PORTAL"] = self.cfg["portal"]
        r = subprocess.run(cmd, shell=shell, env=e, capture_output=True, text=True)
        output = r.stdout + r.stderr
        if token := env.get("VDC_TOKEN"):
            output = output.replace(token, "[redacted]")
        lines = output.strip().splitlines()
        tail = [x.strip() for x in lines if x.strip().startswith("! ")] + lines[-3:]
        if r.returncode != 0:
            note(tenant, label, "failed", " | ".join(tail))
            raise subprocess.CalledProcessError(r.returncode, label)
        note(tenant, label, "ok", " | ".join(tail))

    # ---- the old spoke is back: its stale copies must not run next to the new ones
    def fence(self, node, iid):
        path = self.cfg["state"] / "incidents" / iid / "incident.json"
        incident = read_json(path, None)
        if not incident:
            log(f"{node}: no incident {iid} to fence")
            return
        try:
            where = {v["name"]: v.get("node") for v in self.c.vms()}
        except (ApiError, requests.RequestException) as e:
            log(f"{node}: cannot read the registry ({e}); fence later with: failover.py fence {node}")
            return
        for v in incident["victims"]:
            rebuilt = any(a["what"].split(" (")[0] in ("release lost registration " + v["name"],
                                                       "remove container host " + v["name"])
                          for a in incident["actions"] if a["result"] == "ok")
            if not rebuilt:
                continue
            if where.get(v["name"]) == node:
                log(f"  {v['name']}: the registered guest runs on {node} now, not fencing it")
                continue
            cmd = f"virsh destroy {shlex.quote(v['name'])}; virsh autostart --disable {shlex.quote(v['name'])}; true"
            if self.dry:
                log(f"  would run on {node}: {cmd}")
                continue
            r = subprocess.run(self.hubctl("exec", node, cmd), capture_output=True, text=True)
            out = (r.stdout + r.stderr).strip().replace("\n", " ")
            log(f"  fenced stale {v['name']} on {node}: {'ok' if r.returncode == 0 else 'failed'} {out[:160]}")
        incident["fenced"] = stamp()
        if not self.dry:
            save_json(path, incident)
        log(f"{node}: stale copies stopped; their disks stay on {node} for salvage "
            f"(remove later: hubctl exec {node} virsh undefine NAME --remove-all-storage)")

    def hubctl(self, *args):
        cmd = list(self.cfg["hubctl"]) + list(args)
        if os.geteuid() != 0 and cmd[0] != "sudo":
            cmd = ["sudo", "-n"] + cmd
        return cmd

    # ---- what would happen now
    def status(self):
        nodes = self.c.nodes()
        t = now()
        print(f"{'NODE':10} {'STATUS':9} {'GUESTS':6} {'DOWN':>7}  PLAN")
        for n in nodes:
            rec = self.state.get(n["name"], {})
            down = f"{int(t - rec['down_since'])}s" if rec.get("down_since") else "-"
            if n["name"] == "hub" or n["status"] == "Ready":
                plan = f"fenced {rec['fenced']}" if rec.get("fenced") else ""
            elif rec.get("evacuated"):
                plan = f"evacuated ({rec['evacuated']}); fenced when it returns"
            elif rec.get("down_since"):
                left = max(0, self.cfg["grace"] - int(t - rec["down_since"]))
                plan = f"rebuild elsewhere in {left}s"
            else:
                plan = "seen down now; the watch starts the grace period"
            print(f"{n['name']:10} {n['status']:9} {n.get('guests', 0):<6} {down:>7}  {plan}")
            if n["status"] != "Ready" and n["name"] != "hub":
                for v in victims_of(self.c, n["name"]):
                    pol = self.policy(v["tenant"])
                    how = (container_hold(v, pol) or "containers: rebuild"
                           if v["container_host"] else f"vms: {pol['vms']}")
                    print(f"{'':10} - {v['name']:14} {v['tenant']:12} {v.get('ip') or '-':15} {how}")


# ---------------------------------------------------------------- command line
def main(argv=None):
    global LOGFILE
    p = argparse.ArgumentParser(description="recover the guests of a lost spoke")
    p.add_argument("command", choices=["status", "watch", "evacuate", "fence"])
    p.add_argument("node", nargs="?")
    p.add_argument("-c", "--config", default=str(HERE / "recovery.yaml"))
    p.add_argument("--dry-run", action="store_true", help="say what would be done, change nothing")
    p.add_argument("-y", "--yes", action="store_true", help="evacuate without asking")
    p.add_argument("--once", action="store_true", help="watch: one round, then exit")
    a = p.parse_args(argv)
    cfg = load_config(a.config)
    if not a.dry_run:
        cfg["state"].mkdir(parents=True, exist_ok=True)
        LOGFILE = cfg["state"] / "failover.log"
    f = Failover(cfg, Clouds(cfg), dry_run=a.dry_run)

    if a.command == "status":
        f.status()
    elif a.command == "watch":
        log(f"watching: grace {cfg['grace']}s, every {cfg['interval']}s, "
            f"automatic recovery with {len(cfg['tenants'])} tenant override(s)"
            + (", dry run" if a.dry_run else ""))
        while True:
            f.step()
            if a.once:
                break
            time.sleep(cfg["interval"])
    elif a.command in ("evacuate", "fence"):
        if not a.node:
            sys.exit(f"usage: failover.py {a.command} NODE")
        node = next((n for n in f.c.nodes() if n["name"] == a.node), None)
        if node is None:
            sys.exit(f"no node {a.node}")
        rec = f.state.setdefault(a.node, {})
        if a.command == "fence":
            iid = rec.get("evacuated") or rec.get("fenced")
            if not iid:
                sys.exit(f"{a.node}: no incident to fence")
            f.fence(a.node, iid)
            rec["fenced"], rec["evacuated"] = iid, None
        else:
            if node["status"] == "Ready":
                sys.exit(f"{a.node} is Ready: drain it the planned way instead (runbook 4)")
            if rec.get("evacuated"):
                sys.exit(f"{a.node} was already evacuated ({rec['evacuated']})")
            if not a.yes and not a.dry_run:
                for v in victims_of(f.c, a.node):
                    print(f"  {v['name']:14} {v['tenant']:12} vms: {f.policy(v['tenant'])['vms']}")
                if input(f"rebuild these elsewhere and fence {a.node} when it returns? (yes/no) ").strip() != "yes":
                    sys.exit("nothing done")
            if not rec.get("down_since"):
                rec["down_since"] = now()
            rec["evacuated"] = f.evacuate(a.node, rec.get("down_since"))
        f.save()


if __name__ == "__main__":
    main()
