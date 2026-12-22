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
                               managed PaaS apps are rebuilt automatically; PostgreSQL requires a saved dump
                after: [...]   commands run as the tenant afterwards: Ansible, restore a backup,
                               other tenant-specific configuration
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
IAC_LAB = HERE.parents[1] / "cloud2023" / "iac-lab"          # vdc.py and vdc_api.py
sys.path.insert(0, str(IAC_LAB))
from vdc_api import ApiError, Vdc  # noqa: E402
import paas_recovery as pr  # noqa: E402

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
        backup_interval=int(cfg.get("backup_interval_seconds", 300)),
        portal=(cfg.get("portal") or os.environ.get("VDC_PORTAL") or "").rstrip("/") or None,
        hubctl=cfg.get("hubctl") or ["./cloud2023/vdc-cluster/cluster.sh", "hubctl"],
        vdc=str(Path(cfg.get("vdc_py") or IAC_LAB / "vdc.py")),
        state=(base / cfg.get("state_dir", "state")).resolve(),
        tenants={},
    )
    if out["backup_interval"] < 0:
        sys.exit("backup_interval_seconds must be nonnegative")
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
    pr.private_json(path, data)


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
    if not policy["after"] and any(c["name"].startswith(PAAS_PREFIX) and not pr.managed(c["name"]) for c in host["containers"]):
        return "Unknown PaaS container naming; manual recovery required"
    return None


