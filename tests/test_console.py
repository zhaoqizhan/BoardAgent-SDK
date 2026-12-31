from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from boardagent.console import Console, Handler, Server, metrics
from boardagent.probe import collect
from boardagent.core import record
from boardagent.reports import save


class ConsoleTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        with patch("boardagent.console.read_cpu", return_value=(100, 10)):
            self.app = Console("dut", self.path)

    def test_metrics(self):
        info = dict(mem_available_kib=1024, mem_total_kib=4096,
                    thermal_millicelsius={"soc-thermal": "34123"})
        value = metrics(info, (100, 10), (200, 90))
        self.assertEqual((value["cpu"], value["mem"], value["temp"]), (20, 75, 34.1))

    def test_history(self):
        for board, source in (("dut", "local"), ("other", "local"), ("dut", "demo")):
            save(record(board, source, "scan", inventory=collect(self.path)), self.path)
        self.assertEqual(len(self.app.listing()), 1)
        with self.assertRaises(ValueError):
            self.app.get("../file")

    def test_actions(self):
        for body in ({"active": 1}, {"active": True, "path": "/"}, {"active": False, "baseline": "../x"}):
            with self.assertRaises(ValueError):
                self.app.examine(body)
        with patch("boardagent.console.health", return_value=record("dut", "local", "scan",
                   inventory=collect(self.path))) as h:
            self.app.examine({"active": False})
            h.assert_called_once_with("dut", self.path, active=False, reference=None)
            with self.assertRaises(RuntimeError):
                self.app.examine({"active": False})

    def test_queue_when_board_is_busy(self):
        self.app.action_lock.acquire()
        try:
            queued = self.app._start(None, None, development={"goal":"queued"}, enqueue=True)
            self.assertTrue(queued["queued"])
            with patch("boardagent.console.read_cpu", return_value=(100, 10)):
                self.assertEqual(self.app.status()["queue"][0]["id"], queued["id"])
            cancelled = self.app.queue({"cancel": queued["id"]})
            self.assertTrue(cancelled["cancelled"])
            with patch("boardagent.console.read_cpu", return_value=(100, 10)):
                self.assertEqual(self.app.status()["queue"], [])
        finally:
            self.app.action_lock.release()

    def test_queue_starts_after_current_job_releases_board(self):
        self.app.action_lock.acquire()
        queued = self.app._start(None, None, development={"goal": "queued"}, enqueue=True)
        self.app.action_lock.release()
        with patch("boardagent.console.threading.Thread") as thread:
            self.app._launch_next()
            thread.assert_called_once()
            self.assertEqual(self.app.job["id"], queued["id"])
            self.assertTrue(self.app.job["running"])
        self.app.action_lock.release()

    def test_web(self):
        with Server(("127.0.0.1", 0), Handler) as web:
            web.tls, web.token, web.app = None, b"test-secret", self.app
            thread = Thread(target=web.serve_forever, daemon=True)
            thread.start()
            try:
                for url, key, code in (("/", "", 200), ("/api/status", "", 401), ("/api/runs", "x", 401),
                                       ("/api/runs", "test-secret", 200), ("/app.js", "", 200)):
                    c = HTTPConnection(*web.server_address, timeout=3)
                    c.request("GET", url, headers={"Authorization": "Bearer " + key})
                    res = c.getresponse()
                    self.assertEqual(res.status, code)
                    self.assertNotIn(web.token, res.read())
                    c.close()
            finally:
                web.shutdown()
                thread.join()
