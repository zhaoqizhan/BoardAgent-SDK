"""Bounded board environment inspection and preparation planning."""
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import time

from .core import record

MODULES = ("cv2", "numpy", "ultralytics", "rknnlite")
HELPER = Path("/usr/local/sbin/boardagent-env")


def inspect(root=Path("/")):
    devices = sorted(str(p) for p in (root / "dev").glob("video*"))
    camera = ""
    ctl = shutil.which("v4l2-ctl")
    if ctl:
        try:
            camera = subprocess.run([ctl, "--list-devices"], capture_output=True, text=True,
                                    timeout=8).stdout[-8000:]
        except (OSError, subprocess.SubprocessError) as exc:
            camera = type(exc).__name__
    modules = {name: importlib.util.find_spec(name) is not None for name in MODULES}
    libraries = {name: any((root / path / name).is_file()
                           for path in ("usr/lib", "usr/local/lib", "lib",
                                        "usr/lib/aarch64-linux-gnu"))
                 for name in ("librknnrt.so",)}
    models = []
    for directory in (Path("/userdata/BoardAgent/models"), Path("/userdata/models")):
        if directory.is_dir():
            models.extend(str(p) for p in directory.glob("*")
                          if p.suffix.lower() in (".rknn", ".onnx", ".pt"))
    return dict(video_devices=devices, camera=camera, python_modules=modules,
                libraries=libraries, models=sorted(models),
                tools={name: bool(shutil.which(name)) for name in ("v4l2-ctl", "apt-get", "sudo")},
                python=shutil.which("python3"))


def run(app, task, stop, update):
    result = record(app.board, "local", "environment")
    started = time.monotonic()
    trace = []
    data = inspect()

    def step(title, detail):
        trace.append(dict(title=title, detail=detail,
                          seconds=round(time.monotonic() - started, 1)))
        update(title, trace)

    step("扫描摄像头节点", f"{len(data['video_devices'])} 个 video 节点")
    step("扫描 Python 依赖", ", ".join(k for k, v in data["python_modules"].items() if v) or "未发现目标模块")
    step("扫描 RKNN 运行库", "已发现" if data["libraries"]["librknnrt.so"] else "未发现")
    step("扫描模型文件", ", ".join(data["models"]) if data["models"] else "未发现 .rknn/.onnx/.pt 模型")
    missing = [name for name, present in data["python_modules"].items() if not present]
    actions = []
    if task.get("apply") is True and task.get("root") is True:
        if not HELPER.is_file():
            data["root_error"] = "缺少受控 root 助手，请先安装 /usr/local/sbin/boardagent-env"
        else:
            if any(name in missing for name in ("cv2", "numpy")):
                actions.append("install-python")
            if not data["models"]:
                actions.append("prepare-model-dir")
            for action in actions:
                if stop.is_set():
                    break
                step("执行 root 环境动作", action)
                try:
                    proc = subprocess.run(["sudo", "-n", str(HELPER), action],
                                          capture_output=True, text=True, timeout=300)
                    data.setdefault("root_actions", []).append(dict(
                        action=action, exit=proc.returncode,
                        output=(proc.stdout + proc.stderr)[-3000:]))
                except (OSError, subprocess.SubprocessError) as exc:
                    data.setdefault("root_actions", []).append(
                        dict(action=action, exit=-1, output=type(exc).__name__))
            refreshed = inspect()
            data.update(refreshed)
            missing = [name for name, present in data["python_modules"].items() if not present]
    if not data["video_devices"]:
        reason = "未发现视频节点"
        verdict = "BLOCKED"
    elif missing or not data["models"]:
        commands = []
        if missing:
            commands.append("sudo apt-get install -y python3-pip python3-opencv python3-numpy")
        if not data["models"]:
            commands.append("把 YOLO11-Pose 的 .rknn 或 .pt 文件放入 /userdata/BoardAgent/models")
        data["recommended_actions"] = commands
        if data.get("root_error"):
            data["recommended_actions"].insert(0, data["root_error"])
        reason = "摄像头已发现，但仍缺少依赖或模型。需要执行环境准备动作"
        verdict = "WARN"
    else:
        reason = "摄像头、Python 依赖、RKNN 运行库和模型均已发现"
        verdict = "PASS"
    step("环境准备结论", reason)
    return dict(result, verdict=verdict, reason=reason,
                metrics=dict(environment=data, trace=trace,
                             apply=task.get("apply") is True, root=task.get("root") is True))
