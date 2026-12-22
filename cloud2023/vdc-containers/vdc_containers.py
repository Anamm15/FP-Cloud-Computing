#!/usr/bin/env python3
"""vdc-containers: a container service for vdc-cluster, as an add-on that uses the cloud API.

Tenants run Docker containers and Compose stacks without managing a VM themselves. The add-on
puts them on container hosts: ordinary VMs of the tenant (ctr-<tenant>-N), which it creates
through the API with the caller's own token, so the tenant's quota, ownership and VM-hour
billing apply as for any VM. It then sets the host up over SSH (Docker, the vdc-host helper)
and runs `vdc-host` there for every action. The kit is not changed.

    python3 vdc_containers.py --api http://127.0.0.1:36100        # on the main PC
    python3 vdc_containers.py --check                              # API reachable? SSH key?

Every request carries the caller's API token (Authorization: Bearer ...), as with the API;
portal.py passes /addon/containers on to this service (--addon containers=http://...:8091).
Python 3.8+ standard library only. It must run where the tenant subnets are routed (the main
PC), as any user with an `ssh` client.
"""
import argparse
import hashlib
import json
import os
import re
import secrets
import shlex
import stat
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
PREFIX = "/addon/containers"

NAME = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
IMAGE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._/:@-]{0,199}$")
ENVKEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
RESERVED = {"hosts", "stacks", "jobs", "config"}
EXPOSE = ("internal", "ports", "floating")


class Conf:
    api = "http://127.0.0.1:36100"
    state = os.path.join(HERE, "state")
    host_flavor = "medium"
    host_image = "alpine"
    max_hosts = 2
    reserve_mb = 256
    host_ports = (20000, 20999)
    catalog = None
    cache_dir = None
    ssh = ["ssh"]
    timeout_vm = 900             # s: VM creation job
    timeout_ssh = 600            # s: until a new host answers SSH
    idle_seconds = 30          # s: an empty host can still be reused during this window
    scale_down_interval = 30    # s: between automatic scale-down checks
    auto_scale_down = False
    scale_down_key_file = None


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Fail(Exception):
    """an answer to the caller: HTTP code and message"""
    def __init__(self, code, detail):
        super().__init__(detail)
        self.code, self.detail = code, detail


# ------------------------------------------------------------------------------- database
SCHEMA = """
CREATE TABLE IF NOT EXISTS hosts (name TEXT PRIMARY KEY, tenant TEXT, ip TEXT, user TEXT, root TEXT,
    flavor TEXT, vcpus INTEGER, mem_mb INTEGER, status TEXT, error TEXT, created TEXT, spoke TEXT,
    empty_since REAL);
CREATE TABLE IF NOT EXISTS containers (tenant TEXT, name TEXT, host TEXT, image TEXT, command TEXT,
    cpus REAL, mem_mb INTEGER, env TEXT, ports TEXT, expose TEXT, address TEXT, floating_ip TEXT,
    status TEXT, error TEXT, created TEXT, flavor TEXT, PRIMARY KEY (tenant, name));
CREATE TABLE IF NOT EXISTS stacks (tenant TEXT, name TEXT, host TEXT, compose TEXT, mem_mb INTEGER,
    ports TEXT, expose TEXT, status TEXT, error TEXT, created TEXT, PRIMARY KEY (tenant, name));
CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, tenant TEXT, username TEXT, kind TEXT, target TEXT,
    state TEXT, log TEXT, error TEXT, created TEXT, ended TEXT);
CREATE TABLE IF NOT EXISTS deleted_container_specs (
    host TEXT, tenant TEXT, name TEXT, cpus REAL, PRIMARY KEY (host, tenant, name));
"""
_db_lock = threading.RLock()
_db = None


def db():
    global _db
    if _db is None:
        os.makedirs(Conf.state, exist_ok=True)
        _db = sqlite3.connect(os.path.join(Conf.state, "containers.db"), check_same_thread=False)
        _db.row_factory = sqlite3.Row
        _db.executescript(SCHEMA)
        if "flavor" not in {row["name"] for row in _db.execute("PRAGMA table_info(containers)")}:
            _db.execute("ALTER TABLE containers ADD COLUMN flavor TEXT")
        columns = {row["name"] for row in _db.execute("PRAGMA table_info(hosts)")}
        if "spoke" not in columns:
            _db.execute("ALTER TABLE hosts ADD COLUMN spoke TEXT")
        if "empty_since" not in columns:
            _db.execute("ALTER TABLE hosts ADD COLUMN empty_since REAL")
        # a job that was running when the service stopped will not finish
        _db.execute("UPDATE jobs SET state='failed', error='interrupted: the service stopped', ended=? "
                    "WHERE state IN ('queued','started')", (now(),))
        _db.execute("UPDATE hosts SET status='error', error='host setup interrupted; check the VM before retrying' "
                    "WHERE status IN ('creating','setting-up')")
        _db.execute("UPDATE hosts SET status='error', error='host deletion interrupted; check the VM before retrying' "
                    "WHERE status='deleting'")
        for table in ("containers", "stacks"):
            _db.execute(f"UPDATE {table} SET status='error', error='creation interrupted; check the host before retrying' "
                        "WHERE status='creating'")
        _db.commit()
    return _db


def q(sql, args=()):
    with _db_lock:
        return [dict(r) for r in db().execute(sql, args).fetchall()]


def x(sql, args=()):
    with _db_lock:
        db().execute(sql, args)
        db().commit()


# ------------------------------------------------------------------------------- the cloud API
class Kit:
    """the cloud API, with one caller's token"""
    def __init__(self, token):
        self.token = token

    def authorize(self, request):
        request.add_header("Authorization", "Bearer " + self.token)

    def open_request(self, request):
        return urllib.request.urlopen(request, timeout=120)

    def call(self, method, path, body=None, ok404=False):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(Conf.api + path, data=data, method=method)
        self.authorize(req)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with self.open_request(req) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            if ok404 and e.code == 404:
                return None
            try:
                detail = json.loads(e.read()).get("detail")
            except Exception:
                detail = None
            raise Fail(e.code if e.code in (401, 403, 404, 409, 422, 503) else 502,
                       f"cloud API {method} {path}: {detail or e.reason}")
        except (urllib.error.URLError, OSError) as e:
            raise Fail(502, f"cloud API at {Conf.api} does not answer ({getattr(e, 'reason', e)})")

    def wait_job(self, job_id, log, limit, side="/tenant"):
        end = time.time() + limit
        while time.time() < end:
            j = self.call("GET", f"{side}/jobs/{job_id}")
            if j["state"] == "finished":
                return j
            if j["state"] in ("failed", "unknown"):
                raise Fail(409, f"job {job_id}: {j.get('error') or j['state']}")
            time.sleep(3)
        raise Fail(504, f"job {job_id} did not finish in {limit} s")


SCALE_DOWN_ACTOR = "caas-scale-down"
SCALE_DOWN_HEADER = "X-VDC-CaaS-Worker-Key"
SCALE_DOWN_API = "/internal/caas"


def scale_down_key_path():
    return Conf.scale_down_key_file or os.path.join(Conf.state, ".scale-down-worker.key")


def read_scale_down_key():
    path = scale_down_key_path()
    with open(path, "rb") as f:
        mode = os.fstat(f.fileno()).st_mode
        if not stat.S_ISREG(mode) or mode & 0o077:
            raise OSError("CaaS scale-down worker key must be private (0600)")
        key = f.read(256).strip()
    if not re.fullmatch(rb"[0-9a-f]{64}", key):
        raise OSError("CaaS scale-down worker key is invalid")
    return key.decode("ascii")


def ensure_scale_down_key():
    """Generate the local service identity once; no provider account is needed."""
    path = scale_down_key_path()
    os.makedirs(os.path.dirname(os.path.abspath(path)), mode=0o700, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_hex(32) + "\n")
    read_scale_down_key()


class ScaleDownKit(Kit):
    """Authenticate only to Cloud API's internal verified scale-down routes."""
    def __init__(self):
        self.key = read_scale_down_key()
        parsed = urllib.parse.urlsplit(Conf.api)
        if parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in
                                             ("127.0.0.1", "localhost", "::1")):
            raise Fail(503, "CaaS scale-down requires a loopback or HTTPS Cloud API URL")

    def authorize(self, request):
        # Don't forward the private key if a server unexpectedly redirects.
        request.add_unredirected_header(SCALE_DOWN_HEADER, self.key)

    def open_request(self, request):
        # This local control-plane request must not go through a proxy.
        return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=120)


