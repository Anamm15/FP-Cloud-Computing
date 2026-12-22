"""Regression coverage for placement, reconciliation, and safe router changes."""
import sys
import unittest
from copy import deepcopy
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

PAAS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PAAS / "autoscaler"), str(PAAS / "controller")]
import autoscaler
import router
import storage
from controller import App, Error, Paas, arguments, execute


class FakeCaas:
    def __init__(self):
        self.hosts = []
        self.containers = {}
        self.configs = {}
        self.revisions = {}
        self.mutations = []
        self.unhealthy_image = None
        self.locked = set()
        self.router_epoch = "10"
        self.request_count = 0
        self.automatic_scale_down = False

    def call(self, method, path="", body=None, missing=False):
        if method == "GET":
            path = path.partition("?")[0]
            if path == "/config":
                return {"host_selection": True, "physical_host_placement": True, "max_hosts": 2,
                        "verified_scale_down": True, "automatic_scale_down": self.automatic_scale_down}
            if path == "/hosts":
                return [dict(h, stacks=[], containers=[c["name"] for c in self.containers.values()
                                                       if c["host"] == h["name"]]) for h in self.hosts]
            if path == "":
                return deepcopy(list(self.containers.values()))
            return deepcopy(self.containers.get(path.lstrip("/")))
        raise AssertionError((method, path, body))

    def job(self, method, path, body=None, missing=False):
        self.mutations.append((method, path, body))
        if path == "/hosts":
            assert body == {"spread": True}
            index = len(self.hosts) + 1
            self.hosts.append({
                "name": f"vm-{index}", "status": "ready", "spoke": f"hv{index}01",
                "physical_host_id": index, "free_mb": 2048,
            })
        elif path.startswith("/hosts/"):
            assert method == "DELETE"
            prefix, query = path.split("?")
            assert query == "verify_empty=true"
            name = prefix.rsplit("/", 1)[1]
            assert not any(c["host"] == name for c in self.containers.values())
            self.hosts = [host for host in self.hosts if host["name"] != name]
        elif method == "POST":
            name = body["name"]
            assert len(name) <= 31
            assert body["host"] in {h["name"] for h in self.hosts}
            port = {"port": body["ports"][0], "host_port": 20000 + len(self.mutations)}
            if body["expose"] == "ports":
                self.configs[name], self.revisions[name] = router.render([])
                port.update(connect="campus.example:47000", campus_port=47000)
            elif not name.startswith("paasdb-"):
                host_ids = {h["name"]: h["physical_host_id"] for h in self.hosts}
                assert not any(host_ids[c["host"]] == host_ids[body["host"]]
                               and c["name"].rsplit("-", 2)[0] == name.rsplit("-", 2)[0]
                               and c["expose"] == "internal" for c in self.containers.values()
                               ), "two replicas ran on one physical host"
            self.containers[name] = {
                **body, "ports": [port], "status": "running", "state": "running",
                "address": "127.0.0.1", "env": body.get("env", {}),
            }
        else:
            name = path.lstrip("/")
            # A replica may only be removed after the router stops pointing to it.
            assert all(name not in router.active_names(config) for config in self.configs.values())
            self.containers.pop(name, None)
            self.configs.pop(name, None)

    def exec(self, name, command):
        if name.startswith("paasdb-"):
            assert command == storage.CHECK
            return 0, "1"
        if command == router.STATUS:
            return 0, self.revisions[name]
        if command == router.REQUESTS:
            self.request_count += 1
            return 0, (f"boot\n{self.router_epoch}\nActive connections: 1\n"
                       f"server accepts handled requests\n1 1 {self.request_count}\n"
                       "Reading: 0 Writing: 1 Waiting: 0")
        if command == ["cat", router.CONFIG]:
            return 0, self.configs[name]
        if command[-3] == "paas-lock":
            if name in self.locked:
                return 1, ""
            self.locked.add(name)
        elif command[-3] == "paas-unlock":
            self.locked.remove(name)
        elif command == router.DRAINED:
            pass
        elif command[0] == "wget":
            backend = next(c for c in self.containers.values()
                           if router.endpoint(c) in command[-1])
            return int(backend["image"] == self.unhealthy_image), ""
        elif command[2] == router.INSTALL:
            config = command[-1]
            replicas = [self.containers[c] for c in router.active_names(config)]
            self.configs[name], self.revisions[name] = router.render(replicas)
            self.mutations.append(("reload", name, [c["image"] for c in replicas]))
        else:
            raise AssertionError(command)
        return 0, ""


