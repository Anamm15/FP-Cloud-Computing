#!/usr/bin/env python3
"""vdc-meter: extra billing metrics for vdc-cluster, using the service catalog for VM-based
measurements and metrics.json for IDR rates. The Cloud API meters VM running hours separately.
The portal combines both sources of usage.

    python3 vdc_meter.py                 sample every interval_minutes, forever
    python3 vdc_meter.py --once          one round (for cron or a systemd timer)
    python3 vdc_meter.py --check         one round without saving: show what would be charged
    python3 vdc_meter.py --report [--since 2026-11-01] [--until 2026-12-01] [--tenant tenant-a]

It logs in to the API as a provider account (the API has no read-only role that sees every VM):
VDC_METER_USER / VDC_METER_PASSWORD, or --user and --password-file. Python 3.8+ standard
library only. portal.py reads the same database to show the charges in the web console.
"""
import argparse
import getpass
import json
import math
import os
import shlex
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
VM_CATALOG = Path(HERE).parent / "services" / "catalog" / "flavors.json"
CURRENCY = "IDR"
HOURS_PER_MONTH = 730
SOURCES = ("vm", "tunnels", "tenant", "command")
VM_VALUES = ("count", "vcpus", "mem_gb", "disk_gb")
TENANT_VALUES = ("count", "internet", "vms", "vcpus", "mem_gb", "disk_gb")


def utcnow():
    return datetime.now(timezone.utc)


def iso(d):
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(s):
    """2026-11-01, 2026-11-01T08:00, ...Z or +07:00; without a zone it is UTC"""
    if s is None or isinstance(s, datetime):
        return s
    s = s.strip().replace("Z", "+00:00")
    d = datetime.fromisoformat(s)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


# ------------------------------------------------------------------------------- configuration
def load_config(path):
    with open(path) as f:
        cfg = json.load(f)
    base = os.path.dirname(os.path.abspath(path))
    cfg.setdefault("api", os.environ.get("VDC_API", "http://127.0.0.1:36100"))
    cfg.setdefault("interval_minutes", 5)
    interval = cfg.setdefault("duration_interval_seconds", 15)
    if type(interval) is not int or interval <= 0:
        raise SystemExit("vdc-meter: duration_interval_seconds must be a positive integer")
    db = cfg.get("db", "state/meter-idr.db")
    cfg["db"] = db if os.path.isabs(db) else os.path.join(base, db)
    cfg["vm_flavors"] = (
        {flavor["name"]: flavor for flavor in json.loads(VM_CATALOG.read_text(encoding="utf-8"))}
        if VM_CATALOG.is_file() else None
    )
    names = set()
    for m in cfg.get("metrics", []):
        n = m.get("name", "")
        if not n or not n.replace("-", "").replace("_", "").isalnum() or n in names:
            raise SystemExit(f"vdc-meter: each metric needs a unique name of letters, digits, - or _ ({n!r})")
        names.add(n)
        m.setdefault("label", n)
        m.setdefault("kind", "gauge")
        m.setdefault("per", "hour")
        m.setdefault("unit", (m.get("value", "unit") + "-" + m["per"]) if m["kind"] == "gauge" else "unit")
        m.setdefault("when", "running")
        m.setdefault("enabled", True)
        src = m.get("source")
        if src not in SOURCES:
            raise SystemExit(f"vdc-meter: metric {n}: source must be one of {', '.join(SOURCES)}")
        if m["kind"] not in ("gauge", "amount", "counter", "duration"):
            raise SystemExit(f"vdc-meter: metric {n}: kind must be gauge, amount, counter or duration")
        if m["kind"] == "duration" and src not in ("tunnels", "command"):
            raise SystemExit(f"vdc-meter: metric {n}: duration requires source tunnels or command")
        if m["kind"] == "counter" and src != "command":
            raise SystemExit(f"vdc-meter: metric {n}: counter requires source command")
        if m["per"] not in ("hour", "month"):
            raise SystemExit(f"vdc-meter: metric {n}: per is hour or month")
        if src == "vm" and m.get("value", "count") not in VM_VALUES:
            raise SystemExit(f"vdc-meter: metric {n}: value for source vm is one of {', '.join(VM_VALUES)}")
        if src == "tenant" and m.get("value", "count") not in TENANT_VALUES:
            raise SystemExit(f"vdc-meter: metric {n}: value for source tenant is one of {', '.join(TENANT_VALUES)}")
        if src == "vm" and m["when"] not in ("running", "stopped", "always"):
            raise SystemExit(f"vdc-meter: metric {n}: when is running, stopped or always")
        if src == "command" and not m.get("command"):
            raise SystemExit(f"vdc-meter: metric {n}: source command needs a command")
        try:
            m["price"] = float(m.get("price", 0))
        except (TypeError, ValueError):
            raise SystemExit(f"vdc-meter: metric {n}: price must be a number")
    return cfg


