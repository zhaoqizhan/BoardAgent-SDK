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

## v1.1 原生 Agent 运行时和流式讨论

云端 Responses 网关可用时，Agent 任务会在 `/userdata/BoardAgent/runtime-0.30.0` 的独立依赖环境中使用 OpenAI Agents SDK 执行。板端父进程仍负责工具发现、权限、设备锁、证据和报告。工具结果通过受控 JSON 管道返回，模型无法直接获得板端 Shell 或凭据。当前运行时最多五轮决策和六项工具，失败后保留已经完成的证据。

普通设计讨论支持 Responses 流式输出。明确只讨论时不读取板端状态、不发现工具、不启动硬件任务。页面收到首段文字后显示生成进度，刷新或中断后不会把未完成回答标记为硬件通过。

云端请求按建连、响应头、响应正文和 SSE 事件区分错误。工具执行完成但模型总结超时时，报告状态为 `PARTIAL`，并保留已执行项和硬件判定。

依赖环境和服务切换均放在 `/userdata/BoardAgent`。板端没有 pip 时使用预构建 ARM64 依赖包。运行时不可用会回退到原有的受限 JSON 规划器。

“好的，现在给我实现”“接下来开始开发”等明确转折会启动自主开发任务。任务会把最近的方案摘要传给应用生成器，生成单文件 Python 原型，在隔离环境运行 self-test，失败时最多自动修正三次，并保存最终源码。self-test 通过只代表状态机和配置检查通过，不能代表摄像头、NPU 或模型已经在真实硬件上通过。真实外设调试仍需后续阶段接入。

明确要求“创建工程”“多文件实现”或“CMake 工程”时，控制台会调用多文件工程生成器。它只接受受限 JSON 文件清单，最多 16 个文件和 128 KiB 源码，当前 Python 入口运行 self-test。工程文件会保存到工作区，报告支持工程 ZIP 下载。工程报告中的 `saved` 是文件列表，已单独处理。

## v1.0 自主任务和技能迁移

在「板端助手 → Agent 自主任务」输入目标，例如“看看联网是否稳定，再核对近期内核有没有掉线记录”。此入口将目标和运行时发现的工具交给模型，不需要中文命令前缀。原聊天入口仍可使用快捷指令。任务在后台执行，支持查看进度、停止和逐步审阅证据。

- **发现与执行**　工具由板端 SDK 注册，按内核接口和工具依赖筛选。最多调用 6 个不同工具，每批至多 3 个。工具结果参与后续决策。仅本地模式在首批全部通过时结束，出现异常最多补查一批。小模型可能漏选或多选。混合和云端优先模式在此入口使用当前云端配置，最多 4 轮决策，连同代码生成和修正总计最多 7 次请求。
- **隔离编程**　默认关闭。勾选后可附带当前编辑器源码，并要求模型运行及修正。仅本地支持模板生成及受约束的 Python 标识符错误修正。启用云端时，任务目标、证据、程序输出、修正所需源码及报错可能发送给服务商。不要包含凭据。程序退出码 0 仅表示本次程序执行成功。
- **复用**　通过的任务在报告中保存 schema 2 技能，记录实际执行的工具 ID 和可选的成功程序源码。在目标板打开「工具与技能 → 导入技能 JSON」，预检通过后在本地重新执行。含程序的技能需逐次核对源码并确认。技能会重新读取目标板数据，不含历史观测或服务商配置。源码中自行写入的地址、路径及敏感信息仍会随文件导出。
- **可移植范围**　网络工具按目标板重新选择有线接口，优先使用在线的 eth 或 en 前缀网口。缺少必要工具时拒绝整份技能。设备枚举和状态读取不能证明物理收发正常。旧版诊断技能仍可在原诊断报告中使用。
## v0.9 外设调试和多文件工程

在控制台「外设资源」查看驱动和节点，展开各接口标题可查看原始字段。助手支持“查看硬件接口”“查看 I²C 和 SPI”。板端受控接口与隔离构建分开，程序只读取本次 board.json 快照，不能打开宿主机的设备节点。

| 接口 | 板端操作 | 限制 |
| --- | --- | --- |
| GPIO | 按芯片和线偏移查询方向、占用、使用者 | 不改变引脚。缺少字符设备权限时可查看带时间的管理员快照 |
| UART | 独占业务串口，确认后在 115200 8N1 下回环 4 帧 | 需预先确认接线、电平、端口独占与夹具。禁止调试控制台 |
| I²C | 枚举内核登记设备，经已绑定的 RTC 驱动读取日期时间 | 不扫描地址、不写寄存器。登记不等于器件应答 |
| SPI | 读取驱动绑定及累计消息、字节、错误数 | 保持 RK806 等在用驱动绑定，不产生额外传输 |
| CAN | 已启用的接口可监听 2 秒，最多 16 帧经典 CAN | 不启动接口、不改位速率、不发帧。记录中含接收到的帧数据 |

