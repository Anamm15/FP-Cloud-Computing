# One story, in order: the provider onboards two tenants, each tenant works in its own
# space, the access rules hold, quotas bite, jobs finish, the auditor sees all of it.
import json

from sqlmodel import Session, create_engine, select

from app import config, db, metering
from tests.conftest import login, run_jobs

H = {}


def test_provider_logs_in(client):
    H["admin"] = login(client, "admin", "admin-pass-123")
    assert client.get("/auth/me", headers=H["admin"]).json()["role"] == "provider"


def test_wrong_password_is_refused_and_audited(client):
    assert client.post("/auth/token", data=dict(username="admin", password="nope")).status_code == 401


def test_onboard_tenant_a_with_given_network(client, hub):
    r = client.post("/provider/tenants", headers=H["admin"], json=dict(
        name="tenant-a", admin_username="alice", admin_password="alice-pass-1", vni=199, subnet="10.199.20.0/24"))
    assert r.status_code == 201, r.text
    assert r.json()["gateway"] == "10.199.20.1"
    assert "hubctl tenant add tenant-a 199 10.199.20.0/24" in hub.calls


def test_onboard_tenant_b_from_the_pool(client, hub):
    r = client.post("/provider/tenants", headers=H["admin"], json=dict(
        name="tenant-b", admin_username="bob", admin_password="bob-pass-12",
        quota=dict(max_vms=1, max_vcpus=1, max_mem_mb=512, max_disk_gb=5)))
    assert r.status_code == 201, r.text
    assert (r.json()["vni"], r.json()["subnet"]) == (100, "10.100.20.0/24")   # first free VNI of the pool


def test_onboarding_refuses_clashes(client):
    r = client.post("/provider/tenants", headers=H["admin"], json=dict(
        name="tenant-c", admin_username="carol", admin_password="carol-pass", vni=199))
    assert r.status_code == 409 and "VNI 199" in r.json()["detail"]
    r = client.post("/provider/tenants", headers=H["admin"], json=dict(
        name="tenant-c", admin_username="carol", admin_password="carol-pass", subnet="10.199.0.0/16"))
    assert r.status_code == 409 and "overlaps" in r.json()["detail"]
    r = client.post("/provider/tenants", headers=H["admin"], json=dict(
        name="Bad;Name", admin_username="carol", admin_password="carol-pass"))
    assert r.status_code == 422                                                  # refused before any hub call


def test_tenant_admins_log_in(client):
    H["alice"] = login(client, "alice", "alice-pass-1")
    H["bob"] = login(client, "bob", "bob-pass-12")
    me = client.get("/tenant/me", headers=H["alice"]).json()
    assert me["name"] == "tenant-a" and me["subnet"] == "10.199.20.0/24"


def test_roles_are_enforced(client):
    assert client.get("/provider/tenants", headers=H["alice"]).status_code == 403
    assert client.get("/audit/events", headers=H["bob"]).status_code == 403
    assert client.get("/tenant/me", headers=H["admin"]).status_code == 403   # provider is not a tenant


def test_recovery_sessions_are_available_on_onboarding_and_scoped_to_the_tenant(client):
    provider = H["admin"]
    path = "/provider/tenants/recovery-demo/recovery-token"
    body = dict(name="recovery-demo", admin_username="recovery-admin", admin_password="recovery-pass-1")
    assert client.post(path, headers=provider).status_code == 404
    assert client.post("/provider/tenants", headers=provider, json=body).status_code == 201
    assert client.post(path, headers=H["alice"]).status_code == 403
    assert client.post(path).status_code == 401
    reply = client.post(path, headers=provider)
    assert reply.status_code == 200
    assert reply.headers["Cache-Control"] == "no-store"
    recovery = {"Authorization": "Bearer " + reply.json()["access_token"]}
    me = client.get("/auth/me", headers=recovery).json()
    assert (me["role"], me["tenant"], me["tenant_admin"]) == ("consumer", "recovery-demo", False)
    assert client.get("/tenant/me", headers=recovery).json()["name"] == "recovery-demo"
    assert client.get("/provider/tenants", headers=recovery).status_code == 403
    assert client.post("/tenant/users", headers=recovery, json=dict(
        username="recovery-member", password="recovery-pass-2")).status_code == 403
    assert client.post("/provider/tenants/tenant-a/recovery-token", headers=recovery).status_code == 403
    assert client.delete("/provider/tenants/recovery-demo", headers=provider).status_code == 204
    assert client.get("/auth/me", headers=recovery).status_code == 401
    assert client.post("/provider/tenants", headers=provider, json=body).status_code == 201
    assert client.get("/auth/me", headers=recovery).status_code == 401
    assert client.delete("/provider/tenants/recovery-demo", headers=provider).status_code == 204
    assert client.get("/tenant/me").status_code == 401


