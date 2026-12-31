"""Repeat bounded, passive observations against one fixed baseline."""
import re
import threading

from .core import record, scan

TARGETS = {"usb": "USB 枚举", "network": "eth0 链路", "cpu": "在线 CPU",
           "disk": "分区空间", "temperature": "SoC 温度"}
RANK = ["PASS", "WARN", "BLOCKED", "FAIL", "ERROR"]


def validate(plan):
    if not isinstance(plan, dict) or set(plan) != {"targets", "count", "interval"}:
        raise ValueError("计划格式无效")
    keys = plan["targets"]
    if (not isinstance(keys, list) or not keys or not all(isinstance(k, str) and k in TARGETS for k in keys)
            or len(keys) != len(set(keys)) or type(plan["count"]) is not int
            or not 2 <= plan["count"] <= 60 or type(plan["interval"]) is not int
            or not 1 <= plan["interval"] <= 30):
        raise ValueError("计划参数超出范围")
    return plan


def propose(question):
    if not re.search(r"回归|稳定性测试|连续.*(?:次|轮)|反复测试", question):
        return None
    if re.search("报告|记录|结果|为什么|解释|怎么做|取消|停止|不要|删除|重启|关机|格式化|烧录|sudo", question, re.I):
        return None
    rules = ("usb|集线器|U盘", "网口|以太|网线|eth0|网络", "cpu|核心|处理器",
             "磁盘|空间|存储|分区|userdata", "温度|散热|发热")
    keys = [k for k, rule in zip(TARGETS, rules) if re.search(rule, question, re.I)]
    def number(unit, default):
        m = re.search(r"(\d+)\s*" + unit, question)
        return int(m[1]) if m else default
    return dict(targets=keys or list(TARGETS), count=number("[次轮]", 5), interval=number("秒", 2))


def explicit_request(question, plan):
    """Only an unambiguous, short read-only instruction can bypass the plan dialog."""
    target = r"(?:usb|网口|以太网|eth0|网络|cpu|磁盘|分区|温度|全部项目)"
    pattern = (rf"(?:请|帮我|请帮我)?(?:开始|执行|运行)?{target}(?:(?:和|及|、|与|\+){target})*"
               r"(?:自动)?回归(?:测试)?\d+[轮次][，,]?(?:间隔|每隔)\d+秒[。！!]?")
    return (bool(re.fullmatch(pattern, re.sub(r"\s+", "", question), re.I))
            and 2 <= plan["count"] <= 60 and 1 <= plan["interval"] <= 30
            and plan["count"] * plan["interval"] <= 180
            and ("全部项目" not in question or len(plan["targets"]) == len(TARGETS)))


def describe(plan):
    names = "、".join(TARGETS[key] for key in plan["targets"])
    return f"{names}，{plan['count']} 轮，间隔 {plan['interval']} 秒"


def job_status(job, pending=None):
    if job and job.get("kind") in ("diagnosis","development","agent") and (job["running"] or not pending):
        prefix = {"development":"开发任务 ","diagnosis":"诊断任务 ","agent":"Agent 任务 "}[job["kind"]] + job["id"][:8] + " · "
        if job["running"]:
            return prefix + ("正在停止" if job.get("stopping") else job["phase"])
        if job.get("error"):
            return prefix + job["error"]
        return prefix + job["verdict"] + " · " + job["reason"] + "。报告 " + job["result"][:8]
    if job and job["running"]:
        detail = "正在停止" if job.get("stopping") else "正在运行"
        text = (f"任务 {job['id'][:8]} {detail}，已采集 {job['done']}/{job['total']} 轮。"
                f"\n{describe(job['plan'])}。")
        return text + ("发现异常，已安排追加复测。" if job["retry"] else "")
    if pending:
        validate(pending)
        return f"尚未开始，计划正在等待确认。{describe(pending)}。\n回复“确认开始”或点击“查看计划”继续。"
    if not job:
        return "当前控制台没有运行中的回归任务。可在测试记录中查看以往报告。"
    if job.get("error"):
        return f"任务 {job['id'][:8]} 未完成。{job['error']}。"
    status = "已停止" if job["verdict"] == "CANCELLED" else "已完成"
    return (f"最近的控制台任务 {job['id'][:8]} {status}，{job['verdict']}。"
            f"\n{describe(job['plan'])}。{job['reason']}。报告 {job['result'][:8]}。")


def extract(x, interface="eth0"):
    return dict(usb=x["usb"], cpu=x["cpu_online"],
                disk={k: v["free_mib"] for k, v in x["filesystems"].items()},
                temperature=x["thermal_millicelsius"].get("soc-thermal"),
                network=dict(state=x["network_state"].get(interface), speed=x["network_speed_mbps"].get(interface),
                             errors=x["net_errors"].get(interface)))


