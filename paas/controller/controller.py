#!/usr/bin/env python3
"""Provider-side reconciliation for HTTP applications on VDC."""
import argparse
import contextlib
import hashlib
import json
import os
import re
import sys
import time
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import urlsplit

import requests
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "cloud2023" / "iac-lab"))
from vdc_api import Vdc

import router
import storage

APPS_FILE = Path(__file__).resolve().parents[1] / "deploy" / "apps.yml"

ADDON = "/addon/containers"
APP = re.compile(r"[a-z][a-z0-9-]{0,11}")
ENV = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
IMAGE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._/:@-]{0,199}")
OPERATIONS = {"deploy", "scale", "logs", "env", "delete", "list", "storage"}


class Error(Exception):
    pass


class SessionExpired(Error):
    pass


class Api:
    def __init__(self, *, portal=None, token=None):
        cloud = os.environ.get("VDC_API")
        portal = portal or os.environ.get("VDC_PORTAL")
        token = token or os.environ.get("PAAS_TENANT_TOKEN")
        if not portal or not (cloud or token):
            raise Error("set VDC_API, VDC_PORTAL, VDC_USER and VDC_PASS")
        self.session = requests.Session() if token else Vdc(api=cloud).s
        if token:
            self.session.headers["Authorization"] = f"Bearer {token}"
        self.url = portal.rstrip("/") + ADDON
        self.job_timeout = int(os.environ.get("PAAS_JOB_TIMEOUT", "2700"))

    def call(self, method, path="", body=None, missing=False):
        response = self.session.request(method, self.url + path, json=body, timeout=65)
        if missing and response.status_code == 404:
            return None
        if response.status_code == 401:
            raise SessionExpired("CaaS rejected the tenant session")
        if not response.ok:
            # The API may embed a container specification in validation errors.
            raise Error(f"CaaS {method} {path or '/'} returned HTTP {response.status_code}")
        return response.json() if response.content else None

    def job(self, method, path, body=None, missing=False):
        reply = self.call(method, path, body, missing=missing)
        if reply is None:
            return
        job = reply["job"]
        deadline = time.monotonic() + self.job_timeout
        while time.monotonic() < deadline:
            status = self.call("GET", f"/jobs/{job}")["state"]
            if status == "finished":
                return
            if status in ("failed", "unknown"):
                raise Error(f"CaaS job {job} {status}. Inspect the job in the portal.")
            time.sleep(2)
        raise Error(f"CaaS job {job} is still pending. Inspect it before retrying.")

    def exec(self, name, command):
        result = self.call("POST", f"/{name}/exec", {"command": command})
        return result["exit_code"], result["output"].strip()


@dataclass(frozen=True)
class App:
    name: str
    image: str
    replicas: int = 1
    port: int = 80
    env: dict = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.name, str) or not APP.fullmatch(self.name):
            raise Error("app name: 1–12 lowercase letters, digits or hyphens, starting with a letter")
        if not isinstance(self.image, str) or not IMAGE.fullmatch(self.image):
            raise Error("image must be a container image reference")
        if type(self.replicas) is not int or not 1 <= self.replicas <= 99:
            raise Error("replicas must be between 1 and 99")
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise Error("HTTP port must be between 1 and 65535")
        if not isinstance(self.env, dict) or not all(
            isinstance(k, str) and ENV.fullmatch(k)
            and isinstance(v, str) and len(v) <= 4096 and "\0" not in v
            for k, v in self.env.items()
        ):
            raise Error("env requires valid variable names and string values of at most 4096 characters")

    def names(self):
        spec = json.dumps([self.image, self.port, self.env], sort_keys=True)
        revision = hashlib.sha256(spec.encode()).hexdigest()[:9]
        return [f"paas-{self.name}-r{slot:02}-{revision}" for slot in range(1, self.replicas + 1)]


