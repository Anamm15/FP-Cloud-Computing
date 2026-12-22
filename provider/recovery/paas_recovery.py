"""Recover managed PaaS applications from the tenant's CaaS registry.

No application manifest or per-tenant password is required. A lost database is
only released when a matching, verified dump exists on the hub.
"""
import base64
import hashlib
import json
import os
import re
import sys
import time
import uuid
from dataclasses import asdict, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "paas" / "controller"))
from controller import App, Error, Paas, router_name  # noqa: E402
import router  # noqa: E402
import storage  # noqa: E402

REPLICA = re.compile(r"paas-([a-z][a-z0-9-]{0,11})-r([0-9]{2})-([a-f0-9]{9})")
GATEWAY = re.compile(r"paas-([a-z][a-z0-9-]{0,11})-router")
DATABASE = re.compile(r"paasdb-([a-z][a-z0-9-]{0,11})")
CHUNK = 24000  # below the exec output and SSH argument limits
MAX_BACKUP = 8 * 1024 * 1024  # bounded lab backup, not a general-purpose backup service


def app_name(name):
    match = REPLICA.fullmatch(name) or GATEWAY.fullmatch(name)
    return match[1] if match else None


def managed(name):
    return bool(app_name(name) or DATABASE.fullmatch(name))


def plan_apps(items, lost, paas):
    """Use a reachable router's active names, otherwise a single consistent revision.

    Do not guess between revisions during a partially completed rollout.
    Include healthy replicas and apps bound to a lost database, not just victims.
    """
    lost_names = {c['name'] for c in lost}
    lost_dbs = {m[1] for name in lost_names if (m := DATABASE.fullmatch(name))}
    names = {app_name(c['name']) for c in lost}
    names |= {app_name(c['name']) for c in items if (c.get('env') or {}).get('PAAS_STORAGE') in lost_dbs}
    out = []
    for name in sorted(names - {None}):
        replicas = {c['name']: c for c in items if (m := REPLICA.fullmatch(c['name'])) and m[1] == name}
        gateway = next((c for c in items if c['name'] == router_name(name)), None)
        if not gateway or not replicas:
            raise Error(f'{name}: no complete PaaS deployment in registry')
        active = list(replicas)
        if gateway['name'] not in lost_names:
            active = router.active_names(paas.config(gateway['name']))
            if not active or any(n not in replicas for n in active):
                raise Error(f'{name}: router has incomplete active deployment; retry when stable')
        specs = [replicas[n] for n in active]
        first = specs[0]
        app = App(name, first['image'], len(specs), first['ports'][0]['port'], first.get('env') or {})
        if set(app.names()) != set(active) or any(
            (c['image'], c['ports'][0]['port'], c.get('env') or {}) != (app.image, app.port, app.env)
            for c in specs
        ):
            raise Error(f'{name}: ambiguous or incomplete rollout; recovery will not guess a revision')
        out.append(asdict(app))
    return out


class TenantApi:
    """Adapt the recovery session to the controller API (same tenant token)."""
    def __init__(self, clouds, session):
        self.clouds, self.session = clouds, session

    def call(self, method, path='', body=None, missing=False):
        try:
            return self.clouds.caas(self.session, method, path, body, missing=missing)
        except Exception as exc:
            raise Error(f'CaaS {method} {path}: {type(exc).__name__}') from exc

    def job(self, method, path, body=None, missing=False):
        try:
            return self.clouds.caas_job(self.session, method, path, body)
        except Exception as exc:
            raise Error(f'CaaS job {method} {path}: {type(exc).__name__}') from exc

    def exec(self, name, command):
        result = self.call('POST', f'/{name}/exec', {'command': command})
        return result['exit_code'], result['output'].strip()


class RecoveryPaas(Paas):
    def __init__(self, clouds, session):
        super().__init__(TenantApi(clouds, session))
        self.clouds = clouds

    def hosts(self):
        # CaaS 'ready' is a registration/setup status, not the spoke heartbeat.
        ready = {n['name'] for n in self.clouds.nodes() if n['status'] == 'Ready'}
        placements = {v['name']: v.get('node') for v in self.clouds.vms()}
        return [h for h in super().hosts() if placements.get(h['name']) in ready]

    def recover_app(self, app):
        original = set(app.names())
        if binding := app.env.get('PAAS_STORAGE'):
            app = replace(app, env={**app.env, **self.bind_storage(binding)})
        hosts = self.prepare_hosts(app.replicas)
        name = router_name(app.name)
        gateway, _ = self.inventory(app.name, live=True)
        if gateway and gateway['host'] not in hosts:
            raise Error(f'{name}: router is on an unavailable host')
        if gateway and gateway['status'] == 'error':
            self.remove(name)
            gateway = None
        if not gateway:
            self.create_router(app.name, next(iter(hosts)))
        elif gateway['state'] != 'running':
            self.api.call('POST', f'/{name}/start')
        self.wait(lambda: self.loaded(name), f'{name}: router not ready')
        with self.lock(name):
            _, items = self.inventory(app.name, live=True)
            desired = app.names()
            if set(items) - (original | set(desired)):
                raise Error(f'{name}: deployment changed after incident; refusing to remove unrelated replicas')
            active, occupied = {}, set()
            for index, replica in enumerate(desired, 1):
                item = items.get(replica)
                host_id = hosts.get(item['host']) if item else None
                if (item and host_id is not None and host_id not in occupied
                        and item['state'] == 'running' and self.healthy(name, item)):
                    active[index] = item
                    occupied.add(host_id)
            # Remove dead endpoints before deleting anything. Healthy surviving replicas
            # can be adopted even when the original router was lost.
            self.routes(name, active)
            keep = {c['name'] for c in active.values()}
            for old, item in items.items():
                if old not in keep:
                    if item['host'] not in hosts:
                        raise Error(f'{old}: another unavailable host still owns a replica')
                    self.remove(old)
            for index, replica in enumerate(desired, 1):
                if index in active:
                    continue
                host = next((h for h, host_id in hosts.items() if host_id not in occupied), None)
                if host is None:
                    raise Error(f'{name}: no distinct healthy host for replica {index}')
                active[index] = self.start_replica(app, replica, host, name)
                occupied.add(hosts[host])
                self.routes(name, active)
            self.routes(name, active)
            if not all(self.healthy(name, c) for c in active.values()):
                raise Error(f'{name}: replica health verification failed')
        gateway, _ = self.inventory(app.name, live=True)
        return gateway


