# 从陌生板到独立运行的测试助手

**首板为 RK3588 + Ubuntu。** 这是一份方向调研，附可复查的桌面实验。具体板型、板卡版本、内存、Ubuntu 版本和厂商内核待实测。文中给出的接口名称和验收条件供讨论。

## 先验证哪种体验

> “这是刚换了镜像的板子。帮我看看和上次有什么不同，重跑之前测过的项目，把退化的地方发到手机。”

这句话同时检验三件事。A 能认出板子并找回上次记录。B 能用相同标准复测，发现原来能用的功能消失了。C 能在开发电脑关机后继续执行，并把有依据的结果发回来。

**建议先让一条测试走完这三步。** 可复用的资产包括板卡档案、测试用例、判定条件和故障样本。对话工具和推理模型都允许替换。这样以后换模型或换板厂时，之前验证过的测试仍有价值。

| 用户动作 | 需要保留的内容 | 谁负责 |
|---|---|---|
| 第一次连接新板 | 系统观测、资料来源、板型、接线、待确认项 | A 的开发技能引导采集，厂商资料和实物补全 |
| 这次修好，下次自动查 | 输入、环境、成功判据、失败样本、可重复执行的命令 | B 的执行器运行并判断，AI 分析和提议修改 |
| 在手机上说“再跑一次” | 目标板、用例版本、任务编号、结果和证据 | C 的板端服务接受任务、排队、保存和回复 |

## A　拿到一块陌生板，首次连接能知道什么

先产出一张带来源的板卡档案。重要字段应区分“系统读到”“板厂文档声明”“实测通过”“仍待确认”。例如存在摄像头节点只证明系统列出了设备，要证明出图还需要采集到有效帧。

