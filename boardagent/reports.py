"""Keep each observation and decision in a new directory."""
import json
from pathlib import Path
from html import escape

from .core import validate_scan


def render(result):
    source = {"demo": "模拟数据，未连接硬件", "ssh": "SSH 采集", "local": "板端采集"}[result["source"]]
    rows = [f'# {result["board"]} · {result["kind"]}', "", f'**{source}**　{result["utc"]}', ""]
    if result["kind"] == "health":
        rows += [f'**{result["verdict"]}**　{result["reason"]}', "",
                 "主动抽测" if result["active"] else "只读检查", ""]
        def safe(value):
            return escape(value).replace("|", "｜").replace("\n", " ")
        if result["baseline"]:
            rows += ["## 对比记录 " + result["baseline"], ""]
            rows += [f"- {level}　{safe(msg)}" for level, msg in result["changes"]] or ["可比项未变化。"]
            rows += [""]
        rows += ["| 项目 | 结果 | 证据 |", "|---|---|---|"]
        for name, (level, msg) in result["checks"].items():
            rows.append(f"| {safe(name)} | {level} | {safe(msg)} |")
        rows += ["", "INFO 为观测值，SKIP 表示未检测到对应资源。驱动和运行库可见不能证明推理、渲染或音视频功能。",
                 "短时抽测受系统负载及缓存影响。协商速率不代表吞吐量。"]
    elif result["kind"] == "development":
        metrics = result["metrics"]
        rows += [f'**{result["verdict"]}**　{result["reason"]}', "",
                 "源文件 " + (", ".join(metrics["saved"]) if isinstance(metrics.get("saved"), list)
                              else str(metrics.get("saved", metrics["name"]))), ""]
        for i, run in enumerate(metrics["attempts"], 1):
            rows += [f'## 第 {i} 次 · 退出码 {run["exit"]} · {run["seconds"]} s', "",
                     "~~~text", (run["error"] or run["output"]).replace("~~~","～"), "~~~", ""]
        rows += ["PASS 表示程序退出码为 0，检查覆盖范围取决于源码。各版本源码与快照见 result.json。"]
    elif result["kind"] in ("diagnosis","agent"):
        metrics = result["metrics"]
        rows += [f'**{result["verdict"]}**　{result["reason"]}', "", "## 执行过程", ""]
        for action in metrics["trace"]:
            rows.append(f'- {action["seconds"]} s · {escape(action["title"])}　{escape(action["detail"])}')
        if result["checks"]:
            rows += ["", "## 实测记录", ""]
        for name, (level, msg) in result["checks"].items():
            rows.append(f"- {name} · {level}　{escape(msg)}")
        if metrics.get("analysis"):
            rows += ["", "## 模型解读", "", "~~~text", metrics["analysis"].replace("~~~", "～"), "~~~"]
    elif result["kind"] == "regression":
        metrics = result["metrics"]
        rows += [f'**{result["verdict"]}**　{result["reason"]}', "",
                 "比较基线　" + (metrics["reference"] or "本次首轮"),
                 f'采样间隔　{metrics["plan"]["interval"]} 秒', "",
                 "| 轮次 | UTC | 项目 | 判定 | 观测 |", "|---|---|---|---|---|"]
        for i, sample in enumerate(metrics["samples"], 1):
            for label, (level, message) in sample["findings"].items():
                text = escape(message).replace("|", "｜").replace("\n", " ")
                name = "追加复测" if sample["retry"] else str(i)
                rows.append(f'| {name} | {sample["utc"]} | {label} | {level} | {text} |')
        rows += ["", "只反映采样时刻的状态，未测试传输性能或施加负载。"]
    elif result["kind"] == "scan":
        x = result["inventory"]
        for key, name in (("model", "板型"), ("compatible", "兼容标识"), ("os", "系统"),
                          ("kernel", "内核"), ("mem_total_kib", "内存 KiB"),
                          ("selected_device_names", "设备节点")):
            val = x.get(key)
            if isinstance(val, list):
                val = "、".join(val) if val else "未发现"
            rows.append(f'- {name}　{escape(str(val or "未知"))}')
        rows += ["", "## 运行状态与 UART 映射", "", "~~~json",
                 json.dumps({k: x.get(k) for k in ("cpu_online", "thermal_millicelsius", "network_state",
                            "network_speed_mbps", "devfreq_hz", "uart_nodes", "serial_aliases")},
                            ensure_ascii=False, indent=2),
                 "~~~", "", "## 控制台线索", "", "~~~json",
                 json.dumps(x["console_clues"], indent=2, ensure_ascii=False), "~~~",
                 "", "## USB 枚举", ""]
        usb = x["usb"]
        if usb["error"] is not None:
            rows.append("采集不完整　" + usb["error"])
        elif not usb["devices"]:
            rows.append("未发现外接设备" if usb["buses"] else "未发现 USB 总线")
        else:
            rows += ["| 总线与端口 | VID:PID |", "|---|---|"]
            rows.extend(f"| {p} | {v} |" for p, v in usb["devices"].items())
        if x["missing_required_reads"]:
            rows += ["", "未读取到以下信息", ""]
            rows.extend(f'- {e["path"]} ({e["error"]})' for e in x["missing_required_reads"])
        rows += ["", "枚举仅表明系统发现了设备。未验证数据收发，也未批准串口写入。"]
    else:
        rows += [f'**{result["verdict"]}**　{result["reason"]}', ""]
        if result["kind"] == "usb-stability":
            m = result["metrics"]
            rows += [f'基线　{m["baseline"]}', "", "| UTC | 端口与标识 |", "|---|---|"]
            for sample in m["samples"]:
                view = " · ".join(f"{k} {v}" for k, v in sample["devices"].items())
                rows.append(f'| {sample["utc"]} | {sample["error"] or view or "空"} |')
            rows += ["", "仅观测采样时刻的枚举，不能排除间隔内的瞬时掉线。"]
        elif result["kind"].startswith("usb-"):
            rows += [f'目标拓扑端口　{result["port"]}', "", "| 记录 | VID:PID | 内核 |", "|---|---|---|"]
            for rid, usb_id, kernel in zip(result["inputs"], result["observed"], result["kernels"]):
                rows.append(f'| {rid} | {usb_id or "—"} | {escape(kernel or "未知")} |')
            rows += ["", "只比较拓扑位置与 VID:PID，同型号设备可能共享标识。"]
        else:
            rows += ["~~~json", json.dumps(result["metrics"], ensure_ascii=False, indent=2), "~~~"]
    return "\n".join(rows) + "\n"


def save(result, root=Path("runs")):
    if result["kind"] == "scan":
        validate_scan(result)
    directory = Path(root) / result["run_id"]
    directory.mkdir(parents=True, exist_ok=False)
    (directory / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n",
                                            encoding="utf-8")
    (directory / "report.md").write_text(render(result), encoding="utf-8")
    if result["kind"] in ("diagnosis","agent") and result["metrics"].get("skill"):
        (directory / "skill.json").write_text(json.dumps(result["metrics"]["skill"], indent=2), encoding="utf8")
    return directory


def load_scan(path):
    path = Path(path)
    if path.is_dir():
        path = path / "result.json"
    item = json.loads(path.read_text(encoding="utf-8"))
    validate_scan(item)
    return item