def public_metrics(cfg):
    """what the console may show: the definitions without commands"""
    keep = ("name", "label", "unit", "kind", "per", "price", "source", "value", "when", "description")
    out = []
    for m in cfg.get("metrics", []):
        if m.get("enabled", True):
            d = {k: m[k] for k in keep if k in m}
            if m["source"] == "tunnels" and m.get("protocol"):
                d["protocol"] = m["protocol"]
            if m["source"] not in ("vm", "tenant"):
                d.pop("when", None)                      # only vm and tenant sources look at power state
            out.append(d)
    return out


# ------------------------------------------------------------------------------------- the API
class Api:
    def __init__(self, base, user, password):
        self.base, self.user, self.password, self.token = base.rstrip("/"), user, password, None

    def _req(self, path, data=None, headers=None):
        req = urllib.request.Request(self.base + path, data=data, headers=headers or {})
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read() or b"null")

    def login(self):
        if not self.user or not self.password:
            raise SystemExit("vdc-meter: give a provider account: VDC_METER_USER and VDC_METER_PASSWORD "
                             "(or --user and --password-file)")
        body = urllib.parse.urlencode({"username": self.user, "password": self.password}).encode()
        try:
            self.token = self._req("/auth/token", body, {"Content-Type": "application/x-www-form-urlencoded"})["access_token"]
        except urllib.error.HTTPError as e:
            raise SystemExit(f"vdc-meter: login as {self.user} refused ({e.code})")
        me = self.get("/auth/me")
        if me.get("role") != "provider":
            raise SystemExit(f"vdc-meter: {self.user} is a {me.get('role')}; the meter needs a provider account")

    def get(self, path):
        if not self.token:
            self.login()
        try:
            return self._req(path, headers={"Authorization": "Bearer " + self.token})
        except urllib.error.HTTPError as e:
            if e.code != 401:
                raise
            self.login()                                    # the token expired (8 h): log in again
            return self._req(path, headers={"Authorization": "Bearer " + self.token})


# ------------------------------------------------------------------------------------ measuring
def snapshot(api, catalog):
    """VM usage scoped to the catalog, with owners of older VMs for tunnel compatibility."""
    flavors = catalog if catalog is not None else {f["name"]: f for f in api.get("/provider/flavors")}
    vms = api.get("/provider/vms?state=true")
    tenants = api.get("/provider/tenants")
    eligible = [
        dict(v, disk_gb=flavors.get(v["flavor"], {}).get("disk_gb", 0), mem_gb=v["mem_mb"] / 1024, count=1)
        for v in vms if catalog is None or v["flavor"] in catalog
    ]
    return dict(vms=eligible, tenants=tenants, owners={v["name"]: v["tenant"] for v in vms})


def vm_selected(v, when):
    if v.get("status") not in ("active", "error"):          # creating / deleting: not yet / no longer
        return False
    running = v.get("state") == "running"
    return when == "always" or (when == "running" and running) or (when == "stopped" and not running)