_who = {}


def whoami(token):
    hit = _who.get(token)
    if hit and hit[0] > time.time():
        return hit[1]
    me = Kit(token).call("GET", "/auth/me")
    if len(_who) > 1000:
        _who.clear()
    _who[token] = (time.time() + 60, me)
    return me


# ------------------------------------------------------------------------------- SSH to the hosts
def key_path():
    return os.path.join(Conf.state, "id_containers")


def ensure_key():
    k = key_path()
    if not os.path.exists(k):
        os.makedirs(Conf.state, exist_ok=True)
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "vdc-containers", "-f", k], check=True)
    with open(k + ".pub") as f:
        return f.read().strip()


def ssh(host, args, stdin=None, timeout=300, log=None, check=True, archive=None):
    """run `vdc-host ARGS` (or a raw command when args is a str) on a host, as root"""
    if isinstance(args, str):
        remote = args
    else:
        remote = " ".join(shlex.quote(str(a)) for a in ["/usr/local/bin/vdc-host", *args])
        if host.get("root"):
            remote = host["root"] + " " + remote
    argv = Conf.ssh + ["-i", key_path(), "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
                       "-o", "StrictHostKeyChecking=accept-new",
                       "-o", "UserKnownHostsFile=" + os.path.join(Conf.state, "known_hosts"),
                       f"{host['user']}@{host['ip']}", remote]
    if log:
        log(f"{host['name']}$ {remote}")
    try:
        p = subprocess.run(argv, input=stdin, stdin=archive, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Fail(504, f"{host['name']}: no answer in {timeout} s")
    out = (p.stdout + p.stderr).strip()
    if check and p.returncode != 0:
        detail = p.stderr.strip() or p.stdout.strip() or f"ssh exit {p.returncode}"
        raise Fail(409 if p.returncode != 255 else 502,
                   f"{host['name']}: {detail}")
    return out if check else (p.returncode, out)


def forget_host_key(ip):
    kh = os.path.join(Conf.state, "known_hosts")
    if os.path.exists(kh):
        subprocess.run(["ssh-keygen", "-R", ip, "-f", kh], capture_output=True)


def setup_payload():
    with open(os.path.join(HERE, "host", "vdc-host")) as f:
        helper = f.read()
    with open(os.path.join(HERE, "host", "host-setup.sh")) as f:
        setup = f.read()
    return ("set -e\nmkdir -p /usr/local/bin\ncat >/usr/local/bin/vdc-host <<'VDC_HOST_EOF'\n" + helper +
            "VDC_HOST_EOF\nchmod 755 /usr/local/bin/vdc-host\n" + setup)


def seed_alpine_packages(host, log):
    if not Conf.cache_dir or not os.path.isdir(os.path.join(Conf.cache_dir, "apk")):
        return
    platform = ssh(host, "if test -r /etc/alpine-release && "
                         "! (docker compose version >/dev/null 2>&1 && rc-service --exists docker); then "
                         "printf '%s-%s\\n' \"$(cut -d. -f1,2 /etc/alpine-release)\" \"$(uname -m)\"; fi",
                   timeout=30)
    if not re.fullmatch(r"[0-9]+\.[0-9]+-[a-z0-9_]+", platform):
        return
    path = os.path.join(Conf.cache_dir, "apk", platform + ".tar")
    if not os.path.isfile(path):
        return
    log(f"{host['name']}: installing Docker packages from the Alpine {platform} cache")
    script = """set -e
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
tar -C "$stage" -xf -
apk add --no-network --repositories-file /dev/null "$stage"/*.apk
"""
    command = (host["root"] + " sh -c " + shlex.quote(script)).strip()
    with open(path, "rb") as archive:
        ssh(host, command, archive=archive, timeout=900)


def seed_container_image(host, image, log):
    if not Conf.cache_dir:
        return
    digest = hashlib.sha256(image.encode()).hexdigest()
    path = os.path.join(Conf.cache_dir, "images", digest + ".tar")
    if not os.path.isfile(path):
        return
    inspect = (host["root"] + " docker image inspect " + shlex.quote(image) + " >/dev/null").strip()
    if ssh(host, inspect, timeout=30, check=False)[0] == 0:
        return
    log(f"{host['name']}: loading {image} from the container image cache")
    with open(path, "rb") as archive:
        ssh(host, (host["root"] + " docker load").strip(), archive=archive, timeout=900)


# ------------------------------------------------------------------------------- jobs
def new_job(me, kind, target):
    jid = f"{kind}-{uuid.uuid4().hex[:12]}"
    x("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?)",
      (jid, me.get("tenant"), me["username"], kind, target, "queued", "", None, now(), None))
    return jid


def run_job(jid, fn, *args):
    def logger(line):
        with _db_lock:
            r = db().execute("SELECT log FROM jobs WHERE id=?", (jid,)).fetchone()
            db().execute("UPDATE jobs SET log=? WHERE id=?", ((r["log"] if r else "") + f"{now()} {line}\n", jid))
            db().commit()

    def body():
        x("UPDATE jobs SET state='started' WHERE id=?", (jid,))
        try:
            fn(logger, *args)
            x("UPDATE jobs SET state='finished', ended=? WHERE id=?", (now(), jid))
        except Exception as e:                       # noqa: BLE001  (the job records any failure)
            msg = e.detail if isinstance(e, Fail) else f"{e.__class__.__name__}: {e}"
            logger("failed: " + msg)
            x("UPDATE jobs SET state='failed', error=?, ended=? WHERE id=?", (msg, now(), jid))
    t = threading.Thread(target=body, name=jid, daemon=True)
    t.start()
    return t


def job_out(j):
    return dict(j, log=j["log"].splitlines() if j.get("log") else [], status_url=f"{PREFIX}/jobs/{j['id']}")


# ------------------------------------------------------------------------------- hosts
_tenant_locks = {}


def tenant_lock(t):
    with _db_lock:
        return _tenant_locks.setdefault(t, threading.Lock())


def host_name(tenant, n):
    return f"{('ctr-' + tenant)[:12].rstrip('-')}-{n}"


def used_mb(host):
    a = q("SELECT COALESCE(SUM(mem_mb),0) m FROM containers WHERE host=? AND status!='error'", (host,))[0]["m"]
    b = q("SELECT COALESCE(SUM(mem_mb),0) m FROM stacks WHERE host=? AND status!='error'", (host,))[0]["m"]
    return a + b


def free_mb(h):
    return h["mem_mb"] - Conf.reserve_mb - used_mb(h["name"])


def pick_host(tenant, mem_mb):
    """the fullest ready host that still fits: fewer hosts, fewer VM hours"""
    fits = [h for h in q("SELECT * FROM hosts WHERE tenant=? AND status='ready' ORDER BY name", (tenant,))
            if free_mb(h) >= mem_mb]
    return min(fits, key=free_mb) if fits else None


def ensure_tenant_key(kit, log):
    pub = ensure_key()
    if not any(k.get("comment") == "vdc-containers" for k in kit.call("GET", "/tenant/keys")):
        log("adding the add-on's SSH key to the tenant (POST /tenant/keys): new VMs accept it")
        kit.call("POST", "/tenant/keys", {"key": pub})


def host_spokes(kit, hosts):
    legacy = {h["name"]: h for h in hosts if h["status"] == "ready" and not h["spoke"]}
    if legacy:
        for job in kit.call("GET", "/tenant/jobs?limit=500"):
            result = job.get("result") or {}
            h = legacy.get(job["target"])
            if h and job["kind"] == "vm.create" and job["state"] == "finished" and result.get("ip") == h["ip"]:
                node = result.get("node")
                if node and node != "hub":
                    h["spoke"] = node
                    del legacy[h["name"]]
    return hosts


def physical_host_id(spoke):
    # cluster.sh encodes HOST_ID followed by the two-digit spoke number.
    match = re.fullmatch(r"hv([1-9][0-9]{0,2})([0-9]{2})", spoke or "")
    if match and 1 <= int(match[1]) <= 254 and match[2] != "00":
        return int(match[1])
    return None


def physical_spread_hints(occupied):
    hints = {"paas_physical": "required"}
    chunks = []
    for host_id in map(str, sorted(occupied)):
        if chunks and len(chunks[-1]) + len(host_id) + 1 <= 40:
            chunks[-1] += ":" + host_id
        else:
            chunks.append(host_id)
    if len(chunks) > 3:
        raise Fail(409, "Too many existing physical hosts to request strict placement")
    hints.update({f"avoid_{index}": chunk for index, chunk in enumerate(chunks, 1)})
    return hints


def create_host(kit, me, log, spread=False):
    tenant = me["tenant"]
    hosts = q("SELECT * FROM hosts WHERE tenant=?", (tenant,))
    if len(hosts) >= Conf.max_hosts:
        raise Fail(409, f"tenant {tenant} has {len(hosts)} container hosts, the most allowed ({Conf.max_hosts}); "
                        "delete containers or an empty host")
    flavors = {f["name"]: f for f in kit.call("GET", "/tenant/flavors")}
    f = flavors.get(Conf.host_flavor)
    if not f:
        raise Fail(409, f"machine type {Conf.host_flavor} (--host-flavor) does not exist")
    spec = {"flavor": Conf.host_flavor, "image": Conf.host_image}
    if spread:
        host_spokes(kit, hosts)
        occupied = {physical_host_id(h["spoke"]) for h in hosts} - {None}
        spec["placement"] = {"group": "paas-hosts", "hints": physical_spread_hints(occupied)}
        preview = kit.call("POST", "/tenant/placement/preview", spec)
        if not preview["fits"]:
            raise Fail(409, preview.get("reason") or "No eligible spoke on an unused physical host")
        if preview["by"] != "physical-spread":
            raise Fail(409, "Update the hub to enable built-in physical host placement")
    ensure_tenant_key(kit, log)
    taken = {h["name"] for h in q("SELECT name FROM hosts")}
    for n in range(1, 100):
        name = host_name(tenant, n)
        if name in taken:
            continue
        log(f"new container host {name}: POST /tenant/vms flavor {Conf.host_flavor}, image {Conf.host_image}")
        try:
            acc = kit.call("POST", "/tenant/vms", dict(spec, name=name))
            break
        except Fail as e:
            if e.code == 409 and "exists" in e.detail:      # the name is used by another VM
                continue
            raise
    else:
        raise Fail(409, "no free container host name")
    h = dict(name=name, tenant=tenant, ip=None, user=None, root=None, flavor=f["name"], vcpus=f["vcpus"],
             mem_mb=f["mem_mb"], status="creating", error=None, created=now())
    x("INSERT INTO hosts (name,tenant,ip,user,root,flavor,vcpus,mem_mb,status,error,created) "
      "VALUES (:name,:tenant,:ip,:user,:root,:flavor,:vcpus,:mem_mb,:status,:error,:created)", h)
    try:
        log(f"waiting for job {acc['job']}")
        result = kit.wait_job(acc["job"], log, Conf.timeout_vm).get("result") or {}
        node = result.get("node")
        spoke = node if node and node != "hub" else None
        placement = result.get("placement") or {}
        host_id = physical_host_id(spoke)
        if spread and (host_id is None or host_id in occupied or placement.get("by") != "physical-spread"):
            raise Fail(409, "VM creation did not verify an unused physical host. "
                            "Inspect and remove the failed empty host before retrying.")
        vm = kit.call("GET", f"/tenant/vms/{name}")
        user = next((g["user"] for g in kit.call("GET", "/tenant/access")["guests"] if g["name"] == name), None)
        h.update(ip=vm["ip"], user=user or "alpine", status="setting-up")
        x("UPDATE hosts SET ip=?, user=?, status=?, spoke=? WHERE name=?",
          (h["ip"], h["user"], h["status"], spoke, name))
        forget_host_key(h["ip"])
        setup_host(h, log)
        return h
    except Fail as e:
        x("UPDATE hosts SET status='error', error=? WHERE name=?", (e.detail, name))
        raise


def setup_host(h, log):
    log(f"{h['name']} ({h['ip']}): waiting for SSH as {h['user']}")
    end = time.time() + Conf.timeout_ssh
    while True:
        code, out = ssh(h, "id -u; command -v doas || true; command -v sudo || true", timeout=30, check=False)
        if code == 0:
            break
        if time.time() > end:
            raise Fail(504, f"{h['name']}: no SSH in {Conf.timeout_ssh} s ({out.splitlines()[-1] if out else ''})")
        time.sleep(10)
    lines = out.split()
    root = ""
    if lines and lines[0] != "0":
        for cand in ("doas -n", "sudo -n"):
            if any(l.endswith("/" + cand.split()[0]) for l in lines) and ssh(h, cand + " true", timeout=30, check=False)[0] == 0:
                root = cand
                break
        else:
            raise Fail(409, f"{h['name']}: {h['user']} can't become root without a password (doas or sudo)")
    h["root"] = root
    x("UPDATE hosts SET root=? WHERE name=?", (root, h["name"]))
    seed_alpine_packages(h, log)
    log(f"{h['name']}: configuring and checking Docker (host-setup.sh)")
    try:
        out = ssh(h, (root + " sh -s").strip(), stdin=setup_payload(), timeout=900)
    except Fail as e:
        raise Fail(e.code, f"Docker host setup failed: {e.detail}") from e
    for line in out.splitlines()[-3:]:
        log(f"{h['name']}: {line}")
    x("UPDATE hosts SET status='ready', error=NULL WHERE name=?", (h["name"],))
    h["status"] = "ready"


def job_add_host(log, kit, me, spread=False):
    with tenant_lock(me["tenant"]):
        h = create_host(kit, me, log, spread)
    log(f"container host {h['name']} is ready ({h['mem_mb'] - Conf.reserve_mb} MB for containers)")


def host_or_new(kit, me, mem_mb, log, requested=None):
    if requested:
        h = one_host(requested)
        if not h or h["tenant"] != me["tenant"]:
            raise Fail(404, f"no container host {requested}")
        if h["status"] != "ready" or free_mb(h) < mem_mb:
            raise Fail(409, f"{requested} is not ready or lacks {mem_mb} MB free")
    else:
        h = pick_host(me["tenant"], mem_mb)
    if h:
        log(f"placed on {h['name']} ({free_mb(h)} MB free)")
        return h
    n = len(q("SELECT name FROM hosts WHERE tenant=? AND status!='deleting'", (me["tenant"],)))
    if n >= Conf.max_hosts:
        raise Fail(409, f"no container host has {mem_mb} MB free, and the tenant has the most hosts allowed "
                        f"({Conf.max_hosts}): delete a container, or an empty or broken host")
    f = next((f for f in kit.call("GET", "/tenant/flavors") if f["name"] == Conf.host_flavor), None)
    if f and f["mem_mb"] - Conf.reserve_mb < mem_mb:
        raise Fail(422, f"{mem_mb} MB is more than a container host has ({f['mem_mb']} MB, {Conf.reserve_mb} MB kept for the host)")
    return create_host(kit, me, log)


# ------------------------------------------------------------------------------- containers
def load_catalog(directory):
    catalog = {}
    for key in ("flavors", "images"):
        with open(os.path.join(directory, f"container-{key}.json"), encoding="utf-8") as f:
            entries = json.load(f)
        if not isinstance(entries, list) or not entries or not all(isinstance(e, dict) for e in entries):
            raise ValueError(f"container-{key}.json must contain a non-empty list of objects")
        catalog[key] = entries

    names = set()
    for f in catalog["flavors"]:
        name, cpus, mem = f.get("name"), f.get("cpus"), f.get("mem_mb")
        if not isinstance(name, str) or not NAME.fullmatch(name) or name in names:
            raise ValueError(f"invalid or duplicate container flavor {name!r}")
        if type(cpus) not in (int, float) or not 0.1 <= cpus <= 8 or type(mem) is not int or not 32 <= mem <= 16384:
            raise ValueError(f"invalid CPU or memory limit for {name}")
        names.add(name)

    images = set()
    for i in catalog["images"]:
        image, category, recommended = i.get("image"), i.get("category"), i.get("recommended_flavor")
        if not isinstance(image, str) or not IMAGE.fullmatch(image) or image in images:
            raise ValueError(f"invalid or duplicate container image {image!r}")
        if not isinstance(category, str) or not category.strip():
            raise ValueError(f"missing category for {image}")
        if not isinstance(recommended, str) or recommended not in names:
            raise ValueError(f"unknown recommended flavor for {image}")
        images.add(image)
    return catalog


def check_ports(ports):
    out = []
    for p in ports or []:
        if not isinstance(p, dict):
            p = {"port": p}
        port, proto = p.get("port"), p.get("protocol", "tcp")
        if not isinstance(port, int) or not 1 <= port <= 65535 or proto not in ("tcp", "udp"):
            raise Fail(422, f"ports: {p!r}: port 1-65535, protocol tcp or udp")
        if any(o["port"] == port and o["protocol"] == proto for o in out):
            raise Fail(422, f"ports: {port}/{proto} twice")
        out.append({"port": port, "protocol": proto})
    return out


def check_container(b):
    name = b.get("name", "")
    if not isinstance(name, str) or not NAME.match(name) or name in RESERVED:
        raise Fail(422, "name: a-z, 0-9 and -, starting with a letter, at most 31 (not hosts/stacks/jobs/config)")
    if not isinstance(b.get("image"), str) or not IMAGE.match(b["image"]):
        raise Fail(422, "image: an image reference such as nginx:alpine or ghcr.io/org/app:1.2")
    cmd = b.get("command") or []
    if isinstance(cmd, str):
        cmd = shlex.split(cmd)
    if not isinstance(cmd, list) or not all(isinstance(c, str) and "\0" not in c for c in cmd) or len(cmd) > 64:
        raise Fail(422, "command: a list of strings")
    env = b.get("env") or {}
    if not isinstance(env, dict) or not all(ENVKEY.match(k) and isinstance(v, str) and len(v) <= 4096 and "\0" not in v
                                            for k, v in env.items()):
        raise Fail(422, "env: {\"NAME\": \"value\"}")
    flavor = b.get("flavor")
    if flavor is not None:
        if not Conf.catalog:
            raise Fail(422, "container flavor requires a configured catalog")
        entry = next((f for f in Conf.catalog["flavors"] if f["name"] == flavor), None)
        if entry is None:
            raise Fail(422, "choose a container flavor from the catalog")
        if not any(i["image"] == b["image"] for i in Conf.catalog["images"]):
            raise Fail(422, "choose a container image from the catalog")
        if "cpus" in b or "mem_mb" in b:
            raise Fail(422, "a container flavor already defines cpus and mem_mb")
        cpus, mem = entry["cpus"], entry["mem_mb"]
    else:
        try:
            cpus = float(b.get("cpus", 0.5))
            mem = int(b.get("mem_mb", 256))
        except (TypeError, ValueError):
            raise Fail(422, "cpus: a number; mem_mb: whole MB")
    if not 0.1 <= cpus <= 8 or not 32 <= mem <= 16384:
        raise Fail(422, "cpus 0.1-8, mem_mb 32-16384")
    expose = b.get("expose", "internal")
    if expose not in EXPOSE:
        raise Fail(422, "expose: internal (my subnet only), ports (a campus port each) or floating (a floating IP)")
    ports = check_ports(b.get("ports"))
    if expose != "internal" and not ports:
        raise Fail(422, f"expose {expose} needs ports")
    host = b.get("host")
    if host is not None and (not isinstance(host, str) or not NAME.fullmatch(host)):
        raise Fail(422, "host: the name of a container host in your tenant")
    return dict(name=name, image=b["image"], flavor=flavor, command=cmd, env=env,
                cpus=cpus, mem_mb=mem, expose=expose, ports=ports, host=host)


def free_host_ports(host, n):
    used = set()
    for c in q("SELECT ports FROM containers WHERE host=?", (host,)):
        used |= {p.get("host_port") for p in json.loads(c["ports"] or "[]")}
    for s in q("SELECT ports FROM stacks WHERE host=?", (host,)):
        used |= {p["port"] for p in json.loads(s["ports"] or "[]")}
    lo, hi = Conf.host_ports
    free = [p for p in range(lo, hi + 1) if p not in used][:n]
    if len(free) < n:
        raise Fail(409, f"{host}: no free host ports in {lo}-{hi}")
    return free


def subnet_prefix(kit):
    return kit.call("GET", "/tenant/me")["subnet"].split("/")[1]


def job_create_container(log, kit, me, spec):
    tenant = me["tenant"]
    ports = spec["ports"]
    address = fip = None
    try:
        with tenant_lock(tenant):
            h = host_or_new(kit, me, spec["mem_mb"], log, spec.get("host"))
            if spec["expose"] != "floating":
                for p, hp in zip(ports, free_host_ports(h["name"], len(ports))):
                    p["host_port"] = hp
            x("UPDATE containers SET host=?, ports=? WHERE tenant=? AND name=?",
              (h["name"], json.dumps(ports), tenant, spec["name"]))
            x("UPDATE hosts SET empty_since=NULL WHERE name=?", (h["name"],))
        seed_container_image(h, spec["image"], log)
        run = ["run", "--name", spec["name"], "--label", "vdc.managed=1", "--label", f"vdc.tenant={tenant}",
               "--label", f"vdc.cpus={spec['cpus']}", "--restart", "unless-stopped", "--cpus", spec["cpus"], "--memory", f"{spec['mem_mb']}m"]
        for k, v in spec["env"].items():
            run += ["-e", f"{k}={v}"]
        if spec["expose"] == "floating":
            address = kit.call("POST", "/tenant/ips", {"note": f"ctr-{spec['name']}"[:32]})["ip"]
            log(f"own address {address} (POST /tenant/ips), on {h['name']}")
            x("UPDATE containers SET address=? WHERE tenant=? AND name=?", (address, tenant, spec["name"]))
            ssh(h, ["addr", "add", f"{address}/{subnet_prefix(kit)}"], log=log)
            for p in ports:
                run += ["-p", f"{address}:{p['port']}:{p['port']}/{p['protocol']}"]
        else:
            address = h["ip"]
            for p in ports:
                run += ["-p", f"{p['host_port']}:{p['port']}/{p['protocol']}"]
        run += [spec["image"], *spec["command"]]
        log(f"{h['name']}$ /usr/local/bin/vdc-host run {spec['name']} ({spec['image']}, {spec['cpus']} vCPU, {spec['mem_mb']} MB)")
        ssh(h, run, timeout=900)                               # pulls the image the first time
        if spec["expose"] == "ports":
            for p in ports:
                r = kit.call("POST", "/tenant/ports", {"target": h["name"], "port": p["host_port"], "protocol": p["protocol"]})
                p["campus_port"], p["connect"] = r["campus_port"], r["connect"]
                log(f"campus port {r['connect']} -> {h['name']}:{p['host_port']} -> container :{p['port']}")
        if spec["expose"] == "floating":
            fip = kit.call("POST", "/tenant/floating-ips", {"target": address})["ip"]
            log(f"floating IP {fip} -> {address}")
        x("UPDATE containers SET ports=?, address=?, floating_ip=?, status='running', error=NULL WHERE tenant=? AND name=?",
          (json.dumps(ports), address, fip, tenant, spec["name"]))
    except Fail as e:
        x("UPDATE containers SET status='error', error=?, ports=?, address=?, floating_ip=? WHERE tenant=? AND name=?",
          (e.detail, json.dumps(ports), address, fip, tenant, spec["name"]))
        raise


def release_network(kit, me, c, h, log):
    """the campus ports, floating IP and own address of a container (gone ones are fine)"""
    side = "/provider" if me["role"] == "provider" else "/tenant"
    for p in json.loads(c["ports"] or "[]"):
        if p.get("campus_port"):
            log(f"closing campus port {p['campus_port']}")
            kit.call("DELETE", f"{side}/ports/{p['campus_port']}", ok404=True)
    if c.get("floating_ip"):
        log(f"releasing floating IP {c['floating_ip']}")
        kit.call("DELETE", f"{side}/floating-ips/{c['floating_ip']}", ok404=True)
    if c.get("expose") == "floating" and c.get("address"):
        if h and h.get("status") == "ready":
            ssh(h, ["addr", "del", c["address"]], log=log, check=False)
        log(f"releasing own address {c['address']}")
        kit.call("DELETE", f"{side}/ips/{c['address']}", ok404=True)


def job_delete_container(log, kit, me, c):
    h = one_host(c["host"]) if c.get("host") else None
    if h and h["status"] == "ready":
        code, out = ssh(h, ["rm", c["name"]], log=log, check=False)
        if code != 0:
            log(f"{h['name']} did not answer ({out}); the container goes with the host")
    try:
        release_network(kit, me, c, h, log)
    except Fail as e:
        x("UPDATE containers SET status='error', error=? WHERE tenant=? AND name=?", (e.detail, c["tenant"], c["name"]))
        raise
    with _db_lock:
        conn = db()
        with conn:
            if c["host"]:
                conn.execute("INSERT OR IGNORE INTO deleted_container_specs VALUES (?, ?, ?, ?)",
                             (c["host"], c["tenant"], c["name"], c["cpus"]))
            conn.execute("DELETE FROM containers WHERE tenant=? AND name=?", (c["tenant"], c["name"]))
    log(f"container {c['name']} deleted")


# ------------------------------------------------------------------------------- stacks
def check_stack(b):
    name = b.get("name", "")
    if not isinstance(name, str) or not NAME.match(name) or name in RESERVED:
        raise Fail(422, "name: a-z, 0-9 and -, starting with a letter, at most 31")
    compose = b.get("compose")
    if not isinstance(compose, str) or not compose.strip() or len(compose) > 65536:
        raise Fail(422, "compose: the compose.yaml text (at most 64 KB)")
    try:
        mem = int(b.get("mem_mb", 512))
    except (TypeError, ValueError):
        raise Fail(422, "mem_mb: whole MB")
    if not 64 <= mem <= 16384:
        raise Fail(422, "mem_mb 64-16384: memory to keep free for the whole stack on its host")
    expose = b.get("expose", "internal")
    if expose not in ("internal", "ports"):
        raise Fail(422, "expose: internal or ports")
    ports = check_ports(b.get("ports"))
    if expose == "ports" and not ports:
        raise Fail(422, "expose ports needs ports: the host ports the compose file publishes")
    return dict(name=name, compose=compose, mem_mb=mem, expose=expose, ports=ports)


def job_create_stack(log, kit, me, spec):
    tenant = me["tenant"]
    ports = spec["ports"]
    try:
        with tenant_lock(tenant):
            h = host_or_new(kit, me, spec["mem_mb"], log)
            used = set()
            for c in q("SELECT ports FROM containers WHERE host=?", (h["name"],)):
                used |= {p.get("host_port") for p in json.loads(c["ports"] or "[]")}
            for s in q("SELECT name, ports FROM stacks WHERE host=? AND NOT (tenant=? AND name=?)", (h["name"], tenant, spec["name"])):
                used |= {p["port"] for p in json.loads(s["ports"] or "[]")}
            clash = [p["port"] for p in spec["ports"] if p["port"] in used]
            if clash:
                raise Fail(409, f"{h['name']}: host port(s) {clash} already used there")
            x("UPDATE stacks SET host=? WHERE tenant=? AND name=?", (h["name"], tenant, spec["name"]))
            x("UPDATE hosts SET empty_since=NULL WHERE name=?", (h["name"],))
        out = ssh(h, ["stack", "up", spec["name"]], stdin=spec["compose"], timeout=1200, log=log)
        for line in out.splitlines()[-5:]:
            log(f"{h['name']}: {line}")
        if spec["expose"] == "ports":
            for p in ports:
                r = kit.call("POST", "/tenant/ports", {"target": h["name"], "port": p["port"], "protocol": p["protocol"]})
                p["campus_port"], p["connect"] = r["campus_port"], r["connect"]
                log(f"campus port {r['connect']} -> {h['name']}:{p['port']}")
        x("UPDATE stacks SET ports=?, status='running', error=NULL WHERE tenant=? AND name=?",
          (json.dumps(ports), tenant, spec["name"]))
    except Fail as e:
        x("UPDATE stacks SET status='error', error=?, ports=? WHERE tenant=? AND name=?",
          (e.detail, json.dumps(ports), tenant, spec["name"]))
        raise


def job_delete_stack(log, kit, me, s):
    h = one_host(s["host"]) if s.get("host") else None
    if h and h["status"] == "ready":
        code, out = ssh(h, ["stack", "down", s["name"]], timeout=600, log=log, check=False)
        if code != 0:
            log(f"{h['name']} did not answer ({out}); the stack goes with the host")
    side = "/provider" if me["role"] == "provider" else "/tenant"
    for p in json.loads(s["ports"] or "[]"):
        if p.get("campus_port"):
            kit.call("DELETE", f"{side}/ports/{p['campus_port']}", ok404=True)
    x("DELETE FROM stacks WHERE tenant=? AND name=?", (s["tenant"], s["name"]))
    log(f"stack {s['name']} deleted")


def job_delete_host(log, kit, me, h, verify_empty=False, automatic=False):
    side = "/provider" if me["role"] == "provider" else "/tenant"
    deletion_requested = False
    verify_empty = verify_empty or automatic
    try:
        if automatic:
            log(f"automatic scale-down after at least {Conf.idle_seconds} s empty in CaaS")
        if verify_empty:
            log(f"checking Docker containers and volumes on {h['name']}")
            check = "docker container ls --all --quiet; docker volume ls --quiet"
            command = f"{h['root'] or ''} sh -ec {shlex.quote(check)}".strip()
            if ssh(h, command, timeout=30):
                raise Fail(409, f"{h['name']} still has Docker containers or volumes")
        if automatic:
            path = f"{SCALE_DOWN_API}/hosts/{h['name']}/scale-down"
            log(f"requesting verified VM deletion for {h['name']} as {SCALE_DOWN_ACTOR}")
            try:
                r = kit.call("POST", path, {"tenant": h["tenant"], "ip": h["ip"], "flavor": h["flavor"]})
            except Fail as e:
                # A normal authorization/inventory refusal didn't queue a delete.
                # An ambiguous transport failure still requires manual inspection.
                deletion_requested = e.code == 502
                raise
            deletion_requested = True
            side = SCALE_DOWN_API
        else:
            path = f"{side}/vms/{h['name']}"
            if verify_empty:
                path += "/verified"
            log(f"deleting VM {h['name']} (DELETE {path})")
            deletion_requested = True
            r = kit.call("DELETE", path, ok404=not verify_empty)
        if verify_empty and not (r and r.get("job")):
            raise Fail(502, "Cloud API did not return a verified VM delete job")
        if r and r.get("job"):
            log(f"waiting for cloud job {r['job']}")
            kit.wait_job(r["job"], log, Conf.timeout_vm, side=side)
        if verify_empty:
            log(f"VM removal on the node confirmed for {h['name']}")
        if h.get("ip"):
            forget_host_key(h["ip"])
        x("DELETE FROM hosts WHERE name=?", (h["name"],))
    except Exception as exc:
        status = "error" if deletion_requested else h["status"]
        x("UPDATE hosts SET status=?, error=? WHERE name=?", (status, str(exc), h["name"]))
        raise


def start_host_deletion(kit, me, host, verify_empty, automatic=False):
    """Reserve the host before releasing its tenant's placement lock."""
    jid = new_job(dict(me, tenant=host["tenant"]), "host-delete", host["name"])
    x("UPDATE hosts SET status='deleting', empty_since=NULL WHERE name=?", (host["name"],))
    run_job(jid, job_delete_host, kit, me, host, verify_empty, automatic)
    return jid


# Grace starts when the scanner first observes an empty host. Placement resets it,
# including when a workload is placed and removed between scans.
IDLE_HOST = """status='ready'
    AND NOT EXISTS (SELECT 1 FROM containers c WHERE c.host=hosts.name
                    OR (c.tenant=hosts.tenant AND c.host IS NULL AND c.status='creating'))
    AND NOT EXISTS (SELECT 1 FROM stacks s WHERE s.host=hosts.name
                    OR (s.tenant=hosts.tenant AND s.host IS NULL AND s.status='creating'))
"""


def scale_down_once():
    checked = time.time()
    cutoff = checked - Conf.idle_seconds
    x(f"UPDATE hosts SET empty_since=? WHERE empty_since IS NULL AND {IDLE_HOST}", (checked,))
    candidates = q(f"SELECT name, tenant FROM hosts WHERE empty_since<=? AND {IDLE_HOST} ORDER BY empty_since, name",
                   (cutoff,))
    if not candidates:
        return
    kit = ScaleDownKit()
    kit.call("GET", f"{SCALE_DOWN_API}/health")
    actor = dict(username=SCALE_DOWN_ACTOR, role="service")
    for candidate in candidates:
        lock = tenant_lock(candidate["tenant"])
        if not lock.acquire(blocking=False):
            continue
        try:
            rows = q(f"SELECT * FROM hosts WHERE name=? AND tenant=? AND empty_since<=? AND {IDLE_HOST}",
                     (candidate["name"], candidate["tenant"], cutoff))
            if rows:
                start_host_deletion(kit, actor, rows[0], verify_empty=True, automatic=True)
        finally:
            lock.release()


def watch_idle_hosts(stop):
    while not stop.is_set():
        try:
            scale_down_once()
        except Exception as exc:                       # keep watching after API or database errors
            print(f"vdc-containers: automatic scale-down: {exc}", file=sys.stderr, flush=True)
        stop.wait(Conf.scale_down_interval)


# ------------------------------------------------------------------------------- views
def one_host(name):
    r = q("SELECT * FROM hosts WHERE name=?", (name,))
    return r[0] if r else None


def host_out(h):
    return dict(name=h["name"], tenant=h["tenant"], ip=h["ip"], flavor=h["flavor"], vcpus=h["vcpus"], mem_mb=h["mem_mb"],
                free_mb=max(0, free_mb(h)), status=h["status"], error=h["error"], created=h["created"], spoke=h["spoke"],
                physical_host_id=physical_host_id(h["spoke"]), empty_since=h["empty_since"],
                containers=[c["name"] for c in q("SELECT name FROM containers WHERE host=?", (h["name"],))],
                stacks=[s["name"] for s in q("SELECT name FROM stacks WHERE host=?", (h["name"],))])


def container_out(c, states=None):
    o = dict(c, command=json.loads(c["command"] or "[]"), env=json.loads(c["env"] or "{}"),
             ports=json.loads(c["ports"] or "[]"))
    if states is not None:
        st = states.get((c["host"], c["name"]))
        o["state"], o["state_detail"] = (st or ("unknown", ""))
    return o


def stack_out(s, states=None):
    o = dict(s, ports=json.loads(s["ports"] or "[]"))
    if states is not None:
        o["services"] = states.get((s["host"], s["name"]), [])
    return o


def live_states(hosts):
    """(host, container) -> (state, status) from `vdc-host ps` on each host, in parallel"""
    out, threads = {}, []

    def one(h):
        code, txt = ssh(h, ["ps"], timeout=30, check=False)
        for line in (txt.splitlines() if code == 0 else []):
            f = line.split("\t")
            if len(f) >= 2:
                out[(h["name"], f[0])] = (f[1], f[2] if len(f) > 2 else "")
    for h in hosts:
        if h and h["status"] == "ready":
            t = threading.Thread(target=one, args=(h,))
            t.start()
            threads.append(t)
    for t in threads:
        t.join(40)
    return out


def docker_seconds(events, inspections, since, until, fallback):
    """Integrate Docker start/die events, using inspect for runs spanning the window."""
    states, specs = {}, {}
    for event in events:
        actor = event["Actor"]
        cid, labels = actor["ID"], actor["Attributes"]
        states.setdefault(cid, set()).add((event["timeNano"], event["Action"] == "start"))
        specs[cid] = (labels, labels.get("name"))
    for cid, name, labels, state in inspections:
        specs[cid] = (labels, name.lstrip("/"))
        transitions = states.setdefault(cid, set())
        for field, running in (("StartedAt", True), ("FinishedAt", False)):
            stamp = state[field]
            if not stamp.startswith("0001-"):
                whole, _, fraction = stamp.removesuffix("Z").partition(".")
                ns = int(datetime.fromisoformat(whole).replace(tzinfo=timezone.utc).timestamp()) * 10**9
                transitions.add((ns + int(fraction.ljust(9, "0")), running))
    start, end = since * 10**9, until * 10**9
    usage = {}
    for cid, transitions in states.items():
        labels, name = specs[cid]
        tenant = labels.get("vdc.tenant")
        cpus = labels.get("vdc.cpus") or fallback.get((tenant, name))
        if not tenant or not name or not cpus:
            continue
        ordered = sorted(transitions)
        # A stop without a preceding start closes a run already in progress.
        active = bool(ordered and not ordered[0][1])
        cursor, elapsed = start, 0
        for at, running in ordered:
            if at >= end:
                break
            if active:
                elapsed += max(0, at - cursor)
            cursor, active = max(cursor, at), running
        if active:
            elapsed += end - cursor
        if elapsed:
            key = tenant, "ctr:" + name
            usage[key] = usage.get(key, 0) + float(cpus) * elapsed / 10**9
    return [dict(tenant=t, resource=r, seconds=seconds) for (t, r), seconds in usage.items()]


def container_usage(kit, since, until):
    hosts = q("SELECT * FROM hosts WHERE status='ready'")
    vm_states = {v["name"]: v.get("state") for v in kit.call("GET", "/provider/vms?state=true")}
    out = []
    for host in hosts:
        rows = q("SELECT tenant, name, cpus FROM containers WHERE host=?", (host["name"],))
        deleted = q("SELECT tenant, name, cpus FROM deleted_container_specs WHERE host=?", (host["name"],))
        fallback = {(r["tenant"], r["name"]): r["cpus"] for r in rows + deleted}
        fmt = '[{{json .Id}},{{json .Name}},{{json .Config.Labels}},{{json .State}}]'
        docker = (host["root"] + " docker").strip()
        command = f"""set -e
{docker} events --since {since} --until {until} --filter type=container --filter label=vdc.managed=1 --filter event=start --filter event=die --format '{{{{json .}}}}'
printf '%s\n' --inspect--
ids=$({docker} ps -aq --filter label=vdc.managed=1 --filter label=vdc.tenant)
if [ -n "$ids" ]; then
    {docker} inspect --format {shlex.quote(fmt)} $ids
fi"""
        try:
            result = ssh(host, command, timeout=30)
        except Fail:
            if vm_states.get(host["name"]) == "shut off":
                continue
            raise
        events, marker, inspections = result.partition("--inspect--")
        if not marker:
            raise Fail(502, f"{host['name']}: incomplete Docker lifecycle data")
        try:
            out.extend(docker_seconds([json.loads(line) for line in events.splitlines() if line.strip()],
                                      [json.loads(line) for line in inspections.splitlines() if line.strip()],
                                      since, until, fallback))
        except (ValueError, KeyError, TypeError) as e:
            raise Fail(502, f"{host['name']}: invalid Docker lifecycle data") from e
    return out


def scope(me, query):
    """the tenant a request may see: its own for a consumer, any (or ?tenant=) for provider/auditor"""
    if me["role"] == "consumer":
        if not me.get("tenant"):
            raise Fail(403, "no tenant")
        return me["tenant"]
    return query.get("tenant") or None


def find(table, me, name, query):
    t = scope(me, query)
    rows = q(f"SELECT * FROM {table} WHERE name=?" + (" AND tenant=?" if t else ""), (name, t) if t else (name,))
    if not rows:
        raise Fail(404, f"no {table[:-1]} {name}")
    if len(rows) > 1:
        raise Fail(409, f"{name} exists in several tenants: add ?tenant=")
    return rows[0]


def paas_request_counter(container, host):
    if not re.fullmatch(r"paas-[a-z][a-z0-9-]{0,11}-router", container["name"]) or (
        container["image"] != "nginx:alpine" or container["expose"] != "ports"
    ):
        raise Fail(404, "no PaaS router request counter")
    # The private Nginx listener appends two bytes per control request. Subtract
    # those and the scrape itself from stub_status's process-wide total.
    probe = r'''
size() { stat -c %s /dev/shm/paas-control.log 2>/dev/null || printf '0\n'; }
for attempt in 1 2 3; do
    before=$(size)
    status=$(wget -q -T 2 -O - http://127.0.0.1:8081/requests)
    after=$(size)
    if [ "$after" -eq "$before" ]; then
        sleep 0.05
        after=$(size)
    fi
    if [ "$after" -eq "$((before + 2))" ]; then
        cat /proc/sys/kernel/random/boot_id
        awk '{print $22}' /proc/1/stat
        printf '%s\n' "$status"
        printf '%s\n' "$((after / 2))"
        exit 0
    fi
done
exit 1
'''
    code, output = ssh(host, ["exec", container["name"], "sh", "-ec", probe], timeout=12, check=False)
    lines = output.splitlines()
    if code or len(lines) != 7 or lines[3].split() != ["server", "accepts", "handled", "requests"]:
        raise Fail(503, "router counter unavailable; apply the updated PaaS router configuration")
    counts = lines[4].split()
    if (len(counts) != 3 or not counts[2].isdigit() or not lines[6].isdigit()
            or not re.fullmatch(r"[a-f0-9-]{36}", lines[0]) or not lines[1].isdigit()):
        raise Fail(503, "invalid router request counter")
    total = int(counts[2]) - int(lines[6])
    return {"requests": max(0, total), "epoch": f"{container['created']}/{lines[0]}/{lines[1]}"}


# ------------------------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "vdc-containers"

    def log_message(self, fmt, *args):
        if not getattr(self.server, "quiet", False):
            sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

    def reply(self, code, obj):
        body = json.dumps(obj, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            b = json.loads(self.rfile.read(n))
        except ValueError:
            raise Fail(422, "the body is not JSON")
        if not isinstance(b, dict):
            raise Fail(422, "the body must be a JSON object")
        return b

    def route(self):
        try:
            path, _, qs = self.path.partition("?")
            query = {k: v[-1] for k, v in urllib.parse.parse_qs(qs).items()}
            if path.rstrip("/") == "/health":
                return self.reply(200, {"ok": True})
            if not (path == PREFIX or path.startswith(PREFIX + "/")):
                raise Fail(404, "not found")
            auth = self.headers.get("Authorization", "")
            if not auth.startswith("Bearer "):
                raise Fail(401, "log in to the cloud API first (Authorization: Bearer <token>)")
            token = auth[7:]
            me = dict(whoami(token), _token=token)
            parts = [p for p in path[len(PREFIX):].split("/") if p]
            code, obj = self.dispatch(me, Kit(token), self.command, parts, query)
            return self.reply(code, obj)
        except Fail as e:
            return self.reply(e.code, {"detail": e.detail})

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = route

    # --------------------------------------------------------------- the routes
    def dispatch(self, me, kit, m, p, query):
        role = me["role"]
        writer = role in ("consumer", "provider")
        if m != "GET" and not writer:
            raise Fail(403, "read only (auditor)")
        if p == ["config"] and m == "GET":
            return 200, dict(host_flavor=Conf.host_flavor, host_image=Conf.host_image, max_hosts=Conf.max_hosts,
                             reserve_mb=Conf.reserve_mb, host_ports=f"{Conf.host_ports[0]}-{Conf.host_ports[1]}",
                             expose=list(EXPOSE), catalog=Conf.catalog, host_selection=True, spoke_placement=True, physical_host_placement=True,
                             verified_scale_down=True, automatic_scale_down=Conf.auto_scale_down,
                             idle_seconds=Conf.idle_seconds, scale_down_interval=Conf.scale_down_interval)
        if p == ["usage"] and m == "GET":
            if role != "provider":
                raise Fail(403, "provider role required")
            try:
                since, until = int(query["since"]), int(query["until"])
                if not 0 < since < until <= int(time.time()):
                    raise ValueError
            except (KeyError, ValueError):
                raise Fail(422, "since and until must be increasing Unix timestamps ending in the past")
            return 200, container_usage(kit, since, until)
        # jobs
        if p[:1] == ["jobs"]:
            t = scope(me, query)
            if len(p) == 1 and m == "GET":
                rows = q("SELECT * FROM jobs" + (" WHERE tenant=?" if t else "") + " ORDER BY created DESC LIMIT 100",
                         (t,) if t else ())
                return 200, [job_out(j) for j in rows]
            if len(p) == 2 and m == "GET":
                rows = q("SELECT * FROM jobs WHERE id=?" + (" AND tenant=?" if t else ""), (p[1], t) if t else (p[1],))
                if not rows:
                    raise Fail(404, f"no job {p[1]}")
                return 200, job_out(rows[0])
        # hosts
        if p[:1] == ["hosts"]:
            t = scope(me, query)
            if len(p) == 1 and m == "GET":
                rows = q("SELECT * FROM hosts" + (" WHERE tenant=?" if t else "") + " ORDER BY name",
                         (t,) if t else ())
                if role == "consumer" and query.get("placement") == "true":
                    host_spokes(kit, rows)
                return 200, [host_out(h) for h in rows]
            if len(p) == 1 and m == "POST":          # a host ahead of time, e.g. before a class
                if role != "consumer":
                    raise Fail(403, "a tenant user adds a container host (it is a VM of the tenant)")
                n = len(q("SELECT 1 FROM hosts WHERE tenant=? AND status!='deleting'", (t,)))
                if n >= Conf.max_hosts:
                    raise Fail(409, f"tenant {t} has {n} container hosts, the most allowed ({Conf.max_hosts})")
                spread = self.body().get("spread", False)
                if type(spread) is not bool:
                    raise Fail(422, "spread must be a boolean")
                jid = new_job(me, "host-create", t)
                run_job(jid, job_add_host, kit, me, spread)
                return 202, {"job": jid, "status_url": f"{PREFIX}/jobs/{jid}"}
            if len(p) == 2:
                h = one_host(p[1])
                if not h or (t and h["tenant"] != t):
                    raise Fail(404, f"no container host {p[1]}")
                if m == "GET":
                    return 200, host_out(h)
                if m == "DELETE":
                    verify_empty = query.get("verify_empty") == "true"
                    with tenant_lock(h["tenant"]):
                        h = one_host(p[1])
                        if not h or (t and h["tenant"] != t):
                            raise Fail(404, f"no container host {p[1]}")
                        if h["status"] == "deleting":
                            raise Fail(409, f"{h['name']} is already deleting")
                        if verify_empty and h["status"] != "ready":
                            raise Fail(409, f"{h['name']} must be ready for verified scale-down")
                        o = host_out(h)
                        if o["containers"] or o["stacks"]:
                            raise Fail(409, f"{h['name']} still runs {', '.join(o['containers'] + o['stacks'])}")
                        jid = start_host_deletion(kit, me, h, verify_empty)
                    return 202, {"job": jid, "status_url": f"{PREFIX}/jobs/{jid}"}
        # stacks
        if p[:1] == ["stacks"]:
            t = scope(me, query)
            if len(p) == 1 and m == "GET":
                rows = q("SELECT * FROM stacks" + (" WHERE tenant=?" if t else "") + " ORDER BY tenant, name", (t,) if t else ())
                states = None
                if query.get("state") == "true":
                    states = stack_states(rows)
                return 200, [stack_out(s, states) for s in rows]
            if len(p) == 1 and m == "POST":
                if role != "consumer":
                    raise Fail(403, "stacks are created by a tenant user")
                spec = check_stack(self.body())
                if q("SELECT 1 FROM stacks WHERE tenant=? AND name=?", (me["tenant"], spec["name"])):
                    raise Fail(409, f"stack {spec['name']} exists")
                x("INSERT INTO stacks VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (me["tenant"], spec["name"], None, spec["compose"], spec["mem_mb"], json.dumps(spec["ports"]),
                   spec["expose"], "creating", None, now()))
                jid = new_job(me, "stack-create", spec["name"])
                run_job(jid, job_create_stack, kit, me, spec)
                return 202, {"job": jid, "status_url": f"{PREFIX}/jobs/{jid}"}
            if len(p) >= 2:
                s = find("stacks", me, p[1], query)
                h = one_host(s["host"]) if s["host"] else None
                if len(p) == 2 and m == "GET":
                    return 200, stack_out(s, stack_states([s]) if query.get("state") == "true" else None)
                if len(p) == 2 and m == "DELETE":
                    x("UPDATE stacks SET status='deleting' WHERE tenant=? AND name=?", (s["tenant"], s["name"]))
                    jid = new_job(dict(me, tenant=s["tenant"]), "stack-delete", s["name"])
                    run_job(jid, job_delete_stack, kit, me, s)
                    return 202, {"job": jid, "status_url": f"{PREFIX}/jobs/{jid}"}
                if p[2:] == ["logs"] and m == "GET" and h:
                    lines = max(1, min(int(query.get("tail", "100") or 100), 5000))
                    return 200, {"logs": ssh(h, ["stack", "logs", s["name"], lines], check=False)[1]}
        # containers
        t = scope(me, query)
        if not p and m == "GET":
            rows = q("SELECT * FROM containers" + (" WHERE tenant=?" if t else "") + " ORDER BY tenant, name", (t,) if t else ())
            states = live_states([one_host(h) for h in {c["host"] for c in rows if c["host"]}]) if query.get("state") == "true" else None
            return 200, [container_out(c, states) for c in rows]
        if not p and m == "POST":
            if role != "consumer":
                raise Fail(403, "containers are created by a tenant user")
            spec = check_container(self.body())
            if q("SELECT 1 FROM containers WHERE tenant=? AND name=?", (me["tenant"], spec["name"])):
                raise Fail(409, f"container {spec['name']} exists")
            x("INSERT INTO containers (tenant, name, host, image, command, cpus, mem_mb, env, ports, expose, "
              "address, floating_ip, status, error, created, flavor) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (me["tenant"], spec["name"], None, spec["image"], json.dumps(spec["command"]), spec["cpus"], spec["mem_mb"],
               json.dumps(spec["env"]), json.dumps(spec["ports"]), spec["expose"], None, None, "creating", None, now(),
               spec["flavor"]))
            jid = new_job(me, "container-create", spec["name"])
            run_job(jid, job_create_container, kit, me, spec)
            return 202, {"job": jid, "status_url": f"{PREFIX}/jobs/{jid}"}
        if p:
            c = find("containers", me, p[0], query)
            h = one_host(c["host"]) if c["host"] else None
            if len(p) == 1 and m == "GET":
                return 200, container_out(c, live_states([h]) if query.get("state") == "true" else None)
            if len(p) == 1 and m == "DELETE":
                if c["status"] in ("creating", "deleting"):
                    raise Fail(409, f"{c['name']} is {c['status']}: wait for its job")
                x("UPDATE containers SET status='deleting' WHERE tenant=? AND name=?", (c["tenant"], c["name"]))
                jid = new_job(dict(me, tenant=c["tenant"]), "container-delete", c["name"])
                run_job(jid, job_delete_container, kit, me, c)
                return 202, {"job": jid, "status_url": f"{PREFIX}/jobs/{jid}"}
            if not h or h["status"] != "ready" or c["status"] not in ("running", "stopped"):
                raise Fail(409, f"{c['name']} is {c['status']}")
            if p[1:] == ["paas-requests"] and m == "GET":
                return 200, paas_request_counter(c, h)
            if len(p) == 2 and p[1] in ("start", "stop", "restart") and m == "POST":
                ssh(h, [p[1], c["name"]], timeout=120)
                st = "stopped" if p[1] == "stop" else "running"
                x("UPDATE containers SET status=? WHERE tenant=? AND name=?", (st, c["tenant"], c["name"]))
                return 200, container_out(dict(c, status=st))
            if p[1:] == ["logs"] and m == "GET":
                lines = max(1, min(int(query.get("tail", "100") or 100), 5000))
                return 200, {"logs": ssh(h, ["logs", c["name"], lines], check=False)[1]}
            if p[1:] == ["exec"] and m == "POST":
                if role != "consumer":
                    raise Fail(403, "exec is for the tenant's own users")
                cmd = self.body().get("command")
                if isinstance(cmd, str):
                    cmd = shlex.split(cmd)
                if not cmd or not isinstance(cmd, list) or not all(isinstance(a, str) for a in cmd):
                    raise Fail(422, "command: a list of strings, e.g. [\"ls\", \"/\"]")
                code, out = ssh(h, ["exec", c["name"], *cmd], timeout=45, check=False)
                return 200, {"exit_code": code, "output": out[-65536:]}
        raise Fail(404, "not found")


