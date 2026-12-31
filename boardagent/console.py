"""Private, single-board console. All test operations use the same SDK as the CLI."""
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import threading
import time
from urllib.parse import parse_qs, urlsplit

from . import __version__
from . import regression, autonomy, workbench, hardware, projects, camera
from . import orchestrator
from .agent import (ask, MODEL, history_messages, discussion_only, implementation_intent,
                    project_intent, environment_intent)
from .providers import Profiles, ProviderError, Changed
from .health import health, validate_history
from .probe import collect
from .reports import save


def read_cpu():
    values = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    return sum(values), sum(values[3:5])


def metrics(info, before, now):
    delta = now[0] - before[0]
    cpu = 100 * (1 - (now[1] - before[1]) / delta) if delta > 0 else None
    if cpu is not None:
        cpu = round(max(0, min(cpu, 100)), 1)
    total, available = info["mem_total_kib"], info["mem_available_kib"]
    mem = round(100 * (1 - available / total), 1) if total and available is not None else None
    temps = info["thermal_millicelsius"]
    raw = temps.get("soc-thermal", "")
    temp = round(int(raw)/1000, 1) if raw.lstrip("-").isdigit() else None
    return {"time": int(time.time()), "cpu": cpu, "mem": mem, "temp": temp}


class Console:
    def __init__(self, board, root, keys=None):
        self.board, self.root = board, Path(root)
        self.providers = Profiles(keys / "providers.json") if keys else None
        self.history = deque(maxlen=300)
        self.last_cpu = read_cpu()
        self.sample_lock = threading.Lock()
        self.action_lock = threading.Lock()
        self.next_run = 0
        self.info = None
        self.workspace = workbench.Workspace(self.root.resolve().parent / "workspace")
        self.job = None
        self.pending = []
        self.application_lock = threading.Lock()
        self.application = None
        self.stop_job = threading.Event()
        self.job_lock = threading.Lock()

    def sample(self, stop):
        while not stop.wait(2):
            try:
                self.status()
            except OSError:
                continue

    def status(self):
        with self.sample_lock:
            if not self.history or time.monotonic() - self.last_tick >= 1.9:
                now = read_cpu()
                self.info = collect(Path("/"))
                self.history.append(metrics(self.info, self.last_cpu, now))
                self.last_tick = time.monotonic()
                self.last_cpu = now
            queued = []
            for i, item in enumerate(self.pending):
                task = item.get("development") or item.get("agent_task") or {}
                queued.append(dict(id=item["job"]["id"], kind=item["job"]["kind"],
                                   position=i + 1,
                                   goal=task.get("goal", "") if isinstance(task, dict) else ""))
            return dict(board=self.board, version=__version__, samples=list(self.history), regression=self.job,
                        queue=queued, inventory=self.info, running=self.action_lock.locked(),
                        application=self.application_status())

    def get(self, key):
        if not re.fullmatch("[0-9a-f]{32}", key):
            raise ValueError("invalid ID")
        path = self.root / key / "result.json"
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError("invalid path")
        item = json.loads(path.read_text(encoding="utf8"))
        if item.get("run_id") != key or item["board"] != self.board or item["source"] not in ("local", "ssh"):
            raise ValueError("wrong record")
        if item["kind"] == "health":
            validate_history(item)
        return item

    def listing(self):
        rows = []
        for path in self.root.glob("*/result.json"):
            try:
                item = self.get(path.parent.name)
                rows.append({k: item.get(k) for k in ("run_id", "kind", "utc", "verdict", "reason", "active")})
            except (ValueError, OSError, KeyError, TypeError, AttributeError):
                continue
        return sorted(rows, key=lambda r: r["utc"], reverse=True)

    def regression(self, body):
        with self.job_lock:
            if set(body) == {"stop"}:
                if not self.job or self.job["id"] != body["stop"] or not self.job["running"]:
                    raise ValueError()
                self.stop_job.set()
                self.job = dict(self.job, stopping=True)
                return self.job
            if set(body) == {"skill"}:
                prior = self.get(body["skill"])
                if prior["kind"] != "diagnosis" or prior["verdict"] != "PASS":
                    raise ValueError()
                skill = autonomy.validate_skill(prior["metrics"]["skill"])
                return self._start(None, None, ("", None, skill))
            if set(body) - {"plan", "baseline", "enqueue"} or not {"plan", "baseline"} <= set(body):
                raise ValueError()
            plan = regression.validate(body["plan"])
            base = self.get(body["baseline"]) if body["baseline"] is not None else None
            if base and (base["kind"] != "regression" or base["verdict"] != "PASS"
                         or base["metrics"]["plan"]["targets"] != plan["targets"]):
                raise ValueError()
            return self._start(plan, base, enqueue=body.get("enqueue") is True)

    def queue(self, body):
        if not isinstance(body, dict) or set(body) != {"cancel"}:
            raise ValueError()
        key = body["cancel"]
        with self.job_lock:
            for i, item in enumerate(self.pending):
                if item["job"]["id"] == key:
                    self.pending.pop(i)
                    return dict(item["job"], queued=False, cancelled=True)
        raise ValueError()

    def application_status(self):
        with self.application_lock:
            item = self.application
            if not item:
                return None
            proc = item["process"]
            if item["running"] and proc.poll() is not None:
                item["running"] = False
                item["exit"] = proc.returncode
            return {k: item.get(k) for k in ("id", "running", "started", "exit", "output", "run_id")}

    def application_control(self, body):
        if not isinstance(body, dict):
            raise ValueError()
        if set(body) == {"stop"}:
            with self.application_lock:
                item = self.application
                if not item or item["id"] != body["stop"] or not item["running"]:
                    raise ValueError()
                item["process"].terminate()
                item["running"] = False
                item["exit"] = item["process"].wait(timeout=5)
                return {k: item.get(k) for k in ("id", "running", "started", "exit", "output", "run_id")}
        if set(body) != {"run_id"}:
            raise ValueError()
        report = self.get(body["run_id"])
        if report.get("kind") != "development" or not report.get("metrics", {}).get("project"):
            raise ValueError()
        data = workbench.snapshot(self.status())
        with self.application_lock:
            if self.application and self.application.get("running"):
                raise RuntimeError("应用已经在运行")
            runtime, proc = workbench.launch_project(self.workspace, data, report["metrics"]["project"])
            item = dict(id=secrets.token_hex(12), running=True, started=int(time.time()),
                        exit=None, output="", run_id=body["run_id"], process=proc, runtime=runtime)
            self.application = item
        def collect_output():
            output, _ = proc.communicate()
            with self.application_lock:
                item["output"] = output[-12000:]
                item["running"] = False
                item["exit"] = proc.returncode
        threading.Thread(target=collect_output, daemon=True).start()
        return {k: item.get(k) for k in ("id", "running", "started", "exit", "output", "run_id")}

    def diagnose(self, question, revision):
        with self.job_lock:
            return self._start(None, None, (question, revision, None))

    def peripheral(self, body):
        if not self.action_lock.acquire(False):
            raise RuntimeError("busy")
        try:
            result = hardware.probe(self.board, self.status()["inventory"], body)
            if body.get("op") == "gpio" and result["verdict"] == "BLOCKED":
                chip = result["metrics"]
                path = self.root.parent / "gpio-snapshot.json"
                if chip.get("node") and path.is_file() and not path.is_symlink():
                    cache = json.loads(path.read_text(encoding="utf8"))
                    lines = cache["controllers"].get(chip["node"], [])
                    if len(lines) == int(chip["lines"]):
                        chip.update(captured=cache["utc"], line=lines[body["offset"]])
                        result.update(verdict="INFO", reason="无实时读取权限，显示历史线信息，请核对采集时间")
            save(result, self.root)
            return result
        finally:
            self.action_lock.release()

    def develop(self, body):
        op = body.get("op")
        ws = self.workspace
        if op == "project":
            goal = body.get("goal", "")
            if not isinstance(goal, str) or not 0 < len(goal.strip()) <= 600:
                raise workbench.WorkspaceError("请填写工程目标")
            revision = body.get("revision")
            self.providers.selection(revision)
            with self.job_lock:
                return self._start(None, None, development=dict(
                    project_task=True, goal=goal.strip(), revision=revision),
                                   enqueue=body.get("enqueue") is True)
        if op == "cmake":
            with self.job_lock:
                if self.action_lock.locked():
                    raise RuntimeError("busy")
                files = projects.demo(ws) if body.get("demo") is True else projects.sources(ws, body["files"])
                return self._start(None, None, development=dict(files=files),
                                   enqueue=body.get("enqueue") is True)
        if op == "list":
            return {"files":ws.listing()}
        if op == "read":
            return ws.read(body["name"])
        if op == "save":
            return ws.save(body["name"], body["code"], body.get("version", ""))
        if op == "terminal":
            argv = workbench.terminal(body["line"])
            if argv[0] not in ("run", "python3") or argv[1] == "--version":
                if not self.action_lock.acquire(False):
                    raise RuntimeError("busy")
                try:
                    ws.prepare()
                    return workbench.execute(ws, workbench.snapshot(self.status()), threading.Event(), argv=argv)
                finally:
                    self.action_lock.release()
            body = dict(op="run", name=argv[1], code=ws.read(argv[1])["code"])
            op = "run"
        if op not in ("generate", "run"):
            raise workbench.WorkspaceError("未知工作区操作")
        name = workbench.valid(body["name"])
        workbench.command(name)
        code = workbench.check_text(body["code"]) if op == "run" else ""
        goal = body.get("goal", "")
        if (not isinstance(goal, str) or len(goal) > 600 or
                not (goal if op == "generate" else code).strip()):
            raise workbench.WorkspaceError("请填写任务描述或源码")
        repair = body.get("repair") is True
        revision = body.get("revision")
        if op == "generate" or repair:
            self.providers.selection(revision)
        task = dict(name=name, code=code, goal=goal, repair=repair, revision=revision,
                    application=body.get("application") is True)
        with self.job_lock:
            return self._start(None, None, development=task,
                               enqueue=body.get("enqueue") is True)

    def tools(self):
        catalog = orchestrator.discover(self, self.stop_job, lambda: None)
        return {k:dict(label=v.label,group=v.group) for k,v in catalog.items()}

    def agent_task(self, body):
        allow = body.get("allow_code") is True
        if "skill" in body:
            try:
                orchestrator.validate_skill(body["skill"],self.tools(),allow)
            except ValueError as exc:
                raise workbench.WorkspaceError(str(exc)) from exc
            task = dict(skill=body["skill"],allow_code=allow)
        else:
            goal = body.get("goal")
            if not isinstance(goal,str) or not 0<len(goal.strip())<=600:
                raise ValueError()
            revision = body.get("revision")
            self.providers.selection(revision)
            if body.get("environment") is True or environment_intent(goal):
                with self.job_lock:
                    return self._start(
                        None, None,
                        agent_task=dict(environment=True, goal=goal.strip(),
                                        revision=revision, apply=body.get("apply") is True,
                                        root=body.get("root") is True),
                        enqueue=body.get("enqueue") is True)
            if (body.get("project") is True or project_intent(goal)
                    or re.search("开始任务|开始开发", goal, re.I)):
                with self.job_lock:
                    return self._start(
                        None, None,
                        development=dict(project_task=True, goal=goal.strip(), revision=revision),
                        enqueue=body.get("enqueue") is True)
            history_messages(body.get("turns", []))
            task = dict(goal=goal,revision=revision,allow_code=allow,turns=body.get("turns", []),
                        discussion=body.get("discussion") is True)
            if allow:
                language = body.get("language","py")
                if language not in ("py","c","cpp"):
                    raise ValueError()
                code = workbench.check_text(body.get("source",""))
                task["program"] = dict(language=language,source=code)
        with self.job_lock:
            return self._start(None,None,agent_task=task,enqueue=body.get("enqueue") is True)

    def _job(self, plan, diagnostic, development, agent_task, queued=False):
        job = dict(id=secrets.token_hex(12), running=not queued, queued=queued,
                   plan=plan, done=0, total=plan["count"] if plan else 0, retry=False)
        if diagnostic:
            job.update(kind="diagnosis", phase="排队等待" if queued else "准备诊断", trace=[])
        if development:
            job.update(kind="development", phase="排队等待" if queued else "准备开发环境", trace=[])
        if agent_task:
            job.update(kind="agent", phase="排队等待" if queued else "准备任务", trace=[])
        return job

    def _start(self, plan, base, diagnostic=None, development=None, agent_task=None, enqueue=False):
        if time.monotonic() < self.next_run or not self.action_lock.acquire(False):
            if enqueue:
                job = self._job(plan, diagnostic, development, agent_task, True)
                self.pending.append(dict(job=job, plan=plan, base=base,
                                         diagnostic=diagnostic, development=development,
                                         agent_task=agent_task))
                job["position"] = len(self.pending)
                return job
            raise RuntimeError("busy")
        self.stop_job.clear()
        self.job = self._job(plan, diagnostic, development, agent_task)
        try:
            threading.Thread(target=self._worker, args=(plan, base, diagnostic, development, agent_task), daemon=True).start()
        except RuntimeError:
            self.job = None
            self.action_lock.release()
            raise
        return self.job

    def _launch_next(self):
        with self.job_lock:
            if self.action_lock.locked() or not self.pending:
                return
            item = self.pending.pop(0)
            self.action_lock.acquire()
            self.stop_job.clear()
            self.job = dict(item["job"], running=True, queued=False, phase="准备任务")
            try:
                threading.Thread(target=self._worker,
                                 args=(item["plan"], item["base"], item["diagnostic"],
                                       item["development"], item["agent_task"]),
                                 daemon=True).start()
            except RuntimeError:
                self.action_lock.release()
                self.job = dict(self.job, running=False, error="排队任务无法启动")

    def _worker(self, plan, base, diagnostic, development, agent_task):
        def update(phase, trace):
            with self.job_lock:
                self.job = dict(self.job, phase=phase, trace=trace)
        def progress(done, total, retry):
            with self.job_lock:
                self.job = dict(self.job, done=done, total=total, retry=retry)
        final = dict(error="采集或保存失败，请检查板端数据和目录权限")
        try:
            if agent_task:
                result = orchestrator.run(self, agent_task, self.stop_job, update)
            elif development and "files" in development:
                result = projects.build(self.board, self.workspace, development, workbench.snapshot(self.status()),
                                        self.stop_job, update)
            elif development and development.get("project_task") is True:
                result = workbench.run_project(self.board, self.workspace, development,
                                               workbench.snapshot(self.status()), self.providers,
                                               self.stop_job, update)
            elif development:
                result = workbench.run(self.board, self.workspace, development, workbench.snapshot(self.status()),
                                       self.providers, self.stop_job, update)
            elif diagnostic:
                question, revision, skill = diagnostic
                result = autonomy.run(self.board, question, self.stop_job, update,
                                      self.providers, revision, skill)
            else:
                result = regression.run(self.board, plan, base, self.stop_job, progress)
            save(result, self.root)
            final = dict(result=result["run_id"], verdict=result["verdict"], reason=result["reason"])
        except Exception as exc:
            final = dict(error="任务执行异常（"+type(exc).__name__+"），已保留当前进度")
        finally:
            with self.job_lock:
                self.job = dict(self.job, running=False, **final)
                self.action_lock.release()
            self._launch_next()

    def examine(self, body):
        if (not isinstance(body, dict) or set(body) - {"active", "baseline"}
                or type(body.get("active")) is not bool):
            raise ValueError("invalid action")
        key = body.get("baseline")
        if key is not None and (not isinstance(key, str) or self.get(key)["kind"] != "health"):
            raise ValueError("invalid baseline")
        if not self.action_lock.acquire(blocking=False):
            raise RuntimeError("busy")
        try:
            if time.monotonic() < self.next_run:
                raise RuntimeError("busy")
            self.next_run = time.monotonic() + (15 if body["active"] else 3)
            record = health(self.board, self.root, active=body["active"], reference=key)
            save(record, self.root)
            return record
        finally:
            self.action_lock.release()


ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css"), "/board.svg": ("board.svg", "image/svg+xml")}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, data, mime="application/json"):
        if not isinstance(data, bytes):
            data = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        supplied = self.headers.get("Authorization", "").encode()
        if not secrets.compare_digest(supplied, b"Bearer " + self.server.token):
            self.reply(401, {"error": "访问码不正确或已更新"})
            return False
        return True

    def do_GET(self):
        parsed = urlsplit(self.path)
        if parsed.path in ASSETS:
            name, mime = ASSETS[parsed.path]
            return self.reply(200, files("boardagent").joinpath("web").joinpath(name).read_bytes(), mime)
        if not self.authorized():
            return
        app = self.server.app
        if self.path == "/api/providers" and app.providers:
            return self.reply(200, dict(app.providers.public(), local=MODEL))
        if self.path == "/api/status":
            return self.reply(200, app.status())
        if parsed.path == "/api/camera/snapshot":
            device = parse_qs(parsed.query).get("device", ["/dev/video74"])[0]
            try:
                return self.reply(200, camera.snapshot(device), "image/jpeg")
            except camera.CameraError as exc:
                return self.reply(503, {"error": str(exc)})
        if self.path == "/api/hardware":
            return self.reply(200, hardware.inventory(app.status()["inventory"]))
        if self.path == "/api/tools":
            return self.reply(200, app.tools())
        if self.path == "/api/runs":
            return self.reply(200, app.listing())
        if self.path.startswith("/api/runs/"):
            try:
                if self.path.endswith("/project.zip"):
                    report = app.get(self.path[len("/api/runs/"):-len("/project.zip")])
                    return self.reply(200, projects.archive(report), "application/zip")
                return self.reply(200, app.get(self.path[len("/api/runs/"):]))
            except (ValueError, KeyError, OSError, TypeError, AttributeError):
                pass
        self.reply(404, {"error": "找不到记录"})

    def stream_discussion(self, app, body):
        self.send_response(200)
        self.send_header("Content-Type","application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control","no-store")
        self.send_header("Connection","close")
        self.end_headers()
        self.close_connection = True

        def send(**event):
            self.wfile.write(json.dumps(event).encode()+b"\n")

        def emit(part):
            app.providers.selection(body.get("revision"))
            send(delta=part)

        try:
            result = ask(app, body, emit)
        except ProviderError as error:
            send(error=str(error))
        except RuntimeError:
            send(error="正在处理上一条消息，请稍后重试")
        except (ValueError, KeyError, AttributeError, TypeError):
            send(error="讨论内容格式无效，请刷新后重试")
        else:
            send(result=result)

    def do_POST(self):
        if not self.authorized():
            return
        if self.path not in ("/api/health", "/api/ask", "/api/providers", "/api/regression", "/api/workspace", "/api/hardware", "/api/agent", "/api/queue", "/api/application"):
            return self.reply(404, {"error": "未知操作"})
        try:
            size = int(self.headers.get("Content-Length", "-1"))
            limit = 262144 if self.path in ("/api/workspace","/api/agent") else 32768
            if not 0 < size <= limit or self.headers.get_content_type() != "application/json":
                raise ValueError()
            body = json.loads(self.rfile.read(size))
            app = self.server.app
            if self.path == "/api/agent":
                result = app.agent_task(body)
            elif self.path == "/api/queue":
                result = app.queue(body)
            elif self.path == "/api/application":
                result = app.application_control(body)
            elif self.path == "/api/providers":
                result = app.providers.handle(body)
            elif self.path == "/api/ask":
                if body.get("stream") is True and (
                        (body.get("discussion") is True or discussion_only(body.get("question","")))
                        and not implementation_intent(body.get("question",""))):
                    return self.stream_discussion(app, body)
                result = ask(app, body)
            elif self.path == "/api/regression":
                result = app.regression(body)
            elif self.path == "/api/workspace":
                result = app.develop(body)
            elif self.path == "/api/hardware":
                result = app.peripheral(body)
            else:
                result = app.examine(body)
        except Changed as error:
            return self.reply(409, {"error": str(error)})
        except (ProviderError, workbench.WorkspaceError) as error:
            return self.reply(400, {"error": str(error)})
        except RuntimeError:
            return self.reply(429, {"error": "测试正在进行或冷却中，请稍后重试"})
        except (ValueError, TypeError, KeyError, AttributeError, OSError):
            return self.reply(400, {"error": "请求或基线无效，请核对记录及结果目录权限"})
        self.reply(200, result)


