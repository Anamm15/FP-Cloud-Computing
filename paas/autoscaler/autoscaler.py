#!/usr/bin/env python3
"""Scale one deployed app using request counts from its tenant's PaaS router."""
import argparse
from contextlib import nullcontext
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
from threading import Event
import signal
import sys
import time
from types import SimpleNamespace

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "controller"))
from controller import Api, Error, Paas, router_name
import router

DEFAULT_CONFIG = Path(__file__).with_name("autoscale.json")


def emit(event, **fields):
    print(json.dumps({"time": datetime.now(timezone.utc).isoformat(), "event": event, **fields}), flush=True)


def resize(paas, app, expected, target):
    name = router_name(app)
    with paas.lock(name):
        gateway, items = paas.inventory(app, live=True)
        if not gateway or gateway["state"] != "running":
            raise Error("Router stopped during sampling; retrying from a new baseline")
        active = paas.routed(name, items)
        names = [active[index]["name"] for index in sorted(active)]
        if names != expected:
            raise Error("Deployment changed during sampling; retrying from a new baseline")
        current = paas.current(app)
        _, revision = router.render([active[index] for index in sorted(active)])
        if names != current.names() or paas.loaded(name) != revision:
            raise Error("Deployment is still reconciling; waiting for stable routes")
        retained = [item for index, item in active.items() if index <= target]
        if target < current.replicas and not all(
            item["state"] == "running" and paas.healthy(name, item) for item in retained
        ):
            raise Error("Scale-down paused because a retained replica failed its HTTP check")
        hosts = paas.prepare_hosts(target)
        paas.reconcile(replace(current, replicas=target), hosts, name)
        return {item["host"] for index, item in active.items() if index > target}


def reclaim_hosts(paas, app, retired, report):
    if not retired:
        return
    candidates = [host["name"] for host in paas.hosts()
                  if host["name"] in retired and host["status"] == "ready"
                  and not host["containers"] and not host["stacks"]]
    if not candidates:
        return
    config = paas.api.call("GET", "/config")
    if config.get("automatic_scale_down"):
        return
    if not config.get("verified_scale_down"):
        raise Error("The CaaS add-on must support verified host scale-down")
    for host in candidates:
        try:
            # Same verified CaaS operation as provider/scale-down/scale-down.sh.
            paas.api.job("DELETE", f"/hosts/{host}?verify_empty=true", missing=True)
            report("host-removal-complete", app=app, host=host, container_hosts=len(paas.hosts()))
        except (Error, requests.RequestException) as exc:
            report("host-removal-failed", app=app, host=host, error=str(exc))


@dataclass(frozen=True)
class Policy:
    min_replicas: int
    max_replicas: int
    up_rps: float
    down_rps: float
    interval: float
    up_windows: int
    down_windows: int
    cooldown: float

    @classmethod
    def from_file(cls, path):
        return cls(**json.loads(Path(path).read_text()))

    def __post_init__(self):
        for key in ("min_replicas", "max_replicas", "up_windows", "down_windows"):
            if type(getattr(self, key)) is not int:
                raise ValueError(f"{key} must be an integer")
        for key in ("up_rps", "down_rps", "interval", "cooldown"):
            if type(getattr(self, key)) not in (int, float):
                raise ValueError(f"{key} must be a number")
        if not 1 <= self.min_replicas <= self.max_replicas <= 99:
            raise ValueError("replica limits must satisfy 1 <= min <= max <= 99")
        if not 0 < self.down_rps < self.up_rps < math.inf:
            raise ValueError("request thresholds must satisfy 0 < down-rps < up-rps")
        if not 1 <= self.interval <= 3600 or not 0 <= self.cooldown <= 86400:
            raise ValueError("interval must be 1–3600 seconds and cooldown must be 0–86400 seconds")
        if not 1 <= min(self.up_windows, self.down_windows) <= max(self.up_windows, self.down_windows) <= 3600:
            raise ValueError("window counts must be 1–3600")


