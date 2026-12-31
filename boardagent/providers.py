"""Board-owned cloud profiles. Never expose credentials or raw upstream errors."""
import http.client
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import tempfile
import threading
from time import monotonic
from urllib.parse import urlsplit


class ProviderError(ValueError):
    """Safe to display to the console."""


class Changed(ProviderError):
    pass


def endpoint(base, gateway=None):
    if gateway and base == gateway["base"]:
        return urlsplit(base)
    if not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?(?:/[\w./~-]*)?", base, re.ASCII):
        raise ProviderError("请填写公网 HTTPS Base URL，去掉参数和凭据")
    url = urlsplit(base)
    if (not url.hostname or "." not in url.hostname or url.port == 0
            or ".." in url.path or url.path.endswith(("/chat/completions", "/messages", "/models", "/responses"))):
        raise ProviderError("请核对 Base URL，不需要填写具体接口路径")
    try:
        addr = ipaddress.ip_address(url.hostname)
    except ValueError:
        return url
    check_public(addr)
    return url


def check_public(addr):
    if not addr.is_global or addr.is_multicast or addr.is_reserved:
        raise ProviderError("云端接口仅允许公网地址")


class PublicHTTPS(http.client.HTTPSConnection):
    def connect(self):
        # Resolve once and connect to the checked address, preserving TLS hostname checks.
        candidates = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)
        for _, _, _, _, peer in candidates:
            addr = ipaddress.ip_address(peer[0])
            check_public(getattr(addr, "ipv4_mapped", None) or addr)
        end = monotonic() + self.timeout
        for family, kind, proto, _, peer in candidates:
            sock = socket.socket(family, kind, proto)
            try:
                sock.settimeout(max(.1, end - monotonic()))
                sock.connect(peer)
            except OSError:
                sock.close()
                if monotonic() >= end:
                    break
                continue
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
            return
        raise OSError("connection failed")