def test_paas_worker_token_is_scoped_without_creating_a_tenant_user(client, tmp_path, monkeypatch):
    worker_key = "paas-test-worker-key-" + "x" * 32
    path = tmp_path / "worker.key"
    path.write_text(worker_key)
    path.chmod(0o600)
    monkeypatch.setattr(config, "PAAS_AUTOSCALE_KEY_FILE", path)
    issuer = "/auth/paas-autoscale/tenant-a/token"
    initial_users = client.get("/tenant/users", headers=H["alice"]).json()
    assert client.post(issuer, headers=H["alice"]).status_code == 401
    key_header = {"X-VDC-PaaS-Worker-Key": worker_key}
    assert client.post("/auth/paas-autoscale/nonexistent/token", headers=key_header).status_code == 404
    response = client.post(issuer, headers=key_header)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    worker = {"Authorization": "Bearer " + response.json()["access_token"]}
    identity = client.get("/auth/me", headers=worker).json()
    assert (identity["username"], identity["tenant"], identity["role"], identity["tenant_admin"]) == (
        "paas-autoscale:tenant-a", "tenant-a", "consumer", False,
    )
    assert client.get("/tenant/me", headers=worker).json()["name"] == "tenant-a"
    assert client.get("/provider/tenants", headers=worker).status_code == 403
    assert client.post("/tenant/users", headers=worker, json=dict(
        username="new-worker", password="pass-not-used")).status_code == 403
    assert client.get("/tenant/users", headers=H["alice"]).json() == initial_users
    path.chmod(0o644)
    assert client.post(issuer, headers=key_header).status_code == 503


def test_alice_creates_a_vm_async(client, hub):
    r = client.post("/tenant/vms", headers=H["alice"], json=dict(name="a1", flavor="small"))
    assert r.status_code == 202, r.text
    H["job_a1"] = r.json()["job"]
    assert client.get("/tenant/vms/a1", headers=H["alice"]).json()["status"] == "creating"
    run_jobs()
    j = client.get(r.json()["status_url"], headers=H["alice"]).json()
    assert j["state"] == "finished", j
    vm = client.get("/tenant/vms/a1", headers=H["alice"]).json()
    assert (vm["status"], vm["ip"], vm["mem_mb"], vm["state"]) == ("active", "10.199.20.10", 512, "running")
    assert vm["node"] is None                                                    # tenants do not see placement
    assert any("hubctl vm add tenant-a a1 --image cirros --mem 512 --cpus 1 --disk 5G" in c for c in hub.calls)


def test_bob_creates_a_vm_in_his_own_subnet(client):
    r = client.post("/tenant/vms", headers=H["bob"], json=dict(name="b1", flavor="small"))
    assert r.status_code == 202
    run_jobs()
    assert client.get("/tenant/vms/b1", headers=H["bob"]).json()["ip"] == "10.100.20.10"


def test_tenants_cannot_see_each_other(client):
    assert [v["name"] for v in client.get("/tenant/vms", headers=H["bob"]).json()] == ["b1"]
    assert client.get("/tenant/vms/a1", headers=H["bob"]).status_code == 404     # exists, but not for bob
    assert client.delete("/tenant/vms/a1", headers=H["bob"]).status_code == 404
    assert client.get(f"/tenant/jobs/{H['job_a1']}", headers=H["bob"]).status_code == 404
    assert all(a["vm"] in (None, "b1") for a in client.get("/tenant/network", headers=H["bob"]).json()["allocations"])


