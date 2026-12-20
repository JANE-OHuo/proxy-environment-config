"""Offline regression tests. No production settings, network or browser."""
import json
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "monitor/src"))
from agent import config
from agent.obs.sampler import Sampler, fmt_bps
from agent.obs.store import Store, MonitorReader
from agent.obs.rules import judge


class MonitorTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch("agent.obs.store._ensure_dirs"))
        self.enterContext(patch.object(config, "load_state", return_value={"baseline_ip": "192.0.2.1"}))
        self.db = Store(self.root / "test.db")
        self.reader = MonitorReader(self.db.path)
        self.addCleanup(self.db._conn().close)
        self.addCleanup(self.reader._conn().close)
        self.settings = config.Settings(expect={"countries": ["US"]})
        self.events = []
        self.sp = Sampler(self.settings, lambda: None, self.db, on_event=lambda *e: self.events.append(e))
        self.intl = dict(client_ok=1, mode="rule", tun=1, tun_count=1, node="A")
        self.ext = dict(ts=time.time(), cc="US", ip="192.0.2.1", dns_ip="192.0.2.2",
                        dns_cc="US", probe_ok=1, web_ok=1)
        self.sp.intl.collect = Mock(side_effect=lambda **kw: dict(self.intl))
        self.sp.ext.collect = Mock(side_effect=lambda: dict(self.ext, ts=time.time()))

    def tick(self, force=True):
        return self.sp.tick(force_ext=force)["verdict"]["code"]

    def test_missing_stale_and_tun(self):
        self.assertEqual(self.tick(False), "waiting")
        self.sp._ext_last = dict(self.ext, ts=time.time()-300)
        self.assertEqual(self.tick(False), "stale")
        self.intl.update(tun=None)
        self.assertEqual(self.tick(), "unknown")
        self.intl.update(tun=0)
        self.assertEqual(self.tick(), "off")
        self.intl.update(tun=1, tun_count=0)
        self.assertEqual(self.tick(), "R06")

    def test_switch_and_baseline(self):
        self.assertEqual(self.tick(), "ok")
        self.intl.update(node="B")
        self.assertEqual(self.tick(False), "switch")
        self.assertEqual(self.tick(), "ok")
        self.ext.update(ip="192.0.2.9")
        self.assertEqual(self.tick(), "R07")
        self.intl.update(node="C")
        self.assertEqual(self.tick(False), "switch")
        self.sp._switch_until = 0
        self.assertEqual(self.tick(False), "R07")

    def test_threshold_recovery_and_repeated_ticks(self):
        self.sp.ext.collect.side_effect = TimeoutError
        self.assertEqual(self.tick(), "retry")
        self.assertEqual(self.tick(False), "retry")
        self.assertEqual(self.tick(), "retry")
        self.assertEqual(self.tick(), "R05")
        self.sp.ext.collect.side_effect = lambda: dict(self.ext,ts=time.time())
        self.assertEqual(self.tick(), "recovering")
        self.assertEqual(self.tick(False), "recovering")
        self.assertEqual(self.tick(), "ok")
        self.assertEqual(self.events[-1][1], "recovered")

    def test_live_refresh_and_stale_heartbeat(self):
        self.assertEqual(self.reader.snapshot()["verdict"]["code"], "offline")
        snap = self.sp.tick(force_ext=True)
        self.db.publish(snap)
        self.assertEqual(self.reader.snapshot()["verdict"]["code"], "ok")
        self.assertTrue(self.reader.request_external())
        self.assertTrue(self.reader.request_external())
        self.tick(False)
        self.assertTrue(self.sp._ext_now.is_set())
        self.assertFalse(self.db.consume_refresh())
        self.db.publish(dict(snap, ts=time.time()-16))
        self.assertFalse(self.reader.request_external())
        self.assertEqual(fmt_bps(1000000), "1.0 MB/s")

    def test_storage_failure(self):
        with patch.object(self.db, "add_internal", side_effect=OSError):
            self.assertEqual(self.tick(), "storage")
        self.assertEqual(self.tick(), "ok")

    def test_upgrade_rollback(self):
        module = runpy.run_path(str(HERE/"install-desktop.py"))
        state, agent = self.root / "state", self.root / "agent"
        state.mkdir()
        (state / "chrome-bridge.py").write_text("# old")
        conf = agent / "config/models.toml"
        conf.parent.mkdir(parents=True)
        conf.write_text("# user")
        folder = module["install"](agent, state)
        self.assertIsNone(module["install"](agent, state))
        self.assertTrue((agent / "na-monitor.pyw").exists())
        module["rollback"](folder, agent, state)
        self.assertFalse((agent / "na-monitor.pyw").exists())
        self.assertEqual((state / "chrome-bridge.py").read_text(), "# old")
        self.assertEqual(conf.read_text(), "# user")

    def test_chrome_proof(self):
        module = runpy.run_path(str(HERE/"chrome-policy.py"))
        check = module["verify_trace"]
        log = self.root/"log"
        result = subprocess.CompletedProcess([], 1, b"", b"")
        log.write_text('{"proxy":"127.0.0.1:17897"}')
        with self.assertRaises(ValueError):
            check(result,log,17897)
        result.returncode = 0
        result.stdout = b"ip=192.0.2.1\n"
        response = {"constants":{"logEventTypes":{"HTTP_STREAM_JOB_CONTROLLER":1,
                     "HTTP_STREAM_JOB_CONTROLLER_PROXY_SERVER_RESOLVED":2}},
                    "events":[{"type":1,"source":{"id":5},"params":{"url":module["TRACE_URL"]}},
                              {"type":2,"source":{"id":6},"params":{"proxy_chain":"[127.0.0.1:17897]"}}]}
        log.write_text(json.dumps(response))
        with self.assertRaises(ValueError):
            check(result,log,17897)
        response["events"][1]["source"]["id"] = 5
        log.write_text(json.dumps(response))
        check(result,log,17897)


if __name__ == "__main__":
    unittest.main()