# ---------------------------------------------------------------- the steps
class Failover:
    def __init__(self, cfg, clouds, dry_run=False):
        self.cfg, self.c, self.dry = cfg, clouds, dry_run
        self.nodes_file = cfg["state"] / "nodes.json"
        self.state = read_json(self.nodes_file, {})
        self.next_backup = 0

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
                    path = self.cfg['state'] / 'incidents' / rec['evacuated'] / 'incident.json'
                    old = read_json(path, {})
                    if self.cfg['fence'] and not self.fence(name, rec['evacuated']):
                        continue
                    pending = [tenant for tenant, state in old.get('tenant_status', {}).items() if state == 'pending']
                    if pending:
                        try:
                            where = {v['name']: v.get('node') for v in self.c.vms()}
                            for tenant in pending:
                                guests = [v for v in old['victims'] if v['tenant'] == tenant]
                                released = [v for v in guests if where.get(v['name']) != name]
                                if not released and not old.get('checkpoints', {}).get(tenant):
                                    old['tenant_status'][tenant] = 'cancelled'
                                    log(f"{name}: [{tenant}] original guest(s) returned; recovery cancelled")
                            if any(v == 'pending' for v in old['tenant_status'].values()):
                                self.resume(old, path.parent, source_returned=True)
                                if any(v == 'pending' for v in old['tenant_status'].values()):
                                    continue
                            elif not self.dry:
                                old['outcome'] = 'cancelled/source returned'
                                save_json(path, old)
                        except (ApiError, requests.RequestException, OSError) as e:
                            log(f"{name}: recovery retry deferred ({type(e).__name__})")
                            continue
                    rec["fenced"], rec["evacuated"] = rec["evacuated"], None
                continue
            if not rec.get("down_since"):
                rec["down_since"] = t
                log(f"{name}: {nodes[name]['status']} ({nodes[name].get('guests', '?')} guest(s)); "
                    f"waiting {self.cfg['grace']}s before rebuilding them elsewhere")
            if t - rec['down_since'] >= self.cfg['grace'] and spokes and len(down) / len(spokes) > self.cfg['max_down_fraction']:
                if not rec.get('held'):
                    log(f"{name}: not evacuating: {len(down)} of {len(spokes)} spokes are down at once - check the hub and the underlay first (runbook 5)")
                rec['held'] = True
                continue
            if rec.get("evacuated"):
                path = self.cfg['state'] / 'incidents' / rec['evacuated'] / 'incident.json'
                old = read_json(path, {})
                if old.get('tenant_status') and any(v == 'pending' for v in old['tenant_status'].values()):
                    # Retry from the original snapshot, even after registry entries were removed.
                    try:
                        self.resume(old, path.parent)
                    except (ApiError, requests.RequestException, OSError) as e:
                        log(f"{name}: recovery retry deferred ({type(e).__name__})")
                elif old.get('actions') and all(a['result'] == 'skipped' and
                        a['detail'] == 'PaaS recovery needs an after hook' for a in old['actions']):
                    rec['evacuated'] = None  # upgrade a pre-automatic-recovery incident
                if rec.get('evacuated'):
                    continue
            if t - rec["down_since"] < self.cfg["grace"]:
                continue
            rec["held"] = False
            try:
                rec["evacuated"] = self.evacuate(name, rec["down_since"])
            except (ApiError, requests.RequestException) as e:
                log(f"{name}: cannot evacuate yet ({e}); trying again next round")
        self.save()
        if not self.dry and self.cfg['backup_interval'] > 0 and t >= self.next_backup and not down and not any(r.get('evacuated') for r in self.state.values()):
            self.next_backup = t + self.cfg['backup_interval']
            self.backup_databases()

    def backup_databases(self):
        if not self.cfg['portal']:
            return
        try:
            containers = self.c.containers()
            ready = {n['name'] for n in self.c.nodes() if n['status'] == 'Ready'}
            placements = {v['name']: v.get('node') for v in self.c.vms()}
            for c in containers:
                if not pr.DATABASE.fullmatch(c['name']) or placements.get(c['host']) not in ready:
                    continue
                if self.policy(c['tenant'])['containers'] == 'wait' or c.get('status') != 'running':
                    continue
                try:
                    api, _ = self.c.tenant(c['tenant'], self.policy(c['tenant'])['credentials'])
                    pr.backup(pr.TenantApi(self.c, api.s), self.cfg['state'], c['tenant'], c)
                    log(f"  [{c['tenant']}] database backup {c['name']}: ok")
                except (pr.Error, ApiError, requests.RequestException, OSError, ValueError) as e:
                    log(f"  [{c['tenant']}] database backup {c['name']}: failed ({type(e).__name__})")
        except (ApiError, requests.RequestException) as e:
            log(f"database backup inventory unavailable ({type(e).__name__})")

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
                        dry_run=self.dry, tenant_status={tenant: 'pending' for tenant, _, _ in plans},
                        paas_plans={}, checkpoints={})
        log(f"{node}: declared lost, incident {iid}: {len(victims)} guest(s) "
            f"{', '.join(v['name'] for v in victims) or '-'}")
        if not self.dry:
            save_json(idir / "incident.json", incident)
            # Persist the incident pointer before any destructive operations.
            self.state.setdefault(node, {})['evacuated'] = iid
            self.save()
        self.resume(incident, idir)
        return iid

    def resume(self, incident, idir, source_returned=False):
        def persist():
            if not self.dry:
                save_json(idir / 'incident.json', incident)

        def note(tenant, what, result='ok', detail=''):
            incident['actions'].append(dict(at=stamp(), tenant=tenant, what=what, result=result, detail=detail))
            log(f"  [{tenant}] {what}: {result}{(' - ' + detail) if detail else ''}")
            persist()

        for tenant, status in list(incident['tenant_status'].items()):
            if status != 'pending':
                continue
            guests = [v for v in incident['victims'] if v['tenant'] == tenant]
            try:
                if source_returned:
                    # Only finish already-released guests; never delete returned originals.
                    where = {v['name']: v.get('node') for v in self.c.vms()}
                    if any(where.get(v['name']) == incident['node'] and not (
                            ('release-host:' if v['container_host'] else 'release-vm:') + v['name']
                            in incident['checkpoints'].get(tenant, [])) for v in guests):
                        note(tenant, 'rebuild', 'failed', 'original host returned during partial recovery; no further originals will be deleted')
                        continue
                completed = self.rebuild_tenant(tenant, guests, self.policy(tenant), idir, note,
                                                incident=incident, persist=persist)
                incident['tenant_status'][tenant] = 'done' if completed is not False else 'held'
            except (ApiError, pr.Error, requests.RequestException, subprocess.CalledProcessError, OSError, ValueError) as e:
                detail = str(e) if isinstance(e, pr.Error) else type(e).__name__
                note(tenant, 'rebuild', 'failed', f'{detail} - will retry from the saved incident')
            persist()
        if any(s == 'pending' for s in incident['tenant_status'].values()):
            log(f"{incident['node']}: incident {incident['id']} pending; recovery will retry")
            return
        incident['finished'] = now()
        took = int(incident['finished'] - (incident['down_since'] or incident['started']))
        incident['recovery_seconds'] = took
        outcome = 'held/partial' if any(s != 'done' for s in incident['tenant_status'].values()) else 'done'
        incident['outcome'] = outcome
        persist()
        log(f"{incident['node']}: incident {incident['id']} {outcome}, {took}s after the spoke went down"
            + (' (dry run: nothing was changed)' if self.dry else ''))

    def rebuild_tenant(self, tenant, vms, pol, idir, note, *, incident=None, persist=lambda: None):
        incident = incident if incident is not None else dict(paas_plans={}, checkpoints={}, node=None)
        checkpoints = incident['checkpoints'].setdefault(tenant, [])
        def done(key):
            if key not in checkpoints:
                checkpoints.append(key)
                persist()
        plain = [v for v in vms if not v['container_host']]
        hosts = [v for v in vms if v['container_host']]
        active_hosts, held = [], False
        for h in hosts:
            reason = container_hold(h, pol)
            if reason:
                note(tenant, f"container host {h['name']}", 'skipped', reason)
                held = True
            else:
                active_hosts.append(h)
        lost = [c for h in active_hosts for c in h['containers']]
        is_paas = any(pr.managed(c['name']) for c in lost)
        dbs = [c for c in lost if pr.DATABASE.fullmatch(c['name'])]
        if self.dry:
            for h in active_hosts:
                note(tenant, f"remove container host {h['name']}", 'planned')
            for c in lost:
                note(tenant, f"recover container {c['name']}", 'planned')
            if plain and pol['vms'] != 'wait':
                note(tenant, f'vdc.py apply -f {tenant}.yaml', 'planned')
            return not held
        api, env = self.c.tenant(tenant, pol['credentials']) if (active_hosts or
            (plain and pol['vms'] != 'wait') or pol['after']) else (None, None)
        paas = pr.RecoveryPaas(self.c, api.s) if is_paas else None
        if is_paas and tenant not in incident['paas_plans']:
            # Save the desired deployment before removing any CaaS records. A partial
            # rollout or a missing backup is a hard stop, not permission to lose data.
            for c in dbs:
                data = pr.load_backup(self.cfg['state'], tenant, c)
                if not data:
                    raise pr.Error(f"{c['name']}: no matching PostgreSQL backup; leave original host registered")
                pr.private_json(pr.backup_path(idir, tenant, c['name']), data)
            items = [c for c in self.c.containers() if c['tenant'] == tenant]
            incident['paas_plans'][tenant] = pr.plan_apps(items, lost, paas)
            persist()
        # A released host can have its name reused on another spoke. Always compare
        # actual placement to the original incident before issuing any delete.
        for h in active_hosts:
            key = 'release-host:' + h['name']
            if key in checkpoints:
                continue
            where = {v['name']: v.get('node') for v in self.c.vms()}
            if h['name'] in where and where[h['name']] == incident['node']:
                if any(n['name'] == incident['node'] and n['status'] == 'Ready' for n in self.c.nodes()):
                    raise ApiError('source spoke returned before release')
                current = {c['name']: c for c in self.c.containers() if c['tenant'] == tenant}
                unexpected = {c['name'] for c in current.values() if c.get('host') == h['name']} - {c['name'] for c in h['containers']}
                if unexpected:
                    raise ApiError(f"{h['name']}: container inventory changed; recovery paused")
                done('release-intent:' + h['name'])
                for c in h['containers']:
                    if current.get(c['name'], {}).get('host') == h['name']:
                        self.c.caas_job(self.c.p.s, 'DELETE', f"/{c['name']}", params={'tenant': tenant})
                        note(tenant, f"forget container {c['name']} (was on {h['name']})")
                self.c.caas_job(self.c.p.s, 'DELETE', f"/hosts/{h['name']}", params={'tenant': tenant})
                if h['name'] in {v['name'] for v in self.c.vms()}:
                    self.c.delete_vm(h['name'])
            note(tenant, f"remove container host {h['name']}")
            done(key)
        if plain and pol['vms'] != 'wait':
            for v in plain:
                key = 'release-vm:' + v['name']
                if key not in checkpoints:
                    if any(x['name'] == v['name'] and x.get('node') == incident['node'] for x in self.c.vms()):
                        if any(n['name'] == incident['node'] and n['status'] == 'Ready' for n in self.c.nodes()):
                            raise ApiError('source spoke returned before release')
                        done('release-intent:' + v['name'])
                        self.c.delete_vm(v['name'])
                    note(tenant, f"release lost registration {v['name']} ({v.get('ip') or '-'})")
                    done(key)
            if pol['vms'] == 'rebuild':
                path = idir / f'{tenant}.yaml'
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('# written by failover.py\n' + yaml.safe_dump(manifest_for(plain), sort_keys=False))
            else:
                path = Path(pol['manifest'])
            if 'vms-applied' not in checkpoints:
                self.run(tenant, env, [sys.executable, self.cfg['vdc'], 'apply', '-y', '-f', str(path)],
                         note, f'vdc.py apply -f {path.name}')
                done('vms-applied')
        elif plain:
            held = True
            note(tenant, f"VM(s) {', '.join(v['name'] for v in plain)}", 'skipped', 'vms: wait')
        for c in lost:
            if c['name'].startswith(PAAS_PREFIX):
                continue  # the controller recreates router and replicas, not a blind Docker replay
            key = 'container:' + c['name']
            if key in checkpoints:
                continue
            current = next((x for x in self.c.containers() if x['tenant'] == tenant and x['name'] == c['name']), None)
            if current:
                where = {v['name']: v.get('node') for v in self.c.vms()}
                ready = {n['name'] for n in self.c.nodes() if n['status'] == 'Ready'}
                if where.get(current['host']) not in ready:
                    raise ApiError(f"{c['name']}: existing container is on an unavailable spoke")
                if current.get('status') in ('creating', 'deleting'):
                    raise ApiError(f"{c['name']}: wait for current container job")
                if (current.get('image') != c['image'] or (current.get('env') or {}) != (c.get('env') or {})
                        or (current.get('command') or []) != (c.get('command') or [])):
                    raise pr.Error(f"{c['name']}: container spec changed; refusing to overwrite it")
            if current and current.get('status') == 'error':
                self.c.caas_job(api.s, 'DELETE', f"/{c['name']}")
                current = None
            if not current:
                spec = container_spec(c)
                # A stale CaaS 'ready' host on a down spoke must never receive new work.
                nodes = {n['name'] for n in self.c.nodes() if n['status'] == 'Ready'}
                where = {v['name']: v.get('node') for v in self.c.vms()}
                available = [h for h in self.c.hosts() if h['tenant'] == tenant and h['status'] == 'ready'
                             and where.get(h['name']) in nodes and h.get('free_mb', 0) >= c.get('mem_mb', 0)]
                if not available:
                    self.c.caas_job(api.s, 'POST', '/hosts', {'spread': False})
                    where = {v['name']: v.get('node') for v in self.c.vms()}
                    available = [h for h in self.c.hosts() if h['tenant'] == tenant and h['status'] == 'ready'
                                 and where.get(h['name']) in nodes and h.get('free_mb', 0) >= c.get('mem_mb', 0)]
                if not available:
                    raise ApiError(f"{c['name']}: no healthy container host with capacity")
                spec['host'] = available[0]['name']
                self.c.caas_job(api.s, 'POST', '', spec)
            actual = next((x for x in self.c.containers() if x['tenant'] == tenant and x['name'] == c['name']), None)
            if not actual or actual.get('status') != 'running':
                raise ApiError(f"{c['name']}: replacement container is not running")
            if pr.DATABASE.fullmatch(c['name']):
                data = pr.load_backup(idir, tenant, c)
                if not data:
                    raise pr.Error(f"{c['name']}: saved backup no longer available")
                pr.restore(paas, c, data)
                note(tenant, f"restore database {c['name']}", detail=f"backup age {int(now() - data['created'])}s")
            else:
                note(tenant, f"run container {c['name']} again ({c['image']})")
            done(key)
        for spec in incident['paas_plans'].get(tenant, []):
            key = 'app:' + spec['name']
            if key in checkpoints:
                continue
            gateway = paas.recover_app(pr.App(**spec))
            note(tenant, f"recover PaaS app {spec['name']}", detail=f"{spec['replicas']} replica(s) healthy; router {gateway['name']}")
            done(key)
        for i, cmd in enumerate(pol['after']):
            if f'after:{i}' not in checkpoints:
                self.run(tenant, env, cmd, note, cmd if isinstance(cmd, str) else ' '.join(cmd), shell=isinstance(cmd, str))
                done(f'after:{i}')
        return not held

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
            return False
        try:
            where = {v["name"]: v.get("node") for v in self.c.vms()}
        except (ApiError, requests.RequestException) as e:
            log(f"{node}: cannot read the registry ({e}); fence later with: failover.py fence {node}")
            return False
        success = True
        for v in incident["victims"]:
            rebuilt = any(a["what"].split(" (")[0] in ("release lost registration " + v["name"],
                                                       "remove container host " + v["name"])
                          for a in incident["actions"] if a["result"] == "ok")
            intent = 'release-intent:' + v['name'] in incident.get('checkpoints', {}).get(v['tenant'], [])
            if not rebuilt and not intent:
                continue
            if where.get(v["name"]) == node:
                log(f"  {v['name']}: the registered guest runs on {node} now, not fencing it")
                continue
            guest = shlex.quote(v['name'])
            if self.dry:
                log(f"  would disable autostart and stop {guest} on {node}, then verify it is not active")
                continue
            ok, out = self.fence_guest(node, v['name'])
            log(f"  fenced stale {v['name']} on {node}: {'ok' if ok else 'failed'} {out[:160]}")
            success = success and ok
        if not success:
            return False
        incident["fenced"] = stamp()
        if not self.dry:
            save_json(path, incident)
        log(f"{node}: fencing check complete; any stopped stale disks stay on {node} for salvage")
        return True

    def fence_guest(self, node, name):
        """Disable and stop a stale domain, without letting shell operators escape to the hub."""
        guest = shlex.quote(name)

        def invoke(command):
            # cluster.sh forwards arguments via SSH and hubctl exec forwards them again.
            # A compound shell command can execute its trailing clauses on the hub instead
            # of the spoke, so issue one virsh command per SSH invocation.
            return subprocess.run(self.hubctl("exec", node, command), capture_output=True, text=True)

        def names(result):
            return set(line.strip() for line in result.stdout.splitlines() if line.strip())

        def failure(command, result):
            return False, f"{command}: " + (result.stderr or result.stdout).strip().replace("\n", " ")

        # Already absent is a successful, idempotent fence, but only after a successful query.
        domains = invoke("virsh list --all --name")
        if domains.returncode:
            return failure("list domains", domains)
        if name not in names(domains):
            return True, "domain absent"

        disabled = invoke(f"virsh autostart --disable {guest}")
        if disabled.returncode:
            return failure("disable autostart", disabled)

        active = invoke("virsh list --name")
        if active.returncode:
            return failure("list active domains", active)
        if name not in names(active):
            return True, "already stopped; autostart disabled"

        stopped = invoke(f"virsh destroy {guest}")
        # Even if destroy raced with a shutdown, judge the outcome by a successful query.
        active = invoke("virsh list --name")
        if active.returncode:
            return failure("verify stopped", active)
        if name in names(active):
            return failure("destroy (domain still active)", stopped)
        return True, "stopped; autostart disabled"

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
                plan = (f"incident {rec['evacuated']}: pending recovery/fencing" if rec.get('evacuated') else
                        f"fenced {rec['fenced']}" if rec.get('fenced') else '')
            elif rec.get("evacuated"):
                inc = read_json(self.cfg['state'] / 'incidents' / rec['evacuated'] / 'incident.json', {})
                plan = f"incident {rec['evacuated']}: {inc.get('outcome', 'pending/legacy')}"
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
            if not f.fence(a.node, iid):
                sys.exit('fencing incomplete; retry when the spoke is reachable')
            old = read_json(cfg['state'] / 'incidents' / iid / 'incident.json', {})
            if 'pending' not in old.get('tenant_status', {}).values():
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