def test_names_are_unique_cluster_wide(client):
    r = client.post("/tenant/vms", headers=H["bob"], json=dict(name="a1", flavor="tiny"))
    assert r.status_code == 409


def test_quota_refuses_and_is_audited(client):
    r = client.post("/tenant/vms", headers=H["bob"], json=dict(name="b2", flavor="tiny"))
    assert r.status_code == 403 and "quota exceeded" in r.json()["detail"]
    r = client.post("/tenant/vms", headers=H["alice"], json=dict(name="a2", flavor="huge"))
    assert r.status_code == 404


def test_provider_raises_bobs_quota(client):
    r = client.put("/provider/tenants/tenant-b/quota", headers=H["admin"],
                   json=dict(max_vms=2, max_vcpus=2, max_mem_mb=1024, max_disk_gb=10))
    assert r.status_code == 200
    assert client.post("/tenant/vms", headers=H["bob"], json=dict(name="b2", flavor="tiny")).status_code == 202
    run_jobs()


def test_tenant_admin_adds_a_member(client):
    r = client.post("/tenant/users", headers=H["alice"], json=dict(username="andi", password="andi-pass-1"))
    assert r.status_code == 201
    H["andi"] = login(client, "andi", "andi-pass-1")
    assert client.post("/tenant/users", headers=H["andi"], json=dict(username="x1", password="x1-pass-12")).status_code == 403
    assert [v["name"] for v in client.get("/tenant/vms", headers=H["andi"]).json()] == ["a1"]


def test_provider_sees_everything_with_placement(client):
    vms = client.get("/provider/vms", headers=H["admin"]).json()
    assert {v["name"]: v["tenant"] for v in vms} == {"a1": "tenant-a", "b1": "tenant-b", "b2": "tenant-b"}
    assert all(v["node"] for v in vms)
    inv = client.get("/provider/inventory", headers=H["admin"]).json()
    assert len(inv["nodes"]) == 3 and len(inv["tenants"]) == 2
    assert client.get("/provider/health", headers=H["admin"]).json()["nodes_ready"] == 3


def test_delete_tenant_refused_while_it_has_vms(client):
    assert client.delete("/provider/tenants/tenant-b", headers=H["admin"]).status_code == 409


def test_metering_and_usage(client, monkeypatch, tmp_path):
    monkeypatch.setattr(metering, "VM_CATALOG", tmp_path / "missing.json")
    assert metering.sample_once(minutes=60) == 3                                 # three running VMs, one hour
    u = client.get("/tenant/usage", headers=H["bob"]).json()
    assert {l["vm"] for l in u["lines"]} == {"b1", "b2"}
    assert u["total_cost"] == 15
    assert len(client.get("/provider/usage", headers=H["admin"]).json()["lines"]) == 3


def test_catalog_meter_rates_all_catalog_vms_in_rupiah(monkeypatch):
    engine = create_engine("sqlite://")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(metering, "engine", engine)
    db.init_db()
    catalog = json.loads(metering.VM_CATALOG.read_text(encoding="utf-8"))
    with Session(engine) as s:
        t = db.Tenant(name="catalog", vni=200, subnet="10.20.200.0/24",
                      max_vms=5, max_vcpus=10, max_mem_mb=10000, max_disk_gb=100)
        s.add(t)
        s.flush()
        for f in catalog:
            s.add(db.Flavor(**{**f, "price_per_hour": 1}))
        for name in [f["name"] for f in catalog] + ["tiny"]:
            s.add(db.Vm(name=name, tenant_id=t.id, owner="tester", flavor=name, status="active"))
        s.commit()
    monkeypatch.setattr(metering.labhub, "hub", lambda _: "")
    monkeypatch.setattr(metering.labhub, "table",
                        lambda _: [{"guest": name, "state": "running"} for name in [f["name"] for f in catalog] + ["tiny"]])
    assert metering.sample_once(minutes=60) == len(catalog)
    with Session(engine) as s:
        r = metering.report(s, tenant="catalog")
    assert {line["flavor"]: (line["minutes"], line["cost"]) for line in r["lines"]} == {
        f["name"]: (60, f["price_per_hour"]) for f in catalog
    }