def router_name(app):
    if not isinstance(app, str) or not APP.fullmatch(app):
        raise Error("invalid app name")
    return f"paas-{app}-router"


def storage_name(name):
    if not APP.fullmatch(name):
        raise Error("storage name: 1–12 lowercase letters, digits or hyphens, starting with a letter")
    return f"paasdb-{name}"


def replica_names(app, containers):
    pattern = re.compile(rf"paas-{re.escape(app)}-r[0-9]{{2}}-[a-f0-9]{{9}}")
    return {c["name"]: c for c in containers if pattern.fullmatch(c["name"])}


def slot(name):
    return int(name.rsplit("-", 2)[-2][1:])


def published_url(ports):
    for port in ports:
        campus_port = port.get("campus_port")
        if campus_port:
            connect = port.get("connect") or ""
            if connect and not connect.startswith("<"):
                return f"http://{connect}"
            host = urlsplit(os.environ.get("PAAS_PUBLIC_URL") or os.environ.get("VDC_PORTAL", "")).hostname
            if host:
                return f"http://{host}:{campus_port}"
    return None


def ready_physical_hosts(hosts):
    return {h["name"]: h["physical_host_id"] for h in hosts
            if h["status"] == "ready" and h.get("physical_host_id") is not None}


class Paas:
    def __init__(self, api):
        self.api = api

    def inventory(self, app, live=False):
        items = self.api.call("GET", "?state=true" if live else "")
        name = router_name(app)
        gateway = next((c for c in items if c["name"] == name), None)
        return gateway, replica_names(app, items)

    def hosts(self):
        return sorted(self.api.call("GET", "/hosts?placement=true"), key=lambda host: host["name"])

    def prepare_hosts(self, required):
        config = self.api.call("GET", "/config")
        if not config.get("physical_host_placement"):
            raise Error("The CaaS add-on must support verified physical host placement")
        hosts = self.hosts()
        while len(set(ready_physical_hosts(hosts).values())) < required:
            if any(h["status"] != "ready" for h in hosts):
                blocked = [f"{h['name']}: {h.get('error') or h['status']}"
                           for h in hosts if h["status"] != "ready"]
                raise Error("Container hosts are not ready: " + ", ".join(blocked))
            if len(hosts) >= config["max_hosts"]:
                raise Error(f"Need {required} distinct physical hosts. Check the tenant host limit and legacy placement.")
            self.api.job("POST", "/hosts", {"spread": True})
            hosts = self.hosts()
        return ready_physical_hosts(hosts)

    def storage_info(self, name):
        container = self.api.call("GET", f"/{storage_name(name)}?state=true", missing=True)
        if container and (
            container["image"] != storage.IMAGE or container["expose"] != "internal"
            or [port["port"] for port in container["ports"]] != [5432]
            or not re.fullmatch(r"[a-f0-9]{64}", container["env"].get(storage.PASSWORD_ENV, ""))
        ):
            raise Error(f"{container['name']} conflicts with a managed PostgreSQL container")
        return container

    def create_storage(self, name):
        container = self.storage_info(name)
        if container is None:
            ready = self.prepare_hosts(1)
            hosts = self.hosts()
            host = next((h["name"] for h in hosts if h["name"] in ready and h["free_mb"] >= storage.MEM_MB), None)
            if host is None:
                new_hosts = self.prepare_hosts(len(set(ready.values())) + 1).keys() - ready.keys()
                host = next((h["name"] for h in self.hosts()
                             if h["name"] in new_hosts and h["free_mb"] >= storage.MEM_MB), None)
            if host is None:
                raise Error(f"PostgreSQL needs {storage.MEM_MB} MB free on a ready PaaS container host")
            self.api.job("POST", "", storage.spec(storage_name(name), host))
            container = self.storage_info(name)
        if container["status"] not in ("running", "stopped"):
            raise Error(f"{container['name']} is {container['status']}; inspect its CaaS state")
        if container["state"] != "running":
            self.api.call("POST", f"/{container['name']}/start")
        container_name = container["name"]
        if self.api.exec(container_name, storage.CHECK)[0] != 0:
            self.wait(lambda: self.api.exec(container_name, storage.BOOTSTRAP)[0] == 0,
                      f"PostgreSQL initialization failed for {container_name}; inspect its logs", timeout=90)
            self.wait(lambda: self.api.exec(container_name, storage.CHECK)[0] == 0,
                      f"PostgreSQL login failed for {container_name}")
        return storage.public_info(name, self.storage_info(name))

    def bind_storage(self, name):
        container = self.storage_info(name)
        if not container:
            raise Error(f"Storage {name} does not exist. Run paas storage create {name}")
        if container["state"] != "running" or self.api.exec(container["name"], storage.CHECK)[0] != 0:
            raise Error(f"Storage {name} is unavailable. Check its status with paas storage create {name}")
        return {"PAAS_STORAGE": name, "DATABASE_URL": storage.database_url(container)}

    def loaded(self, name):
        code, output = self.api.exec(name, router.STATUS)
        return output if code == 0 else None

    def config(self, name):
        code, config = self.api.exec(name, ["cat", router.CONFIG])
        if code:
            raise Error(f"cannot read Nginx configuration from {name}")
        return config

    @contextlib.contextmanager
    def lock(self, name, deleting=False):
        owner = uuid.uuid4().hex
        code, _ = self.api.exec(name, [
            "sh", "-ec", 'mkdir "$1"; printf "%s" "$2" >"$1/owner"',
            "paas-lock", router.LOCK, owner,
        ])
        if code:
            raise Error(f"{name} is already being changed. Check for an interrupted operation in the portal.")
        try:
            yield
        finally:
            try:
                if not deleting or self.api.call("GET", f"/{name}", missing=True):
                    code, _ = self.api.exec(name, [
                        "sh", "-ec", 'if [ "$(cat "$1/owner" 2>/dev/null)" = "$2" ]; then '
                        'rm "$1/owner"; rmdir "$1"; fi', "paas-unlock", router.LOCK, owner,
                    ])
                    if code:
                        raise Error("lock cleanup failed")
            except (Error, requests.RequestException):
                print(f"could not release {name} lock", file=sys.stderr)

    def wait(self, action, message, timeout=45):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if action():
                return
            time.sleep(1)
        raise Error(message)

    def create_router(self, app, host):
        self.api.job("POST", "", {
            "name": router_name(app), "image": "nginx:alpine", "host": host,
            "flavor": "ctr-micro", "ports": [80], "expose": "ports",
            "command": router.boot_command(),
        })

    def routes(self, gateway, active):
        config, revision = router.render([active[i] for i in sorted(active)])
        if self.config(gateway) != config or self.loaded(gateway) != revision:
            code, _ = self.api.exec(gateway, ["sh", "-ec", router.INSTALL,
                                             "paas-reload", router.CONFIG, config])
            if code:
                raise Error(f"Nginx rejected the configuration for {gateway}")
            self.wait(lambda: self.loaded(gateway) == revision,
                      f"{gateway} did not activate the new route. Inspect it before retrying.")
        self.wait(lambda: self.api.exec(gateway, router.DRAINED)[0] == 0,
                  f"{gateway} is still draining old connections. Retry before deleting old replicas.")

    def routed(self, gateway, items):
        active = {}
        for name in router.active_names(self.config(gateway)):
            if name in items:
                active[slot(name)] = items[name]
        return active

    def create_replica(self, app, name, host):
        self.api.job("POST", "", {
            "name": name, "image": app.image, "host": host,
            "cpus": 0.25, "mem_mb": 128, "ports": [app.port],
            "expose": "internal", "env": app.env,
        })
        replica = self.api.call("GET", f"/{name}")
        if replica["host"] != host:
            self.remove(name)
            raise Error(f"{name} was not placed on the requested host {host}")
        return replica

    def remove(self, name):
        self.api.job("DELETE", f"/{name}", missing=True)

    def healthy(self, gateway, backend):
        return self.api.exec(gateway, ["wget", "-q", "-T", "2", "-O", "/dev/null",
                                       f"http://{router.endpoint(backend)}/"])[0] == 0

    def plan(self, app):
        hosts = self.hosts()
        ready = ready_physical_hosts(hosts)
        gateway, items = self.inventory(app.name, live=True)
        desired = app.names()
        changes = []
        if len(set(ready.values())) < app.replicas:
            changes.append(f"ensure {app.replicas} distinct ready physical hosts (found {len(set(ready.values()))})")
        running_router = gateway and gateway["state"] == "running"
        if not running_router:
            changes.append(f"ensure router {router_name(app.name)}")
        seen = set()
        for name in desired:
            item = items.get(name)
            host_id = ready.get(item["host"]) if item else None
            if not item or item["state"] != "running" or host_id is None or host_id in seen:
                changes.append(f"ensure replica {name} on a distinct physical host")
            seen.add(host_id)
        if running_router and all(
            name in items and items[name]["address"] and items[name]["ports"][0].get("host_port")
            for name in desired
        ):
            config, revision = router.render([items[name] for name in desired])
            if self.config(gateway["name"]) != config or self.loaded(gateway["name"]) != revision:
                changes.append(f"reconcile routes for {app.name}")
        changes += [f"remove old replica {name}" for name in sorted(items.keys() - set(desired))]
        return changes

    def apply(self, app):
        changes = self.plan(app)
        if not changes:
            return []
        hosts = self.prepare_hosts(app.replicas)
        name = router_name(app.name)
        gateway, _ = self.inventory(app.name, live=True)
        if gateway and gateway["status"] == "error":
            self.remove(name)
            gateway = None
        if not gateway:
            self.create_router(app.name, next(iter(hosts)))
        elif gateway["status"] in ("running", "stopped") and gateway["state"] != "running":
            self.api.call("POST", f"/{name}/start")
        self.wait(lambda: self.loaded(name), f"router {name} did not become ready")
        with self.lock(name):
            self.reconcile(app, hosts, name)
        return changes

    def reconcile(self, app, hosts, name):
        # The caller holds the router lock across updates, draining, and replica deletion.
        _, items = self.inventory(app.name)
        active = self.routed(name, items)
        self.routes(name, active)
        active_names = {item["name"] for item in active.values()}
        for old_name in sorted(items.keys() - active_names):
            self.remove(old_name)
        for index in sorted(active.keys() - set(range(1, app.replicas + 1)), reverse=True):
            retired = active.pop(index)
            self.routes(name, active)
            self.remove(retired["name"])
        occupied = set()
        for index, item in sorted(active.items()):
            host_id = hosts.get(item["host"])
            if host_id is None:
                raise Error("An existing replica has no verified physical host. Redeploy on registered spokes.")
            if host_id not in occupied:
                occupied.add(host_id)
                continue
            # Replace a replica carried over from the old spoke-only placement.
            if not any(self.healthy(name, other) for i, other in active.items() if i != index):
                raise Error("No other active replica passed its HTTP check; placement repair is paused")
            del active[index]
            self.routes(name, active)
            self.remove(item["name"])
        for index, replica in enumerate(app.names(), start=1):
            previous = active.get(index)
            if previous and previous["name"] == replica:
                candidate = self.api.call("GET", f"/{replica}?state=true")
                if candidate["state"] != "running":
                    self.api.call("POST", f"/{replica}/start")
                self.wait(lambda: self.healthy(name, candidate), f"{replica} failed its HTTP check")
                continue
            taken = {hosts[item["host"]] for item in active.values()}
            host = next((h for h, host_id in hosts.items() if host_id not in taken), None)
            if host is None and len(active) == 1:
                hosts = self.prepare_hosts(2)
                host = next(h for h, host_id in hosts.items() if host_id not in taken)
            if host is not None:
                candidate = self.start_replica(app, replica, host, name)
                active[index] = candidate
                self.routes(name, active)
                if previous:
                    self.remove(previous["name"])
                continue
            # The other hosts keep serving while this slot is replaced on its own host.
            if not any(self.healthy(name, item) for i, item in active.items() if i != index):
                raise Error("No other active replica passed its HTTP check; rollout is paused")
            active.pop(index)
            self.routes(name, active)
            self.remove(previous["name"])
            try:
                candidate = self.start_replica(app, replica, previous["host"], name)
            except Error:
                saved = App(app.name, previous["image"], 1, previous["ports"][0]["port"], previous["env"])
                active[index] = self.start_replica(saved, previous["name"], previous["host"], name)
                self.routes(name, active)
                raise
            active[index] = candidate
            self.routes(name, active)

    def start_replica(self, app, replica, host, gateway):
        candidate = self.create_replica(app, replica, host)
        try:
            self.wait(lambda: self.healthy(gateway, candidate),
                      f"{replica} did not serve HTTP on /; previous routes are still active")
        except Error:
            self.remove(replica)
            raise
        return candidate

    def current(self, name):
        gateway, items = self.inventory(name)
        active = self.routed(gateway["name"], items) if gateway else {}
        if not active:
            raise Error(f"{name} has no active deployment")
        item = active[min(active)]
        return App(name, item["image"], len(active), item["ports"][0]["port"], item["env"])

    def delete(self, app):
        gateway, items = self.inventory(app, live=True)
        if gateway is None or gateway["status"] == "error":
            for name in sorted(items):
                self.remove(name)
            if gateway:
                self.remove(gateway["name"])
            return
        name = gateway["name"]
        if gateway["status"] in ("running", "stopped") and gateway["state"] != "running":
            self.api.call("POST", f"/{name}/start")
            self.wait(lambda: self.loaded(name), f"router {name} did not become ready")
        with self.lock(name, deleting=True):
            _, items = self.inventory(app)
            self.routes(name, {})
            for replica in sorted(items):
                self.remove(replica)
            self.remove(name)

    def describe(self, app=None):
        items = self.api.call("GET", "?state=true")
        hosts = {h["name"]: h for h in self.hosts() if h["status"] == "ready"}
        result = []
        for item in items:
            match = re.fullmatch(r"paas-([a-z][a-z0-9-]{0,11})-router", item["name"])
            if not match or (app and app != match[1]):
                continue
            replicas = replica_names(match[1], items)
            active = self.routed(item["name"], replicas) if item["state"] == "running" else {}
            result.append({
                "app": match[1], "url": published_url(item["ports"]),
                "router": item["name"], "replicas": [
                    dict({k: c[k] for k in ("name", "host", "image", "state")},
                         spoke=hosts.get(c["host"], {}).get("spoke"),
                         physical_host_id=hosts.get(c["host"], {}).get("physical_host_id"))
                    for _, c in sorted(active.items())
                ],
            })
        return result