def assess(key, base, value, interface="eth0"):
    if key == "usb":
        if base["error"] is not None or value["error"] is not None:
            return "BLOCKED", "USB 采集不完整"
        old, new = base["devices"], value["devices"]
        changed = [port for port in old if old[port] != new.get(port)]
        if changed:
            return "FAIL", "端口丢失或标识变化 " + "、".join(changed)
        if not base["buses"] or not value["buses"]:
            return "BLOCKED", "未读到 USB 总线"
        if old != new or base["buses"] != value["buses"]:
            return "WARN", "总线或设备数量变化"
        return "PASS", f"{len(new)} 个非根设备，{len(value['buses'])} 条总线"
    if key == "network":
        if not value["state"] or not base["state"]:
            return "BLOCKED", "未检测到 "+interface
        if value["state"] != "up":
            return "FAIL", interface+" "+value["state"]
        old, new = base["errors"], value["errors"]
        if not old or not new or not all(v and v.isdigit() for v in old+new):
            return "BLOCKED", "错误计数缺失"
        if old != new:
            return "WARN", f"RX/TX 错误计数 {old} → {new}"
        if base["speed"] != value["speed"] or base["state"] != value["state"]:
            return "WARN", "链路状态或协商速率变化"
        speed = value["speed"]
        return "PASS", "链路在线，错误计数不变" + (f"，{speed} Mb/s" if speed and speed.isdigit() else "")
    if key == "disk":
        missing = set(base) - set(value)
        if missing:
            return "FAIL", "挂载点丢失 " + "、".join(sorted(missing))
        if "/" not in base or "/" not in value:
            return "BLOCKED", "根分区信息缺失"
        return ("WARN" if min(value.values()) < 1024 else "PASS",
                "，".join(f"{k} 可用 {v} MiB" for k, v in value.items()))
    if not base or not value:
        return "BLOCKED", "观测缺失"
    if key == "cpu":
        return ("PASS", value) if base == value else ("WARN", f"{base} → {value}")
    if not all(str(v).lstrip("-").isdigit() for v in (base, value)):
        return "BLOCKED", "温度格式异常"
    delta = (int(value)-int(base))/1000
    return ("WARN" if delta >= 10 else "PASS", f"{int(value)/1000:.1f} °C，相对基线 {delta:+.1f} °C")


def run(board, plan, baseline=None, stop=None, progress=None, interface="eth0"):
    validate(plan)
    cancel = stop or threading.Event()
    keys = plan["targets"]
    base = None
    if baseline is not None:
        if (baseline["board"] != board or baseline["kind"] != "regression" or baseline["source"] != "local"
                or baseline["verdict"] != "PASS" or baseline["metrics"]["plan"]["targets"] != keys):
            raise ValueError("需要同一板卡及项目的通过记录")
        base = baseline["metrics"]["samples"][0]["values"]
    samples, checks = [], {}
    item = record(board, "local", "regression", metrics=dict(plan=plan, samples=samples,
                  reference=baseline["run_id"] if baseline else None), checks=checks)
    retry = False
    for i in range(plan["count"]+1):
        if i == plan["count"] and not retry:
            break
        if cancel.is_set() or (i and cancel.wait(plan["interval"])):
            break
        snap = scan(board)
        data = extract(snap["inventory"], interface)
        values = {k: data[k] for k in keys}
        if base is None:
            base = values
        findings = {}
        for key in keys:
            level, detail = assess(key, base[key], values[key], interface)
            label = TARGETS[key].replace("eth0",interface)
            findings[label] = [level, detail]
            if level != "PASS":
                retry = True
            if label not in checks or RANK.index(level) >= RANK.index(checks[label][0]):
                checks[label] = [level, f"第 {i+1} 轮 · {detail}"]
        samples.append(dict(utc=snap["utc"], values=values, findings=findings, retry=i == plan["count"]))
        if progress:
            progress(i+1, plan["count"] + int(retry), retry)
    stopped = len(samples) < plan["count"] + int(retry)
    worst = max((x[0] for x in checks.values()), key=RANK.index, default="BLOCKED")
    verdict = "CANCELLED" if stopped else worst
    reason = f"{len(keys)} 项 · {len(samples)} 轮"
    if stopped:
        reason += "，已停止，保留已有采样"
    elif retry:
        recovered = all(x[0] == "PASS" for x in samples[-1]["findings"].values())
        reason += "，追加复测已恢复，保留异常" if recovered else "，追加复测仍有异常"
    else:
        reason += "，采样点未见异常"
    return dict(item, verdict=verdict, reason=reason)
