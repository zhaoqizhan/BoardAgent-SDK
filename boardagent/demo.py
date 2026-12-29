"""Exercise the same probe and USB comparison with temporary synthetic Linux files."""
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timedelta, timezone

from .core import check_usb, record
from .probe import collect
from .reports import save


def demo(root):
    with TemporaryDirectory() as tmp:
        fs = Path(tmp)
        for name, data in {
            "proc/device-tree/model": "RK3588 Demo\0",
            "proc/device-tree/compatible": "demo,board\0rockchip,rk3588\0",
            "proc/device-tree/chosen/stdout-path": "serial2:1500000n8\0",
            "sys/class/tty/console/active": "ttyFIQ0",
            "proc/cmdline": "console=ttyFIQ0",
            "etc/os-release": 'PRETTY_NAME="Ubuntu (simulated)"',
            "proc/sys/kernel/osrelease": "6.1-demo",
            "proc/meminfo": "MemTotal: 7700000 kB",
            "dev/ttyFIQ0": "",
        }.items():
            path = fs / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data.encode())
        usb = fs / "sys/bus/usb/devices"
        (usb / "usb1").mkdir(parents=True)
        scans = []
        start = datetime.now(timezone.utc) - timedelta(seconds=2)
        for index in range(3):
            target = usb / "1-2"
            if index == 1:
                target.rename(fs / "detached")
            else:
                target.mkdir()
                (target / "idVendor").write_text("1234")
                (target / "idProduct").write_text("abcd")
            snapshot = record("rk3588-demo", "demo", "scan", inventory=collect(fs))
            snapshot["utc"] = (start + timedelta(seconds=index)).isoformat()
            save(snapshot, root)
            scans.append(snapshot)
        return check_usb(scans, "1-2")