class Autoscaler:
    def __init__(self, settings):
        self.settings = settings
        self.resume_at = 0
        self.reset()

    def reset(self):
        self.previous = None
        self.streak = 0

    def step(self, paas, *, report=None, mutation=nullcontext):
        report = report or emit
        settings = self.settings
        app = settings.app
        gateway, items = paas.inventory(app)
        if not gateway or gateway["status"] != "running":
            raise Error(f"{app} has no running router")
        active = paas.routed(gateway["name"], items)
        if not active:
            raise Error(f"{app} has no routed replicas")
        names = [active[index]["name"] for index in sorted(active)]
        code, output = paas.api.exec(gateway["name"], router.REQUESTS)
        now = time.monotonic()
        if code:
            raise Error("Cannot read the private router request counter")
        epoch, total = router.request_counter(output)
        identity = (epoch, gateway.get("created"), names)
        previous = self.previous
        self.previous = (identity, total, now)
        replicas = len(names)
        host_count = len(paas.hosts())
        if not previous or identity != previous[0] or total < previous[1] or now <= previous[2]:
            self.streak = 0
            report("baseline", app=app, replicas=replicas, container_hosts=host_count)
            return

        # The counter includes the single private scrape in this interval.
        rps = max(0, total - previous[1] - 1) / (now - previous[2])
        target = replicas
        if now < self.resume_at:
            self.streak = 0
        elif replicas < settings.min_replicas:
            target += 1
        elif replicas > settings.max_replicas:
            target -= 1
        elif rps > settings.up_rps and replicas < settings.max_replicas:
            self.streak = max(0, self.streak) + 1
            if self.streak >= settings.up_windows:
                target += 1
        elif rps < settings.down_rps and replicas > settings.min_replicas:
            self.streak = min(0, self.streak) - 1
            if -self.streak >= settings.down_windows:
                target -= 1
        else:
            self.streak = 0
        report("sample", app=app, rps=round(rps, 3), replicas=replicas, target=target, container_hosts=host_count)
        if target != replicas:
            with mutation():
                try:
                    retired = resize(paas, app, names, target)
                    report("scaled", app=app, replicas=target, container_hosts=len(paas.hosts()))
                    reclaim_hosts(paas, app, retired, report)
                finally:
                    self.reset()
                    self.resume_at = time.monotonic() + settings.cooldown


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = parser.parse_args(argv)
    try:
        router_name(args.app)
        policy = Policy.from_file(args.config)
    except (Error, OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    return SimpleNamespace(app=args.app, **asdict(policy))


def main():
    args = arguments()
    if not all(os.environ.get(key) for key in ("VDC_API", "VDC_PORTAL", "VDC_USER", "VDC_PASS")):
        raise SystemExit("Set VDC_API, VDC_PORTAL, VDC_USER and VDC_PASS before starting the autoscaler")
    if os.environ.get("PAAS_TENANT_TOKEN"):
        raise SystemExit("Use VDC_USER and VDC_PASS so the autoscaler can renew its tenant session")
    stop = Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    scaler = Autoscaler(args)
    paas = None
    renew_at = 0
    while not stop.is_set():
        try:
            if time.monotonic() >= renew_at:
                api = Api()
                who = api.session.get(os.environ["VDC_API"].rstrip("/") + "/auth/me", timeout=10)
                who.raise_for_status()
                identity = who.json()
                if identity.get("role") != "consumer" or not identity.get("tenant"):
                    raise SystemExit("Run the autoscaler with an account for the application's tenant")
                paas = Paas(api)
                renew_at = time.monotonic() + 3600
            scaler.step(paas)
        except (Error, ValueError, requests.RequestException) as exc:
            scaler.reset()
            emit("error", app=args.app, error=str(exc))
        stop.wait(args.interval)


if __name__ == "__main__":
    main()
