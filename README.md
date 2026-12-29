# BoardAgent-SDK

BoardAgent-SDK 探索如何用自然语言熟悉嵌入式 Linux 开发板、执行硬件测试，并把调试经验保存为可重复运行的回归用例。首个真机验证平台选用 RK3588 + Ubuntu。

## 研究方向

- **开发技能**　帮助开发者识别陌生板卡，核对系统、设备树和外设资源。
- **自动回归**　记录测试条件和原始证据，用已知故障样本检查测试能否发现问题。
- **板端助手**　让开发板在电脑关机后独立执行任务，逐步支持手机、语音和聊天软件。

## 第一次运行

核心命令只需 Python 3.9 及以上版本。从仓库根目录开始，Windows 可用 python，Linux 可用 python3。

```bash
python -m boardagent demo
python -m unittest discover -s tests -v
python tools/build.py
```

`demo` 在临时目录模拟 USB 接入、拔出和恢复，每次生成三份快照和一份判定。将生成的 `dist/boardagent.pyz` 复制到 Linux 板端即可独立执行。可选依赖需要另行安装。实机已在飞凌 OK3588 的 Ubuntu 22.04 上完成只读采集和 USB 枚举复测。其他板型、物理串口和实体拔插仍需验证。

## 在真机建立回归基线

使用稳定的板卡别名区分同型号实物。例子中的拓扑端口 2-1 需要根据第一次采集的 USB 表选择。第一次采集只用于观察，确认设备连接正确后再把该记录选为基线。

```bash
python3 boardagent.pyz scan --board rk3588-01
python3 boardagent.pyz recheck --board rk3588-01 --baseline runs/BASE_ID --port 2-1
python3 boardagent.pyz stability --board rk3588-01 --baseline runs/BASE_ID --count 21 --interval 1
```

把 BASE_ID 替换为第一次采集打印的目录名。每次独立生成 `runs/<ID>/report.md` 和 `result.json`。recheck 会额外保留当次快照。stability 比较所有 USB 总线、拓扑端口与 VID:PID，采样间隔内的瞬态变化可能漏检。实体拔插需要三次独立 scan，分别记录设备在位、拔出和重新连接，依次传给以下命令。

```bash
python3 boardagent.pyz usb --port 2-1 runs/BEFORE runs/REMOVED runs/AFTER
```

USB 通过仅表示枚举满足预期，同型号设备可能具有相同标识。内核或拓扑更改后需复核端口映射。不存在的基线设备、缺少控制器和不完整采集都需要先排查。采集命令成功只说明生成了档案，核对采集缺口后再解释结果。全局选项 `--out 目录` 和 `--json` 放在子命令之前。测试退出码为 PASS 0、FAIL 1、BLOCKED 2、ERROR 3。命令行语法错误由 argparse 返回 2。

## 从电脑或 Agent 调用

电脑端 `python -m boardagent scan --board rk3588-01 --ssh my-board` 通过 OpenSSH 传送只读采集脚本，无需常驻服务。需已信任主机密钥且支持非交互登录。可加 `--ssh-port` 指定非默认端口。使用密码登录时可以在已登录的板端直接运行单文件程序。请勿提交凭据和 runs 目录。

仓库内的 [Codex 技能](.agents/skills/boardagent/SKILL.md) 提供板卡摸底和回归流程。可在支持 stdio 的 MCP 客户端配置以下进程，工作目录为仓库根目录，Python 需为 3.10 及以上。

```bash
python -m pip install ".[mcp]"
python -m boardagent mcp --board rk3588-01 --ssh my-board
```

可用工具为 board_inventory、usb_compare 和 demo_usb_cycle。工具返回成功时仍需读取测试判定。服务端固定目标，未提供任意 Shell 和串口写入工具。MCP 依赖位于运行客户端工具的主机。手机、聊天和语音入口尚未接入。

## 串口与故障样本

```bash
python -m pip install ".[uart]"
python -m boardagent uart --board demo --simulate --frames 10000
```

模拟使用 pySerial 软件回环。物理测试仅限 Linux 板端，在核对板卡手册、接口电平、目标端口独占与物理回环后，使用实际设备路径的 `--device` 和 `--confirm-loopback` 替换 `--simulate`。设备打开可能改变控制线状态。工具会检查控制台和部分映射冲突，不能自动确认夹具或所有占用者。出现首个错帧或超时即停止并记录证据。

[首轮调研与复现实验](research/rk3588-ubuntu/README.md) 保留早期设计依据和模拟样本。