def fingerprint(container):
    # Do not restore a previous database with the same name after user recreation.
    env = container.get('env') or {}
    return hashlib.sha256(json.dumps([container['image'], env], sort_keys=True).encode()).hexdigest()


def backup_path(state, tenant, name):
    key = hashlib.sha256(f'{tenant}\0{name}'.encode()).hexdigest()
    return state / 'backups' / f'{key}.json'


def load_backup(state, tenant, container):
    try:
        data = json.loads(backup_path(state, tenant, container['name']).read_text())
        raw = base64.b64decode(data['archive'], validate=True)
        if (not isinstance(data.get('created'), (int, float)) or
                data['fingerprint'] != fingerprint(container) or not raw.startswith(b'PGDMP')
                or hashlib.sha256(raw).hexdigest() != data['sha256'] or len(raw) > MAX_BACKUP):
            return None
        return data
    except (OSError, ValueError, KeyError, TypeError):
        return None


def private_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(f'.{path.name}.{uuid.uuid4().hex}.tmp')
    try:
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as f:
            json.dump(data, f)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def checked(api, name, command):
    code, output = api.exec(name, command)
    if code:
        raise Error(f'{name}: database backup/restore command failed')
    return output


def backup(api, state, tenant, container):
    name = container['name']
    path = f'/tmp/paas-recovery-{uuid.uuid4().hex}'
    try:
        size = int(checked(api, name, ['sh', '-ec',
            'umask 077; PGPASSWORD="$POSTGRES_PASSWORD" pg_dump -U postgres -d app -Fc -f "$1"; pg_restore -l "$1" >/dev/null; wc -c < "$1"',
            'backup', path]))
        if not 0 < size <= MAX_BACKUP:
            raise Error(f'{name}: backup exceeds supported {MAX_BACKUP} bytes')
        chunks = []
        for offset in range(0, size, CHUNK):
            encoded = checked(api, name, ['sh', '-ec', 'dd if="$1" bs="$2" skip="$3" count=1 2>/dev/null | base64',
                   'read', path, str(CHUNK), str(offset // CHUNK)])
            chunks.append(base64.b64decode(''.join(encoded.split()), validate=True))
        raw = b''.join(chunks)
        if len(raw) != size or not raw.startswith(b'PGDMP'):
            raise Error(f'{name}: incomplete database dump')
        digest = hashlib.sha256(raw).hexdigest()
        if checked(api, name, ['sh', '-ec', 'sha256sum "$1" | cut -d " " -f 1', 'hash', path]) != digest:
            raise Error(f'{name}: dump checksum mismatch')
        private_json(backup_path(state, tenant, name), dict(fingerprint=fingerprint(container),
                     created=time.time(), sha256=digest, archive=base64.b64encode(raw).decode()))
    finally:
        try:
            api.exec(name, ['rm', '-f', path])
        except Exception:
            pass


def restore(paas, container, data):
    name = container['name']
    api = paas.api
    # Initialize the app role with the saved password, not a new credential.
    paas.create_storage(DATABASE.fullmatch(name)[1])
    path = f'/tmp/paas-recovery-{uuid.uuid4().hex}'
    raw = base64.b64decode(data['archive'], validate=True)
    try:
        checked(api, name, ['sh', '-ec', 'umask 077; : > "$1"', 'init', path])
        for offset in range(0, len(raw), CHUNK):
            encoded = base64.b64encode(raw[offset:offset + CHUNK]).decode()
            checked(api, name, ['sh', '-ec', 'printf %s "$2" | base64 -d >> "$1"', 'write', path, encoded])
        if checked(api, name, ['sh', '-ec', 'sha256sum "$1" | cut -d " " -f 1', 'hash', path]) != data['sha256']:
            raise Error(f'{name}: restore checksum mismatch')
        checked(api, name, ['sh', '-ec', 'PGPASSWORD="$POSTGRES_PASSWORD" pg_restore -U postgres -d app --clean --if-exists --exit-on-error --single-transaction "$1"', 'restore', path])
        checked(api, name, storage.CHECK)
    finally:
        try:
            api.exec(name, ['rm', '-f', path])
        except Exception:
            pass
