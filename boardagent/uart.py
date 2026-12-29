"""Explicitly requested local loopback. This tool is never exposed to the model over MCP."""
import re
import struct
import sys
import time
from pathlib import Path

from .core import record
from .probe import collect


def transfer(stream, count, seconds=120):
    end = time.monotonic() + seconds
    metrics = dict(requested=count, sent=0, received=0, mismatches=0, timeouts=0)
    for index in range(1, count + 1):
        if time.monotonic() >= end:
            return "ERROR", "超过整轮测试时限", metrics
        frame = struct.pack(">II", index, index ^ 0xffffffff)
        if stream.write(frame) != len(frame):
            return "ERROR", "写入不完整", metrics
        metrics["sent"] += 1
        received = stream.read(len(frame))
        if len(received) == len(frame):
            metrics["received"] += 1
        else:
            metrics["timeouts"] += 1
        if frame != received:
            if len(received) == len(frame):
                metrics["mismatches"] += 1
            metrics["bad_frame"] = index
            metrics["expected"] = frame.hex()
            metrics["got"] = received.hex()
            return "FAIL", "读取超时或内容不一致，已停止", metrics
    return "PASS", "全部测试帧内容一致", metrics


def blocked_reason(info, name):
    clues = info["console_clues"]
    if not clues["active"] or not info["compatible"]:
        return "未确认控制台或板型"
    if name not in (info["selected_device_names"] or []):
        return "未发现指定设备节点"
    if name in clues["kernel_console_args"] + clues["active"]:
        return "目标是调试控制台"
    if name.startswith("ttyS"):
        n = int(name[4:])
        out = (clues["stdout_path"] or "").split(":")[0]
        fiq = clues["fiq_serial_id"]
        uses_fiq = any(x.startswith("ttyFIQ") for x in clues["active"] + clues["kernel_console_args"])
        if uses_fiq and (fiq is None or clues.get("fiq_status") not in ("okay", "ok")):
            return "无法确认 FIQ 调试口映射"
        if n == fiq or out == f"serial{n}":
            return "端口可能与调试口复用"
        aliases = info["serial_aliases"]
        target = info["uart_nodes"].get(name)
        if not target or target != aliases.get(f"serial{n}"):
            return "目标串口的设备树节点与别名无法对应"
        if uses_fiq and aliases.get(f"serial{fiq}") in (None, "", target):
            return "无法排除 FIQ 调试口"
        if out and (not clues["alias_target"] or clues["alias_target"] == target):
            return "无法排除设备树指定的输出端口"
        if not out and not uses_fiq:
            return "缺少调试串口映射"
    return None


def uart(board, device, count, baud, confirmed, simulated=False):
    if not 1 <= count <= 10000 or baud not in (9600, 115200, 1500000):
        raise ValueError("帧数或波特率超出范围")
    result = record(board, "demo" if simulated else "local", "uart-loop",
                    device="loop://" if simulated else device, baud=baud,
                    metrics={"requested": count, "sent": 0})

    def block(reason):
        return dict(result, verdict="BLOCKED", reason=reason)

    if not simulated:
        if not confirmed:
            return block("需人工核对接线、电平、端口映射、占用和回环夹具")
        if sys.platform != "linux" or not re.fullmatch(r"/dev/tty(?:S|USB|ACM)[0-9]+", device):
            return block("仅支持 Linux 本地指定的业务串口")
        path = Path(device)
        if path.is_symlink() or not path.is_char_device():
            return block("目标不是直接字符设备")
        reason = blocked_reason(collect(Path("/")), path.name)
        if reason:
            return block(reason)
    try:
        import serial
    except ImportError:
        return block("需安装 pyserial 3.5")
    try:
        with serial.serial_for_url("loop://" if simulated else device, baudrate=baud,
                                   timeout=0.5, write_timeout=1, exclusive=True) as stream:
            verdict, reason, metrics = transfer(stream, count)
    except (OSError, ValueError) as exc:
        return dict(result, verdict="ERROR", reason=str(exc), metrics={"requested": count})
    return dict(result, verdict=verdict, reason=reason, metrics=metrics)