class Phase6Test(unittest.TestCase):
    def setUp(self):
        self.api = FakeCaas()
        self.paas = Paas(self.api)
        self.app = App("demo-project", "nginx:alpine")

    def test_storage_is_internal_idempotent_and_bound_at_first_deploy(self):
        argv = arguments(["storage", "create", "notes"])
        info = execute(self.paas, argv)
        count = len(self.api.mutations)
        self.assertEqual(execute(self.paas, argv), info)
        self.assertEqual(len(self.api.mutations), count)
        self.assertEqual(set(info), {"storage", "engine", "container", "host", "state"})
        db = self.api.containers[info["container"]]
        self.assertEqual(db["expose"], "internal")
        self.assertNotIn("campus_port", db["ports"][0])

        deploy = ["deploy", "notes", "example/app:v1", "--port", "8080"]
        result, = execute(self.paas, arguments([
            *deploy, "--storage", "notes", "--env-json", '{"SESSION_SECRET":"test"}',
        ]))
        self.assertEqual(len(self.api.containers), 3)
        replica = self.api.containers[result["replicas"][0]["name"]]
        self.assertEqual(replica["env"]["DATABASE_URL"], storage.database_url(db))
        self.assertEqual(replica["env"]["SESSION_SECRET"], "test")
        execute(self.paas, arguments(deploy))
        self.assertEqual(self.paas.current("notes").env, replica["env"])
        self.paas.delete("notes")
        self.assertEqual(list(self.api.containers), [info["container"]])

    def test_missing_storage_leaves_no_app(self):
        with self.assertRaisesRegex(Error, "Storage missing does not exist"):
            execute(self.paas, arguments(["deploy", "notes", "example/app:v1", "--storage", "missing"]))
        self.assertEqual(self.api.mutations, [])

    def test_rebuild_spread_and_idempotence(self):
        self.assertTrue(self.paas.plan(self.app))
        self.assertEqual(self.api.mutations, [])
        self.paas.apply(self.app)
        two = replace(self.app, replicas=2)
        self.paas.apply(two)
        view, = self.paas.describe()
        self.assertEqual([r["host"] for r in view["replicas"]], ["vm-1", "vm-2"])
        self.assertEqual([r["spoke"] for r in view["replicas"]], ["hv101", "hv201"])
        self.assertEqual([r["physical_host_id"] for r in view["replicas"]], [1, 2])
        self.assertEqual(view["url"], "http://campus.example:47000")
        self.assertTrue(all(self.api.containers[r["name"]]["expose"] == "internal"
                            for r in view["replicas"]))
        before = list(self.api.mutations)
        self.assertEqual(self.paas.plan(two), [])
        self.assertEqual(self.paas.apply(two), [])
        self.assertEqual(self.api.mutations, before)

    def test_rollout_switches_one_at_a_time_and_preserves_url(self):
        two = replace(self.app, replicas=2)
        self.paas.apply(two)
        before = len(self.api.mutations)
        changed = replace(two, image="httpd:alpine", env={"TEXT": "updated"})
        self.paas.apply(changed)
        self.assertEqual([entry[2] for entry in self.api.mutations[before:] if entry[0] == "reload"],
                         [["nginx:alpine"], ["httpd:alpine", "nginx:alpine"],
                          ["httpd:alpine"], ["httpd:alpine", "httpd:alpine"]])
        self.assertEqual(self.paas.current(two.name), changed)
        self.assertEqual(self.paas.describe()[0]["url"], "http://campus.example:47000")
        self.paas.apply(replace(changed, replicas=1))
        self.assertEqual(len(self.paas.describe()[0]["replicas"]), 1)
        self.paas.delete(two.name)
        self.assertEqual(self.paas.describe(), [])
        self.assertEqual(self.api.containers, {})
        self.assertEqual(len(self.api.hosts), 2)

    def test_unhealthy_replacement_leaves_live_routes_and_can_retry(self):
        self.paas.apply(self.app)
        bad = replace(self.app, image="httpd:alpine")
        self.api.unhealthy_image = bad.image

        def check_once(action, message, timeout=45):
            if not action():
                raise Error(message)

        self.paas.wait = check_once
        with self.assertRaisesRegex(Error, "previous routes are still active"):
            self.paas.apply(bad)
        self.assertEqual(self.paas.current(self.app.name), self.app)
        self.assertEqual(self.api.locked, set())
        self.api.unhealthy_image = None
        self.paas.apply(bad)
        self.assertEqual(self.paas.current(self.app.name), bad)
        self.assertEqual(len(self.api.containers), 2)

    def test_physical_host_capacity_rejects_scale_without_changing_routes(self):
        two = replace(self.app, replicas=2)
        self.paas.apply(two)
        before = list(self.api.mutations)
        with self.assertRaisesRegex(Error, "3 distinct physical hosts"):
            self.paas.apply(replace(two, replicas=3))
        self.assertEqual(self.api.mutations, before)

    def test_existing_replicas_on_one_physical_host_are_rebalanced(self):
        two = replace(self.app, replicas=2)
        self.paas.apply(two)
        self.api.hosts[1].update(spoke="hv102", physical_host_id=1)
        self.api.hosts.append(dict(name="vm-3", status="ready", spoke="hv201",
                                   physical_host_id=2, free_mb=2048))

        self.paas.apply(two)

        app, = self.paas.describe()
        self.assertEqual([r["physical_host_id"] for r in app["replicas"]], [1, 2])
        self.assertEqual([r["state"] for r in app["replicas"]], ["running", "running"])
        self.assertEqual(self.paas.plan(two), [])

    def test_full_spread_failed_update_restores_original_slot(self):
        two = replace(self.app, replicas=2)
        self.paas.apply(two)
        self.api.unhealthy_image = "httpd:alpine"

        def check_once(action, message, timeout=45):
            if not action():
                raise Error(message)

        self.paas.wait = check_once
        with self.assertRaisesRegex(Error, "did not serve HTTP"):
            self.paas.apply(replace(two, image="httpd:alpine"))
        app, = self.paas.describe()
        self.assertEqual([r["image"] for r in app["replicas"]], ["nginx:alpine"] * 2)