def manifest(path):
    with open(path) as stream:
        data = yaml.safe_load(stream)
    if not isinstance(data, dict) or not isinstance(data.get("apps"), dict):
        raise Error("manifest must contain an apps mapping")
    return [App(name, **spec) for name, spec in data["apps"].items()]


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    deploy = commands.add_parser("deploy")
    deploy.add_argument("app")
    deploy.add_argument("image")
    deploy.add_argument("--port", type=int)
    deploy.add_argument("--replicas", type=int)
    deploy.add_argument("--storage")
    deploy.add_argument("--env-json", type=json.loads, default={})
    storage_commands = commands.add_parser("storage").add_subparsers(dest="storage_command", required=True)
    storage_commands.add_parser("create").add_argument("name")
    scale = commands.add_parser("scale")
    scale.add_argument("app")
    scale.add_argument("replicas", type=int)
    env = commands.add_parser("env")
    env.add_argument("app")
    env.add_argument("assignment", metavar="KEY=VALUE")
    for cmd in ("logs", "delete"):
        commands.add_parser(cmd).add_argument("app")
    commands.add_parser("list").add_argument("app", nargs="?")
    for cmd in ("plan", "apply"):
        commands.add_parser(cmd).add_argument("-f", "--file", default=str(APPS_FILE))
    return parser.parse_args(argv)