def load_gateway(path):
    """Only the board administrator can authorize one exact LAN Responses endpoint."""
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf8"))
    base = data["base"]
    if not re.fullmatch(r"http://[0-9.]+:[0-9]{1,5}/v1", base):
        raise ProviderError("网关需指定内网 IPv4、端口和 /v1")
    url = urlsplit(base)
    addr = ipaddress.IPv4Address(url.hostname)
    if not url.port or not any(addr in ipaddress.ip_network(net) for net in
                               ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
        raise ProviderError("网关必须是局域网地址")
    actor = data.get("actor", "")
    if not re.fullmatch(r"[A-Za-z0-9._-]{0,128}", actor):
        raise ProviderError("网关标识无效")
    return dict(base=base, actor=actor)


def read_events(response, key, delta, deadline):
    size, text, sent = 0, "", 0
    items = []
    text_done = False
    def completed():
        output = [x for x in items if isinstance(x, dict)]
        if not output and text:
            output = [dict(type="message", content=[dict(type="output_text", text=text)])]
        if not output:
            raise ProviderError("云端流中没有回答内容")
        return dict(status="completed", output=output)
    while True:
        line = response.readline(1048577)
        size += len(line)
        if not line:
            if text_done:
                return completed()
            raise ProviderError("云端流中断，未收到完整回答")
        if line.strip() == b"data: [DONE]":
            return completed()
        if monotonic() > deadline or size > 67108864 or len(line) > 8388608:
            raise ProviderError("云端流超过时间或大小限制")
        if not line.startswith(b"data:"):
            continue
        event = json.loads(line[5:])
        if not isinstance(event, dict):
            raise ProviderError("云端事件格式异常")
        kind = event.get("type")
        if kind == "response.output_text.delta":
            part = event.get("delta")
            if not isinstance(part, str) or len(text)+len(part) > 32768 or key in text+part:
                raise ProviderError("云端流内容无效")
            text += part
            # Retain any suffix that could be a partial credential across two events.
            end = len(text)
            for length in range(min(len(key)-1, len(text)-sent), 0, -1):
                if text.endswith(key[:length]):
                    end -= length
                    break
            if delta and end > sent:
                delta(text[sent:end])
                sent = end
        elif kind == "response.output_text.done":
            text_done = True
        elif kind == "response.output_item.done":
            items.append(event.get("item"))
        elif kind == "response.completed":
            result = event.get("response")
            if not isinstance(result, dict):
                raise ProviderError("云端未返回完整响应")
            if not result.get("output"):
                result["output"] = items
            return result
        elif kind in ("response.failed", "error", "response.incomplete"):
            raise ProviderError("云端生成未完成，请检查输出上限或网关状态")


def request(profile, path, payload=None, timeout=18, *, delta=None):
    gateway = profile.get("_gateway") if profile["protocol"] == "responses" else None
    url = endpoint(profile["base"], gateway)
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    stream = bool(payload and payload.get("stream"))
    if stream:
        headers["Accept"] = "text/event-stream"
    deadline = monotonic()+timeout
    if profile["protocol"] == "anthropic":
        headers.update({"x-api-key": profile["key"], "anthropic-version": "2023-06-01"})
    else:
        headers["Authorization"] = "Bearer " + profile["key"]
    if url.scheme == "http":
        if gateway["actor"]:
            headers["x-openai-actor-authorization"] = gateway["actor"]
        conn = http.client.HTTPConnection(url.hostname, url.port, timeout=timeout)
    else:
        conn = PublicHTTPS(url.hostname, url.port, timeout=timeout, context=ssl.create_default_context())
    stage = "连接或发送请求"
    try:
        conn.request("POST" if payload else "GET", url.path + path,
                     json.dumps(payload).encode() if payload else None, headers)
        stage = "等待响应头"
        with conn.getresponse() as response:
            code = response.status
            if code != 200:
                hint = {401: "密钥无效", 403: "无权限", 404: "请核对接口路径和模型",
                        429: "限流或额度不足"}.get(code, "请核对端点、模型和协议")
                raise ProviderError(f"云端 HTTP {code}，{hint}")
            stage = "读取响应正文"
            if stream and "text/event-stream" in response.getheader("Content-Type",""):
                stage = "等待流式事件"
                result = read_events(response, profile["key"], delta, deadline)
            else:
                raw = response.read(1048577)
                if len(raw) > 1048576:
                    raise ProviderError("云端响应过大")
                result = json.loads(raw)
            if not isinstance(result, dict) or profile["key"] in json.dumps(result, ensure_ascii=False):
                raise ProviderError("云端响应无效")
            return result
    except ProviderError:
        raise
    except (TimeoutError, socket.timeout):
        raise ProviderError(f"云端{stage}超时（{timeout:g} 秒），请稍后重试或缩短问题") from None
    except socket.gaierror:
        raise ProviderError("云端域名解析失败，请检查地址和 DNS") from None
    except ssl.SSLError:
        raise ProviderError("云端 TLS 握手或证书校验失败") from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ProviderError("云端响应不是有效的 JSON，请检查网关和接口协议") from None
    except (ConnectionError, http.client.IncompleteRead):
        raise ProviderError(f"云端{stage}时连接失败或中断") from None
    except (OSError, ValueError, http.client.HTTPException, RecursionError):
        raise ProviderError("云端连接或响应异常，请检查网络、证书和接口") from None
    finally:
        conn.close()


EFFORTS = ("low", "medium", "high", "xhigh", "max")


def complete(profile, system, messages, timeout=18, *, max_tokens=1536, delta=None,
             stream_long=True):
    payload = {"model": profile["model"], "max_tokens": max_tokens}
    try:
        if profile["protocol"] == "responses":
            payload = dict(model=profile["model"], instructions=system, input=messages,
                           max_output_tokens=max_tokens, store=False, stream=False)
            effort = profile.get("effort")
            if effort:
                payload["reasoning"] = {"effort": effort}
                payload["max_output_tokens"] = max(4096, max_tokens)
            if (stream_long and profile.get("_gateway") and
                    profile["base"] == profile["_gateway"]["base"] and timeout >= 80):
                payload["stream"] = True
                result = request(profile, "/responses", payload, timeout, delta=delta)
            else:
                result = request(profile, "/responses", payload, timeout)
            reasoning = result.get("reasoning")
            if effort and isinstance(reasoning, dict) and reasoning.get("effort", effort) != effort:
                raise ProviderError("网关返回的推理档位不同，请改用默认档")
            if result.get("status", "completed") != "completed":
                details = result.get("incomplete_details")
                if isinstance(details, dict) and details.get("reason") == "max_output_tokens":
                    raise ProviderError("回答达到输出上限，请分段提问或降低推理强度")
                raise ProviderError("Responses 未完成回答")
            text = "\n".join(part["text"] for item in result["output"] if item["type"] == "message"
                             for part in item["content"] if part["type"] == "output_text")
        elif profile["protocol"] == "anthropic":
            payload.update(system=system, messages=messages)
            result = request(profile, "/messages", payload, timeout)
            text = "\n".join(b["text"] for b in result["content"] if b["type"] == "text")
        else:
            if urlsplit(profile["base"]).hostname == "api.openai.com":
                payload["max_completion_tokens"] = payload.pop("max_tokens")
            payload.update(messages=[dict(role="system", content=system)] + messages)
            result = request(profile, "/chat/completions", payload, timeout)
            text = result["choices"][0]["message"]["content"]
        if isinstance(text, str) and 0 < len(text.strip()) <= 32768:
            return text.strip()
    except (KeyError, IndexError, TypeError):
        pass
    raise ProviderError("模型未返回可用文本，请检查协议和模型名称")


def field(data, key, limit, optional=False):
    value = data.get(key, "")
    if not isinstance(value, str) or len(value) > limit or not value.isprintable():
        raise ProviderError("配置字段格式无效")
    if not optional and not value.strip():
        raise ProviderError("请填写完整配置")
    return value.strip()


def validate(data, old=None, listing=False, gateway=None):
    profile = dict(name=field(data, "name", 50), base=field(data, "base", 300).rstrip("/"),
                   protocol=field(data, "protocol", 12), model=field(data, "model", 160, listing))
    endpoint(profile["base"], gateway if profile["protocol"] == "responses" else None)
    if profile["protocol"] not in ("openai", "anthropic", "responses"):
        raise ProviderError("不支持此接口协议")
    key = field(data, "key", 2048, True)
    if not key and old:
        if any(profile[k] != old[k] for k in ("base", "protocol")):
            raise ProviderError("地址或协议变更后必须重新输入密钥")
        key = old["key"]
    if not re.fullmatch(r"[!-~]{6,2048}", key) or any(key in v for v in profile.values()):
        raise ProviderError("请仅在 API Key 栏输入有效密钥")
    effort = data.get("effort", "")
    if "effort" not in data and old and all(old[k] == profile[k] for k in ("base", "protocol", "model")):
        effort = old.get("effort", "")
    if effort != "":
        if profile["protocol"] != "responses" or effort not in EFFORTS:
            raise ProviderError("推理强度无效")
        profile["effort"] = effort
    return dict(profile, key=key)


class Profiles:
    def __init__(self, path):
        self.path = path
        self.gateway = load_gateway(path.with_name("gateway.json"))
        self.lock = threading.RLock()
        self.data = dict(mode="local", active="", profiles={}, revision="initial")
        if path.exists():
            self.data = json.loads(path.read_text(encoding="utf8"))

    def public(self):
        with self.lock:
            rows = [dict(id=i, effort=p.get("effort", ""), **{k: p[k] for k in ("name", "base", "protocol", "model")})
                    for i, p in self.data["profiles"].items()]
            return dict(profiles=rows, active=self.data["active"], mode=self.data["mode"],
                        revision=self.data["revision"])

    def selection(self, revision):
        with self.lock:
            if revision != self.data["revision"]:
                raise Changed("其他页面已更新模型配置，请刷新后重试")
            profile = self.data["profiles"].get(self.data["active"])
            return self.data["mode"], dict(profile, _gateway=self.gateway) if profile else None

    def save(self, profiles, mode, active):
        data = dict(mode=mode, active=active, profiles=profiles, revision=secrets.token_hex(12))
        self.path.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".profiles-")
        try:
            with os.fdopen(fd, "w", encoding="utf8") as f:
                json.dump(data, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        self.data = data
        return self.public()

    def handle(self, body):
        with self.lock:
            self.selection(body.get("revision"))
            op, uid = body.get("op"), body.get("id", "")
            rows = self.data["profiles"].copy()
            mode, active = self.data["mode"], self.data["active"]
            if not isinstance(uid, str) or (uid and uid not in rows):
                raise ProviderError("找不到该配置")
            if op == "tune" and uid and uid == active:
                profile = rows[uid].copy()
                model = field(body, "model", 160)
                effort = body.get("effort", "")
                if profile["key"] in model or (effort != "" and (
                        profile["protocol"] != "responses" or effort not in EFFORTS)):
                    raise ProviderError("模型或推理强度无效")
                profile["model"] = model
                if effort:
                    profile["effort"] = effort
                else:
                    profile.pop("effort", None)
                if profile == rows[uid]:
                    return self.public()
                rows[uid] = profile
                return self.save(rows, mode, active)
            if op == "switch":
                mode = body.get("mode")
                if mode not in ("local", "hybrid", "cloud") or (mode != "local" and not uid):
                    raise ProviderError("请先选择一个云端配置")
                return self.save(rows, mode, uid if mode != "local" else "")
            if op == "delete" and uid:
                del rows[uid]
                if uid == active:
                    mode, active = "local", ""
                return self.save(rows, mode, active)
            if op not in ("save", "test", "models"):
                raise ProviderError("未知配置操作")
            profile = validate(body["profile"], rows.get(uid), op == "models", self.gateway)
            if op == "save":
                if not uid and len(rows) >= 32:
                    raise ProviderError("最多保存 32 组云端配置")
                if uid and uid == active and any(rows[uid][k] != profile[k] for k in ("base", "protocol", "key")):
                    mode, active = "local", ""
                rows[uid or secrets.token_hex(10)] = profile
                return self.save(rows, mode, active)

        # Do not hold the settings lock during network I/O.
        profile["_gateway"] = self.gateway
        if op == "test":
            start = monotonic()
            complete(profile, "Respond briefly.", [dict(role="user", content="Reply OK")])
            return dict(ms=round((monotonic() - start) * 1000))
        items = request(profile, "/models").get("data")
        if not isinstance(items, list):
            raise ProviderError("无法获取模型列表，可手动输入模型 ID")
        return {"models": sorted({x["id"] for x in items if isinstance(x, dict)
                                   and isinstance(x.get("id"), str) and 0 < len(x["id"]) <= 160})[:1000]}
