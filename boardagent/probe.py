"""Standalone Linux probe. Read procfs/sysfs and list /dev without opening device nodes."""
import json
import os
from pathlib import Path
import re
import sys


PORT = re.compile(r"[0-9]+-[0-9]+(?:\.[0-9]+)*")
USB_ID = re.compile(r"[0-9a-f]{4}:[0-9a-f]{4}")


def usb_inventory(directory):
    """Reject partial enumeration, including a port disappearing during the read."""
    def topology():
        entries = [p.name for p in directory.iterdir()]
        return (sorted(n for n in entries if PORT.fullmatch(n)),
                sorted(n[3:] for n in entries if re.fullmatch(r"usb[0-9]+", n)))

    devices = {}
    try:
        before, buses = topology()
        for port in before:
            parts = [(directory / port / key).read_text(encoding="ascii").strip().lower()
                     for key in ("idVendor", "idProduct")]
            identifier = ":".join(parts)
            if not USB_ID.fullmatch(identifier):
                return {"error": "invalid ID at " + port, "devices": {}}
            devices[port] = identifier
        if topology() != (before, buses) or any(p.split("-")[0] not in buses for p in before):
            return {"error": "USB topology changed during scan", "devices": {}}
    except (OSError, UnicodeError) as e:
        return {"error": type(e).__name__, "devices": {}}
    return {"devices": devices, "buses": buses, "error": None}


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
    aliases = {path.name: value(path) for path in (dt / "aliases").glob("serial[0-9]*")}
    mapping = {}
    for path in (root / "sys/class/tty").glob("ttyS[0-9]*/device/of_node"):
        try:
            mapping[path.parents[1].name] = "/" + path.resolve(strict=True).relative_to(dt.resolve()).as_posix()
        except (OSError, ValueError):
            continue
    def attributes(pattern, key):
        return {entry.name: value(entry / key) for entry in (root / "sys/class").glob(pattern)}

    online = value(root / "sys/devices/system/cpu/online")
    meminfo = value(root / "proc/meminfo", True)
    mem = re.search(r"^MemTotal:\s+(\d+)\s+kB", meminfo, re.M)
    available = re.search(r"^MemAvailable:\s+(\d+)\s+kB", meminfo, re.M)
    policies = root / "sys/devices/system/cpu/cpufreq"
    frequencies = {p.name: value(p / "scaling_cur_freq") for p in policies.glob("policy*")}
    drivers = {p.name: (p / "device/driver").resolve().name
               for p in (root / "sys/class/devfreq").glob("*") if (p / "device/driver").exists()}
    runtime = any((root / lib / "librknnrt.so").is_file()
                  for lib in ("usr/lib", "usr/local/lib", "lib", "usr/lib/aarch64-linux-gnu"))
    disks = {}
    if root == Path("/") and hasattr(os, "statvfs"):
        for mount in ("/", "/userdata"):
            if not os.path.ismount(mount):
                continue
            try:
                stats = os.statvfs(mount)
                device = os.stat(mount).st_dev
                block = Path(f"/sys/dev/block/{os.major(device)}:{os.minor(device)}")
                disks[mount] = dict(free_mib=stats.f_bavail * stats.f_frsize // (1 << 20),
                                    total_mib=stats.f_blocks * stats.f_frsize // (1 << 20),
                                    device=block.resolve().name if block.exists() else None)
            except OSError:
                continue
    os_info = re.search(r"^PRETTY_NAME=(.*)$", value(root / "etc/os-release", True), re.M)
    device = re.compile(r"tty(?:S|FIQ|USB|ACM|AMA)\d+|i2c-\d+|gpiochip\d+|spidev\d+\.\d+|video\d+|media\d+|rknpu")
    try:
        nodes = sorted(p.name for p in (root / "dev").iterdir() if device.fullmatch(p.name))
    except OSError as e:
        nodes = None
        missing.append({"path": "dev", "error": type(e).__name__})
    return {
        "scope": "inventory_only", "usb": usb_inventory(root / "sys/bus/usb/devices"),
        "model": model or None, "compatible": list(filter(None, compat)),
        "os": os_info[1].strip('"') if os_info else None,
        "kernel": value(root / "proc/sys/kernel/osrelease", True) or None,
        "mem_total_kib": int(mem[1]) if mem else None,
        "mem_available_kib": int(available[1]) if available else None,
        "cpu_khz": frequencies, "drivers": drivers, "rknn_runtime": runtime,
        "filesystems": disks,
        "hdmi": attributes("drm/*-HDMI-*", "status"),
        "audio_cards": re.findall(r"^\s*\d+\s+\[([^\]]+)\]", value(root / "proc/asound/cards"), re.M),
        "net_errors": {p.name: [value(p / "statistics/rx_errors"), value(p / "statistics/tx_errors")]
                       for p in (root / "sys/class/net").glob("*") if (p / "device").exists()},
        "cpu_online": online or None,
        "network_state": attributes("net/*", "operstate"),
        "network_speed_mbps": attributes("net/*", "speed"),
        "devfreq_hz": attributes("devfreq/*", "cur_freq"),
        "thermal_millicelsius": {value(z / "type") or z.name: value(z / "temp")
                                for z in (root / "sys/class/thermal").glob("thermal_zone*")},
        "uart_nodes": mapping, "serial_aliases": aliases,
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
        sys.exit("Linux required for live inventory")
    print(json.dumps(collect(Path("/"))))
