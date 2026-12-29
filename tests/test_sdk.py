import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import Mock, patch

from boardagent import core, probe, uart
from boardagent.__main__ import main
from boardagent.demo import demo
from boardagent.reports import load_scan, save
from boardagent.stability import stability


class USBTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.result = demo(self.root)
        self.items = [load_scan(self.root / name) for name in self.result["inputs"]]

    def verdict(self, *indexes):
        return core.check_usb([self.items[i] for i in indexes], "1-2")["verdict"]

    def test_cycle_and_recheck(self):
        self.assertEqual(self.result["verdict"], "PASS")
        self.assertEqual(self.verdict(0, 2), "PASS")
        self.assertEqual(self.verdict(0, 1), "FAIL")
        self.assertEqual(self.verdict(1, 2), "BLOCKED")

    def test_wrong_device(self):
        self.items[-1]["inventory"]["usb"]["devices"]["1-2"] = "ffff:0001"
        self.assertEqual(self.verdict(0, 1, 2), "FAIL")

    def test_no_unplug(self):
        self.items[1]["inventory"]["usb"]["devices"]["1-2"] = "1234:abcd"
        self.assertEqual(self.verdict(0, 1, 2), "FAIL")

    def test_missing_bus_or_partial_read(self):
        self.items[1]["inventory"]["usb"]["buses"] = []
        self.assertEqual(self.verdict(0, 1, 2), "BLOCKED")
        self.items[1]["inventory"]["usb"] = {"error": "PermissionError", "devices": {}}
        self.assertEqual(self.verdict(0, 1, 2), "BLOCKED")

    def test_incompatible_boards(self):
        self.items[1]["board"] = "other"
        self.assertEqual(self.verdict(0, 1), "BLOCKED")
        self.items[2]["inventory"]["compatible"] = ["unknown"]
        self.assertEqual(self.verdict(0, 2), "BLOCKED")

    def test_demo_cannot_be_live_evidence(self):
        self.items[0]["source"] = "ssh"
        self.assertEqual(self.verdict(0, 2), "BLOCKED")

    def test_out_of_order_or_duplicate(self):
        self.assertEqual(self.verdict(2, 0), "BLOCKED")
        self.assertEqual(self.verdict(0, 0), "BLOCKED")

    def test_incomplete_record(self):
        del self.items[0]["inventory"]["usb"]["error"]
        with self.assertRaises(ValueError):
            self.verdict(0, 2)

    @patch("boardagent.stability.time.sleep")
    @patch("boardagent.stability.usb_inventory")
    @patch("boardagent.stability.collect")
    def test_stability(self, collect, usb, sleep):
        base = self.items[0]
        base["source"] = "local"
        collect.return_value = base["inventory"]
        wanted = base["inventory"]["usb"]
        for sample, verdict in [(wanted, "PASS"), (self.items[1]["inventory"]["usb"], "FAIL"),
                                ({"error": "PermissionError", "devices": {}}, "BLOCKED")]:
            usb.side_effect = [wanted, sample]
            result = stability(base, base["board"], 2, 1)
            self.assertEqual(result["verdict"], verdict)
            self.assertEqual(len(result["metrics"]["samples"]), 2)

    def test_records_are_not_overwritten(self):
        save(self.result, self.root)
        with self.assertRaises(FileExistsError):
            save(self.result, self.root)

    @patch("boardagent.__main__.scan")
    def test_recheck(self, capture):
        base, current = self.items[0], self.items[1]
        folder = self.root / "mock-live"
        base["source"] = current["source"] = "local"
        baseline = save(base, folder)
        capture.return_value = current
        buf = StringIO()
        with redirect_stdout(buf):
            code = main(["--out", str(folder), "--json", "recheck", "--board", base["board"],
                         "--baseline", str(baseline), "--port", "1-2"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(buf.getvalue())["verdict"], "FAIL")
        self.assertEqual(len(list(folder.glob("*/result.json"))), 3)
        self.assertEqual(load_scan(baseline), base)

    def test_bad_input_cli(self):
        args = [sys.executable, "-m", "boardagent", "--out", str(self.root), "--json", "usb", "--port", "1-2"]
        run = subprocess.run(args + [str(self.root / "missing")], capture_output=True)
        self.assertEqual(run.returncode, 3)
        self.assertEqual(json.loads(run.stderr)["verdict"], "ERROR")

    def test_cli_exit_codes(self):
        args = [sys.executable, "-m", "boardagent", "--out", str(self.root), "--json", "usb", "--port", "1-2"]
        for indexes, code in [([0, 1, 2], 0), ([0, 1], 1), ([0, 0], 2)]:
            run = subprocess.run(args + [str(self.root / self.items[i]["run_id"]) for i in indexes],
                                 capture_output=True)
            self.assertEqual(run.returncode, code, run.stderr)
            self.assertEqual(json.loads(run.stdout)["verdict"], self.verdict(*indexes))

    def test_bad_sysfs(self):
        d = self.root / "sys"
        self.assertIsNotNone(probe.usb_inventory(d)["error"])
        (d / "usb1").mkdir(parents=True)
        (d / "1-2.1").mkdir()
        (d / "1-2.1/idVendor").write_text("FF00")
        self.assertIsNotNone(probe.usb_inventory(d)["error"])
        (d / "1-2.1/idProduct").write_text("0001")
        self.assertIsNone(probe.PORT.fullmatch("1-2.1:1.0"))
        (d / "non-device").mkdir()
        self.assertEqual(probe.usb_inventory(d)["devices"], {"1-2.1": "ff00:0001"})

    @patch("boardagent.core.subprocess.run")
    def test_ssh_probe(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, json.dumps(self.items[0]["inventory"]).encode())
        item = core.scan("my-board", "user@test", 2222)
        self.assertEqual(item["source"], "ssh")
        cmd = run.call_args.args[0]
        self.assertIn("2222", cmd)
        self.assertIn("-oStrictHostKeyChecking=yes", cmd)
        self.assertEqual(cmd[-3:], ["python3", "-IB", "-"])
        compile(run.call_args.kwargs["input"], "probe", "exec")
        with self.assertRaises(ValueError):
            core.capture("-bad-host")
        self.assertEqual(run.call_count, 1)


class UARTTests(unittest.TestCase):
    def test_no_confirmation(self):
        r = uart.uart("dut", "/dev/ttyS2", 100, 115200, False)
        self.assertEqual((r["verdict"], r["metrics"]["sent"]), ("BLOCKED", 0))

    def test_fiq_guard(self):
        info = dict(selected_device_names=["ttyS2"], compatible=["demo"],
                    console_clues=dict(active=["ttyFIQ0"], kernel_console_args=[],
                                       fiq_serial_id=2, stdout_path="serial0:115200", alias_target="/a"))
        self.assertTrue(uart.blocked_reason(info, "ttyS2"))

    def test_fiq_without_stdout(self):
        info = dict(selected_device_names=["ttyS2", "ttyS4"], compatible=["board"],
                    serial_aliases={"serial2": "/debug", "serial4": "/data"},
                    uart_nodes={"ttyS4": "/data"},
                    console_clues=dict(active=["ttyFIQ0"], kernel_console_args=["ttyFIQ0"],
                                       fiq_serial_id=2, fiq_status="okay", stdout_path=None))
        self.assertIsNone(uart.blocked_reason(info, "ttyS4"))
        self.assertTrue(uart.blocked_reason(info, "ttyS2"))
        info["uart_nodes"]["ttyS4"] = "/debug"
        self.assertTrue(uart.blocked_reason(info, "ttyS4"))

    def test_fault(self):
        for fault, metric in [("bit", "mismatches"), ("drop", "timeouts")]:
            stream = Mock()
            stream.write.return_value = 8
            def read(n):
                data = stream.write.call_args.args[0]
                if stream.write.call_count == 73:
                    return bytes([data[0] ^ 1]) + data[1:] if fault == "bit" else b""
                return data
            stream.read.side_effect = read
            verdict, _, m = uart.transfer(stream, 100)
            self.assertEqual((verdict, m["bad_frame"], m[metric]), ("FAIL", 73, 1))

    def test_short_write(self):
        stream = Mock()
        stream.write.return_value = 1
        self.assertEqual(uart.transfer(stream, 1)[0], "ERROR")

    def test_simulation(self):
        try:
            import serial
        except ImportError:
            self.skipTest("pyserial not installed")
        r = uart.uart("demo", None, 10000, 115200, False, simulated=True)
        self.assertEqual((r["source"], r["verdict"], r["metrics"]["received"]), ("demo", "PASS", 10000))
