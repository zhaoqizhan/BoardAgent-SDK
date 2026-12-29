from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from boardagent.core import record
from boardagent.exercise import memory, storage
from boardagent.health import health
from boardagent.link import measure, SIZE
from boardagent.probe import collect
from boardagent.reports import save


class HealthTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.x = collect(self.root)
        self.x.update(model="OK", compatible=["demo,board"], kernel="1", cpu_online="0-7",
                      mem_total_kib=1000000, mem_available_kib=500000, missing_required_reads=[],
                      filesystems={"/": {"free_mib": 4096, "device": "test", "total_mib": 8192}},
                      usb={"devices": {"2-1": "1234:5678"}, "error": None, "buses": ["2"]},
                      drivers={"n.npu": "RKNPU"}, net_errors={"eth0": ["0", "0"]})
        with patch("boardagent.health.scan", side_effect=self.snapshot):
            self.first = health("dut", self.root)
            save(self.first, self.root)
        self.assertEqual(self.first["verdict"], "PASS")

    def snapshot(self, *args):
        item = record("dut", "local", "scan", inventory=self.x)
        if not hasattr(self, "first"):
            item["utc"] = "2020-01-01T00:00:00+00:00"
        return item

    def again(self, reference="latest"):
        with patch("boardagent.health.scan", side_effect=self.snapshot):
            return health("dut", self.root, reference=reference)

    def test_normal_fluctuations(self):
        self.x["cpu_khz"]["policy0"] = "408000"
        self.x["thermal_millicelsius"] = {"soc": "51234"}
        self.x["filesystems"]["/"]["free_mib"] -= 1
        result = self.again(self.first["run_id"])
        self.assertEqual(result["verdict"], "PASS")
        self.assertEqual(result["baseline"], self.first["run_id"])
        path = save(result, self.root)
        self.assertIn("51.234", (path/"report.md").read_text(encoding="utf8"))

    def test_usb_failure(self):
        self.x["usb"]["devices"] = {}
        self.assertEqual(self.again()["verdict"], "FAIL")

    def test_incomplete_usb(self):
        self.x["usb"] = {"error": "OSError", "devices": {}}
        self.assertEqual(self.again()["verdict"], "BLOCKED")

    def test_driver_change(self):
        self.x["drivers"] = {}
        self.assertEqual(self.again()["verdict"], "WARN")

    def test_counters(self):
        self.x["net_errors"]["eth0"][0] = "12"
        self.assertEqual(self.again()["verdict"], "WARN")

    def test_low_space(self):
        self.x["filesystems"]["/"]["free_mib"] = 512
        self.assertEqual(self.again()["verdict"], "WARN")

    def test_reject_wrong_board(self):
        self.x["compatible"] = ["another"]
        with self.assertRaises(ValueError):
            self.again()

    def test_bad_reference(self):
        with self.assertRaises(ValueError):
            self.again("../x")
        with self.assertRaises(ValueError):
            health("other", self.root, reference="latest")

    def test_guards(self):
        with self.assertRaises(ValueError):
            health("dut", self.root, host="test", active=True)
        self.assertEqual(memory(1200)[0], "BLOCKED")
        with patch("boardagent.exercise.shutil.disk_usage", return_value=Mock(free=1234)):
            self.assertEqual(storage(self.root)[0], "BLOCKED")

    def test_link_integrity(self):
        client = Mock()
        stream = BytesIO(b"READY\nOK\n" + b"x" * SIZE)
        stream.channel = Mock()
        stream.channel.recv_exit_status.return_value = 0
        client.exec_command.return_value = Mock(), stream, Mock()
        self.assertFalse(measure(client, b"y" * SIZE)["verified"])
        stream.seek(0)
        self.assertTrue(measure(client, b"x" * SIZE)["verified"])