def measure(m, snap, api, cfg, log=print, tenant_filter=None, window=None):
    """Measurements for one metric; counter commands also return an epoch."""
    src, out = m["source"], []
    if src == "vm":
        val = m.get("value", "count")
        out = [(v["tenant"], v["name"], float(v[val])) for v in snap["vms"] if vm_selected(v, m["when"])]
    elif src == "tunnels" and window:
        since, until = (iso(datetime.fromtimestamp(t, timezone.utc)) for t in window)
        params = urllib.parse.urlencode({"since": since, "until": until})
        out = [(t["tenant"], t["resource"], t["seconds"]) for t in api.get("/provider/tunnels/usage?" + params)
               if not m.get("protocol") or t["protocol"] == m["protocol"]]
    elif src == "tunnels":
        n = defaultdict(int)
        for t in api.get("/provider/tunnels"):
            if m.get("protocol") and t["protocol"] != m["protocol"]:
                continue
            tenant = t.get("tenant") or snap["owners"].get(t["vm"])
            if not tenant:
                log(f"{iso(utcnow())} metric {m['name']}: missing tenant for tunnel {t['id']}")
                continue
            n[(tenant, t["vm"])] += 1
        out = [(t, v, float(c)) for (t, v), c in n.items()]
    elif src == "tenant":
        val = m.get("value", "count")
        for t in snap["tenants"]:
            mine = [v for v in snap["vms"] if v["tenant"] == t["name"] and vm_selected(v, m["when"])]
            x = {"count": 1, "internet": 1 if t.get("internet") else 0, "vms": len(mine),
                 "vcpus": sum(v["vcpus"] for v in mine), "mem_gb": sum(v["mem_gb"] for v in mine),
                 "disk_gb": sum(v["disk_gb"] for v in mine)}[val]
            if x:
                out.append((t["name"], "-", float(x)))
    elif src == "command":
        env = dict(os.environ, VDC_API=cfg["api"], VDC_TOKEN=api.token or "", VDC_METRIC=m["name"],
                   VDC_METER_TENANT=tenant_filter or "",
                   VDC_INTERVAL_MINUTES=str(cfg["interval_minutes"]))
        if window:
            env.update(VDC_METER_SINCE=str(window[0]), VDC_METER_UNTIL=str(window[1]))
        r = subprocess.run(m["command"], shell=True, capture_output=True, text=True, timeout=m.get("timeout", 120),
                           env=env, cwd=HERE)
        if r.returncode:
            raise RuntimeError(f"command exited {r.returncode}: {r.stderr.strip()[:300]}")
        if r.stderr.strip():
            log(f"{iso(utcnow())} metric {m['name']}: {r.stderr.strip()[:300]}")
        seen = set()
        for line in r.stdout.splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            p = line.split()
            if m["kind"] == "counter":
                if len(p) not in (3, 4) or not p[2].isascii() or not p[2].isdecimal():
                    raise RuntimeError("counter command must print TENANT RESOURCE NONNEGATIVE_INTEGER [EPOCH]")
                value = int(p[2])
                key = tuple(p[:2])
                if value > 2**63 - 1 or key in seen:
                    raise RuntimeError("counter command printed an out-of-range or duplicate counter")
                seen.add(key)
                out.append((*key, value, p[3] if len(p) == 4 else ""))
                continue
            if len(p) != 3:
                raise RuntimeError(f"command printed {line!r}; expected: TENANT VM VALUE")
            value = float(p[2])
            if not math.isfinite(value):
                raise RuntimeError("command value must be finite")
            out.append((p[0], p[1], value))
    return out


def charge(m, value, minutes):
    """(quantity in the metric's unit, cost) for one value over one round"""
    if m["kind"] == "duration":
        q = value / 3600 / (HOURS_PER_MONTH if m["per"] == "month" else 1)
    elif m["kind"] in ("amount", "counter"):
        q = value
    else:                                                    # a level held for `minutes`
        q = value * minutes / 60 / (HOURS_PER_MONTH if m["per"] == "month" else 1)
    return q, q * m["price"]


