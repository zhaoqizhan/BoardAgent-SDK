"""Run with python -m boardagent."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from .core import check_usb, scan
from .demo import demo
from .reports import load_scan, render, save
from .uart import uart
from .stability import stability
from .health import health
from .link import link


def parser():
    cli = argparse.ArgumentParser(prog="boardagent", description="嵌入式 Linux 板卡识别与回归")
    cli.add_argument("--out", type=Path, default=Path("runs"), help="结果根目录")
    cli.add_argument("--json", action="store_true", help="打印机器可读结果")
    commands = cli.add_subparsers(dest="command", required=True)
    from .regression import TARGETS
    diagnostic = commands.add_parser("diagnose", help="运行本地只读诊断或复用诊断技能")
    diagnostic.add_argument("--board", required=True)
    diagnostic.add_argument("--skill", type=Path)
    diagnostic.add_argument("goal", nargs="?", default="检查全部项目")
    regress = commands.add_parser("regress", help="按固定基线执行多轮只读回归")
    regress.add_argument("--board", required=True)
    regress.add_argument("--targets", choices=list(TARGETS), nargs="+", default=list(TARGETS))
    regress.add_argument("--count", type=int, default=5)
    regress.add_argument("--interval", type=int, default=2)
    commands.add_parser("demo", help="完全离线的 USB 拔插回放")
    ask_cli = commands.add_parser("ask", help="用自然语言查询当前开发板")
    ask_cli.add_argument("--board", required=True)
    ask_cli.add_argument("--use-profile", action="store_true", help="采用控制台当前策略，可能发送到云端")
    ask_cli.add_argument("--keys", type=Path, default=Path(".boardagent-web"))
    ask_cli.add_argument("question")
    web = commands.add_parser("web", help="启动板端控制台")
    web.add_argument("--board", required=True)
    web.add_argument("--bind", default="127.0.0.1")
    web.add_argument("--port", type=int, default=8765)
    web.add_argument("--keys", type=Path, default=Path(".boardagent-web"))
    network = commands.add_parser("link", help="用 SSH 实测双向各 8 MiB 应用层传输")
    network.add_argument("--board", required=True)
    network.add_argument("--ssh", required=True, help="user@host")
    network.add_argument("--ssh-port", type=int, default=22)
    network.add_argument("--ask-password", action="store_true")
    stable = commands.add_parser("stability", help="板端 USB 枚举重复采样")
    stable.add_argument("--baseline", type=Path, required=True)
    stable.add_argument("--board", required=True)
    stable.add_argument("--count", type=int, default=10)
    stable.add_argument("--interval", type=float, default=1)
    for cmd, text in (("scan", "板端或 SSH 只读采集"), ("mcp", "运行 stdio MCP 工具服务"),
                      ("health", "板级体检与历史对比"),
                      ("recheck", "采集并对照已有 USB 基线")):
        sub = commands.add_parser(cmd, help=text)
        sub.add_argument("--board", required=True, help="用于区分不同实物的稳定别名")
        sub.add_argument("--ssh", help="SSH 别名或 user@host，默认本机 Linux")
        sub.add_argument("--ssh-port", type=int, default=22)
        if cmd == "health":
            sub.add_argument("--baseline", help="已保存的体检编号或 latest")
            sub.add_argument("--exercise", action="store_true", help="本机执行 CPU、内存和 16 MiB 临时文件读写测试")
        if cmd == "recheck":
            sub.add_argument("--baseline", required=True, type=Path)
            sub.add_argument("--port", required=True)
    usb = commands.add_parser("usb", help="比较同一拓扑端口的两份或三份记录")
    usb.add_argument("--port", required=True, help="如 1-2")
    usb.add_argument("snapshots", type=Path, nargs="+")
    loop = commands.add_parser("uart", help="本机串口回环或软件模拟")
    loop.add_argument("--board", required=True)
    target = loop.add_mutually_exclusive_group(required=True)
    target.add_argument("--simulate", action="store_true")
    target.add_argument("--device", help="仅限已核对的 Linux 本地独立业务串口")
    loop.add_argument("--confirm-loopback", action="store_true", help="已核对独占端口、电平、接线和回环夹具")
    loop.add_argument("--baud", type=int, choices=(9600, 115200, 1500000), default=115200)
    loop.add_argument("--frames", type=int, default=100)
    return cli


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = parser().parse_args(argv)
    try:
        if args.command == "ask":
            from .console import Console
            from .agent import ask
            import time
            session = Console(args.board, args.out, args.keys if args.use_profile else None)
            revision = session.providers.public()["revision"] if session.providers else None
            time.sleep(0.25)
            reply = ask(session, {"question":args.question, "revision":revision})
            if not args.json and reply.get("fallback"):
                print(reply["fallback"] + "，已回退本地", file=sys.stderr)
            if reply["action"] in ("check","compare"):
                reply["answer"] = "请在控制台确认体检或使用 health 命令。尚未执行测试。"
            print(json.dumps(reply, ensure_ascii=False) if args.json else reply["answer"])
            return 0
        if args.command == "web":
            from .console import serve
            serve(args)
            return 0
        if args.command == "mcp":
            from .server import serve
            serve(args)
            return 0
        if args.command == "diagnose":
            from .autonomy import run as diagnose
            from threading import Event
            skill = json.loads(args.skill.read_text(encoding="utf8")) if args.skill else None
            result = diagnose(args.board, args.goal, Event(), lambda *args: None, skill=skill)
        elif args.command == "regress":
            from .regression import run
            result = run(args.board, dict(targets=args.targets, count=args.count, interval=args.interval))
        elif args.command == "demo":
            result = demo(args.out)
        elif args.command == "link":
            result = link(args.board, args.ssh, args.ssh_port, args.ask_password)
        elif args.command == "health":
            result = health(args.board, args.out, args.ssh, args.ssh_port, args.baseline, args.exercise)
        elif args.command == "stability":
            result = stability(load_scan(args.baseline), args.board, args.count, args.interval)
        elif args.command == "scan":
            result = scan(args.board, args.ssh, args.ssh_port)
        elif args.command == "recheck":
            base = load_scan(args.baseline)
            if base["source"] == "demo" or base["board"] != args.board:
                raise ValueError("请选择同一板卡的实机基线")
            current = scan(args.board, args.ssh, args.ssh_port)
            save(current, args.out)
            result = check_usb([base, current], args.port)
        elif args.command == "usb":
            result = check_usb([load_scan(p) for p in args.snapshots], args.port)
        else:
            result = uart(args.board, args.device, args.frames, args.baud,
                          args.confirm_loopback, args.simulate)
        path = save(result, args.out)
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        else:
            print(render(result))
            print(path / "report.md")
        return {"PASS": 0, "FAIL": 1, "BLOCKED": 2, "ERROR": 3, "WARN": 4}[result.get("verdict", "PASS")]
    except (ValueError, KeyError, TypeError, ImportError, RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        print(json.dumps({"verdict": "ERROR", "reason": str(e)}, ensure_ascii=False), file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