class AutoscalerTest(unittest.TestCase):
    def setUp(self):
        self.api = FakeCaas()
        self.paas = Paas(self.api)
        self.app = App("demo", "nginx:alpine")
        self.paas.apply(self.app)
        policy = replace(autoscaler.Policy.from_file(autoscaler.DEFAULT_CONFIG), up_rps=20, down_rps=5, cooldown=20)
        self.scaler = autoscaler.Autoscaler(SimpleNamespace(app="demo", **asdict(policy)))
        self.now = 0

    def sample(self, client_requests):
        self.now += 10
        self.api.request_count += client_requests
        with patch("autoscaler.time.monotonic", return_value=self.now), patch("autoscaler.emit"):
            self.scaler.step(self.paas)

    def test_sustained_load_scales_up_and_idle_reclaims_the_empty_host(self):
        self.sample(0)
        self.sample(300)
        self.assertEqual(len(self.api.hosts), 1)
        self.sample(300)
        self.assertEqual(self.paas.current("demo").replicas, 2)
        self.assertEqual(len(self.api.hosts), 2)
        self.sample(0)  # New baseline during cooldown.
        self.sample(0)
        self.sample(0)
        self.assertEqual(self.paas.current("demo").replicas, 2)
        self.sample(0)
        self.assertEqual(self.paas.current("demo").replicas, 1)
        self.assertEqual([host["name"] for host in self.api.hosts], ["vm-1"])
        self.assertIn(("DELETE", "/hosts/vm-2?verify_empty=true", None), self.api.mutations)

    def test_restarted_router_resets_a_high_window_even_when_total_increases(self):
        self.sample(0)
        self.sample(300)
        self.api.router_epoch = "20"
        self.sample(300)
        self.sample(300)
        self.assertEqual(self.paas.current("demo").replicas, 1)
        self.sample(300)
        self.assertEqual(self.paas.current("demo").replicas, 2)

    def test_scale_down_keeps_a_host_that_still_runs_storage(self):
        self.paas.apply(replace(self.app, replicas=2))
        self.api.job("POST", "", storage.spec("paasdb-test", "vm-2"))
        for _ in range(4):
            self.sample(0)
        self.assertEqual(self.paas.current("demo").replicas, 1)
        self.assertEqual(len(self.api.hosts), 2)
        self.assertIn("paasdb-test", self.api.containers)

    def test_scale_down_leaves_empty_host_for_caas_when_automatic_reclaim_is_enabled(self):
        self.api.automatic_scale_down = True
        self.paas.apply(replace(self.app, replicas=2))
        for _ in range(4):
            self.sample(0)
        self.assertEqual(self.paas.current("demo").replicas, 1)
        self.assertEqual(len(self.api.hosts), 2)
        self.assertFalse(any(method == "DELETE" and path.startswith("/hosts/") for method, path, _ in self.api.mutations))

    def test_scale_down_requires_a_healthy_retained_replica(self):
        self.paas.apply(replace(self.app, replicas=2))
        self.api.unhealthy_image = self.app.image
        for _ in range(3):
            self.sample(0)
        with self.assertRaisesRegex(Error, "retained replica failed"):
            self.sample(0)
        self.assertEqual(self.paas.current("demo").replicas, 2)
        self.assertEqual(len(self.api.hosts), 2)


if __name__ == "__main__":
    unittest.main()
