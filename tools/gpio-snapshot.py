"""Print a read-only GPIO character device snapshot on Linux using GPIO ABI v1."""
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import struct


def sample(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        chip = bytearray(68)
        fcntl.ioctl(fd, 0x8044B401, chip)
        for offset in range(struct.unpack_from("=I", chip, 64)[0]):
            data = bytearray(struct.pack("=II32s32s", offset, 0, b"", b""))
            fcntl.ioctl(fd, 0xC048B402, data)
            _, flags, _, owner = struct.unpack("=II32s32s", data)
            yield dict(offset=offset, used=bool(flags & 1), output=bool(flags & 2),
                       active_low=bool(flags & 4), consumer=owner.rstrip(b"\x00").decode(errors="replace"))
    finally:
        os.close(fd)


if __name__ == "__main__":
    nodes = [p for p in Path("/dev").glob("gpiochip*") if re.fullmatch(r"gpiochip\d+", p.name)]
    result = {p.name: list(sample(p)) for p in nodes if p.is_char_device() and not p.is_symlink()}
    print(json.dumps(dict(utc=datetime.now(timezone.utc).isoformat(), controllers=result)))
