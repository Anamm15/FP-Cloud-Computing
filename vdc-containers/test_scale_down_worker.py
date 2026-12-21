"""Socket-free tests for CaaS worker setup and automatic deletion."""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import vdc_containers as vc


class WorkerTest(unittest.TestCase):
    def test_defaults_without_provider_credentials_and_preserve_overrides(self):
        with tempfile.TemporaryDirectory() as directory:
            attrs = {name: value for name, value in vars(vc.Conf).items() if not name.startswith("_")}
            try:
                with patch.dict(os.environ, {}, clear=True), patch.object(vc, "ensure_key"), \
                     patch.object(vc, "db"), patch.object(vc, "ThreadingHTTPServer"), \
                     patch.object(vc.threading, "Thread") as thread:
                    vc.main(["--state", directory])
                    self.assertEqual((vc.Conf.idle_seconds, vc.Conf.scale_down_interval), (30, 30))
                    self.assertTrue(vc.Conf.auto_scale_down)
                    path = Path(directory) / ".scale-down-worker.key"
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                    key = path.read_text()
                    self.assertEqual(len(key.strip()), 64)
                    self.assertEqual(thread.call_args.kwargs["target"], vc.watch_idle_hosts)
                    self.assertEqual(len(thread.call_args.kwargs["args"]), 1)
                    # Environment and then CLI take precedence over class defaults.
                    os.environ.update(VDC_CONTAINERS_IDLE_SECONDS="45", VDC_CONTAINERS_SCALE_DOWN_INTERVAL="50")
                    vc.main(["--state", directory, "--idle-seconds", "12"])
                    self.assertEqual((vc.Conf.idle_seconds, vc.Conf.scale_down_interval), (12, 50))
                    self.assertEqual(path.read_text(), key)
                    thread.reset_mock()
                    vc.main(["--state", directory, "--idle-seconds", "0"])
                    self.assertFalse(vc.Conf.auto_scale_down)
                    thread.assert_not_called()
            finally:
                for name, value in attrs.items():
                    setattr(vc.Conf, name, value)

    def test_key_is_private_stable_and_not_a_provider_token(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(vc.Conf, "state", directory), \
                patch.object(vc.Conf, "scale_down_key_file", None), patch.object(vc.Conf, "api", "http://127.0.0.1:36100"):
            vc.ensure_scale_down_key()
            before = vc.read_scale_down_key()
            vc.ensure_scale_down_key()
            self.assertEqual(vc.read_scale_down_key(), before)
            request = MagicMock()
            vc.ScaleDownKit().authorize(request)
            request.add_unredirected_header.assert_called_once_with(vc.SCALE_DOWN_HEADER, before)
            request.add_header.assert_not_called()
            Path(vc.scale_down_key_path()).chmod(0o644)
            with self.assertRaises(OSError):
                vc.ScaleDownKit()

    def test_automatic_job_only_uses_scoped_verified_endpoint(self):
        host = dict(name="ctr-tenant-1", tenant="tenant", ip="10.0.0.2", flavor="medium",
                    root="", status="ready")
        worker = MagicMock()
        worker.call.return_value = {"job": "vm-delete-test"}
        actor = dict(username=vc.SCALE_DOWN_ACTOR, role="service")
        with patch.object(vc, "ssh", return_value="") as ssh, patch.object(vc, "x") as update, \
                patch.object(vc, "forget_host_key"):
            vc.job_delete_host(MagicMock(), worker, actor, host, automatic=True)
            self.assertIn("docker volume ls", ssh.call_args.args[1])
            worker.call.assert_called_once_with("POST", "/internal/caas/hosts/ctr-tenant-1/scale-down",
                                                {"tenant": "tenant", "ip": "10.0.0.2", "flavor": "medium"})
            worker.wait_job.assert_called_once()
            self.assertEqual(worker.wait_job.call_args.kwargs["side"], "/internal/caas")
            update.assert_called_once_with("DELETE FROM hosts WHERE name=?", ("ctr-tenant-1",))
        worker.reset_mock()
        with patch.object(vc, "ssh", return_value="a-volume"), patch.object(vc, "x"):
            with self.assertRaisesRegex(vc.Fail, "still has Docker containers or volumes"):
                vc.job_delete_host(MagicMock(), worker, actor, host, verify_empty=True, automatic=True)
            worker.call.assert_not_called()

    def test_scanner_honors_idle_30_seconds_and_excludes_occupied_hosts(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.executescript(vc.SCHEMA)
        conn.executemany("INSERT INTO hosts (name,tenant,status) VALUES (?,?,?)",
                         [("ctr-a-1","a","ready"),("ctr-b-1","b","ready")])
        conn.execute("INSERT INTO containers (tenant,name,host,status) VALUES (?,?,?,?)",
                     ("b","kept","ctr-b-1","stopped"))
        conn.commit()
        with patch.object(vc, "_db", conn), patch.object(vc, "ScaleDownKit"), \
             patch.object(vc, "start_host_deletion") as remove, patch.object(vc.Conf, "idle_seconds", 30):
            for now in (100, 129):
                with patch.object(vc.time,"time",return_value=now):
                    vc.scale_down_once()
                remove.assert_not_called()
            with patch.object(vc.time,"time",return_value=130):
                vc.scale_down_once()
            remove.assert_called_once()
            actor, host = remove.call_args.args[1:]
            self.assertEqual(actor["username"], vc.SCALE_DOWN_ACTOR)
            self.assertEqual(host["name"], "ctr-a-1")
            self.assertTrue(remove.call_args.kwargs["verify_empty"])
            self.assertIsNone(vc.one_host("ctr-b-1")["empty_since"])
        conn.close()


    def test_scanner_does_not_reserve_hosts_when_service_api_unavailable(self):
        candidate = {"name": "ctr-tenant-1", "tenant": "tenant"}
        client = MagicMock()
        client.call.side_effect = vc.Fail(503, "worker unavailable")
        with patch.object(vc, "x"), patch.object(vc, "q", return_value=[candidate]), \
                patch.object(vc, "ScaleDownKit", return_value=client), patch.object(vc, "start_host_deletion") as remove:
            with self.assertRaises(vc.Fail):
                vc.scale_down_once()
            remove.assert_not_called()
            client.call.assert_called_once_with("GET", "/internal/caas/health")


if __name__ == "__main__":
    unittest.main()
