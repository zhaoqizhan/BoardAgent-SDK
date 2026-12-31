# BoardAgent 的 Agent 架构选型与验证

**状态**　调研建议，尚未选定或部署新运行时。基线为 [v1.0.0 · 368f53f](https://github.com/zhaoqizhan/BoardAgent-SDK/tree/368f53fcb15e83bd4925f31c2bb949f4b39656ae21a091b2ca42d7e759dfbfad)。目标为 RK3588 Ubuntu 22.04 ARM64、Python 3.10。小内存板与精简根文件系统需要单独评估。

**建议先做一个可撤销的选择**　BoardAgent 继续负责实际设备、权限、测试证据与任务状态。单独启动可替换的 Agent 进程，优先验证 OpenAI Agents SDK Python，保留 Pi 作为第二候选。Codex 和 OpenCode 可作为开发者使用的客户端，通过 MCP 调用相同的板端能力。手机与语音接入独立排期。先用一个 Agent 验证闭环。

选型的关键约束是现有局域网 Responses 网关、可切换服务商、板端独立运行、已有 Python 工具和跨板迁移。优先 Python 的依据是接入成本和审批机制。模型质量、真实网关兼容性和板端内存仍需实测。

## 1. 两次失败揭示了什么

两次任务最后一次请求到结果文件落盘都约 25.05 秒。一次在五个工具完成后中断，一次在首轮中断。计时由开始时间、文件时间与保留一位小数的执行轨迹推算。与 25 秒套接字超时高度吻合。原始异常已被归并，无法从存档确认是等响应头、读正文还是网关自身超时。没有证据将其归因于证书、摄像头、模型能力或板端算力。

| 基线代码 | 对用户的影响 | 建议 |
|---|---|---|
| [普通聊天](https://github.com/zhaoqizhan/BoardAgent-SDK/blob/368f53f/boardagent/agent.py#L171-L245) 预取关键词命中的观测，最多三轮诊断 | 讨论 USB 方案也可能带上实际设备情况 | 显式讨论模式发送空工具集，不预采集，独立上下文 |
| [自主任务](https://github.com/zhaoqizhan/BoardAgent-SDK/blob/368f53f/boardagent/orchestrator.py#L172-L187) 强制模型选择工具或给出 JSON 回答，截取 1600 字符 | 长方案需要完整生成并成功解析，等待期间看不到进度 | 用原生工具协议，文本、追问和工具请求分别处理 |
| [执行循环](https://github.com/zhaoqizhan/BoardAgent-SDK/blob/368f53f/boardagent/orchestrator.py#L234-L285) 最多四轮、六项，已用工具从候选中移除 | 无工具回答会被标为 BLOCKED。连续四轮都选工具时没有单独总结机会。修复后无法直接复查同一工具 | 允许直接结束，按参数与证据变化控制重复，预留收尾预算 |
| [请求层](https://github.com/zhaoqizhan/BoardAgent-SDK/blob/368f53f/boardagent/providers.py#L88-L158) 使用非流式请求，合并多类异常 | 同一个报错覆盖网络中断和响应格式问题 | 记录请求阶段、首事件、最后事件、终态与脱敏错误类别 |
| [后台任务](https://github.com/zhaoqizhan/BoardAgent-SDK/blob/368f53f/boardagent/console.py#L216-L265) 持有全局锁，结束时保存报告 | 等模型时占用执行入口，进程中断后缺少中间状态 | 记录持久任务事件，仅在真实资源操作期间持有相应锁 |
| [MCP](https://github.com/zhaoqizhan/BoardAgent-SDK/blob/368f53f/boardagent/server.py) 有四个工具，含一个模拟场景，[网页自主任务](https://github.com/zhaoqizhan/BoardAgent-SDK/blob/368f53f/boardagent/orchestrator.py#L25-L82) 动态发现，现场为 17 项 | 换一个 MCP 客户端无法直接继承全部网页能力 | 建立一份工具注册表，按客户端和授权过滤。保留模拟数据标识 |

已存在的结果回传能力应保留。模拟测试证实旧循环能将观测交回模型。问题集中在何时使用工具、何时结束、如何维持状态及如何向用户报告失败。

## 2. 成熟实现的分工

| 项目与一手资料 | 核心机制 | 在本项目中的定位与代价 |
|---|---|---|
| OpenAI Agents SDK Python · [运行循环](https://github.com/openai/openai-agents-python/blob/66f3ca382d1bcb97850aaf7fbb8ecd7627d01a87/src/agents/run_internal/run_loop.py)、[审批](https://openai.github.io/openai-agents-python/human_in_the_loop/)、[会话](https://openai.github.io/openai-agents-python/sessions/) | Runner 串联模型、工具结果和终态。审批中断可导出 RunState，批准或拒绝后恢复。会话可用 SQLite | 首选验证。可包装已有 Python 函数，能复用审批与流式事件。需要独立依赖环境、自定义网关验证和持久任务表。SDK 本身不提供硬件隔离 |
| Pi · [内层工具循环与外层追问](https://github.com/earendil-works/pi/blob/58ac65df2476a35430267a9d0c77fb9f9cb9a5a4/packages/agent/src/agent-loop.ts)、[Responses 适配器](https://github.com/earendil-works/pi/blob/58ac65df2476a35430267a9d0c77fb9f9cb9a5a4/packages/ai/src/api/openai-responses.ts)、[RPC](https://github.com/earendil-works/pi/blob/58ac65df2476a35430267a9d0c77fb9f9cb9a5a4/packages/coding-agent/docs/rpc.md) | 执行前检查参数与策略，支持串行工具、运行中插话和排队追问。完整 coding-agent 还管理压缩及重试 | 第二候选。适合强调多服务商与交互控制的产品。Core 与完整 CLI 能力不同。需增加 Node 或独立进程和 Python 桥接。该 Responses 适配器请求流式输出 |
| Codex · [循环](https://openai.com/index/unrolling-the-codex-agent-loop/)、[App Server](https://developers.openai.com/codex/app-server/)、[配置](https://developers.openai.com/codex/config-reference/) | 线程、轮次、事件项分层，支持恢复线程、流式增量、审批及中断。模型提供方协议为 Responses | 可用作代码工作区客户端或独立对照。可复用完整编辑流程。需要收紧内置终端、文件和工具权限，单独验证网关事件兼容性。[官方仓库](https://github.com/openai/codex)提供 Linux ARM64 构建 |
| OpenCode · [Agent 配置](https://opencode.ai/docs/agents/)、[权限](https://opencode.ai/docs/permissions/)、[MCP](https://opencode.ai/docs/mcp-servers/)、[服务商](https://opencode.ai/docs/providers/) | Agent 配置组合模型、系统提示和权限。可按动作及资源允许、询问或拒绝 | 适合作为多模型开发客户端。需固定主版本，V1 与 V2 权限字段不同。只读规划仍可能读文件，纯讨论需额外禁用工具 |
| OpenClaw · [网关](https://docs.openclaw.ai/concepts/architecture)、[运行与等待](https://docs.openclaw.ai/concepts/agent-loop)、[源码](https://github.com/openclaw/openclaw/blob/f2b973f96b0b46a8e222ed44efba370d5502286c/src/gateway/server-methods/agent.ts) | 提交请求得到 runId，后续等待或订阅。等待超时后原任务仍可继续 | 借鉴断线重连及多入口会话映射。后续手机或聊天接入再评估，避免同时运行两个独立决策循环 |
| ZeroClaw · [项目与 Peripheral 接口](https://github.com/zeroclaw-labs/zeroclaw/blob/c5c0bf0990512a53f0e0902bd1a4e3da953bc2e7/README.md) | Rust 单二进制，提供模型、通道与硬件抽象 | 小板部署候选。需验证目标系统、工具桥接和实际占用。现有硬件后端不代表已覆盖 OK3588 的接线、BSP 与证据要求 |
| LangGraph · [持久化](https://docs.langchain.com/oss/python/langgraph/persistence)、[执行循环](https://github.com/langchain-ai/langgraph/blob/0c679ad980faf1102a74e78e9ac975061f06debc/libs/langgraph/langgraph/pregel/_loop.py) | 用检查点保存图执行状态，可恢复中断 | 长流程具有分支、跨进程等待和补偿操作时再引入。当前先验证单一运行时加任务日志，控制恢复逻辑的复杂度 |

源码链接用于定位研究时的实现。仓库主分支快照与已发布包未必相同，下面的实验结果以实际安装版本为准。

## 3. 验证结果与边界

Windows、Python 3.14.5、Node 24.15.0。使用真实循环和脚本化模型，工具仅返回固定文本。三组程序均不访问真实网关或设备。第三列只计实际执行的模拟工具，模型调用数指脚本化模型被调用次数。

| 测试 | 模型调用 | 工具执行 | 观察结果 |
|---|---:|---:|---|
| [旧版](baseline.py)直接回答 | 1 | 0 | 回复存在，任务被标 BLOCKED |
| 旧版观测后总结 | 2 | 1 | 观测进入下一次请求，PASS 且有回答 |
| 旧版连续四次选不同工具 | 4 | 4 | 工具均 PASS，仅生成本地摘要，模型无收尾轮 |
| [Agents SDK](agents_loop.py) 空工具讨论 | 1 | 0 | 直接回答 |
| Agents SDK 观测后总结 | 2 | 1 | 合成证据进入下一次请求 |
| Agents SDK 暂停后批准 | 2 | 1 | 审批前零执行，内存中恢复后仅执行一次 |
| [Pi Core](pi_loop.mjs) 空工具讨论 | 1 | 0 | 直接回答 |
| Pi Core 观测后总结 | 2 | 1 | 合成证据进入下一次请求 |
| Pi Core 拒绝调用 | 2 | 0 | 模型收到拒绝原因，未执行工具 |

这九个用例是确定性控制流验证。两套框架的审批测试覆盖不同路径，不能据此比较模型智力、实时性、故障恢复率或平均延迟。

**复现**　仓库根目录运行下列命令。需要含基线提交的 Git 历史。安装步骤使用外部包索引，限定在临时目录。实验固定顶层版本，传递依赖可能随时间变化。测试时 Python 环境另含 openai 3.77.0 和 mcp 2.4.1。

```sh
lab=$(mktemp -d)
python3 -m venv "$lab/env"
"$lab/env/bin/python" -m pip install openai-agents==0.30.0
npm install --prefix "$lab" --ignore-scripts --no-audit --no-fund @earendil-works/pi-agent-core@1.12.0 @earendil-works/pi-ai@1.12.0
"$lab/env/bin/python" research/agent-architecture/baseline.py
"$lab/env/bin/python" research/agent-architecture/agents_loop.py
cp research/agent-architecture/pi_loop.mjs "$lab/"
node "$lab/pi_loop.mjs"
```

**ARM64 预检**　[Agents SDK 项目元数据](https://pypi.org/project/openai-agents/0.30.0/)要求 Python 3.10+。用 uv 0.14.0 按下列目标解析，独立环境共 39 个分发包。再取 PyPI 发布文件，以 CPython 3.10、aarch64、manylinux glibc 2.17 至 2.35 和通用 wheel 标签匹配，39 个均找到非撤回文件，逐包选最小匹配文件合计约 14.47 MiB。该数字仅为压缩包参考值，未计解释器、安装展开和运行内存。加入本项目可选约束 mcp>=1.21,<2 后重新解析得到 42 个分发包，选择 mcp 1.30.0，后者未逐包复核。解析器宿主是 Python 3.14.5，未执行 ARM64 安装或启动。Pi Core 1.12.0 的包声明需要 Node >=22.19.0。精简 Buildroot 的 libc、Python 和 Node 条件需要另查。

```sh
printf '%s\n' 'openai-agents==0.30.0' > "$lab/requirements.in"
uv pip compile "$lab/requirements.in" --python-version 3.10 --python-platform aarch64-unknown-linux-gnu --no-python-downloads --only-binary :all: --default-index https://pypi.org/simple --no-config
```

## 4. 哪些自己维护

```mermaid
flowchart TD
  UI[网页 / 未来手机入口] --> C[BoardAgent 会话与任务服务]
  C --> R[独立 Agent 运行时]
  R <--> M[所选本地或云端模型]
  R -->|有权限的工具请求| P[板端工具注册表和策略校验]
  X[Codex / OpenCode] --> MCP[MCP 适配器]
  MCP --> P
  P --> E[板端执行器与隔离工作区]
  E --> L[任务事件和原始证据]
  L --> C
  L -->|结构化结果| R
```

| 自己维护 | 直接复用 | 边界 |
|---|---|---|
| 用户、板卡、工作区、模型配置和数据外发选择 | SDK 模型客户端、会话和增量事件 | 服务商切换时隔离历史。禁止隐式上传完整日志、源码、图像与密钥。验证时关闭外部[追踪导出](https://openai.github.io/openai-agents-python/tracing/) |
| 每个工具的输入输出、前置条件、权限和设备锁 | SDK 工具调用和 [MCP 工具协议](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) | Python 包装和 MCP 从同一注册表生成。执行端重新检查权限、参数、板型和审批有效期。MCP 客户端不得直接获得任意 Shell |
| 任务状态、证据和重试规则 | SDK 的调用循环、审批暂停和恢复 | SDK 处理会话。板端任务表回答“有没有启动”，不从 CPU 占用推断。硬件结果只由可检查的证据决定 |
| 编译、沙箱、资源限额、失败日志和复测断言 | 代码生成、补丁建议和多轮修正 | 模型可修改候选源码，不得改写通过标准。编译成功、程序退出和硬件通过分别记录 |
| 适用板型、能力约束、验证记录、技能版本 | [Agent Skills](https://agentskills.io/specification) 说明和渐进加载 | 保留现有 schema 2 步骤回放。成功轨迹先进入候选区，经重复测试与另一板型预检后再声明适用范围 |

**执行语义**

1. 一个会话对应多个用户轮次。每个后台任务有稳定 run_id，每次尝试有 attempt_id，每次真实操作记录 operation_id。多入口重连读取同一任务表。任务证据与聊天摘要分别持久化。切到其他板型后重新发现能力。
2. 明确“只讨论”时禁用工具注册、板端预取、工作区读取与技能执行。普通咨询允许直接回答或追问。目标有歧义并可能产生副作用时先澄清。明确讨论约束优先于模型选工具的建议。不要靠扩充中文词表承担权限控制。
3. 工具执行前把操作意图及参数摘要写入日志。审批绑定目标板、操作、参数摘要与有效期。对相同设备串行化，模型等待期间不持有设备锁。发生断电或超时且执行结果未知时先核对，禁止自动重复硬件写操作。
4. 模型请求区分建连、首事件、流空闲与总预算。只有参数完整才执行工具。发生中断保留已完成的工具证据，允许仅重新生成摘要。模型请求重试受总预算限制。网关缺少原生工具协议时明确降级为纯讨论或既有确定性任务。
5. 对话可以已回答，任务可以待批准、运行中、完成、取消或中断，硬件可以未测试、通过、失败或证据不足。三种状态独立。举例，五项检查通过但总结超时，应显示“五项检查通过，模型总结超时”，提供查看证据与重新总结。

## 5. 定案前的验证顺序

下列内容是下一阶段的建议验收条件，未在本轮执行。

1. **先验证网关。** 使用相同模型、推理强度和匿名样例，分别测普通文本、长回答、SSE 中断、[原生工具调用与 call_id 回传](https://developers.openai.com/api/docs/guides/function-calling/)、自定义请求头和 store=false。记录首事件、总耗时及终态。模型目录可用不能证明上述能力。若仅非流式接口可用，优先试 Python SDK 非流式请求和独立进度事件。若两者都不支持工具协议，先解决网关适配。
2. **再验证语义和安全。** 同一组问题对照旧版、Python SDK 和 Pi，固定模型、工具描述、权限、轮次与费用上限。每个场景至少重复五次，记录意图匹配、越权、重复执行、失败类别与首条可见反馈。纯讨论、拒绝授权、断线重连不得发生意外操作。真实板端测试需另行安排。
3. **最后测板端成本。** 独立进程和环境放在 /userdata 下，与旧服务分离。比较冷启动、空闲和峰值 RSS、磁盘、与本地模型并发、长会话及断网表现。保留标准库版 SDK 和现有网页回退路径。无需为每块板强制安装完整开发客户端。

| 用例 | 成功判据 |
|---|---|
| 只讨论 RK3588、USB 摄像头与 YOLO11-Pose 的方案，随后追问误判问题 | 连续两轮零工具、零采集，正常回答，保留设计约束 |
| 网口与 CPU 回归 10 轮、间隔 3 秒，随后询问进度 | 查真实 run_id 和轮数，区分待确认、执行中与结束，不重复启动 |
| 人工构造编译失败并自动修正 | 保留原始错误、补丁、同一测试断言和复测结果。不能用删除断言换取通过 |
| 工具完成后断开模型流，前端刷新 | 能找回证据，只补总结。未确认的副作用不自动重放 |
| 同一技能换到缺少对应接口的目标板 | 在执行前解释缺失能力，不能复用上一块板的通过结论 |

**决策规则**　满足权限与恢复条件后再比较真实成功率、资源和维护成本。Python SDK 在网关适配和资源验证通过时优先。若其多服务商适配成本偏高且 Pi 的流式请求和 Node 资源满足要求，再转向 Pi。若需求集中于完整工程编辑、终端交互与补丁审阅，可优先试 Codex 或 OpenCode 作为外部开发端。现阶段不引入第二套调度器，也不扩大硬件接口范围。
