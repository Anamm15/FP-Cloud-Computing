"""Regression coverage for placement, reconciliation, and safe router changes."""
import unittest
from copy import deepcopy
from dataclasses import replace

import router
from controller import App, Error, Paas


class FakeCaas:
    def __init__(self):
        self.hosts = []
        self.containers = {}
        self.configs = {}
        self.revisions = {}
        self.mutations = []
        self.unhealthy_image = None
        self.locked = set()

    def call(self, method, path="", body=None, missing=False):
        if method == "GET":
            path = path.partition("?")[0]
            if path == "/config":
                return {"host_selection": True, "spoke_placement": True, "max_hosts": 2}
            if path == "/hosts":
                return deepcopy(self.hosts)
            if path == "":
                return deepcopy(list(self.containers.values()))
            return deepcopy(self.containers.get(path.lstrip("/")))
        raise AssertionError((method, path, body))

    def job(self, method, path, body=None, missing=False):
        self.mutations.append((method, path, body))
        if path == "/hosts":
            assert body == {"spread": True}
            index = len(self.hosts) + 1
            self.hosts.append({"name": f"vm-{index}", "status": "ready", "spoke": f"hv10{index}"})
        elif method == "POST":
            name = body["name"]
            assert len(name) <= 31
            assert body["host"] in {h["name"] for h in self.hosts}
            port = {"port": body["ports"][0], "host_port": 20000 + len(self.mutations)}
            if body["expose"] == "ports":
                self.configs[name], self.revisions[name] = router.render([])
                port.update(connect="campus.example:47000", campus_port=47000)
            else:
                assert not any(c["host"] == body["host"] and c["expose"] == "internal"
                               for c in self.containers.values()), "two replicas ran on one spoke"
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
        if command == router.STATUS:
            return 0, self.revisions[name]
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

    def test_rebuild_spread_and_idempotence(self):
        self.assertTrue(self.paas.plan(self.app))
        self.assertEqual(self.api.mutations, [])
        self.paas.apply(self.app)
        two = replace(self.app, replicas=2)
        self.paas.apply(two)
        view, = self.paas.describe()
        self.assertEqual([r["host"] for r in view["replicas"]], ["vm-1", "vm-2"])
        self.assertEqual([r["spoke"] for r in view["replicas"]], ["hv101", "hv102"])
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

    def test_spoke_capacity_rejects_scale_without_changing_routes(self):
        two = replace(self.app, replicas=2)
        self.paas.apply(two)
        before = list(self.api.mutations)
        with self.assertRaisesRegex(Error, "3 distinct spokes"):
            self.paas.apply(replace(two, replicas=3))
        self.assertEqual(self.api.mutations, before)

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


if __name__ == "__main__":
    unittest.main()
