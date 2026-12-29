"""Read-only Linux board inventory. Prints JSON. No network or device I/O."""
import json
from pathlib import Path
import re
import sys


def collect(root):
    missing = []

    def read(path, required=False):
        try:
            return path.read_bytes()
        except OSError as e:
            if required:
                missing.append({"path": str(path.relative_to(root)), "error": type(e).__name__})
            return b""

    def value(path, required=False):
        return read(path, required).decode("utf-8", "replace").rstrip("\x00\n")

    dt = root / "proc/device-tree"
    model = value(dt / "model", True)
    compat = value(dt / "compatible", True).split("\x00")
    out = value(dt / "chosen/stdout-path") or value(dt / "chosen/linux,stdout-path")
    alias = out.split(":")[0]
    target = value(dt / "aliases" / alias) if re.fullmatch(r"serial\d+", alias) else None
    consoles = value(root / "sys/class/tty/console/active", True).split()
    boot_console = re.findall(r"(?:^|\s)console=([a-zA-Z0-9_./-]+)", value(root / "proc/cmdline"))
    fiq = dt / "fiq-debugger"
    fiq_id = read(fiq / "rockchip,serial-id")
    mem = re.search(r"^MemTotal:\s+(\d+)\s+kB", value(root / "proc/meminfo", True), re.M)
    os_info = re.search(r"^PRETTY_NAME=(.*)$", value(root / "etc/os-release", True), re.M)
    device = re.compile(r"tty(?:S|FIQ|USB|ACM|AMA)\d+|i2c-\d+|gpiochip\d+|spidev\d+\.\d+|video\d+|media\d+|rknpu")
    try:
        nodes = sorted(p.name for p in (root / "dev").iterdir() if device.fullmatch(p.name))
    except OSError as e:
        nodes = None
        missing.append({"path": "dev", "error": type(e).__name__})
    return {
        "scope": "inventory_only",
        "model": model or None, "compatible": list(filter(None, compat)),
        "os": os_info[1].strip('"') if os_info else None,
        "kernel": value(root / "proc/sys/kernel/osrelease", True) or None,
        "mem_total_kib": int(mem[1]) if mem else None,
        "console_clues": {
            "stdout_path": out or None, "alias_target": target or None,
            "kernel_console_args": boot_console, "active": consoles,
            "fiq_serial_id": int.from_bytes(fiq_id, "big") if len(fiq_id) == 4 else None,
            "fiq_status": value(fiq / "status") or None,
        },
        "selected_device_names": nodes, "missing_required_reads": missing,
        "verified_peripherals": [], "approved_test_ports": [],
    }


if __name__ == "__main__":
    if not sys.platform.startswith("linux"):
        sys.exit("Linux required. For simulated tests use replay.py.")
    print(json.dumps(collect(Path("/")), indent=2, ensure_ascii=False))