class Server(ThreadingHTTPServer):
    def get_request(self):
        connection, addr = super().get_request()
        connection.settimeout(10)
        return connection, addr

    def finish_request(self, sock, addr):
        if self.tls:
            try:
                with self.tls.wrap_socket(sock, server_side=True) as conn:
                    super().finish_request(conn, addr)
            except (OSError, TimeoutError):
                pass
        else:
            super().finish_request(sock, addr)


def serve(args):
    ip = ipaddress.IPv4Address(args.bind)
    private = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    if not ip.is_loopback and not any(ip in ipaddress.ip_network(net) for net in private):
        raise ValueError("请指定单个局域网地址或回环地址")
    args.keys.mkdir(exist_ok=True, mode=0o700, parents=True)
    path = args.keys / "access"
    if not path.exists():
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(secrets.token_urlsafe(32))
    token = path.read_bytes().strip()
    if not re.fullmatch(rb"[a-zA-Z0-9_-]{32,128}", token):
        raise ValueError("访问码格式错误")
    tls = None
    if not ip.is_loopback:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(args.keys / "cert.pem", args.keys / "key.pem")
    with Server((str(ip), args.port), Handler) as server:
        server.app = Console(args.board, args.out, args.keys)
        server.tls, server.token = tls, token
        print(f"BoardAgent {'https' if tls else 'http'}://{ip}:{args.port}  访问码文件 {path}", flush=True)
        stop = threading.Event()
        sampler = threading.Thread(target=server.app.sample, args=(stop,), daemon=True)
        sampler.start()
        try:
            server.serve_forever()
        finally:
            stop.set()
            sampler.join()
