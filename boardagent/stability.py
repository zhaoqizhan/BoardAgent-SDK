"""Read-only repeated USB inventory against a fixed observation."""
import time
from datetime import datetime, timezone
from pathlib import Path

from .core import record, validate_scan
from .probe import collect, usb_inventory


def stability(base, board, count, interval):
    validate_scan(base)
    if base["board"] != board or base["source"] == "demo":
        raise ValueError("需要该板卡的实机基线")
    if not 2 <= count <= 300 or not 0.1 <= interval <= 60:
        raise ValueError("采样次数 2~300，间隔 0.1~60 秒")
    inventory = base["inventory"]
    wanted = inventory["usb"]
    metrics = dict(baseline=base["run_id"], expected=wanted, interval_seconds=interval, samples=[])
    result = record(board, "local", "usb-stability", metrics=metrics)
    if (wanted["error"] or not wanted["devices"] or not inventory["compatible"]
            or inventory["compatible"][:1] != collect(Path("/"))["compatible"][:1]):
        return dict(result, verdict="BLOCKED", reason="基线无设备、采集不完整或板型不同")
    failures, gaps = 0, 0
    for i in range(count):
        if i:
            time.sleep(interval)
        actual = usb_inventory(Path("/sys/bus/usb/devices"))
        metrics["samples"].append(dict(utc=datetime.now(timezone.utc).isoformat(), **actual))
        if actual["error"] is not None:
            gaps += 1
        elif actual != wanted:
            failures += 1
    metrics.update(changed=failures, incomplete=gaps)
    if failures:
        return dict(result, verdict="FAIL", reason="USB 总线、端口或设备标识与基线不同")
    if gaps:
        return dict(result, verdict="BLOCKED", reason="采样不完整")
    return dict(result, verdict="PASS", reason=f"{count} 次 USB 枚举与基线一致")
