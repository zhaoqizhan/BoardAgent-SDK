"""Translate a short request into allowlisted observations. Never run model-supplied code."""
import json
import os
import re
import threading
from time import monotonic
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.parse import urlsplit

TOOLS = {
    "temperature": "温度、发热、散热",
    "memory": "内存、RAM、DDR",
    "cpu": "CPU、处理器、核心、负载",
    "disk": "磁盘、空间、存储、分区",
    "network": "网口、网线、以太网速率",
    "usb": "USB 外设",
    "uart": "串口、调试口",
    "accelerator": "NPU、GPU、RKNN、神经网络推理",
    "display": "HDMI、音频、显示器",
    "board": "开发板型号、系统版本、内核",
    "history": "查看最后一次体检报告",
    "check": "请求一次新的板级体检",
    "compare": "与上次比较、复测",
    "help": "其他话题或不能执行的操作",
}
RULES = {
    "temperature": "温度|发热|热不热|几度|烫",
    "memory": "内存|ram|ddr",
    "cpu": "cpu|处理器|核心|负载",
    "disk": "空间|磁盘|存储|分区|emmc",
    "network": "(?<!神经)网络|网口|以太|网线|eth0|网速",
    "usb": "usb", "uart": "uart|串口|调试口",
    "accelerator": "npu|gpu|rknn|推理环境|神经网络",
    "display": "hdmi|音频|显示器|声卡",
    "board": "型号|系统版本|内核|什么板|啥系统|什么系统",
}
MODEL = os.environ.get("BOARDAGENT_MODEL", "Qwen3-0.6B")
BASE = os.environ.get("BOARDAGENT_API_BASE", "http://127.0.0.1:8181/v1").rstrip("/")
LOCK = threading.Lock()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def plan(question, previous):
    url = urlsplit(BASE)
    local = url.hostname in ("127.0.0.1", "localhost", "::1")
    if not local and (url.scheme != "https" or os.environ.get("BOARDAGENT_REMOTE") != "yes"):
        raise ValueError("remote provider not enabled")
    if url.scheme not in ("https", "http") or url.username or url.query or url.fragment:
        raise ValueError("invalid endpoint")
    labels = dict(zip(("温度","内存","CPU","磁盘","网口","USB","串口","AI加速器","音视频",
                       "系统信息","历史报告","新体检","对比","其他"), TOOLS))
    choices = {"type": "array", "items": {"type": "string", "enum": list(labels)},
               "minItems": 1, "maxItems": 3}
    schema = {"type": "object", "properties": {"tools": choices}, "required": ["tools"],
              "additionalProperties": False}
    system = ("你只做板卡工具分类。选择能回答用户问题的最少工具，多个问题最多选三个。"
              '仅输出JSON。例子：还有多少地方可以存录像→{"tools":["磁盘"]}，板子热吗→{"tools":["温度"]}，'
              '网线接着吗→{"tools":["网口"]}，查看U盘→{"tools":["USB"]}，内存和核心→{"tools":["内存","CPU"]}。'
              "对于无关请求只选其他。\n"
              + "\n".join(f"{k}={TOOLS[v]}" for k, v in labels.items()))
    payload = dict(model=MODEL, temperature=0, max_tokens=48, stream=False,
                   messages=[{"role":"system","content":system},
                             {"role":"user","content":question+"\n/no_think"}],
                   response_format={"type":"json_schema","json_schema":{"name":"plan","schema":schema}})
    headers = {"Content-Type":"application/json"}
    if os.environ.get("BOARDAGENT_API_KEY"):
        headers["Authorization"] = "Bearer " + os.environ["BOARDAGENT_API_KEY"]
    req = Request(BASE+"/chat/completions", data=json.dumps(payload).encode(), headers=headers)
    with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=12) as response:
        msg = json.loads(response.read(65536))["choices"][0]["message"]["content"]
    parsed = json.loads(msg)
    if not isinstance(parsed, dict) or set(parsed) != {"tools"}:
        raise ValueError("unexpected response")
    selected = parsed["tools"]
    if (not isinstance(selected, list) or not 1 <= len(selected) <= 3
            or not all(isinstance(x, str) and x in labels for x in selected)):
        raise ValueError("unknown tool")
    return list(dict.fromkeys(labels[x] for x in selected))