def test_startup_updates_legacy_flavor_prices(monkeypatch):
    engine = create_engine("sqlite://")
    monkeypatch.setattr(db, "engine", engine)
    db.init_db()
    with Session(engine) as s:
        flavors = {f.name: f for f in s.exec(select(db.Flavor))}
        assert {name: f.price_per_hour for name, f in flavors.items()} == {
            "tiny": 5, "small": 10, "medium": 20,
        }
        flavors["tiny"].price_per_hour = 0.005
        flavors["small"].price_per_hour = 0.01
        flavors["small"].disk_gb = 8
        flavors["medium"].price_per_hour = 35
        s.add(db.Flavor(name="custom", vcpus=1, mem_mb=256, disk_gb=2, price_per_hour=0.005))
        s.add(db.UsageSample(tenant="tenant-a", vm="old-vm", flavor="tiny",
                             vcpus=1, mem_mb=256, minutes=60, cost=0.005))
        s.commit()

    db.init_db()
    db.init_db()
    with Session(engine) as s:
        assert {f.name: f.price_per_hour for f in s.exec(select(db.Flavor))} == {
            "tiny": 5, "small": 0.01, "medium": 35, "custom": 0.005,
        }
        assert s.exec(select(db.UsageSample)).one().cost == 0.005


def test_auditor(client):
    r = client.post("/provider/users", headers=H["admin"], json=dict(username="tari", password="tari-pass-1", role="auditor"))
    assert r.status_code == 201
    H["tari"] = login(client, "tari", "tari-pass-1")
    ev = client.get("/audit/events?result=denied", headers=H["tari"]).json()
    assert {e["action"] for e in ev} >= {"auth.login", "vm.create"}               # bad password, bob over quota
    rep = client.get("/audit/reports/tenant-b", headers=H["tari"]).json()
    assert rep["usage"]["vms"] == 2 and rep["activity"]["vm.create:denied"] == 1
    j = client.get("/audit/journal?node=hv101&tool=ip&lines=5", headers=H["tari"])
    assert j.status_code == 200 and "geneve" in j.text
    assert client.get("/audit/journal?node=hv101;reboot", headers=H["tari"]).status_code == 422
    assert client.post("/provider/tenants", headers=H["tari"], json={}).status_code == 403   # read only
    assert client.get("/carrier/underlay", headers=H["tari"]).status_code == 200


def test_failed_create_shows_error_and_frees_quota(client):
    before = client.get("/tenant/me", headers=H["alice"]).json()["usage"]["vms"]
    r = client.post("/tenant/vms", headers=H["alice"], json=dict(name="boom1", flavor="small"))
    assert r.status_code == 202
    run_jobs()
    j = client.get(r.json()["status_url"], headers=H["alice"]).json()
    assert j["state"] == "failed" and "512 MB" in j["error"]
    vm = client.get("/tenant/vms/boom1", headers=H["alice"]).json()
    assert vm["status"] == "error" and "512 MB" in vm["error"]
    assert client.get("/tenant/me", headers=H["alice"]).json()["usage"]["vms"] == before   # errors do not count
    assert client.delete("/tenant/vms/boom1", headers=H["alice"]).status_code == 202       # clean up the record
    run_jobs()
    assert client.get("/tenant/vms/boom1", headers=H["alice"]).status_code == 404


def test_delete_vm_releases_quota(client):
    assert client.delete("/tenant/vms/b2", headers=H["bob"]).status_code == 202
    run_jobs()
    assert client.get("/tenant/vms/b2", headers=H["bob"]).status_code == 404
    assert client.get("/tenant/me", headers=H["bob"]).json()["usage"]["vms"] == 1