GPIO 快照可由管理员核对 [采集脚本](tools/gpio-snapshot.py) 后，在板端部署目录手动生成。脚本使用 [Linux GPIO 字符设备 ABI](https://docs.kernel.org/userspace-api/gpio/chardev_v1.html)。更换开发板后需重新采集。控制台仍使用普通用户运行。

```bash
cd /userdata/BoardAgent
sudo python3 -ISB gpio-snapshot.py > gpio-snapshot.json
```

在「开发工作区 → 运行硬件示例」或聊天输入“运行 CMake 硬件示例”。示例包含两个 C 文件和一个头文件。自定义工程可通过「CMake 工程」勾选最多 16 个已保存的 .c、.cpp、.h、.hpp 文件，或输入“构建 CMake 工程 periph_main.c periph.c periph.h”。由 SDK 生成单目标 CMakeLists.txt 和 board_hw.h，支持 C11 与 C++17。报告可以下载包含源码、构建描述与当次硬件快照的 ZIP。重新选择文件构建时读取工作区当前版本。

Linux ARM64 glibc 环境可在部署目录执行 `python3 -IB install-cmake-arm64.py`。将 [安装脚本](tools/install-cmake-arm64.py) 复制到该目录即可。脚本从 PyPI 下载固定版本并校验 SHA-256，将 CMake 3.31.6 放在 runtime/cmake。构建环境还需要 GNU Make、GCC 或 G++，沿用单文件构建的隔离和资源限制。
## v0.8 板端开发工作区

打开控制台的「开发工作区」，新建、打开和保存文件，点击「编译运行」执行编辑器当前内容。运行已保存的文件可以使用终端或直接对助手说下面这些话。

- 生成并运行 Python 测试脚本，检查网口和 CPU
- 列出工作区文件
- 查看文件 example.c
- 运行 example.c
- 终端 uname -m

网页助手对“生成并运行”“生成并执行”“编写并运行”开头的明确程序请求会直接启动，其他生成需求先填入工作区。终端提供 pwd、ls、uname -m、cat、head、tail、wc、run、python3 及编译器版本查询。用 `cat board.json` 查看本次采样字段。开发运行记录中可对照各轮源码、输出及退出码。PASS 表示程序退出码为 0，实际覆盖范围取决于代码。

**模型与费用**　仅本地模式用固定 Python 模板读取 eth0、USB、CPU、温度、内存或分区数据，可修正部分 print 拼写错误。混合及云端优先模式通过已选模型生成源码。勾选「自动修正」或明确要求自动修正后，遇到可识别的编程错误最多重试两次，会向该模型发送源码和错误输出，可能含程序打印的数据，请勿包含凭据。断言失败、超时和一般测试失败不触发自动修正。生成或修正得到的新文件另存，避免覆盖原稿。请核对每轮代码及测试条件。

**运行边界**　OK3588 使用 `/userdata/BoardAgent/workspace`（与 runs 同级），限制 128 个文件，每个最多 32 KiB。支持单文件 Python 3、C、C++。程序读取当前源码和本次板卡观测快照，临时文件写入 /tmp，结束即丢弃。程序没有直接访问外设、网络和主机用户目录的接口。源码和输出保存在 runs 中，持有控制台访问码的客户端均能读取，仅限可信用户使用。

执行依赖 Linux 用户命名空间、Bubblewrap、setpriv、prlimit、Python 3 和相应的 GCC/G++ 工具链。缺少隔离条件时不在宿主机直接运行。单次编译运行限制 10 秒、每进程 6 秒 CPU、256 MiB 地址空间、单文件写入 4 MiB 和约 12 KiB 输出。上述限制不提供整机资源配额，不能作为多租户环境使用。
## v0.7 自主诊断与技能复用

在网页助手里输入“帮我排查网口偶发掉线”或“自主诊断 USB 和温度”。任务直接在板端后台启动。问“查看进度”“停止诊断”或“诊断报告”即可跟进。控制台同一时刻只执行一项体检、回归或诊断。停止时会等待当前模型请求结束，已发出的请求无法撤回。

1. 本地统计本次启动后最近 30 分钟、最多 250 条内核日志中的匹配事件。没有日志权限会标记 BLOCKED。保留统计数字，不保存和上传原始日志。
2. 混合和云端优先模式会发送用户目标、事件计数及所需的采样摘要。模型最多参与三次请求，分别规划首轮、决定是否补查、生成解读。每个计划只允许采样 2–6 次，间隔 1–2 秒。模型输出不可用时由板端规则继续。
3. 诊断覆盖 USB 枚举、eth0 链路、在线 CPU、分区空间和 SoC 温度。未识别到具体项目时默认采集这五项。判定仅针对已检查项目，不验证其他硬件或故障已修复。出现异常时追加复测，保留最严重的板端判定。
4. 在「测试记录 → 自主诊断」查看执行时间线、逐轮数据及模型建议。通过的诊断附带 `skill.json`，可点击「导出技能」或「复用技能」。复用时按保存的项目、轮数及间隔本地重跑，并重新检查日志，不调用云端。

命令行默认使用本地规则。技能文件只定义采样步骤，不包含可执行命令、密钥或原始观测。

```bash
cd /userdata/BoardAgent
python3 boardagent.pyz diagnose --board rk3588-01 '排查网口掉线'
python3 boardagent.pyz diagnose --board rk3588-01 --skill runs/<运行编号>/skill.json
```
## v0.6.1 自动回归

在控制台点「自动回归」，或发送“USB 和网口回归 10 轮，间隔 2 秒”。板端用本地规则识别项目和数字，未指定或未匹配时预选全部五项。网页助手遇到完整的短时只读指令（例如“网口和 CPU 回归 10 轮，间隔 3 秒”）可直接启动，轮数乘间隔不得超过 180 秒。其余计划先确认，默认 5 轮，每轮采样完等待 2 秒。关闭计划弹窗后可在同一标签页回复“确认开始”或“取消计划”。发送“开始测试了吗？”或“查看进度”会直接读取当前控制台任务状态，服务重启后可在测试记录查找已保存的报告。可选 2–60 轮、间隔 1–30 秒。网页关闭后任务继续，停止会保留已采样的轮次，重启服务会中断在途任务。

- 以第一轮为基线。「作为基线复测」使用同一板卡上指定 PASS 报告的首轮数据，保留原项目集合。「再跑一次」采用新首轮。
- USB 端口消失、标识改变、eth0 离线及分区消失会报 FAIL。检查 CPU 在线核心、链路速率及错误计数变化。任一分区可用空间低于 1 GiB 或 SoC 温度相比基线上升至少 10 °C 时提示 WARN，供复核使用。
- 异常或采样不完整时再采一轮，最终保留整次任务中最严重的判定。PASS 仅覆盖采样点，无法排除间隔内掉线，也未验证 USB 数据传输、网络吞吐或负载稳定性。
- 「测试记录 → 自动回归」可查看逐轮证据及下载 JSON。「查看回归结果」返回最近一次摘要。启用云端后「分析回归报告」将最近一次的结论与分项摘要交给模型解读，可能计费。模型无权更改判定。

命令行示例会直接开始，报告存放在 `runs/<运行编号>/` 下。

```bash
cd /userdata/BoardAgent
python3 boardagent.pyz regress --board rk3588-01 --targets usb network --count 5 --interval 2
```
## v0.5 本地与云端混合助手

首次启动保持仅本地。打开控制台，在「板端助手 → API 与模式 → 添加配置」选服务商，填入自己的 API Key。点「选择模型 → 填入配置」或手动输入模型 ID，点「测试连接」发送一次简短请求，保存后再选择「启用混合」或「云端优先」。同一服务商可保存多组模型和密钥。配置对这台板的所有配对客户端生效。

| 模式 | 示例与行为 |
| --- | --- |
| 仅本地 | “温度和内存多少？”由本地模型选工具，固定格式返回实测值。 |
| 混合 | 常用短查询留在本地。“结合温度趋势分析是否有散热问题”“分析上次体检报告”等问题交给云端。规则无法识别的提问也可能发往云端。 |
| 云端优先 | 普通问答交给所选云端模型。复查、直接查看历史、体检确认和操作限制仍由板端处理。 |

**接口选择**　支持 [OpenAI Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) 兼容接口和 [Anthropic Messages](https://platform.claude.com/docs/en/api/messages/create)。预设包含 [DeepSeek](https://api-docs.deepseek.com/)、[通义千问](https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope)、OpenAI、Claude 和 [Gemini](https://ai.google.dev/gemini-api/docs/openai)。请按账号所在区域、工作空间和服务商文档调整地址。自定义地址仅接受公网 HTTPS Base URL，应包含所需版本前缀，省略具体接口路径。不跟随重定向。部分网关不提供模型列表，连接测试仅验证文本响应，模型仍需能按照提示输出 JSON。

**数据与费用**　云端会收到当前问题、这个页面最近三轮云端问答及按需获取的观测摘要，例如网口状态、USB 标识、内核版本、趋势统计或体检项状态。模型可在同一份板端采样上再选择两轮只读工具，每轮至多三项，每次提问至多三次云端请求。回答下方可展开板端观测核对。模型没有终端执行权限。连接失败、超时或工具协议无效时显示原因并回退本地。配置变动会清空后续请求携带的对话上下文，其他页面需刷新。已发出的请求无法撤回。

**凭据**　板端使用 `.boardagent-web/providers.json` 原子保存配置和明文密钥，Linux 文件权限为 0600。网页不会读回密钥。请保护访问码、板端账户和备份，所有持有访问码的人都能用已保存的配置产生费用。更换地址或协议需重填密钥，更换地址、协议、密钥或删除当前配置会切回本地。请勿将密钥填入名称、地址、模型 ID 或聊天内容。

CLI 默认保持本地。以下命令显式使用控制台的当前配置，可能产生云端费用。指定了自定义凭据目录时请同时传入 `--keys`。

```bash
cd /userdata/BoardAgent
python3 boardagent.pyz --json ask --board rk3588-01 --use-profile '分析当前温度趋势，说明还需要什么测试'
```

### v0.5.3 快捷切换模型与推理强度

启用云端配置后，点击板端助手的「选择模型」按钮，搜索或刷新网关模型列表，选择模型后点「应用」。保留当前 API 地址、密钥和混合或云端优先模式。编辑当前 API 时也能在模型 ID 旁点击「选择模型」。若还有其他配置改动，先点「填入配置」，再点「保存配置」。仅本地时点击「启用云端」会打开配置管理。切换后清空随下一次请求发送的历史上下文，设置由整台板共用。

Responses 配置支持「低、中、高、超高、最高」五档，分别发送 `low`、`medium`、`high`、`xhigh` 和 `max`。选择新模型或点击「恢复默认」后，省略 `reasoning.effort`。网关没有提供每个模型的档位清单，具体支持范围请参考[推理参数说明](https://developers.openai.com/api/docs/guides/reasoning)及实际网关响应。如果指定档位被拒绝，请恢复默认。
### v0.5.1 自建 Responses 网关

在编辑器选择「OpenAI Responses」，填入 Base URL 和模型 ID。板端使用 Bearer 认证，按需请求 `/models`，问答使用非流式 `/responses`，设置 `store=false`。网关需支持文本输出。该适配只接入模型问答，不执行 Codex 客户端的沙箱、搜索或图片生成配置。

默认仅允许公网 HTTPS。确需在可信局域网中使用 HTTP 时，板端管理员可在 `--keys` 目录中创建权限为 0600 的 `gateway.json`，然后重启控制台。下面是示例地址。

```json
{"base":"http://192.168.1.10:8080/v1","actor":"example"}
```

仅此地址和 Responses 协议可使用例外。可选字段 `actor` 对应网关要求的 `x-openai-actor-authorization` 请求头。密钥仍通过控制台单独保存。HTTP 明文传输密钥、问题和观测数据，建议优先使用 HTTPS。删除该文件后重启即可关闭例外。
## 本地模型与工具选择

打开控制台询问“还剩多少内存和磁盘空间”，再输入“再查一次”。界面记录工具名、选择方式和耗时。也能在板端直接运行下面的命令。

```bash
cd /userdata/BoardAgent
python3 boardagent.pyz --json ask --board rk3588-01 '帮我看网线插上没'
```

模型负责选择最多三个工具，数值取自板端观测。助手会处理温度、内存、存储、CPU、网络、串口、USB、音视频、推理环境、板型和体检报告。页面仅记住本次会话上一轮选中的工具。体检和对比先打开确认框，模型没有命令执行权限。CLI 只提示如何执行。遇到不支持的问题，小模型可能选错工具，请检查工具名。

实机使用 [Qwen3-0.6B Q8_0](https://modelscope.cn/models/Qwen/Qwen3-0.6B-GGUF) 和 [llama.cpp b6500](https://github.com/ggml-org/llama.cpp/tree/b6500)。部署目录中的 models 存放 GGUF，runtime 存放本机编译的 llama-server。二者分别保留许可证，不打包进 Git。实机模型 SHA-256 为 `9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031`。

已部署的 OK3588 重启后，进入部署目录执行 `sh start-ok3588.sh 当前局域网IPv4地址`。地址需匹配证书。此脚本使用临时 systemd 单元、普通用户 forlinx 和 CPU 4 至 7，具体参数见 [启动脚本](tools/start-ok3588.sh)。在其他板卡使用前需调整用户、核心、目录和板卡别名。程序驻留会占用内存，做性能基准时可先执行 `sudo systemctl stop boardagent-model`。

默认请求本机 `http://127.0.0.1:8181/v1/chat/completions`，需要支持 JSON Schema。BOARDAGENT_API_BASE 与 BOARDAGENT_MODEL 仅用于回环地址上的本地推理。v0.5 起不再读取 BOARDAGENT_REMOTE 和 BOARDAGENT_API_KEY，请在控制台重新添加云端配置。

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