def route(question, previous):
    if re.search("重启|关机|烧录|清空|删除|格式化|执行命令|sudo|reboot|shutdown", question, re.I):
        return ["help"], "操作限制"
    if re.search("上次.*(对比|比较|变化|区别)|对比|比较|复测", question):
        return ["compare"], "本地规则"
    if re.search("报告|记录|历史|上次.*结果", question):
        return ["history"], "本地规则"
    if re.search("体检|自检|全面检查", question):
        return ["check"], "本地规则"
    if previous and re.fullmatch(r"(现在呢|再查一次|再查一下|再看看|再来一次)[？?。]?", question):
        return previous, "会话上下文"
    try:
        chosen = plan(question, previous)
        mode = MODEL
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        chosen, mode = [], "规则回退"
    matches = [k for k, rule in RULES.items() if re.search(rule, question, re.I)]
    if matches and not set(matches[:3]).issubset(chosen):
        return matches[:3], "规则校正" if chosen else mode
    if matches and len(chosen) > len(matches):
        return matches[:3], "规则校正"
    return chosen or ["help"], mode


def explain(tool, x, sample):
    if tool == "temperature":
        return f"SoC 当前温度 {sample['temp']} °C。" if sample["temp"] is not None else "没有取得 SoC 温度。"
    if tool == "cpu":
        used = str(sample["cpu"])+"%" if sample["cpu"] is not None else "采样中"
        return f"CPU 使用率 {used}，在线核心编号 {x['cpu_online'] or '未知'}。"
    if tool == "memory":
        avail, total = x["mem_available_kib"], x["mem_total_kib"]
        return f"内存可用 {avail/1048576:.2f} / {total/1048576:.2f} GiB。" if total and avail is not None else "未取得内存数据。"
    if tool == "disk":
        return "\n".join(f"{k} 可用 {v['free_mib']/1024:.2f} GiB" for k,v in x["filesystems"].items()) or "未读取到分区。"
    if tool == "network":
        return "\n".join(k+" "+v+("，协商 "+x["network_speed_mbps"][k]+" Mb/s"
                         if x["network_speed_mbps"].get(k,"").isdigit() else "")
                         for k,v in x["network_state"].items() if k!="lo") or "未读取到网口。"
    if tool == "usb":
        if x["usb"]["error"]:
            return "USB 读取不完整，无法判断。"
        return "\n".join("USB "+k+" · "+v for k,v in x["usb"]["devices"].items()) or "未枚举到 USB 设备。"
    if tool == "uart":
        return ("控制台 "+("、".join(x["console_clues"]["active"]) or "未知")+"，串口节点 "
                +("、".join(sorted(x["uart_nodes"])) or "未知")+"。未发送数据。")
    if tool == "accelerator":
        return ("驱动 "+("、".join(x["drivers"].values()) or "未知")+"。RKNN 运行库"
                +("已发现" if x["rknn_runtime"] else "未检测到")+"，未执行推理。")
    if tool == "display":
        return ("HDMI "+("、".join(x["hdmi"].values()) or "未知")+"。声卡 "+("、".join(x["audio_cards"]) or "未检测到"))
    if tool == "board":
        return " · ".join(v for v in (x["model"],x["os"],x["kernel"]) if v) or "型号未知。"
    return "支持查询板卡状态、系统资源和外设，查看最近体检，或申请体检和对比。没有执行其他操作。"


def ask(app, body):
    if not isinstance(body, dict):
        raise ValueError()
    q, previous = body.get("question"), body.get("previous", [])
    if (not isinstance(q,str) or not 1 <= len(q.strip()) <= 120
            or not isinstance(previous,list) or len(previous)>3
            or any(not isinstance(k,str) or k not in TOOLS for k in previous)):
        raise ValueError()
    if not LOCK.acquire(blocking=False):
        raise RuntimeError("busy")
    try:
        start = monotonic()
        state = app.status()
        tools, mode = route(q.strip(), previous)
        action = next((k for k in tools if k in ("check","compare","history")), None)
        if action:
            tools = [action]
        if action in ("check","compare"):
            text = "请确认体检范围。尚未执行测试。"
        elif action == "history":
            last = next((r for r in app.listing() if r["kind"]=="health"),None)
            text = f"最近体检 {last['verdict']} · {last['reason']}" if last else "尚无体检记录。"
        else:
            text = "\n".join(explain(t,state["inventory"],state["samples"][-1]) for t in tools)
        return dict(answer=text,tools=tools,mode=mode,action=action,
                    observed_at=state["samples"][-1]["time"], elapsed_ms=round(1000*(monotonic()-start)))
    finally:
        LOCK.release()