# -------------------------------------------------------------------------------------- storing
SCHEMA = """
create table if not exists round (id integer primary key, ts text not null, minutes real not null);
create index if not exists round_ts on round (ts);
create table if not exists sample (
  round_id integer not null references round(id), metric text not null, label text not null,
  unit text not null, kind text not null, tenant text not null, vm text not null,
  value real not null, quantity real not null, price real not null, cost real not null);
create index if not exists sample_round on sample (round_id);
create index if not exists sample_tenant on sample (tenant);
create table if not exists counter_state (
  metric text not null, tenant text not null, vm text not null,
  total integer not null, epoch text not null, observed_ns integer not null,
  primary key (metric, tenant, vm));
create table if not exists duration_cursor (metric text primary key, until_epoch integer not null);
"""


def connect(path):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    c = sqlite3.connect(path, timeout=10)
    c.executescript(SCHEMA)
    return c


def counter_delta(db, key, total, epoch, observed_ns, save):
    previous = db.execute(
        "select total, epoch, observed_ns from counter_state where metric=? and tenant=? and vm=?", key,
    ).fetchone() if db else None
    if previous and observed_ns <= previous[2]:
        return 0
    if previous and epoch and epoch == previous[1] and total < previous[0]:
        return 0  # an explicit epoch identifies the same counter; keep its high-water mark
    if save:
        db.execute(
            "insert or replace into counter_state (metric, tenant, vm, total, epoch, observed_ns) "
            "values (?, ?, ?, ?, ?, ?)", (*key, total, epoch, observed_ns),
        )
    if not previous or epoch != previous[1] or total < previous[0]:
        return 0
    return total - previous[0]


def priced_rows(measurements, minutes, db, save):
    rows = []
    for m, observed_ns, vals in measurements:
        for tenant, vm, value, *epoch in vals:
            if m["kind"] == "counter":
                value = counter_delta(db, (m["name"], tenant, vm), value, epoch[0], observed_ns, save)
            q, cost = charge(m, value, minutes)
            rows.append((m["name"], m["label"], m["unit"], m["kind"], tenant, vm, value, q, m["price"], cost))
    return rows