def stack_states(rows):
    out = {}
    for s in rows:
        h = one_host(s["host"]) if s["host"] else None
        if h and h["status"] == "ready":
            code, txt = ssh(h, ["stack", "ps", s["name"]], timeout=30, check=False)
            out[(h["name"], s["name"])] = [dict(zip(("name", "state", "status"), l.split("\t")))
                                           for l in (txt.splitlines() if code == 0 else []) if "\t" in l]
    return out


# ------------------------------------------------------------------------------- main
def main(argv=None):
    ap = argparse.ArgumentParser(description="container service add-on for the vdc-cluster cloud API")
    env = os.environ.get
    ap.add_argument("--api", default=env("VDC_API", Conf.api), help="the cloud API as this host reaches it")
    ap.add_argument("--bind", default=env("VDC_CONTAINERS_BIND", "0.0.0.0"))
    ap.add_argument("--port", type=int, default=int(env("VDC_CONTAINERS_PORT", "8091")))
    ap.add_argument("--state", default=env("VDC_CONTAINERS_STATE", Conf.state), help="database, SSH key, known_hosts")
    ap.add_argument("--host-flavor", default=env("VDC_CONTAINERS_FLAVOR", Conf.host_flavor), help="machine type of a new host")
    ap.add_argument("--host-image", default=env("VDC_CONTAINERS_IMAGE", Conf.host_image), help="image of a new host")
    ap.add_argument("--max-hosts", type=int, default=int(env("VDC_CONTAINERS_MAX_HOSTS", str(Conf.max_hosts))),
                    help="container hosts per tenant")
    ap.add_argument("--reserve-mb", type=int, default=int(env("VDC_CONTAINERS_RESERVE_MB", str(Conf.reserve_mb))),
                    help="MB of each host never given to containers")
    ap.add_argument("--host-ports", default=env("VDC_CONTAINERS_HOST_PORTS", "20000-20999"),
                    help="ports on a host for containers' published ports")
    ap.add_argument("--catalog-dir", default=env("VDC_CONTAINERS_CATALOG", ""),
                    help="directory of container-flavors.json and container-images.json")
    ap.add_argument("--cache-dir", default=env("VDC_CONTAINERS_CACHE", ""),
                    help="optional directory of Alpine package bundles and Docker image archives")
    ap.add_argument("--idle-seconds", type=int, default=env("VDC_CONTAINERS_IDLE_SECONDS", str(Conf.idle_seconds)),
                    help="minimum empty time before automatic scale-down (0 disables it)")
    ap.add_argument("--scale-down-interval", type=int, default=env("VDC_CONTAINERS_SCALE_DOWN_INTERVAL", str(Conf.scale_down_interval)),
                    help="seconds between automatic scale-down checks")
    ap.add_argument("--scale-down-key-file", default=env("VDC_CAAS_SCALE_DOWN_KEY_FILE"),
                    help="private local service key; generated automatically if absent")
    ap.add_argument("--check", action="store_true", help="check the API and the SSH key, then exit")
    ap.add_argument("--quiet", action="store_true", help="no request log")
    a = ap.parse_args(argv)
    if a.idle_seconds < 0 or a.scale_down_interval < 1:
        ap.error("--idle-seconds must be nonnegative and --scale-down-interval must be positive")
    try:
        Conf.catalog = load_catalog(a.catalog_dir) if a.catalog_dir else None
    except (OSError, ValueError) as e:
        ap.error(f"container catalog: {e}")
    Conf.api = a.api.rstrip("/")
    Conf.state = os.path.abspath(a.state)
    Conf.cache_dir = os.path.abspath(a.cache_dir) if a.cache_dir else None
    Conf.host_flavor, Conf.host_image = a.host_flavor, a.host_image
    Conf.max_hosts, Conf.reserve_mb = a.max_hosts, a.reserve_mb
    lo, _, hi = a.host_ports.partition("-")
    Conf.host_ports = (int(lo), int(hi or lo))
    Conf.ssh = shlex.split(env("VDC_CONTAINERS_SSH", "ssh"))
    Conf.idle_seconds, Conf.scale_down_interval = a.idle_seconds, a.scale_down_interval
    Conf.scale_down_key_file = a.scale_down_key_file
    Conf.auto_scale_down = bool(a.idle_seconds)
    pub = ensure_key()
    if a.check:
        try:
            with urllib.request.urlopen(Conf.api + "/docs", timeout=10):
                pass
            print(f"ok: cloud API {Conf.api} answers; SSH key {key_path()} ({pub.split()[0]}); state {Conf.state}")
            return 0
        except (urllib.error.URLError, OSError) as e:
            print(f"vdc-containers: the cloud API at {Conf.api} does not answer ({getattr(e, 'reason', e)})", file=sys.stderr)
            return 1
    if Conf.auto_scale_down:
        try:
            ensure_scale_down_key()
        except OSError as e:
            ap.error(f"cannot initialize CaaS scale-down worker: {e}")
    db()
    srv = ThreadingHTTPServer((a.bind, a.port), Handler)
    srv.quiet = a.quiet
    print(f"vdc-containers on http://{a.bind}:{a.port}{PREFIX}  ->  API {Conf.api}; hosts: {Conf.host_flavor} "
          f"{Conf.host_image}, at most {Conf.max_hosts} per tenant; state {Conf.state}", flush=True)
    stop = threading.Event()
    if Conf.auto_scale_down:
        print(f"automatic scale-down: empty for {Conf.idle_seconds} s, checked every {Conf.scale_down_interval} s",
              flush=True)
        threading.Thread(target=watch_idle_hosts, args=(stop,),
                         name="idle-host-scale-down", daemon=True).start()
    else:
        print("automatic scale-down disabled by --idle-seconds 0", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
