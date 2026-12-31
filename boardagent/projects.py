"""Build selected source files with a generated, single-target CMake project."""
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

from . import workbench as w
from .core import record

DEMO = {
    "periph_main.c": '#include "periph.h"\nint main(void) { return print_board(); }\n',
    "periph.h": "#pragma once\nint print_board(void);\n",
    "periph.c": '''#include "periph.h"
#include "board_hw.h"
#include <stdio.h>
int print_board(void) {
    printf("GPIO chips: %d | UART: %d | I2C adapters: %d | SPI: %d | CAN: %d\\n",
           BA_GPIO, BA_UART, BA_I2C, BA_SPI, BA_CAN);
    printf("RTC: %s\\n", BA_RTC);
    return 0;
}
'''
}


def sources(ws, names):
    if not isinstance(names, list) or not 1 <= len(names) <= 16:
        raise w.WorkspaceError("选择 1 到 16 个 C、C++ 或头文件")
    if (any(not w.valid(n).endswith((".c", ".cpp", ".h", ".hpp")) or n == "board_hw.h"
            for n in names) or len(set(names)) != len(names)
            or not any(n.endswith((".c", ".cpp")) for n in names)):
        raise w.WorkspaceError("工程至少需要一个 .c 或 .cpp 源文件，不可重复或使用保留文件名")
    with w.FILES:
        return {name: ws.read(name)["code"] for name in names}


def demo(ws):
    for name, code in DEMO.items():
        if name in ws.listing() and ws.read(name)["code"] != code:
            raise w.WorkspaceError("示例文件已经修改，请从工作区选择现有文件构建")
    for name, code in DEMO.items():
        if name not in ws.listing():
            ws.save(name, code)
    return sources(ws, list(DEMO))


def generate(files, hw):
    langs = " ".join(lang for suffix,lang in ((".c","C"),(".cpp","CXX"))
                     if any(name.endswith(suffix) for name in files))
    cmake = ("cmake_minimum_required(VERSION 3.15)\nproject(BoardTest LANGUAGES "+langs+")\n"
             "set(CMAKE_C_STANDARD 11)\nset(CMAKE_CXX_STANDARD 17)\n"
             "add_executable(board_test " + " ".join(files) + ")\n"
             "target_compile_options(board_test PRIVATE -Wall -Wextra)\n")
    counts = {k:len(hw[k]) for k in ("gpio","uart","spi","can")}
    counts["i2c"] = len(hw["i2c"]["adapters"])
    rtc = next(iter(hw["i2c"]["rtc"].values()), {})
    clock = (rtc.get("date", "")+" "+rtc.get("time", "")).strip() or "unavailable"
    header = "#pragma once\n" + "".join(f"#define BA_{k.upper()} {v}\n" for k,v in counts.items())
    header += "#define BA_RTC " + json.dumps(clock) + "\n"
    return {**files, "board_hw.h":header, "CMakeLists.txt":cmake}


def build(board, ws, task, snapshot, stop, update):
    project = generate(task["files"], snapshot["hardware"])
    metrics = dict(name="CMakeLists.txt", project=project, snapshot=snapshot, attempts=[], trace=[])
    item = record(board, "local", "development", metrics=metrics)
    update("CMake 配置、编译和执行", [dict(detail=" · ".join(task["files"]))])
    with TemporaryDirectory(dir=ws.root) as tmp:
        stage = Path(tmp)
        for name, source in project.items():
            (stage/name).write_text(source, encoding="utf8")
        (stage/"board.json").write_text(json.dumps(snapshot,ensure_ascii=False), encoding="utf8")
        argv = ["sh","-ec",
                'cmake=/opt/cmake/bin/cmake; [ -x "$cmake" ] || cmake=/usr/bin/cmake; '
                '"$cmake" -S /work -B /tmp/build -G "Unix Makefiles"; '
                '"$cmake" --build /tmp/build --parallel 1; '
                'exec prlimit --nproc=0:0 -- /tmp/build/board_test']
        trial = w.sandbox(stage, argv, stop, cmake=ws.root.parent/"runtime/cmake")
    metrics["attempts"].append(dict(trial, code=project["CMakeLists.txt"]))
    passed = trial["exit"] == 0 and not trial["error"]
    return dict(item, verdict="CANCELLED" if stop.is_set() else "PASS" if passed else "FAIL",
                reason=trial["error"] or ("CMake 构建及程序退出成功" if passed else "配置、构建或运行失败，请查看日志"))


def archive(report):
    if report["kind"] != "development":
        raise ValueError()
    stream = BytesIO()
    with ZipFile(stream,"w",ZIP_DEFLATED) as z:
        for name, code in report["metrics"]["project"].items():
            if name != "CMakeLists.txt":
                w.valid(name)
            z.writestr(name, code)
        z.writestr("board.json",json.dumps(report["metrics"]["snapshot"],ensure_ascii=False,indent=2))
    return stream.getvalue()
