"""Tests for deploy/release.sh with a fake `paas` CLI and a fake `curl`.

    python3 -m unittest discover -s deploy -p 'test_*.py'      (from saas/)

The fakes keep the PaaS state in a JSON file: apps with their URL, image and replicas, and the
storages. An image listed in FAKE_BROKEN answers HTTP 500 on every path, like a release whose
/health fails. A path listed in FAKE_MISSING answers 404 (the rollback drill).
"""
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
RELEASE = HERE / "release.sh"

FAKE_PAAS = r'''#!/usr/bin/env python3
import json, os, sys
path = os.environ["FAKE_STATE"]
state = json.load(open(path))
log = open(os.environ["FAKE_LOG"], "a")
log.write(" ".join(sys.argv[1:]) + "\n")
args = sys.argv[1:]
def save():
    json.dump(state, open(path, "w"))
if args[0] == "login":
    sys.stdin.read(); sys.exit(0)
if args[0] == "list":
    out = []
    for name, a in state["apps"].items():
        if len(args) > 1 and args[1] != name:
            continue
        out.append({"app": name, "url": a["url"], "router": f"paas-{name}-router",
                    "replicas": [{"name": f"paas-{name}-{i}", "image": a["image"], "state": "running",
                                  "physical_host_id": i + 1, "spoke": f"hv10{i + 1}"} for i in range(a["replicas"])]})
    print(json.dumps(out)); sys.exit(0)
if args[0] == "storage":
    state["storages"].append(args[2]); save(); sys.exit(0)
if args[0] == "deploy":
    name, image = args[1], args[2]
    opts = dict(zip(args[3::2], args[4::2]))
    a = state["apps"].setdefault(name, {"url": f"http://lab:{47000 + len(state['apps'])}", "image": None,
                                        "replicas": 1, "storage": None, "env": None})
    if "--storage" in opts:
        a["storage"] = opts["--storage"]
    if "--env-file" in opts:
        a["env"] = json.load(open(opts["--env-file"]))
    if "--replicas" in opts:
        a["replicas"] = int(opts["--replicas"])
    a["image"] = image
    save(); sys.exit(0)
sys.exit(f"fake paas: unknown {args}")
'''

FAKE_CURL = r'''#!/usr/bin/env python3
import json, os, sys
url = sys.argv[-1]
state = json.load(open(os.environ["FAKE_STATE"]))
app = next((a for a in state["apps"].values() if url.startswith(a["url"] + "/")), None)
path = url.split("/", 3)[3]
code = "000"
if app:
    code = "200"
    if app["image"] in os.environ.get("FAKE_BROKEN", "").split():
        code = "500"
    elif path in os.environ.get("FAKE_MISSING", "").split():
        code = "404"
open(os.environ["FAKE_LOG"], "a").write(f"GET {url} {code}\n")
sys.stdout.write(code)
'''


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        bin_ = self.tmp / "bin"
        bin_.mkdir()
        for name, body in (("paas", FAKE_PAAS), ("curl", FAKE_CURL)):
            f = bin_ / name
            f.write_text(body)
            f.chmod(f.stat().st_mode | stat.S_IEXEC)
        self.state = self.tmp / "state.json"
        self.state.write_text(json.dumps({"apps": {}, "storages": []}))
        self.log = self.tmp / "log"
        self.log.write_text("")
        self.env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", FAKE_STATE=str(self.state),
                        FAKE_LOG=str(self.log), PAAS_CLI_DOWNLOAD="false", VDC_PORTAL="http://portal:8080",
                        VDC_USER="ci", VDC_PASS="x", SESSION_SECRET="s" * 64, METRICS_TOKEN="m" * 64,
                        SMOKE_TRIES="2", SMOKE_WAIT="0", RUNNER_TEMP=str(self.tmp),
                        GITHUB_STEP_SUMMARY=str(self.tmp / "summary.md"))
        self.env.pop("FAKE_BROKEN", None)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def release(self, app, image, **env):
        return subprocess.run(["bash", str(RELEASE), app, image], env=dict(self.env, **env),
                              capture_output=True, text=True)

    def apps(self):
        return json.loads(self.state.read_text())["apps"]

    def deploys(self):
        return [line for line in self.log.read_text().splitlines() if line.startswith("deploy")]

    IMG = "ghcr.io/team/fp/saas:"

    def test_first_release_bootstraps_storage_and_secrets(self):
        r = self.release("saas", self.IMG + "aaa")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        a = self.apps()["saas"]
        self.assertEqual((a["image"], a["replicas"], a["storage"]), (self.IMG + "aaa", 2, "notes"))
        self.assertEqual(a["env"]["SESSION_SECRET"], "s" * 64)
        self.assertIn("notes", json.loads(self.state.read_text())["storages"])
        self.assertIn("/health 200", self.log.read_text())
        self.assertIn("/login 200", self.log.read_text())
        self.assertIn("first release", (self.tmp / "summary.md").read_text())

    def test_staging_uses_its_own_storage(self):
        r = self.release("saas-staging", self.IMG + "aaa")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.apps()["saas-staging"]["storage"], self.apps()["saas-staging"]["replicas"]),
                         ("notes-stage", 1))

    def test_first_release_needs_secrets(self):
        r = self.release("saas", self.IMG + "aaa", SESSION_SECRET="short")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("SESSION_SECRET", r.stderr)
        self.assertEqual(self.deploys(), [])

    def test_rolling_update_keeps_replicas_url_and_env(self):
        self.release("saas", self.IMG + "aaa")
        url = self.apps()["saas"]["url"]
        r = self.release("saas", self.IMG + "bbb")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        a = self.apps()["saas"]
        self.assertEqual((a["image"], a["replicas"], a["url"]), (self.IMG + "bbb", 2, url))
        last = self.deploys()[-1]
        self.assertNotIn("--env-file", last)            # env and storage stay as they are
        self.assertIn("--replicas 2", last)

    def test_same_image_changes_nothing(self):
        self.release("saas", self.IMG + "aaa")
        n = len(self.deploys())
        r = self.release("saas", self.IMG + "aaa")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.deploys()), n)
        self.assertIn("nothing to do", r.stdout)

    def test_failed_production_release_rolls_back(self):
        self.release("saas", self.IMG + "aaa")
        r = self.release("saas", self.IMG + "bad", FAKE_BROKEN=self.IMG + "bad")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.apps()["saas"]["image"], self.IMG + "aaa")
        self.assertIn("restored to aaa", r.stderr)
        self.assertIn("rolling back to aaa", (self.tmp / "summary.md").read_text())

    def test_rollback_drill_with_extra_production_path(self):
        self.release("saas", self.IMG + "aaa")
        r = self.release("saas", self.IMG + "bbb", PRODUCTION_EXTRA_SMOKE_PATH="/rollback-drill",
                         FAKE_MISSING="rollback-drill")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.apps()["saas"]["image"], self.IMG + "aaa")
        self.assertIn("restored to aaa", r.stderr)

    def test_failed_staging_release_does_not_roll_back(self):
        self.release("saas-staging", self.IMG + "aaa")
        r = self.release("saas-staging", self.IMG + "bad", FAKE_BROKEN=self.IMG + "bad")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.apps()["saas-staging"]["image"], self.IMG + "bad")
        self.assertIn("Release of saas-staging failed", r.stderr)

    def test_bad_image_reference_is_refused(self):
        r = self.release("saas", "saas:latest")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("IMAGE must be", r.stderr)


if __name__ == "__main__":
    unittest.main()
