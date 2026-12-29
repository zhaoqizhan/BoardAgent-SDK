"""Bounded PC-to-board SSH transfer. No listeners or remote files."""
from getpass import getpass
import os
from pathlib import Path
import shlex
from time import perf_counter

from .core import record


SIZE = 8 * 1024 * 1024
_ECHO = """
import sys
out = sys.stdout.buffer
out.write(b'READY\\n')
out.flush()
data = sys.stdin.buffer.read(8388608)
if len(data) != 8388608:
    sys.exit(1)
out.write(b'OK\\n')
out.flush()
out.write(data)
out.flush()
"""


def measure(client, payload):
    if len(payload) != SIZE:
        raise ValueError("expected 8 MiB")
    inp, out, _ = client.exec_command("python3 -IB -c " + shlex.quote(_ECHO), timeout=25)
    if out.read(6) != b"READY\n":
        raise RuntimeError("未收到板端就绪信号")
    start = perf_counter()
    inp.write(payload)
    inp.flush()
    inp.channel.shutdown_write()
    if out.read(3) != b"OK\n":
        raise RuntimeError("未收到板端接收确认")
    mid = perf_counter()
    returned = out.read(SIZE)
    end = perf_counter()
    if len(returned) != SIZE or out.channel.recv_exit_status() != 0:
        raise RuntimeError("回传不完整")
    return dict(bytes_each_way=SIZE, upload_mbps=round(SIZE * 8 / 1e6 / (mid-start), 2),
                download_mbps=round(SIZE * 8 / 1e6 / (end-mid), 2), verified=returned == payload)


def link(board, target, port, ask_password):
    import paramiko
    user, _, host = target.rpartition("@")
    if not host or not 1 <= port <= 65535:
        raise ValueError("请指定 [user@]host 与有效端口")
    item = record(board, "ssh", "ssh-echo")
    password = getpass("SSH password: ") if ask_password else None
    try:
        with paramiko.SSHClient() as client:
            client.load_host_keys(str(Path.home() / ".ssh" / "known_hosts"))
            client.connect(host, port=port, username=user or None, password=password,
                           look_for_keys=not ask_password, allow_agent=not ask_password,
                           timeout=8, banner_timeout=10, auth_timeout=15)
            metrics = measure(client, os.urandom(SIZE))
    except (paramiko.SSHException, EOFError, OSError, RuntimeError) as exc:
        return dict(item, verdict="ERROR", metrics={}, reason=f"SSH 传输异常 {type(exc).__name__}")
    passed = metrics["verified"]
    return dict(item, verdict="PASS" if passed else "FAIL", metrics=metrics,
                reason="SSH 双向各 8 MiB 内容一致" if passed else "SSH 回传字节不一致")