def execute(paas, args):
    if args.command in ("plan", "apply"):
        operation = getattr(paas, args.command)
        changes = [change for app in manifest(args.file) for change in operation(app)]
        return {"changed": bool(changes), "actions": changes}
    if args.command == "delete":
        paas.delete(args.app)
        return None
    if args.command == "list":
        return paas.describe(args.app)
    if args.command == "storage":
        return paas.create_storage(args.name)
    gateway, items = paas.inventory(args.app)
    if args.command == "logs":
        if not gateway:
            raise Error(f"application {args.app} does not exist")
        active = paas.routed(gateway["name"], items)
        return "\n".join(
            f"== {name} ==\n{paas.api.call('GET', f'/{name}/logs')['logs']}"
            for name in [gateway["name"], *(c["name"] for _, c in sorted(active.items()))]
        )
    active = gateway and gateway["status"] == "running" and paas.routed(gateway["name"], items)
    if args.command == "deploy":
        current = paas.current(args.app) if active else App(args.app, args.image)
        if not isinstance(args.env_json, dict) or "PAAS_STORAGE" in args.env_json:
            raise Error("deploy environment requires a JSON object without PAAS_STORAGE")
        binding = args.storage if args.storage is not None else current.env.get("PAAS_STORAGE")
        if binding is not None and "DATABASE_URL" in args.env_json:
            raise Error("DATABASE_URL is managed by the storage binding")
        app = replace(
            current, image=args.image, port=current.port if args.port is None else args.port,
            replicas=current.replicas if args.replicas is None else args.replicas,
            env={**current.env, **args.env_json},
        )
        if binding is not None:
            app = replace(app, env={**app.env, **paas.bind_storage(binding)})
    else:
        current = paas.current(args.app)
        if args.command == "scale":
            app = replace(current, replicas=args.replicas)
        else:
            key, separator, value = args.assignment.partition("=")
            if not separator:
                raise Error("use env APP KEY=VALUE")
            if key == "PAAS_STORAGE" or (key == "DATABASE_URL" and "PAAS_STORAGE" in current.env):
                raise Error(f"{key} is managed by the storage binding")
            app = replace(current, env={**current.env, key: value})
    paas.apply(app)
    return paas.describe(app.name)


def run_request():
    source = Path(os.environ["PAAS_REQUEST_FILE"])
    destination = Path(os.environ["PAAS_RESULT_FILE"])
    try:
        argv = json.loads(source.read_text())
        if not isinstance(argv, list) or not argv or argv[0] not in OPERATIONS:
            raise Error("Unsupported operation")
        args = arguments(argv)
        result = {"result": execute(Paas(Api()), args)}
    except SystemExit:
        result = {"error": "Invalid PaaS command arguments"}
    except (Error, OSError, ValueError, TypeError, yaml.YAMLError, requests.RequestException) as exc:
        result = {"error": str(exc)}
    destination.write_text(json.dumps(result))
    return int("error" in result)


def main():
    if sys.argv[1:] == ["request"]:
        return run_request()
    args = arguments()
    try:
        result = execute(Paas(Api()), args)
        if isinstance(result, str):
            print(result)
        elif result is not None:
            print(json.dumps(result, indent=2))
        return 0
    except (Error, OSError, ValueError, TypeError, yaml.YAMLError, requests.RequestException) as exc:
        print(f"paas: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
