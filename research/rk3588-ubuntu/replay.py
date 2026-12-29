"""Offline feasibility experiments. Only pySerial's in-memory loop is used."""
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import serial

from probe import collect


def expect(ok, reason):
    if not ok:
        raise AssertionError(reason)


def sample_check():
    samples = json.loads(Path(__file__).with_name("samples.json").read_text(encoding="utf-8"))
    observations = []
    for board in samples:
        with TemporaryDirectory() as folder:
            root = Path(folder)
            dt = root / "proc/device-tree"
            (dt / "chosen").mkdir(parents=True)
            for path, fields in (("model", [board["model"]]), ("compatible", board["compatible"]),
                                 ("chosen/stdout-path", [board["stdout_path"]])):
                (dt / path).write_bytes(("\0".join(fields) + "\0").encode())
            result = collect(root)
            expect(result["model"] == board["model"] and result["compatible"] == board["compatible"],
                   "device tree identity")
            expect(result["console_clues"]["stdout_path"] == board["stdout_path"], "console")
            expect(not result["approved_test_ports"] and result["missing_required_reads"], "partial data")
            observations.append(result["compatible"][0])
    expect(len(set(observations)) == 8, "board ids must remain distinct")
    with TemporaryDirectory() as folder:
        root = Path(folder)
        expect(not collect(root)["compatible"], "unknown board")
        fixture = {
            "proc/device-tree/fiq-debugger/rockchip,serial-id": struct.pack(">I", 2),
            "proc/device-tree/fiq-debugger/status": b"okay\0",
            "sys/class/tty/console/active": b"tty0 ttyFIQ0\n",
            "proc/cmdline": b"console=ttyFIQ0,1500000 console=tty0 ignored=private",
            "dev/ttyFIQ0": b"", "dev/ttyS2": b"", "dev/mmcblk0": b"",
            "etc/os-release": b'PRETTY_NAME="Ubuntu mock"\n',
            "proc/meminfo": b"MemTotal:       777777 kB\n",
        }
        for name, raw in fixture.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        status = collect(root)
        hints = status["console_clues"]
        expect(hints["fiq_serial_id"] == 2 and "ttyFIQ0" in hints["active"], "FIQ serial")
        expect(status["selected_device_names"] == ["ttyFIQ0", "ttyS2"], "device filter")
        expect(status["mem_total_kib"] == 777777 and status["os"] == "Ubuntu mock", "OS")
        expect(not status["approved_test_ports"] and "private" not in json.dumps(status), "limits")
    return {"matched_fixture_ids": observations, "empty_tree": "unknown", "synthetic_fiq": hints}


def loop_check(scenario, frames=10000):
    record = dict(scenario=scenario, scope="software_loop_only", requested=frames,
                  sent=0, received=0, mismatches=0, timeouts=0, first_anomaly=None)
    if scenario in ("missing_fixture", "console_reserved"):
        return dict(record, verdict="BLOCKED")
    with serial.serial_for_url("loop://", baudrate=115200, timeout=0.05) as port:
        for seq in range(1, frames + 1):
            expected = struct.pack(">II", seq, seq ^ 0xffffffff)
            port.write(expected)
            record["sent"] += 1
            if seq == 73 and scenario == "drop":
                port.reset_input_buffer()
            data = port.read(len(expected))
            if seq == 73 and scenario == "flip":
                data = bytes([data[0] ^ 1]) + data[1:]
            if len(data) != len(expected):
                record["timeouts"] += 1
            else:
                record["received"] += 1
                if data != expected:
                    record["mismatches"] += 1
            if data != expected and record["first_anomaly"] is None:
                record["first_anomaly"] = dict(frame=seq, expected=expected.hex(), got=data.hex())
    same_count = record["received"] == frames
    return dict(record, count_only_would_pass=same_count,
                verdict="PASS" if same_count and not record["mismatches"] else "FAIL")


def main():
    inventory = sample_check()
    rows = [loop_check(case) for case in ("clean", "flip", "drop", "missing_fixture", "console_reserved")]
    expect([r["verdict"] for r in rows] == ["PASS", "FAIL", "FAIL", "BLOCKED", "BLOCKED"], "verdicts")
    expect(rows[1]["count_only_would_pass"] and rows[1]["mismatches"] == 1, "false positive")
    expect(rows[2]["timeouts"] == 1 and rows[2]["received"] == 9999, "dropped frame")
    expect(rows[3]["sent"] == rows[4]["sent"] == 0, "blocked runs")
    print(json.dumps({"environment": "offline simulated inputs, no real hardware",
                      "pyserial": serial.__version__, "inventory": inventory, "uart": rows}, indent=2))


if __name__ == "__main__":
    main()
