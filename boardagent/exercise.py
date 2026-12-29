"""Small, opt-in on-board checks. No device nodes or existing files are written."""
import os
from pathlib import Path
import shutil
import tempfile
from time import perf_counter


MIB = 1 << 20


def cpu():
    n = 1_000_000
    start = perf_counter()
    total = sum(i * i for i in range(n))
    elapsed = perf_counter() - start
    ok = total == (n - 1) * n * (2 * n - 1) // 6
    return ("PASS" if ok else "FAIL", f"单线程 Python 百万次平方求和 {elapsed * 1000:.1f} ms")


def memory(available_kib):
    if not available_kib or available_kib < 128 * 1024:
        return "BLOCKED", "可用内存不足 128 MiB 或未知"
    buf = bytearray(16 * MIB)
    view = memoryview(buf)
    start = perf_counter()
    for pattern in (0x55, 0xAA):
        chunk = bytes([pattern]) * MIB
        for i in range(16):
            view[i*MIB:(i+1)*MIB] = chunk
        for i in range(16):
            if view[i*MIB:(i+1)*MIB] != chunk:
                return "FAIL", f"内存第 {i+1} MiB 校验失败"
    return "PASS", f"16 MiB 两轮填充与校验 {(perf_counter()-start)*1000:.1f} ms"


def storage(directory):
    if shutil.disk_usage(directory).free < 256*MIB:
        return "BLOCKED", "测试目录可用空间不足 256 MiB"
    dev = os.stat(directory).st_dev
    block = Path(f"/sys/dev/block/{os.major(dev)}:{os.minor(dev)}")
    name = block.resolve().name if block.exists() else "未知文件系统"
    data = os.urandom(MIB)
    with tempfile.TemporaryFile(dir=directory) as f:
        start = perf_counter()
        for i in range(16):
            f.write(bytes([i]) + data[1:])
        f.flush()
        os.fsync(f.fileno())
        write = perf_counter() - start
        try:
            os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        except (AttributeError, OSError):
            pass
        f.seek(0)
        start = perf_counter()
        for i in range(16):
            if f.read(MIB) != bytes([i]) + data[1:]:
                return "FAIL", f"{name} 临时文件第 {i+1} MiB 回读不一致"
        read = perf_counter() - start
    return "PASS", f"{name} 16 MiB 写入并同步 {16/write:.1f} MiB/s，回读校验 {16/read:.1f} MiB/s"


def exercise(inventory, directory):
    values = {}
    for label, check in (("CPU 计算", cpu),
                         ("内存抽测", lambda: memory(inventory["mem_available_kib"])),
                         ("文件读写", lambda: storage(directory))):
        try:
            values[label] = check()
        except (OSError, MemoryError) as exc:
            values[label] = ("ERROR", f"{type(exc).__name__} {exc}")
    return values