def test_verified_delete_requires_confirmation_before_removing_vm(client, hub, monkeypatch):
    name = "verify-removal"
    created = client.post("/tenant/vms", headers=H["bob"], json={"name": name, "flavor": "tiny"})
    assert created.status_code == 202
    run_jobs()
    assert client.delete(f"/tenant/vms/{name}/verified", headers=H["alice"]).status_code == 404

    monkeypatch.setattr(hub, "fail_verified_delete", True)
    rejected = client.delete(f"/tenant/vms/{name}/verified", headers=H["bob"])
    assert rejected.status_code == 202
    run_jobs()
    failed = client.get(rejected.json()["status_url"], headers=H["bob"]).json()
    assert failed["state"] == "failed" and "node could not confirm" in failed["error"]
    assert name in hub.vms
    assert client.get(f"/tenant/vms/{name}", headers=H["bob"]).json()["status"] == "error"

    monkeypatch.setattr(hub, "fail_verified_delete", False)
    accepted = client.delete(f"/provider/vms/{name}/verified", headers=H["admin"])
    assert accepted.status_code == 202
    run_jobs()
    assert client.get(accepted.json()["status_url"], headers=H["admin"]).json()["state"] == "finished"
    assert f"hubctl vm del-verified {name}" in hub.calls
    assert client.get(f"/tenant/vms/{name}", headers=H["bob"]).status_code == 404
    assert name not in hub.vms
    assert client.get("/tenant/me", headers=H["bob"]).json()["usage"]["vms"] == 1



