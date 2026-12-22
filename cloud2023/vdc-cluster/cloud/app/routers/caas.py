"""Narrow, internal Cloud API for CaaS automatic scale-down.

The worker is authenticated by a private local service key. It never gains a
provider bearer token or permission to create/delete arbitrary VMs.
"""
import hmac
import os
import re
import sqlite3
import stat
from contextlib import closing
from types import SimpleNamespace

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlmodel import Session

from .. import config, tasks
from ..db import Job, Tenant, Vm, get_session
from ..infra import labhub
from ..schemas import Accepted, JobOut
from ..services import audit, enqueue, hub_call, job_view

ACTOR = "caas-scale-down"
PREFIX = "/internal/caas"


def worker_auth(worker_key: str = Header("", alias="X-VDC-CaaS-Worker-Key")):
    if not worker_key:
        raise HTTPException(401, "CaaS worker authentication required")
    try:
        with config.CAAS_SCALE_DOWN_KEY_FILE.open("rb") as f:
            mode = os.fstat(f.fileno()).st_mode
            if not stat.S_ISREG(mode) or mode & 0o077:
                raise OSError("worker key must be private")
            expected = f.read(256).strip()
        if not re.fullmatch(rb"[0-9a-f]{64}", expected):
            raise OSError("invalid worker key")
    except OSError:
        raise HTTPException(503, "CaaS worker identity is unavailable") from None
    if not hmac.compare_digest(worker_key.encode("utf-8"), expected):
        raise HTTPException(401, "invalid CaaS worker identity")


router = APIRouter(prefix=PREFIX, dependencies=[Depends(worker_auth)],
                   include_in_schema=False)


class HostIdentity(BaseModel):
    tenant: str
    ip: str
    flavor: str


def confirm_caas_reservation(name: str, body: HostIdentity):
    """Read the add-on registry, not a caller's assertion that a VM is empty."""
    try:
        uri = (config.CAAS_STATE / "containers.db").resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as conn:
            conn.execute("BEGIN")
            host = conn.execute(
                "SELECT tenant, ip, flavor, status FROM hosts WHERE name=?", (name,)
            ).fetchone()
            if host != (body.tenant, body.ip, body.flavor, "deleting"):
                raise HTTPException(409, "Cloud API VM does not match a reserved CaaS host")
            # Check every registered container/stack, not merely running ones.
            for table in ("containers", "stacks"):
                if conn.execute(
                    f"SELECT 1 FROM {table} WHERE host=? OR "
                    "(tenant=? AND host IS NULL AND status='creating') LIMIT 1",
                    (name, body.tenant),
                ).fetchone():
                    raise HTTPException(409, "CaaS host is no longer empty")
    except sqlite3.Error:
        raise HTTPException(503, "CaaS host registry is unavailable") from None


@router.get("/health")
def health():
    return {"status": "ok", "service": ACTOR}


@router.post("/hosts/{name}/scale-down", status_code=202, response_model=Accepted)
def scale_down(name: str, body: HostIdentity, s: Session = Depends(get_session)):
    # The CaaS reservation protects against placement onto the host while this
    # job runs. The worker additionally checks Docker containers AND volumes
    # before requesting the job. Only the verified VM deletion path is used.
    expected_prefix = ("ctr-" + body.tenant)[:12].rstrip("-") + "-"
    if not name.startswith(expected_prefix) or not re.fullmatch(r"[1-9][0-9]?", name[len(expected_prefix):]):
        raise HTTPException(409, "Cloud API VM does not match the CaaS host naming convention")
    confirm_caas_reservation(name, body)
    vm = s.get(Vm, name)
    tenant = s.get(Tenant, vm.tenant_id) if vm else None
    if (vm is None or tenant is None or vm.status != "active" or
            tenant.name != body.tenant or vm.flavor != body.flavor or not body.ip):
        raise HTTPException(409, "Cloud API VM does not match the ready CaaS host")
    hub_vm = next((v for v in hub_call(labhub.hub_read, "vms") if v["name"] == name), None)
    if not hub_vm or hub_vm.get("tenant") != body.tenant or hub_vm.get("ip") != body.ip:
        raise HTTPException(409, "Cloud API VM does not match the ready CaaS host")

    caller = SimpleNamespace(username=ACTOR, role="service")
    vm.status = "deleting"
    s.add(vm)
    s.commit()
    try:
        job = enqueue(s, caller, "vm.delete", name, tasks.delete_vm,
                      tenant_id=vm.tenant_id, name=name, verified=True)
    except HTTPException:
        vm.status = "active"
        s.add(vm)
        s.commit()
        raise
    audit(s, caller, "vm.delete", name, "accepted", f"verified CaaS scale-down job {job.id}",
          tenant=body.tenant)
    return Accepted(job=job.id, status_url=f"{PREFIX}/jobs/{job.id}")


@router.get("/jobs/{job_id}", response_model=JobOut)
def status(job_id: str, s: Session = Depends(get_session)):
    job = s.get(Job, job_id)
    if job is None or job.username != ACTOR or job.kind != "vm.delete":
        raise HTTPException(404, "no CaaS scale-down job")
    return job_view(s, job)
