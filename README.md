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

## OK3588 板端目录

本项目在飞凌 OK3588 上统一部署到 `/userdata/BoardAgent`。升级前用 `findmnt -M /userdata` 确认数据分区已挂载，程序和回退版本放在该目录中，历史记录存放在 `runs/`，访问码与证书存放在 `.boardagent-web/`。保留已有记录和密钥，避免升级时重新生成。请使用普通用户运行，下方板端命令默认从此目录执行。

## v0.4 本地模型与工具选择

打开控制台询问“还剩多少内存和磁盘空间”，再输入“再查一次”。界面记录工具名、选择方式和耗时。也能在板端直接运行下面的命令。

```bash
cd /userdata/BoardAgent
python3 boardagent.pyz --json ask --board rk3588-01 '帮我看网线插上没'
```

模型负责选择最多三个工具，数值取自板端观测。助手会处理温度、内存、存储、CPU、网络、串口、USB、音视频、推理环境、板型和体检报告。页面仅记住本次会话上一轮选中的工具。体检和对比先打开确认框，模型没有命令执行权限。CLI 只提示如何执行。遇到不支持的问题，小模型可能选错工具，请检查工具名。

实机使用 [Qwen3-0.6B Q8_0](https://modelscope.cn/models/Qwen/Qwen3-0.6B-GGUF) 和 [llama.cpp b6500](https://github.com/ggml-org/llama.cpp/tree/b6500)。部署目录中的 models 存放 GGUF，runtime 存放本机编译的 llama-server。二者分别保留许可证，不打包进 Git。实机模型 SHA-256 为 `9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031`。

已部署的 OK3588 重启后，进入部署目录执行 `sh start-ok3588.sh 当前局域网IPv4地址`。地址需匹配证书。此脚本使用临时 systemd 单元、普通用户 forlinx 和 CPU 4 至 7，具体参数见 [启动脚本](tools/start-ok3588.sh)。在其他板卡使用前需调整用户、核心、目录和板卡别名。程序驻留会占用内存，做性能基准时可先执行 `sudo systemctl stop boardagent-model`。

默认请求本机 `http://127.0.0.1:8181/v1/chat/completions`，需要支持 JSON Schema 的接口。可通过 BOARDAGENT_API_BASE 和 BOARDAGENT_MODEL 指定其他推理服务。外部服务需显式配置 BOARDAGENT_REMOTE=yes 及 HTTPS 地址，必要时通过环境变量 BOARDAGENT_API_KEY 指定凭据。外部模式会发送用户输入和分类提示词。当前只验证了本机服务。

## v0.3 板端控制台

网页、接口和命令行均随单文件程序部署。实时趋势每两秒采样，在内存保留近十分钟。体检报告默认保存在启动目录的 runs 下，重启后仍可查看。只展示指定板卡的实机记录。v0.4 已接入本地模型，模型不可用时由规则处理常用查询。查询示例有“现在温度多少”“查看 USB”“和上次对比”。主动抽测会读写一个临时文件。

默认仅监听本机。执行 `python3 boardagent.pyz web --board rk3588-01` 后从本机访问 `http://127.0.0.1:8765/`。也可通过 SSH 本地转发访问。访问码首次启动写入 `.boardagent-web/access`，仅在可信终端查看。浏览器在当前标签页会话中保存访问码，退出后清除。

手机直连需使用可信局域网、指定板端私有 IPv4 和 HTTPS。下面的示例在普通用户的部署目录中运行。将示例 IP 换成当前板卡地址。已有证书时请复用，避免覆盖。

```bash
cd /userdata/BoardAgent
umask 077
mkdir -p .boardagent-web
IP=192.168.1.100
if [ ! -e .boardagent-web/key.pem ] && [ ! -e .boardagent-web/cert.pem ]; then
  openssl req -x509 -newkey rsa:2048 -nodes -days 365 -sha256 -subj /CN=BoardAgent \
    -addext "subjectAltName=IP:$IP" -out .boardagent-web/cert.pem -keyout .boardagent-web/key.pem
fi
openssl x509 -in .boardagent-web/cert.pem -noout -fingerprint -sha256
python3 boardagent.pyz web --board rk3588-01 --bind "$IP" --port 8765
```

打开对应的 HTTPS 地址，核对证书指纹后输入访问码。若二维码或页面携带访问码，持有者可以查看记录与发起测试，不要分享。可在停止服务后将 access 文件移至私密备份处，重新启动会生成新码。禁止向公网转发该服务。前台运行可按 Ctrl+C 停止。服务不自动设置开机启动。

## v0.2 板级体检

在板端运行以下命令。首次建立记录，后续比较最近一次体检。长期回归可把 latest 换成固定的健康记录编号，避免将异常状态选作下一次的参考。

```bash
python3 boardagent.pyz health --board rk3588-01
python3 boardagent.pyz health --board rk3588-01 --baseline latest --exercise
```

默认检查只读系统信息，保存结果到 runs。记录包括 CPU 策略频率、温度、可用内存、挂载空间、USB、网络、串口映射、NPU/GPU 驱动、RKNN 运行库、音频卡和 HDMI 连接状态。未检测到可选资源会标记 SKIP。INFO 表示观测值。对比使用同一个结果目录中的记录，并核对板卡别名、板型和时间顺序。请为不同实物分配不同别名。

- 任一挂载点可用空间不足 1 GiB，或者基线中的驱动、串口映射和网络等发生变化时，结果可为 WARN，退出码 4。核对变化是否符合预期。原 USB 设备消失或标识变化会触发 FAIL，枚举不完整则标记 BLOCKED。
- 仅在目标板本地指定 `--exercise` 才运行单线程百万次平方求和、16 MiB 内存两轮校验、结果目录内 16 MiB 临时文件写入同步和回读校验。可用内存不足 128 MiB 或结果分区剩余不足 256 MiB 时相应测试不执行。文件随测试关闭清理。短时指标会受到缓存和负载影响，未设性能合格线。驱动可见不证明推理、渲染或音视频功能。
- MCP 的 `board_health` 提供只读检查和历史对比。首次无参数，复测可传 `{"baseline":"latest"}`。报告与命令行一致。

### SSH 传输校验

在电脑端安装可选的 link 依赖并使用已核对主机密钥的地址。此命令通过 Paramiko 读取用户的 known_hosts，默认使用本地密钥，也支持在交互终端提示输入密码。

```bash
python -m pip install ".[link]"
python -m boardagent link --board rk3588-01 --ssh user@host --ask-password
```

通过单条 SSH 连接发送随机的 8 MiB 数据，在内存回传后逐字节比较。upload_mbps 和 download_mbps 从电脑视角统计，包含加密和协议开销，两段时间以电脑收到确认信息为界。这是短时应用层测量，不能用来判定网口的线速上限。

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

可用工具为 board_inventory、board_health、usb_compare 和 demo_usb_cycle。工具返回成功时仍需读取测试判定。服务端固定目标，未提供任意 Shell 和串口写入工具。MCP 依赖位于运行客户端工具的主机。第三方聊天软件和语音入口尚未接入。

## 串口与故障样本

```bash
python -m pip install ".[uart]"
python -m boardagent uart --board demo --simulate --frames 10000
```

模拟使用 pySerial 软件回环。物理测试仅限 Linux 板端，在核对板卡手册、接口电平、目标端口独占与物理回环后，使用实际设备路径的 `--device` 和 `--confirm-loopback` 替换 `--simulate`。设备打开可能改变控制线状态。工具会检查控制台和部分映射冲突，不能自动确认夹具或所有占用者。出现首个错帧或超时即停止并记录证据。

[首轮调研与复现实验](research/rk3588-ubuntu/README.md) 保留早期设计依据和模拟样本。