def sample_once(cfg, api, save=True, log=print, tenant_filter=None):
    minutes = float(cfg["interval_minutes"])
    snap = snapshot(api, cfg.get("vm_flavors"))
    measurements = []
    for m in cfg.get("metrics", []):
        if not m.get("enabled", True) or m["kind"] == "duration":
            continue
        observed_ns = time.time_ns()
        try:
            vals = measure(m, snap, api, cfg, log=log, tenant_filter=tenant_filter)
        except Exception as e:                               # one bad metric does not stop the others
            log(f"{iso(utcnow())} metric {m['name']}: {e}")
            continue
        measurements.append((m, observed_ns, [v for v in vals if not tenant_filter or v[0] == tenant_filter]))
    if save:
        c = connect(cfg["db"])
        try:
            with c:
                # Advance counter baselines and save the billed deltas in the same transaction.
                c.execute("begin immediate")
                rows = priced_rows(measurements, minutes, c, save=True)
                rid = c.execute("insert into round (ts, minutes) values (?, ?)", (iso(utcnow()), minutes)).lastrowid
                c.executemany("insert into sample values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [(rid,) + r for r in rows])
            return rows
        finally:
            c.close()
    if not os.path.exists(cfg["db"]):
        return priced_rows(measurements, minutes, None, save=False)
    c = sqlite3.connect(Path(cfg["db"]).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        has_counters = c.execute("select 1 from sqlite_master where name='counter_state' and type='table'").fetchone()
        return priced_rows(measurements, minutes, c if has_counters else None, save=False)
    finally:
        c.close()


def collect_durations(cfg, api, save=True, log=print, tenant_filter=None, end=None):
    """Record completed time windows once per metric, with independent retry cursors."""
    metrics = [m for m in cfg.get("metrics", []) if m["kind"] == "duration" and m.get("enabled", True)]
    if not metrics:
        return []
    # A small lag keeps events from the current second out of both Docker and the ledger.
    end = int(time.time()) - 2 if end is None else end
    if save:
        if tenant_filter:
            raise ValueError("duration collection must record all tenants")
        with closing(connect(cfg["db"])) as c, c:
            c.executemany("insert or ignore into duration_cursor values (?, ?)", [(m["name"], end) for m in metrics])
    cursors = {}
    if os.path.exists(cfg["db"]):
        path = Path(cfg["db"]).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(path, uri=True, timeout=10)) as c:
            if c.execute("select 1 from sqlite_master where name='duration_cursor'").fetchone():
                cursors = dict(c.execute("select metric, until_epoch from duration_cursor"))
    collected = []
    for m in metrics:
        start = cursors.get(m["name"], end - cfg.get("duration_interval_seconds", 15))
        while start < end:
            # Assign each interval to its UTC day, including runs that cross a billing month.
            stop = min(end, (start // 86400 + 1) * 86400)
            try:
                values = measure(m, None, api, cfg, log=log, tenant_filter=tenant_filter, window=(start, stop))
                seconds = defaultdict(float)
                for tenant, resource, value in values:
                    if not math.isfinite(value) or value < 0:
                        raise ValueError("duration source returned invalid seconds")
                    if value and (not tenant_filter or tenant == tenant_filter):
                        seconds[tenant, resource] += value
            except Exception as e:
                log(f"{iso(utcnow())} duration metric {m['name']}: {e}")
                break
            rows = priced_rows([(m, 0, [(t, r, v) for (t, r), v in seconds.items()])], 0, None, save=False)
            if save:
                with closing(connect(cfg["db"])) as c, c:
                    # Compare the cursor again after the network request so concurrent collectors cannot double charge.
                    advanced = c.execute("update duration_cursor set until_epoch=? where metric=? and until_epoch=?",
                                         (stop, m["name"], start))
                    if not advanced.rowcount:
                        break
                    ts = iso(datetime.fromtimestamp(stop - 1, timezone.utc))
                    rid = c.execute("insert into round (ts, minutes) values (?, ?)", (ts, (start - stop) / 60)).lastrowid
                    c.executemany("insert into sample values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                  [(rid, *row) for row in rows])
            collected.extend(rows)
            start = stop
    return collected


# ------------------------------------------------------------------------------------ reporting
def report(cfg, since=None, until=None, tenant=None):
    """totals per metric and VM, per day, and the current rate, for [since, until)"""
    until = parse_time(until) or (utcnow() + timedelta(seconds=1))   # rounds are stamped to the second
    since = parse_time(since) or (until - timedelta(days=30))
    out = dict(currency=CURRENCY, since=iso(since), until=iso(until), lines=[], metrics=[], days=[], total_cost=0.0,
               rate_per_hour=0.0, last_sample_at=None)
    if not os.path.exists(cfg["db"]):
        return out
    q = ("select r.ts, s.metric, s.label, s.unit, s.kind, s.tenant, s.vm, s.quantity, s.cost "
         "from sample s join round r on r.id = s.round_id where r.ts >= ? and r.ts < ?")
    args = [iso(since), iso(until)]
    if tenant:
        q += " and s.tenant = ?"
        args.append(tenant)
    lines, metrics, days = {}, {}, defaultdict(float)
    with closing(sqlite3.connect(Path(cfg["db"]).resolve().as_uri() + "?mode=ro", uri=True, timeout=10)) as c:
        c.execute("begin")
        tables = c.execute("select count(*) from sqlite_master where type='table' and name in ('round','sample')")
        if tables.fetchone()[0] != 2:
            return out
        for ts, metric, label, unit, kind, t, vm, qty, cost in c.execute(q, args):
            k = (metric, t, vm)
            ln = lines.setdefault(k, dict(metric=metric, label=label, unit=unit, tenant=t, vm=vm, quantity=0.0, cost=0.0))
            ln["quantity"] += qty
            ln["cost"] += cost
            mt = metrics.setdefault(metric, dict(metric=metric, label=label, unit=unit, quantity=0.0, cost=0.0))
            mt["quantity"] += qty
            mt["cost"] += cost
            days[ts[:10]] += cost
        # The rate is taken from the same database snapshot as the period totals.
        last = c.execute("select id, minutes, ts from round where ts >= ? and ts < ? order by ts desc, id desc limit 1",
                         args[:2]).fetchone()
        if last:
            out["last_sample_at"] = last[2]
        gauge_round = c.execute("select id, minutes from round where ts >= ? and ts < ? and minutes > 0 "
                                "order by ts desc, id desc limit 1", args[:2]).fetchone()
        if gauge_round:
            q2 = "select coalesce(sum(cost), 0) from sample where round_id = ? and kind = 'gauge'"
            lifecycle = [m["name"] for m in cfg.get("metrics", []) if m["kind"] == "duration"]
            if lifecycle:
                q2 += " and metric not in (" + ",".join("?" for _ in lifecycle) + ")"
            a2 = [gauge_round[0], *lifecycle]
            if tenant:
                q2 += " and tenant = ?"
                a2.append(tenant)
            out["rate_per_hour"] = c.execute(q2, a2).fetchone()[0] / (gauge_round[1] / 60)
        if c.execute("select 1 from sqlite_master where name='duration_cursor'").fetchone():
            for metric, end in c.execute("select metric, until_epoch from duration_cursor"):
                ts = iso(datetime.fromtimestamp(end - 1, timezone.utc))
                if not args[0] <= ts < args[1]:
                    continue
                sql = ("select coalesce(sum(s.cost * -60 / r.minutes), 0) from sample s "
                       "join round r on r.id = s.round_id where r.minutes < 0 and r.ts = ? and s.metric = ?")
                values = [ts, metric]
                if tenant:
                    sql += " and s.tenant = ?"
                    values.append(tenant)
                out["rate_per_hour"] += c.execute(sql, values).fetchone()[0]
        out["rate_per_hour"] = round(out["rate_per_hour"], 6)
    r4 = lambda d: {**d, "quantity": round(d["quantity"], 4), "cost": round(d["cost"], 4)}
    out["lines"] = [dict(r4(v), unit_price=round(v["cost"] / v["quantity"], 6) if v["quantity"] else None)
                    for _, v in sorted(lines.items())]
    out["metrics"] = [r4(v) for _, v in sorted(metrics.items())]
    out["days"] = [dict(date=k, cost=round(v, 4)) for k, v in sorted(days.items())]
    out["total_cost"] = round(sum(v["cost"] for v in lines.values()), 4)
    return out


def show_recorded_month(cfg, api, tenant):
    now = utcnow()
    since = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    extra = report(cfg, since=since, tenant=tenant)
    params = {"since": iso(since)}
    if tenant:
        params["tenant"] = tenant
    print(f"\nRecorded month to date ({since:%Y-%m} UTC, {tenant or 'all tenants'})")
    try:
        compute = api.get("/provider/usage?" + urllib.parse.urlencode(params))["total_cost"]
    except (urllib.error.URLError, OSError) as e:
        compute = None
        print(f"VM compute subtotal unavailable ({getattr(e, 'reason', e)})")
    if compute is not None:
        print(f"VM compute                       {compute:.2f} {CURRENCY}")
    print(f"Additional metrics               {extra['total_cost']:.2f} {CURRENCY}")
    if compute is not None:
        print(f"Dashboard total (recorded)       {compute + extra['total_cost']:.2f} {CURRENCY}")
    print(f"Additional usage database        {cfg['db']}")
    if extra["last_sample_at"] is None:
        print("No additional samples saved this month. Start vdc_meter.py without --check to collect them.")
    else:
        last = extra["last_sample_at"]
        print(f"Last saved additional sample     {last}")
        if now - parse_time(last) > timedelta(minutes=2 * cfg["interval_minutes"]):
            print("Additional samples are overdue. Check the meter process.")
        for metric in extra["metrics"]:
            print(f"  {metric['metric']}: {metric['quantity']:.4f} {metric['unit']} / {metric['cost']:.4f} {CURRENCY}")


# ------------------------------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description="extra billing metrics for vdc-cluster, through the cloud API")
    ap.add_argument("-c", "--config", default=os.environ.get("VDC_METER_CONFIG", os.path.join(HERE, "metrics.json")))
    ap.add_argument("--once", action="store_true", help="one round, then exit")
    ap.add_argument("--check", action="store_true", help="one round without saving; print what it would charge")
    ap.add_argument("--report", action="store_true", help="print the totals from the database")
    ap.add_argument("--since"), ap.add_argument("--until")
    ap.add_argument("--tenant", help="show only this tenant in --check or --report")
    ap.add_argument("--user", default=os.environ.get("VDC_METER_USER"))
    ap.add_argument("--password-file", help="a file holding the password (instead of VDC_METER_PASSWORD)")
    a = ap.parse_args()
    cfg = load_config(a.config)
    if a.report:
        print(json.dumps(report(cfg, a.since, a.until, a.tenant), indent=2))
        return
    pw = os.environ.get("VDC_METER_PASSWORD")
    if a.password_file:
        with open(a.password_file) as f:
            pw = f.read().strip()
    if a.user and not pw and sys.stdin.isatty():
        pw = getpass.getpass(f"Provider password for {a.user}: ")
    api = Api(cfg["api"], a.user, pw)
    if a.check or a.once:
        try:
            api.login()
        except (urllib.error.URLError, OSError) as e:
            raise SystemExit(f"vdc-meter: the API at {cfg['api']} does not answer ({getattr(e, 'reason', e)})")
    if a.check:
        rows = sample_once(cfg, api, save=False, tenant_filter=a.tenant)
        durations = collect_durations(cfg, api, save=False, tenant_filter=a.tenant)
        print("Preview of additional metrics for one sampling interval. No sample is saved.")
        cost_header = f"COST ({CURRENCY})"
        print(f"{'METRIC':14} {'TENANT':14} {'RESOURCE':12} {'VALUE':>10} {'QUANTITY':>12} {'UNIT':14} {cost_header:>12}")
        for name, _, unit, _, t, vm, value, q, _, cost in rows:
            print(f"{name:14} {t:14} {vm:12} {value:10.3f} {q:12.6f} {unit:14} {cost:12.6f}")
        print(f"one round of {cfg['interval_minutes']} min: {sum(r[-1] for r in rows):.6f} {CURRENCY}")
        if any(m["kind"] == "duration" and m.get("enabled", True) for m in cfg["metrics"]):
            print("\nLifecycle usage since the last saved cursor (VALUE is weighted seconds):")
            for name, _, unit, _, t, vm, value, q, cost in durations:
                print(f"{name:14} {t:14} {vm:12} {value:10.3f} {q:12.6f} {unit:14} {cost:12.6f}")
            if not durations:
                print("No lifecycle usage in the preview window.")
        show_recorded_month(cfg, api, a.tenant)
        return
    names = ", ".join(m["name"] for m in cfg.get("metrics", []) if m.get("enabled", True)) or "none"
    has_durations = any(m["kind"] == "duration" and m.get("enabled", True) for m in cfg.get("metrics", []))
    lifecycle_interval = f"; lifecycle collection every {cfg['duration_interval_seconds']} sec" if has_durations else ""
    print(f"vdc-meter: API {cfg['api']} as {a.user}, sampled metrics every {cfg['interval_minutes']} min"
          f"{lifecycle_interval}; metrics: {names}; database {cfg['db']}", flush=True)
    next_sample = next_duration = time.monotonic()
    while True:
        tick = time.monotonic()
        try:
            if has_durations and tick >= next_duration:
                next_duration = tick + cfg["duration_interval_seconds"]
                rows = collect_durations(cfg, api)
                if rows:
                    print(f"{iso(utcnow())} recorded {len(rows)} lifecycle charge(s), "
                          f"{sum(r[-1] for r in rows):.6f} {CURRENCY}", flush=True)
            if tick >= next_sample:
                next_sample = tick + cfg["interval_minutes"] * 60
                rows = sample_once(cfg, api)
                print(f"{iso(utcnow())} sampled {len(rows)} value(s), {sum(r[-1] for r in rows):.6f} {CURRENCY}", flush=True)
        except (urllib.error.URLError, OSError) as e:
            print(f"{iso(utcnow())} API not reachable: {getattr(e, 'reason', e)}", flush=True)
        if a.once:
            break
        wake = min(next_sample, next_duration) if has_durations else next_sample
        time.sleep(max(0, wake - time.monotonic()))


if __name__ == "__main__":
    main()