def test_caas_scale_down_worker_is_scoped_to_reserved_empty_hosts(client, hub, tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing

    tenant = "worker-demo"
    name = ("ctr-" + tenant)[:12].rstrip("-") + "-1"
    assert client.post("/provider/tenants", headers=H["admin"], json=dict(
        name=tenant, admin_username="worker-demo-user", admin_password="worker-demo-pass"
    )).status_code == 201
    consumer = login(client, "worker-demo-user", "worker-demo-pass")
    assert client.post("/tenant/vms", headers=consumer,
                       json=dict(name=name, flavor="tiny")).status_code == 202
    run_jobs()
    vm = client.get(f"/tenant/vms/{name}", headers=consumer).json()
    body = dict(tenant=tenant, ip=vm["ip"], flavor=vm["flavor"])
    key = "ab" * 32
    key_path = tmp_path / ".scale-down-worker.key"
    key_path.write_text(key)
    key_path.chmod(0o600)
    monkeypatch.setattr(config, "CAAS_STATE", tmp_path)
    monkeypatch.setattr(config, "CAAS_SCALE_DOWN_KEY_FILE", key_path)
    db_path = tmp_path / "containers.db"
    with closing(sqlite3.connect(db_path)) as conn:
        conn.executescript("""
            CREATE TABLE hosts (name TEXT PRIMARY KEY, tenant TEXT, ip TEXT, flavor TEXT, status TEXT);
            CREATE TABLE containers (host TEXT, tenant TEXT, status TEXT);
            CREATE TABLE stacks (host TEXT, tenant TEXT, status TEXT);
        """)
        conn.execute("INSERT INTO hosts VALUES (?,?,?,?,?)",
                     (name, tenant, vm["ip"], vm["flavor"], "ready"))
        conn.commit()
        header = {"X-VDC-CaaS-Worker-Key": key}
        path = f"/internal/caas/hosts/{name}/scale-down"
        assert client.post(path, json=body).status_code == 401
        assert client.post(path, json=body, headers=H["admin"]).status_code == 401
        assert client.post(path, json=body, headers={"X-VDC-CaaS-Worker-Key": "wrong"}).status_code == 401
        assert client.get("/internal/caas/health", headers=header).status_code == 200
        assert client.get("/provider/tenants", headers=header).status_code == 401
        assert client.delete(f"/provider/vms/{name}/verified", headers=header).status_code == 401
        # A ready host must not be deleted until the CaaS scanner reserves it.
        assert client.post(path, json=body, headers=header).status_code == 409
        conn.execute("UPDATE hosts SET status='deleting'")
        conn.execute("INSERT INTO containers VALUES (?,?,?)", (name, tenant, "stopped"))
        conn.commit()
        assert client.post(path, json=body, headers=header).status_code == 409
        conn.execute("DELETE FROM containers")
        conn.execute("INSERT INTO stacks VALUES (?,?,?)", (name, tenant, "running"))
        conn.commit()
        assert client.post(path, json=body, headers=header).status_code == 409
        conn.execute("DELETE FROM stacks")
        conn.commit()
        assert client.post(path, json=dict(body, ip="10.0.0.99"), headers=header).status_code == 409
        assert name in hub.vms
        key_path.chmod(0o644)
        assert client.post(path, json=body, headers=header).status_code == 503
        key_path.chmod(0o600)
        accepted = client.post(path, json=body, headers=header)
        assert accepted.status_code == 202, accepted.text
        assert accepted.json()["status_url"].startswith("/internal/caas/jobs/")
        run_jobs()
        assert client.get(accepted.json()["status_url"], headers=header).json()["state"] == "finished"
        assert client.get(accepted.json()["status_url"]).status_code == 401
        assert f"hubctl vm del-verified {name}" in hub.calls
        assert name not in hub.vms
    assert client.delete(f"/provider/tenants/{tenant}", headers=H["admin"]).status_code == 204


def test_tenant_made_with_hubctl_is_invisible_until_imported(client, hub):
    # what happens when someone runs: hubctl tenant add tenant-x 150 10.150.20.0/24; hubctl vm add tenant-x x1
    hub.tenants["tenant-x"] = (150, "10.150.20.0/24")
    hub.vms["x1"] = dict(tenant="tenant-x", node="hv101", image="cirros", ip="10.150.20.10",
                         mem="512", cpus="1", mac="52:54:01:00:00:99", state="running")
    names = [t["name"] for t in client.get("/provider/tenants", headers=H["admin"]).json()]
    assert "tenant-x" not in names                                              # the API never heard of it
    un = client.get("/provider/unmanaged", headers=H["admin"]).json()
    assert [t["name"] for t in un["tenants"]] == ["tenant-x"] and [v["name"] for v in un["vms"]] == ["x1"]
    r = client.post("/provider/tenants", headers=H["admin"], json=dict(
        name="tenant-x", admin_username="xena", admin_password="xena-pass-1"))
    assert r.status_code == 409 and "/provider/import" in r.json()["detail"]
    r = client.post("/provider/import", headers=H["admin"]).json()
    assert r["tenants"] == ["tenant-x"] and r["vms"] == ["x1"]
    t = client.get("/provider/tenants/tenant-x", headers=H["admin"]).json()
    assert (t["vni"], t["subnet"], t["usage"]["vms"], t["usage"]["mem_mb"]) == (150, "10.150.20.0/24", 1, 512)
    assert client.get("/provider/unmanaged", headers=H["admin"]).json()["vms"] == []
    # give it an admin, who then sees the imported VM
    assert client.post("/provider/users", headers=H["admin"], json=dict(
        username="xena", password="xena-pass-1", role="consumer", tenant="tenant-x", tenant_admin=True)).status_code == 201
    hx = login(client, "xena", "xena-pass-1")
    vms = client.get("/tenant/vms", headers=hx).json()
    assert [(v["name"], v["flavor"], v["ip"], v["owner"]) for v in vms] == [("x1", "small", "10.150.20.10", "hubctl")]


def test_openapi_is_organised_by_ccra(client):
    spec = client.get("/openapi.json").json()
    tags = {t["name"] for t in spec["tags"]}
    assert {"Business support", "Provisioning & configuration", "Auditor", "Carrier"} <= tags
    assert "/tenant/vms" in spec["paths"] and "/provider/tenants" in spec["paths"]