- **可先自动采集**　设备树型号和兼容串、系统与内核版本、可见内存、活动控制台、部分设备节点。Linux 建议用户态从 [/proc/device-tree](https://www.kernel.org/doc/Documentation/ABI/testing/sysfs-firmware-ofw) 读取设备树，兼容串按具体到通用排序，见[内核说明](https://docs.kernel.org/devicetree/usage-model.html)。
- **需要结合板卡资料**　排针位置、电平、复用、哪些排针已接外设、扩展板版本。板商手册和已验证的连线优先，保留来源与版本。相同 SoC 的另一块板只能提供线索。
- **需要运行时复核**　目标口是否被内核控制台、登录服务、蓝牙或业务程序占用。读取不充分时只列为候选。当前样例未检查所有占用者，也不会批准任何端口执行测试。

### 用公开样本验证了什么

从 Linux v6.18 中取出下列 8 份板级设备树的 `model`、`compatible` 和 `stdout-path`，依据相应的包含文件补齐调试输出字段。将这三项按设备树的二进制字符串格式写入临时目录，再用同一份 [probe.py](probe.py) 回读。8 个样本的板级标识都能保留，空目录保持未知。完整链接和字段见 [samples.json](samples.json)。

| 芯片 | 两个公开样本 | 样本声明的调试输出 |
|---|---|---|
| RK3588 | [ROCK 5B](https://github.com/torvalds/linux/blob/v6.18/arch/arm64/boot/dts/rockchip/rk3588-rock-5b.dts)、[EVB1 V10](https://github.com/torvalds/linux/blob/v6.18/arch/arm64/boot/dts/rockchip/rk3588-evb1-v10.dts) | serial2，1,500,000 |
| RK3576 | [EVB V10](https://github.com/torvalds/linux/blob/v6.18/arch/arm64/boot/dts/rockchip/rk3576-evb1-v10.dts)、[ArmSoM Sige5](https://github.com/torvalds/linux/blob/v6.18/arch/arm64/boot/dts/rockchip/rk3576-armsom-sige5.dts) | serial0，1,500,000 |
| RK3566 | [ZERO 3W](https://github.com/torvalds/linux/blob/v6.18/arch/arm64/boot/dts/rockchip/rk3566-radxa-zero-3w.dts)、[Quartz64 A](https://github.com/torvalds/linux/blob/v6.18/arch/arm64/boot/dts/rockchip/rk3566-quartz64-a.dts) | serial2，1,500,000 |
| H618 | [Orange Pi Zero 3](https://github.com/torvalds/linux/blob/v6.18/arch/arm64/boot/dts/allwinner/sun50i-h618-orangepi-zero3.dts)、[Zero 2W](https://github.com/torvalds/linux/blob/v6.18/arch/arm64/boot/dts/allwinner/sun50i-h618-orangepi-zero2w.dts) | serial0，115,200 |

范围仅覆盖已摘取字段的解析，未编译完整 DTB、加载叠加配置或识别实物。厂商镜像可能改写这些字段，多块同型号板也可能使用相同兼容串。建议用用户分配的设备别名区分具体设备，板级标识用来选配置。

**RK3588 的一个具体风险**　[主线 ROCK 5B 共用配置](https://github.com/torvalds/linux/blob/v6.18/arch/arm64/boot/dts/rockchip/rk3588-rock-5b-5bp-5t.dtsi)指定 serial2。[瑞芯微 6.1 的公共配置](https://github.com/rockchip-linux/kernel/blob/develop-6.1/arch/arm64/boot/dts/rockchip/rk3588-linux.dtsi)又展示了 serial-id 2 与 ttyFIQ0 的组合。两份配置来自不同内核树。不能把 UART2、serial2、ttyS2 和排针编号机械对应。实验用合成输入验证能同时保留 FIQ 编号和控制台名。真机仍需核对最终设备树、[内核控制台](https://docs.kernel.org/admin-guide/serial-console.html)和板卡手册。

## B　让 AI 的一次纠错变成以后的自测

**保留能复现问题的输入，同时保留能拦住错误修复的反例。** 以串口为例，初版只比较收发数量。构造一个数量正确但内容损坏的样本后，旧判断误报通过。加入逐帧内容校验后，错误能被精确定位。这个例子展示了如何改进用例，本轮使用预先编写的实验脚本，未验证模型自主修复驱动。

| 本地场景 | 写入帧数 | 完整收回 | 判定与证据 |
|---|---:|---:|---|
| 正常软件回环 | 10,000 | 10,000 | PASS，逐帧一致 |
| 在接收端改变第 73 帧的一个比特 | 10,000 | 10,000 | FAIL，数量检查漏报，内容检查命中 |
| 清空第 73 帧的回环缓冲 | 10,000 | 9,999 | FAIL，读取超时 1 次 |
| 声明未确认回环线 | 0 | 0 | BLOCKED，前提不足 |
| 声明目标为控制台 | 0 | 0 | BLOCKED，目标保留 |

[原始结果](results.json)使用 [pySerial 的软件回环](https://pyserial.readthedocs.io/en/latest/url_handlers.html#loop)。每帧 8 字节，前半是序号，后半是其逐位取反值。后两项直接注入前提状态，未自动侦测接线或占用。实验只验证判断逻辑，不能推导物理误码率、带宽、驱动可靠性。

### 自动纠错的边界

1. 把失败用例、已知正常样本、环境版本、原始日志归档。先排查接线、环境和测试程序，再定位业务代码或驱动。
2. AI 可以生成最小复现、增加诊断、起草补丁。先在副本重跑正常和故障样本，保留首轮结果。建议最多自动修订两轮，仍然失败就列明阻塞原因。
3. 用旧故障样本验证新用例仍能报错。测试标准单独版本化，禁止通过跳过失败项、放宽阈值或覆盖旧基线获得通过。
4. 修复在目标板通过后，再把用例加入对应板型的回归计划。若同板在相同接线下升级前能识别设备、升级后设备消失，应报告回归嫌疑。用例不能因为设备消失就自动从计划删除。
5. 区分 PASS、FAIL、BLOCKED 和执行器自身的 ERROR。无设备支持的用例可标 SKIP，单列覆盖率。重试后通过也保留第一次失败，方便发现偶发问题。

**可复用的测试来源**　Ubuntu 上优先评估 [Canonical Checkbox 的用例组织](https://canonical-checkbox.readthedocs-hosted.com/stable/explanation/understanding/)和[远程执行](https://canonical-checkbox.readthedocs-hosted.com/stable/explanation/remote/)。跨发行版可挑选 [Linaro Test Definitions](https://test-definitions.readthedocs.io/en/latest/) 的独立脚本，核对每个脚本的依赖、安装和写入行为。内核回归可按需引入 [kselftest](https://docs.kernel.org/dev-tools/kselftest.html)，解析 [KTAP](https://docs.kernel.org/dev-tools/ktap.html) 时保留跳过和预期失败。触及启动、死机和上下电时再接 [labgrid](https://github.com/labgrid-project/labgrid) 与外部控制硬件。

## C　让板子离开电脑后仍然工作

| 验收目标 | 可行路径 | 需要实测 |
|---|---|---|
| 关掉电脑，手机仍能发起任务 | Ubuntu 常驻服务，手机局域网页或聊天入口，模型可用远端 API | 电脑断开后能接单、查询、取消、取回证据 |
| 断开互联网，已保存的测试仍然执行 | 本地用例与判定程序，加 [systemd.timer](https://www.freedesktop.org/software/systemd/man/254/systemd.timer.html) 或板端调度，记录落盘 | 无网络无模型时仍能运行，重启标记中断，网络恢复后只补发一次摘要 |
| 完全本地理解中文指令 | 近场麦克风或局域网手机录音，本地语音识别，固定意图或本地模型调用工具 | 含糊口令能追问，错误板号不会触发动作，测首响应、整体时长和峰值内存 |

**入口候选**　[PicoClaw 工具配置](https://github.com/sipeed/picoclaw/blob/main/docs/reference/tools_configuration.md)支持接入 MCP。它也有[飞书](https://docs.picoclaw.io/docs/channels/feishu/)、[微信](https://docs.picoclaw.io/docs/channels/weixin/)和[定时任务](https://docs.picoclaw.io/docs/cron/)文档。手机网页适合先验证局域网链路，聊天平台依赖平台账号和网络。微信接入还要考虑单会话和回复限制，多板可以先用一个入口按设备别名路由。聊天入口只提供已注册的测试动作，限制发送人和目标板，不给普通消息通用管理员命令权限。

**语音和模型分开评估**　第一轮可用手机按住说话，确认转写文本，再调用测试。离线中文语音可试 [sherpa-onnx 的 SenseVoice](https://k2-fsa.github.io/sherpa/onnx/sense-voice/index.html)。常用指令可先走固定意图，复杂诊断再评估 [RKLLM Server 的 Function Calling](https://github.com/airockchip/rknn-llm/blob/main/examples/rkllm_server_demo/README.md)。工具调用仍要由客户端验证并执行。与 PicoClaw 的接口兼容性、中文准确率和多轮工具调用均未实测。

[瑞芯微 RK3588 基准](https://github.com/airockchip/rknn-llm/blob/main/benchmark.md)中，RKLLM 2.0.0 在最高频率下，Qwen2.5 Instruct 1.5B W4A8 输入 2,048、输出 64 个 token 时，解码 22.49 token/s，峰值驻留内存约 1,212 MiB。这只提供量级参考。模型生成速度无法证明测试指令的正确率，驻留内存也不等同于整板内存需求。执行 NPU、DDR 或温升测试时，应记录或暂停同板推理负载，在采集完成后再生成解释。

### 本轮接口实验

使用 [MCP Python SDK 1.30.0](https://pypi.org/project/mcp/1.30.0/) 在 Windows 上启动客户端和独立工具进程，通过标准输入输出完成握手、工具发现、调用和参数校验。没有监听网络端口。板卡字段回放和五项串口场景均与直接运行得到的 JSON 相同，非法场景参数被拒绝。见 [MCP 实测结果](mcp_results.json) 和 [MCP 工具协议](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)。

**调用成功与测试通过要分开记录。** 比如第 73 帧损坏时，工具正常执行并返回 FAIL。手机端应该提示“串口帧内容不一致”，不能因为工具调用成功而显示“硬件正常”。本次没有接入真实模型、PicoClaw、聊天平台或语音设备。

## SDK 值得先固定什么

| 需要跨项目复用 | 建议稳定的字段或行为 |
|---|---|
| 板卡档案 | 设备别名、板型及版本、软件版本、观测来源、外设逻辑名、接线、保留资源 |
| 测试用例 | 用例 ID 与版本、前提、参数范围、资源互斥、超时、清理、判定条件和故障样本 |
| 运行记录 | 任务 ID、板卡和固件版本、原始结果、判定、重试历史、证据位置、与上次可比结果的差异 |
| 入口和权限 | 允许的动作、调用者、目标板、请求去重、取消和回执。烧录、改设备树、切电等动作单独授权 |

建议首轮只暴露“查看能力、运行用例、查询任务、取回结果”。长任务立即返回任务编号，手机掉线不应终止测试。回归计划和历史结果应独立于聊天记录。后续接入 RK3576 或 H618 时，先只换板卡档案或适配器，检查测试逻辑能否保持不动。公共 SDK、第三方脚本、模型权重和各厂商二进制分开管理，发布前逐项核对许可。

**单板的边界**　内核卡死、启动失败或断电后，板上的 Agent 无法继续采集。需要覆盖此类故障时，可以评估用 H618 做独立串口记录端，配合受控电源或复位器。它是可选扩展，日常测试仍可单板运行。

## 第一轮真机验收建议

1. **只读摸底**　RK3588 Ubuntu 用普通用户运行 [probe.py](probe.py)。核对型号、内核、可用设备名称和控制台线索，确认接线前不写外设。厂商镜像字段缺失时记录未知。样例只枚举部分设备，不能确认 NPU 或摄像头功能。
2. **快速形成可重复用例**　建议选 USB 枚举作为第一条无需外部仪器的测试。同一个已知设备，在相同端口做接入、拔出、重新接入三次观察，预期为可见、缺失、恢复。提前约定设备应在场时，缺失才算回归。记录设备型号与拓扑，避免直接绑定动态编号。
3. **验证真正的数据收发**　核对原理图和运行时占用，选择独立业务串口与匹配的回环夹具。验证正常、断开后超时、重连后恢复。测试只覆盖被测路径，要求外设联调时用第二个独立端点。样例没有发帧到真机的功能。
4. **验证独立运行**　关掉开发电脑，用手机发起同一用例，再断外网运行已保存的测试。两种入口应能返回相同的判据与证据。重复消息只能创建一次任务。
5. **验证可移植性**　建议第二块优先选择 H618，检验是否误把 Rockchip 的接口名、工具路径或推理库写进了通用逻辑。若目前重点是同厂商 SDK 迁移，可先用 RK3576。

### 复现实验

这组文件仅供调研，不会部署服务或操作物理串口。在本目录中使用单独的 Python 环境，本次为 Windows Python 3.14.5。MCP 试验所用版本的 Python 要求为 3.10 以上，Ubuntu 板端运行只读采集脚本不需要 MCP 或 pySerial。

```bash
python -m pip install pyserial==3.5 mcp==1.30.0
python -B replay.py
python -B mcp_trial.py
```

[replay.py](replay.py) 将本次模拟结果打印到终端。[mcp_trial.py](mcp_trial.py) 对照保存的 [results.json](results.json) 检查两种入口结果，遇到差异会终止。两项均可在依赖已安装后离线运行。真机上独立使用的只读采集命令为 `python3 -B probe.py`。
