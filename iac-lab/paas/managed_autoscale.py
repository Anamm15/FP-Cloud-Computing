"""Tenant policies and the autoscaling worker owned by the PaaS service."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import tempfile
import threading
import time
from types import SimpleNamespace

import requests

from autoscaler import Autoscaler, Policy
from controller import Api, Error, Paas, SessionExpired, router_name

WORKERS = 4
EVENT_LIMIT = 720
SESSION_SECONDS = 3600


class Busy(Error):
    pass


def write_private_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(value, stream)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


class ManagedAutoscaling:
    def __init__(self, server, accounts_path, state_path, policy):
        self.server = server
        self.policy = policy
        self.accounts = {}
        if accounts_path:
            accounts_path = Path(accounts_path)
            for tenant, account in json.loads(accounts_path.read_text()).items():
                self.accounts[tenant] = (account["username"], accounts_path.parent / account["password_file"])
        self.state_path = Path(state_path)
        self.generated_path = self.state_path.with_suffix(".accounts.json")
        self.generated = json.loads(self.generated_path.read_text()) if self.generated_path.exists() else {}
        self.apps = {}
        self.disabled = set()
        self.sessions = {}
        self.inflight = set()
        self.stop = threading.Event()
        self.pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="paas-autoscale")
        if self.state_path.exists():
            for tenant, apps in json.loads(self.state_path.read_text()).items():
                for app, enabled in apps.items():
                    router_name(app)
                    # Older state stored a policy object for each enabled app.
                    if enabled is True or isinstance(enabled, dict):
                        self.apps[tenant, app] = self.entry(app)
                    elif enabled is False:
                        self.disabled.add((tenant, app))
                    else:
                        raise ValueError(f"Invalid autoscaling state for {tenant}/{app}")
        self.scheduler = threading.Thread(target=self.run, name="paas-autoscale")
        self.scheduler.start()

    def entry(self, app):
        return SimpleNamespace(scaler=Autoscaler(SimpleNamespace(app=app, **asdict(self.policy))),
                               events=deque(maxlen=EVENT_LIMIT), due=time.monotonic())

    def close(self):
        self.stop.set()
        self.scheduler.join()
        self.pool.shutdown()
        for _, paas in self.sessions.values():
            paas.api.session.close()

    def save(self, apps, disabled):
        state = {}
        for tenant, app in apps:
            state.setdefault(tenant, {})[app] = True
        for tenant, app in disabled:
            state.setdefault(tenant, {})[app] = False
        write_private_json(self.state_path, state)

    def save_account(self, tenant, account):
        # The caller holds the server lock when updating the shared credential file.
        generated = {**self.generated, tenant: account}
        write_private_json(self.generated_path, generated)
        self.generated = generated

    def ensure_account(self, tenant, token, tenant_admin):
        with self.server.lock:
            account = self.generated.get(tenant)
            if tenant in self.accounts or (account and account["ready"]):
                return
            if not tenant_admin:
                raise Error(f"A tenant admin must deploy or enable an app once to prepare autoscaling for {tenant}")
            if account is None:
                # Save credentials before asking Cloud to create the account so a
                # timeout or process restart can retry with the same credentials.
                account = {"username": "paas-autoscale-" + secrets.token_hex(6),
                           "password": secrets.token_hex(32), "ready": False}
                self.save_account(tenant, account)
        credentials = {key: account[key] for key in ("username", "password")}
        response = requests.post(self.server.settings.api + "/tenant/users",
                                 json=credentials, headers={"Authorization": f"Bearer {token}"},
                                 timeout=10, allow_redirects=False)
        if response.status_code == 409:
            # The previous request may have created the account before timing out.
            self.connect(tenant, **credentials).api.session.close()
        elif response.status_code == 401:
            raise SessionExpired("Log in again before enabling autoscaling")
        elif response.status_code == 403:
            raise Error(f"A tenant admin must deploy or enable an app once to prepare autoscaling for {tenant}")
        elif response.status_code != 201:
            raise Error("Cloud API could not create the tenant autoscaler account")
        with self.server.lock:
            self.save_account(tenant, {**account, "ready": True})

    def update(self, tenant, app, enabled):
        with self.server.lock:
            key = tenant, app
            entries = self.apps.copy()
            disabled = self.disabled.copy()
            if enabled is True:
                if key in entries:
                    return
                entries[key] = self.entry(app)
                disabled.discard(key)
            else:
                entries.pop(key, None)
                if enabled is False:
                    disabled.add(key)
                else:
                    disabled.discard(key)
                if entries == self.apps and disabled == self.disabled:
                    return
            self.save(entries, disabled)
            self.apps = entries
            self.disabled = disabled

    def enable_on_deploy(self, tenant, app):
        with self.server.lock:
            if (tenant, app) in self.disabled:
                return False
            self.update(tenant, app, True)
            return True

    def view(self, tenant, app, history=False):
        with self.server.lock:
            entry = self.apps.get((tenant, app))
            if history:
                return list(entry.events) if entry else []
            return {"app": app, "enabled": entry is not None,
                    "policy": asdict(self.policy) if entry else None,
                    "last_event": entry.events[-1] if entry and entry.events else None}

    def paas(self, tenant):
        session = self.sessions.get(tenant)
        if session and session[0] > time.monotonic():
            return session[1]
        if tenant in self.accounts:
            username, password_file = self.accounts[tenant]
            try:
                password = password_file.read_text().strip()
            except OSError:
                raise Error("Could not read the autoscaler account password file") from None
        else:
            account = self.generated.get(tenant)
            if not account or not account["ready"]:
                raise Error(f"Autoscaling for {tenant} is waiting for a tenant admin to deploy or enable an app")
            username, password = account["username"], account["password"]
        paas = self.connect(tenant, username, password)
        if session:
            session[1].api.session.close()
        self.sessions[tenant] = (time.monotonic() + SESSION_SECONDS, paas)
        return paas

    def connect(self, tenant, username, password):
        settings = self.server.settings
        try:
            response = requests.post(settings.api + "/auth/token",
                                     data={"username": username, "password": password},
                                     timeout=10, allow_redirects=False)
            response.raise_for_status()
            token = response.json()["access_token"]
            api = Api(portal=settings.caas, token=token)
            try:
                response = api.session.get(settings.api + "/auth/me", timeout=10, allow_redirects=False)
                response.raise_for_status()
                identity = response.json()
                if (identity.get("role"), identity.get("tenant"), identity.get("username")) != (
                    "consumer", tenant, username
                ):
                    raise Error("Autoscaler account must be a consumer of this tenant")
            except Exception:
                api.session.close()
                raise
        except (OSError, ValueError, KeyError, requests.RequestException):
            raise Error("Could not authenticate the tenant autoscaler account") from None
        return Paas(api)

    def run(self):
        while not self.stop.is_set():
            with self.server.lock:
                now = time.monotonic()
                for key, entry in sorted(self.apps.items(), key=lambda item: item[1].due):
                    tenant, _ = key
                    if len(self.inflight) >= WORKERS or entry.due > now:
                        break
                    if tenant in self.inflight or self.server.tenant_busy(tenant):
                        continue
                    self.inflight.add(tenant)
                    self.pool.submit(self.sample, key, entry)
            self.stop.wait(0.5)

    def sample(self, key, entry):
        tenant, app = key

        def report(event, **fields):
            with self.server.lock:
                if self.apps.get(key) is entry:
                    entry.events.append({"time": datetime.now(timezone.utc).isoformat(), "event": event, **fields})

        @contextmanager
        def mutation():
            with self.server.tenant_mutation(tenant):
                with self.server.lock:
                    if self.apps.get(key) is not entry or self.stop.is_set():
                        raise Busy("Autoscaling policy changed during sampling")
                yield

        try:
            entry.scaler.step(self.paas(tenant), report=report, mutation=mutation)
        except Busy:
            entry.scaler.reset()
        except (Error, ValueError, requests.RequestException) as exc:
            if isinstance(exc, SessionExpired):
                session = self.sessions.pop(tenant, None)
                if session:
                    session[1].api.session.close()
            entry.scaler.reset()
            report("error", app=app, error=str(exc))
        finally:
            with self.server.lock:
                entry.due = time.monotonic() + self.policy.interval
                self.inflight.remove(tenant)
