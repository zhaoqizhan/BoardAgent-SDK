"""Inventory, transport and test decisions shared by CLI and MCP."""
from datetime import datetime, timezone
import json
from pathlib import Path
from importlib.resources import files
import re
import subprocess
import sys
from uuid import uuid4

from . import __version__, probe


def capture(host=None, port=22):
    if not host:
        if sys.platform != "linux":
            raise ValueError("本机采集需要 Linux。请指定 --ssh，或用 demo 回放模拟数据。")
        return probe.collect(Path("/"))
    if not re.fullmatch(r"(?:[A-Za-z0-9_][\w.-]*@)?[A-Za-z0-9_][\w.:-]*", host, re.ASCII):
        raise ValueError("SSH 目标应为别名或 user@host")
    if not 1 <= port <= 65535:
        raise ValueError("SSH 端口无效")
    cmd = ["ssh", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
           "-oConnectTimeout=8", "-oClearAllForwardings=yes"]
    if port != 22:
        cmd += ["-p", str(port)]
    cmd += [host, "python3", "-IB", "-"]
    result = subprocess.run(cmd, input=files("boardagent").joinpath("probe.py").read_bytes(),
                            capture_output=True, timeout=25)
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", "replace").strip()[-600:] or "SSH 采集失败")
    return json.loads(result.stdout)


def record(board, source, kind, **data):
    if not re.fullmatch(r"[\w.-]{1,64}", board):
        raise ValueError("板卡别名只能包含字母、数字、汉字、点、下划线和短横线")
    return dict(schema=1, sdk=__version__, run_id=uuid4().hex,
                utc=datetime.now(timezone.utc).isoformat(timespec="microseconds"),
                board=board, source=source, kind=kind, **data)


def scan(board, host=None, port=22):
    item = record(board, "ssh" if host else "local", "scan")
    item["inventory"] = capture(host, port)
    return item


def validate_scan(item):
    if (not isinstance(item, dict) or item.get("schema") != 1 or item.get("kind") != "scan"
            or item.get("source") not in ("local", "ssh", "demo")
            or not isinstance(item.get("inventory"), dict)
            or not isinstance(item.get("board"), str)
            or not isinstance(item.get("run_id"), str)
            or not re.fullmatch("[a-f0-9]{32}", item["run_id"])):
        raise ValueError("需要 BoardAgent v1 采集记录")
    inventory = item["inventory"]
    usb = inventory.get("usb")
    if (not isinstance(usb, dict) or "error" not in usb
            or not isinstance(usb.get("devices"), dict)
            or not isinstance(inventory.get("compatible"), list)):
        raise ValueError("采集结果缺少设备字段")
    if usb["error"] is None:
        if (not isinstance(usb.get("buses"), list)
                or any(not isinstance(b, str) or not b.isdigit() for b in usb["buses"])
                or any(not probe.PORT.fullmatch(p) or not isinstance(v, str)
                       or not probe.USB_ID.fullmatch(v) or p.split("-")[0] not in usb["buses"]
                       for p, v in usb["devices"].items())):
            raise ValueError("USB 拓扑或设备 ID 格式无效")
    timestamp = datetime.fromisoformat(item["utc"])
    if timestamp.tzinfo is None:
        raise ValueError("采集时间缺少时区")
    return timestamp


def check_usb(items, port):
    """Compare two observations (present again) or three (unplug, reconnect)."""
    if len(items) not in (2, 3) or not probe.PORT.fullmatch(port):
        raise ValueError("需要两份或三份记录，并指定 USB 拓扑端口，例如 1-2.1")
    dates = [validate_scan(x) for x in items]
    base = items[0]
    observations = [x["inventory"] for x in items]
    ids = [x["usb"]["devices"].get(port) for x in observations]
    result = record(base["board"], base["source"], "usb-cycle" if len(items) == 3 else "usb-check",
                    inputs=[x["run_id"] for x in items], port=port, observed=ids,
                    kernels=[x.get("kernel") for x in observations])
    def finish(verdict, reason):
        return dict(result, verdict=verdict, reason=reason)

    if any(x["board"] != base["board"] or (x["source"] == "demo") != (base["source"] == "demo")
           for x in items):
        return finish("BLOCKED", "板卡别名不一致或混用了模拟与实机记录")
    if len(set(result["inputs"])) != len(items) or any(a >= b for a, b in zip(dates, dates[1:])):
        return finish("BLOCKED", "记录重复或采集时间顺序错误")
    if any(not x["compatible"] or x["compatible"][0] != observations[0]["compatible"][0]
           for x in observations):
        return finish("BLOCKED", "缺少板型标识或板型不匹配")
    for index, x in enumerate(observations, 1):
        if x["usb"]["error"] is not None:
            return finish("BLOCKED", f"第 {index} 次 USB 采集不完整")
        if port.split("-")[0] not in x["usb"]["buses"]:
            return finish("BLOCKED", f"第 {index} 次未找到目标总线，需检查控制器或拓扑变化")
    if not ids[0]:
        return finish("BLOCKED", "基线端口没有目标设备")
    if len(items) == 3 and ids[1] is not None:
        return finish("FAIL", "拔出阶段目标端口仍有设备")
    if ids[0] != ids[-1]:
        return finish("FAIL", "目标端口未恢复原 VID:PID，请检查接线、供电与枚举日志")
    return finish("PASS", "指定端口的 USB 枚举观测符合预期")
