"""A repeatable board check. Passive observations are separate from opt-in workloads."""
import json
from pathlib import Path
import re

from .core import scan, validate_scan
from .exercise import exercise


def numbers(values, scale, unit):
    return "，".join(f"{key} {int(value)/scale:g} {unit}" for key, value in sorted(values.items())
                    if str(value).lstrip("-").isdigit())


def summarize(x):
    checks = {}

    def observe(label, detail, required=False):
        checks[label] = ("INFO" if detail else ("BLOCKED" if required else "SKIP"),
                         detail or "未读取到对应信息")

    observe("系统", " · ".join(filter(None, [x["model"], x["os"], x["kernel"]])), True)
    observe("在线 CPU", x["cpu_online"], True)
    observe("CPU 调频", numbers(x["cpu_khz"], 1000, "MHz"))
    observe("温度", numbers(x["thermal_millicelsius"], 1000, "°C"))
    for name, kib in (("系统内存", x["mem_total_kib"]), ("当前可用内存", x["mem_available_kib"])):
        observe(name, f"{kib / 1024:.0f} MiB" if kib else "", True)
    for mount, data in x["filesystems"].items():
        free = data["free_mib"]
        checks["空间 " + mount] = ("WARN" if free < 1024 else "INFO",
                                    f"{data['device']} 可用 {free} / {data['total_mib']} MiB")
    if "/" not in x["filesystems"]:
        observe("空间 /", "", True)
    usb = x["usb"]
    if usb["error"] is not None:
        checks["USB"] = ("BLOCKED", usb["error"])
    else:
        observe("USB", f"{len(usb['buses'])} 条总线，{len(usb['devices'])} 个非根设备")
    for name, errs in sorted(x["net_errors"].items()):
        speed = x["network_speed_mbps"].get(name, "")
        extra = f" {speed} Mb/s" if speed.isdigit() else ""
        observe("网口 " + name, f"{x['network_state'].get(name) or '未知'}{extra}，"
                f"累计 RX/TX 错误 {errs[0] or '—'}/{errs[1] or '—'}")
    for suffix in ("gpu", "npu", "dmc"):
        matches = [f"{name} {driver}" for name, driver in x["drivers"].items()
                   if name.lower().endswith(suffix)]
        observe(suffix.upper() + " 驱动", "，".join(matches))
    observe("RKNN 运行库", "常用库目录中发现 librknnrt.so" if x["rknn_runtime"] else "")
    observe("设备频率", numbers(x["devfreq_hz"], 1000000, "MHz"))
    observe("音频卡", "，".join(c.strip() for c in x["audio_cards"]))
    observe("HDMI", "，".join(f"{k} {v or '未知'}" for k, v in x["hdmi"].items()))
    if x["missing_required_reads"]:
        checks["必需字段"] = ("BLOCKED", "，".join(e["path"] for e in x["missing_required_reads"]))
    return checks


def validate_history(entry):
    if (not isinstance(entry, dict) or entry.get("kind") != "health"
            or entry.get("source") not in ("ssh", "local")):
        raise ValueError("基线须为实机体检记录")
    return validate_scan(dict(entry, kind="scan"))


def history(root, board, reference):
    if not reference:
        return None
    if reference != "latest":
        if not re.fullmatch("[a-f0-9]{32}", reference):
            raise ValueError("请指定 32 位记录编号或 latest")
        entry = json.loads((root / reference / "result.json").read_text(encoding="utf-8"))
        validate_history(entry)
        if entry["run_id"] != reference or entry["board"] != board:
            raise ValueError("基线与指定板卡或编号不符")
        return entry
    candidate = None
    for path in root.glob("*/result.json"):
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
            date = validate_history(entry)
            if entry["board"] == board and entry["run_id"] == path.parent.name:
                if candidate is None or date > candidate[0]:
                    candidate = date, entry
        except (ValueError, OSError, KeyError, TypeError):
            continue
    if candidate is None:
        raise ValueError("没有可比较的体检记录，请先运行一次不带基线的 health")
    return candidate[1]


def compare(old, new):
    if (validate_history(old) >= validate_history(new) or old["board"] != new["board"]
            or old["run_id"] == new["run_id"]):
        raise ValueError("基线不属于同一板卡或时间顺序有误")
    a, b = old["inventory"], new["inventory"]
    if not a["compatible"] or a["compatible"][:1] != b["compatible"][:1]:
        raise ValueError("基线板型未知或不匹配")
    changes = []

    def diff(key, before, after, level="WARN"):
        if before != after:
            changes.append((level, f"{key}　{before} → {after}"))

    for key in ("kernel", "os", "cpu_online", "mem_total_kib", "rknn_runtime", "audio_cards"):
        diff(key, a[key], b[key])
    for key in ("drivers", "hdmi", "uart_nodes", "network_state", "network_speed_mbps"):
        for name in sorted(set(a[key]) | set(b[key])):
            diff(name + " " + key, a[key].get(name), b[key].get(name))
    if a["usb"]["error"] is not None or b["usb"]["error"] is not None:
        changes.append(("BLOCKED", "USB 基线或当前采集不完整"))
    else:
        diff("USB 总线", a["usb"]["buses"], b["usb"]["buses"])
        before, now = a["usb"]["devices"], b["usb"]["devices"]
        for port in sorted(set(before) | set(now)):
            diff("USB " + port, before.get(port), now.get(port), "FAIL" if port in before else "INFO")
    for name, counters in a["net_errors"].items():
        for direction, i in (("RX", 0), ("TX", 1)):
            first, last = counters[i], b["net_errors"].get(name, ["", ""])[i]
            if first.isdigit() and last.isdigit() and int(last) > int(first):
                changes.append(("WARN", f"{name} {direction} 错误计数 {first} → {last}"))
    for name, data in a["filesystems"].items():
        if name not in b["filesystems"]:
            changes.append(("WARN", name + " 挂载点消失"))
        else:
            diff(name + " 可用 MiB", data["free_mib"], b["filesystems"][name]["free_mib"], "INFO")
    for name in ("CPU 计算", "内存抽测", "文件读写"):
        if name in old["checks"] and name in new["checks"]:
            diff(name, old["checks"][name][1], new["checks"][name][1], "INFO")
        elif name in old["checks"]:
            changes.append(("INFO", name + " 本轮未执行"))
    return changes


def health(board, root, host=None, port=22, reference=None, active=False):
    root = Path(root)
    if active and host:
        raise ValueError("主动测试只支持在目标板本地运行")
    base = history(root, board, reference)
    item = scan(board, host, port)
    validate_scan(item)
    x = item["inventory"]
    checks = summarize(x)
    item.update(kind="health", checks=checks, baseline=base["run_id"] if base else None)
    if active:
        root.mkdir(exist_ok=True, parents=True)
        checks.update(exercise(x, root))
    changes = compare(base, item) if base else []
    levels = {level for level, _ in [*checks.values(), *changes]}
    verdict = next((v for v in ("ERROR", "FAIL", "BLOCKED", "WARN") if v in levels), "PASS")
    reason = {"ERROR": "执行器异常", "FAIL": "发现测试失败或原 USB 设备未保持",
              "BLOCKED": "部分必要信息或测试条件缺失", "WARN": "有变化或容量告警，需复核",
              "PASS": "本轮已执行的检查未发现异常"}[verdict]
    return dict(item, verdict=verdict, reason=reason, changes=changes, active=active)
