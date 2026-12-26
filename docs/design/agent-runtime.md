# FreeTV 常驻 AI Bot 运行时设计（极简 MVP 稿）

> 状态：2026-12-21 按「最小开发、降低复杂度、聚焦重点」收敛，取代前版 `freetv-agentd`、Module Supervisor、多端确认与重型 Provider 链设计。本轮只定文档；全局决策见 [`../../ledger/decisions.md`](../../ledger/decisions.md)。
> 当前实现（2026-12-24）：主线已切到 Linux VM，复用本文的 Session/Planner/Gateway/Policy/MCP 边界，实际实现 Linux Kodi Transport 与 Web Remote；下表 Android AVD 阶段 0 为历史验证记录，见 [`../runbooks/linux-vm-tv.md`](../runbooks/linux-vm-tv.md)。
> 关联：[`tools.md`](./tools.md)、[`gaming.md`](./gaming.md)、[工单 `agent-design`](../../ledger/tickets/agent-design.md)。

## 1. 结论先行

| 问题 | 当前方案 | 理由 |
| --- | --- | --- |
| 产品目标 | 旧手机改造电视盒子上随系统常驻的助手「小飞」 | 长期目标不变，但**阶段 0 不先造常驻守护进程** |
| 阶段 0 跑在哪 | Android TV AVD + **宿主机/局域网 Orca** 或脚本化 Planner + **宿主机薄 MCP/ADB 工具网关** | 复用 Orca 与现成 ADB/Intent，零 Android 常驻框架即可闭环 |
| 默认规划链 | 本地确定性规则/脚本 → 本机/局域网 Orca → 云端（默认关闭、手动开启） | 离线可演示、低成本；**不做旧手机本地小模型** |
| 输入与唤醒 | 默认按键/遥控器说话或文本输入；常驻 KWS 默认关闭；阶段 0 以调试文本/按键事件为硬门禁 | 降耗电与隐私风险；宿主机 `sherpa-onnx` 固定 WAV 离线 ASR 为可选软件验证 |
| 工具边界 | 阶段 0 只做 5 个最小工具；内部清单 + MCP 边界；**阶段 0–2 不接第三方外部 MCP** | 先证明一条真实链路，已有能力直接复用，工具按需再加 |
| 权限确认 | R0/R1 自动；R2 阶段 0 用宿主机终端人工确认，不预先实现电视/手机确认 UI；R3 阶段 0 禁用，阶段 2+ 再按需设计；R4 永远禁止 | 不先开发管理员手机 App、随机码配对或独立 Policy 引擎 |
| 游戏 | 非当前重点：阶段 0/1 不开发专用代码，直接装 RetroArch；官方 MCP 需要时手动使用 | 见 [`gaming.md`](./gaming.md) |
| 阶段 0 验收 | 离线一句话「小飞，打开 B 站搜流浪地球」→ 输入/脚本 Planner（或 Orca）→ 5 工具 → mock 桌面/媒体动作 → TTS/日志回执 → JSONL 审计 | 一条链路覆盖输入、规划、策略、工具、动作、反馈与审计 |

**核心原则**：Planner 只是提出工具调用建议，工具执行、参数校验、风险拦截与审计始终由本地薄网关完成；能复用 Orca、ADB、系统 Intent/TTS 就不新写框架。

## 2. 定位与边界

- **目标形态**：运行在旧手机改造 AI 电视盒子上、随系统启动的语音/遥控/远程助手「小飞」。优先解决找片、打开应用、音量、通知/播报、屏幕与 UI 感知等高频低风险操作；安装卸载、系统设置、同步源、刷机等按真实需求逐项加入。
- **不是通用 Agent**：不提供任意文件系统/任意 shell，不静默安装来源不明软件，不默认把语音、截图或记忆传到云端。
- **与 FreeTV 桌面的关系**：桌面/电视壳只提供输入入口与卡片/通知展示，不承载 Agent 业务逻辑；阶段 0 只做一个最小 Demo TV Activity + mock B 站 Activity，不先造完整 Launcher。
- **与底层抽象层的关系**：保留最小扩展点 `DeviceTransport`、`ToolHandler`、`Planner` 与 Policy 校验钩子，但**阶段 0 只实现 ADB/Intent 一个具体后端**；不为 Android/Linux 一次性铺开几十个能力接口。
- **与 sherpa-onnx 的关系**：仅作为可选本地语音组件。阶段 0 在宿主机对固定 WAV 做离线 ASR 验证，不打包进 Android、不做常驻监听；阶段 1 真机再评估按键说话 ASR/TTS。
- **与 scrcpy/ya-webadb/androidtvremote2 的关系**：远程控制/镜像/调试的独立外部工具，不是 Agent 内核；阶段 0 不集成。若需排障可人工用 scrcpy；不向 Agent 暴露任意 scrcpy/shell。
- **与媒体组件的关系**：TVBox/FongMi、Jellyfin、Kodi、IPTV 等阶段 0 不接入真实账号/网络，由本地 mock 目录与 Demo Activity 验证工具契约；后续通过独立适配器按需接。
- **与 GPL/AGPL 组件的关系**：游戏、刷机工具、媒体播放器等保持独立安装/进程/工具边界；核心只做契约与调用，不链接 GPL 代码。

```mermaid
flowchart LR
    IN[按键/遥控/调试文本<br/>可选宿主机离线 ASR] --> PL[Planner<br/>脚本规则 或 宿主机 Orca]
    PL -->|MCP 工具调用| GW[薄 Tool Gateway<br/>工具清单 / Policy / 确认 / 审计]
    GW --> TR[Device Transport<br/>阶段0：ADB + Intent]
    TR --> AVD[Android TV AVD<br/>Demo TV App / mock 媒体 / 音量 / TTS]
    GW --> AUD[JSONL 审计]
    PL -. 仅显式开启 .-> CLOUD[云端 LLM 默认关闭]
```

## 3. 运行形态与生命周期

### 3.1 阶段 0：宿主机按需运行，不在 AVD 内常驻

| 组件 | 运行位置 | 形态 |
| --- | --- | --- |
| Planner | 宿主机 | `scripted` 规则脚本（离线硬门禁）或本机 `orca serve` 的 Bot 会话（可选 LLM，云端默认关） |
| FreeTV Tool Gateway | 宿主机 | 单个小进程/脚本；对 Orca 以 MCP stdio 提供服务，对脚本 Planner 提供同语义 CLI/JSON 调用；内部用 ADB + Intent 操作 AVD |
| Demo TV App / mock 媒体 App | AVD 内 | 最小 Kotlin Android 应用，提供可见页面、mock 搜索/播放态、音量/通知/UI 文本调试入口 |
| 语音/TTS | 宿主机或 AVD | 输入可选宿主机 `sherpa-onnx` 固定 WAV；输出用 Android 系统 TTS 或宿主机 `say`/日志 sink |
| 审计与偏好 | 宿主机本地 | `audit.jsonl` + `prefs.json` |

- **没有 `freetv-agentd`、Android 前台服务、Rust 核心、Module Supervisor 或 systemd 单元**；阶段 0 也不要求 AVD 开机自启。
- **生命周期**：一次会话按需启动，结束即释放；Planner 或网关崩溃只影响当前/下一次调用，已完成动作保持真实状态，下一轮新建会话并记录崩溃审计；不做自动重启看门狗。
- **取消/超时**：Planner 或 Tool 超出预算即中止后续工具调用并回报可播报错误；已发生的设备副作用如实记账，不假装回滚。

### 3.2 后续何时引入设备侧常驻

只有阶段 1+ 真机出现明确需求（例如断网/不依赖宿主机、按键说话本地响应、手机独立当电视盒子）时，才在 FreeTV TV App 进程内嵌**轻量工具网关/会话入口**：

- 优先复用 App 进程 + 可选前台通知；不预建独立 Rust 守护进程或模块监督框架。
- Android 14/15 对前台服务类型、开机广播、麦克风权限有限制，届时逐机型验证；root/Device Owner 不是默认前提。
- Linux/PC 盒子继续以 `systemd` 启动 `orca serve` 为控制面，确需本机工具网关时再加薄适配脚本；阶段 0 不实现。
- **低内存策略**：2–8GB 设备不常驻 ASR/TTS/视觉/本地模型；输出优先系统 TTS，按键说话时才加载 ASR，空闲即释放；2–4GB 保底文本/遥控/规则快路径。常驻 KWS 永远不是默认项。

## 4. 主链路与会话模型

### 4.1 输入 → 规划 → 工具 → 反馈

```mermaid
sequenceDiagram
    participant U as 用户/脚本
    participant P as Planner(脚本规则 或 Orca)
    participant G as Tool Gateway + Policy
    participant D as AVD(mock TV/B站)
    U->>P: 按键说话/调试文本「小飞，打开B站搜流浪地球」
    P->>P: 固定规则匹配或 Orca 规划
    P->>G: app.launch / media.search_play (MCP)
    G->>G: Schema校验 + 风险判定 + 审计
    G->>D: ADB/Intent 拉起 mock App 并搜索
    D-->>G: 搜索/播放态页面
    G-->>P: 结构化结果
    P->>G: ui.notify(text, speak=true)
    G->>D: 通知/系统TTS/日志
    G-->>U: 回执 + audit_id
```

- **输入通道**：阶段 0 是遥控/调试文本与按键说话事件（脚本模拟），可选宿主机固定 WAV 离线 ASR；手机 App/Web 控制与截屏输入推迟；常驻唤醒词仅在未来手动开启。所有输入最终归一化为 `{session_id, text, actor, source}`。
- **Planner 接口**（保持可替换，不引入多框架）：

  `plan(turn, tools, session) -> final_answer | tool_calls[] | clarify(question, options)`

  - `scripted`：阶段 0 对固定命令与“第二个”等澄清做确定性匹配，不联网、无需模型。
  - `orca`：宿主机/局域网 `orca serve` 作为默认复杂规划入口，经 MCP 发现并调用工具；仅使用用户本机已有 Orca 能力，不假设 Android 可嵌入 Orca。
  - `cloud`：只有用户显式开启才把最小化文本上下文交给云端；不把原始音频、截图、完整 memory 外传。
  - **不提供旧手机本地小模型实现**，未来若硬件/需求成立再单独立项。
- **会话状态**：`Idle → Planning → AwaitingConfirm → Executing → Responding → Idle`；任何阶段可取消，取消后回 `Idle`。Planner 默认超时 15s、单工具 8s、确认 30s 超时拒绝；脚本 Planner 目标总耗时 ≤2s，Orca 路径 P95 ≤8s（不含首次模型加载）。
- **多轮澄清**：阶段 0 只实现媒体候选选择（如返回 2 个候选，用户说「第二个」→ `selection_index=2`）；超时/拒绝回到 `Idle` 并播报简短原因。
- **反馈**：`ui.notify` 负责通知/TTS；工具失败返回归一化错误码与可播报的 `user_message`，不泄露路径或凭据。
- **记忆**：阶段 0 只保留会话内上下文 + 本地 `prefs.json` 白名单偏好（如默认媒体 provider、上次应用），**不做向量库、长期记忆服务、云同步或凭据存储**；后续有真实需求再加。

## 5. 组件与语言取舍

| 组件 | 阶段 0 实现 | 暂不做/按需再做 |
| --- | --- | --- |
| Planner | 宿主机 Python/Node 脚本规则；可选复用 `orca serve` + MCP | 自研 Agent Runtime、多 Provider 路由、本地小模型 |
| Tool Gateway | 单个小进程：静态工具清单、JSON Schema 校验、风险/确认、审计；对 Orca 暴露 MCP stdio | 动态插件宿主、外部 MCP Hub、独立 Rust 服务 |
| Device Transport | 固定 ADB/Intent 模板的适配函数 | 跨 OS 大而全抽象层、任意 shell、root 能力 |
| Input Adapter | 宿主机脚本/ADB 按键/文本；可选宿主机 `sherpa-onnx` 固定 WAV | 常驻 KWS、手机 App/Web、多设备配对 |
| Feedback | Demo Activity 卡片/通知 + Android TTS 或宿主机 `say`/日志 | 自研 TTS 引擎、复杂桌面 UI 框架 |
| Audit / Memory | JSONL 审计 + 本地 JSON 偏好 | 遥测、加密存储体系、多用户、云同步 |
| Android Demo App | 最小 Kotlin Activity + 调试入口 | 完整 Launcher、插件 SDK、常驻服务、游戏前端 |

**语言取舍**：阶段 0 优先宿主机 Python 或 Node 小脚本（与 Orca/ADB 生态衔接快），Android 侧只写最小 Kotlin Demo App；不引入 Rust `freetv-agentd`、Electron 或新的大型框架。

## 6. 安全、隐私与合规

**信任边界**：Planner/LLM 输出一律视为不可信建议；工具名、参数、风险等级以本地静态清单为准，模型不能自报低风险或跳过确认。

| 等级 | 定义 | 阶段 0 行为 | 例子 |
| --- | --- | --- | --- |
| `R0` | 只读、无敏感数据 | 自动执行并审计 | 查当前应用、UI 文本摘要 |
| `R1` | 低风险、可逆、影响当前展示/播放 | 自动执行并审计 | 启动已装应用、音量 ≤80、通知、搜索播放 mock |
| `R2` | 改变设置/外部状态、会打扰用户 | 挂起并等**宿主机终端人工确认**（`freetv-tool confirm`）；超时拒绝；阶段 0 不造电视/手机确认 App | 音量 >80、系统设置修改（后续工具） |
| `R3` | 高风险安装/卸载/调试/系统更新/数据删除 | **阶段 0–1 默认禁用**，工具不注册，直接 `POLICY_BLOCKED`；阶段 2+ 按需设计管理员确认，不先做手机/随机码体系 | 侧载 APK、卸载、整机 OTA、任意文件删除 |
| `R4` | 灾难性/越权/凭据/任意系统写入 | 永远禁止 Agent，仅外置工具人工操作 | 任意 shell、root、刷机、恢复出厂、读密码、支付 |

- **数据出设备边界**：默认全本地；云端 Provider 默认关闭，开启后只发送当前轮必要文本与工具 Schema，不发送原始音频/截图/完整历史；审计脱敏 URI、密码、token；禁止把账号密码写入记忆或日志。
- **shell/调试限制**：不向 Agent 注册 `shell` 工具；Gateway 内只允许完成 5 个工具所需的固定 ADB 模板，参数经 Schema 白名单校验，不能拼接任意命令；screencap/scrcpy 仅人工调试使用，阶段 0 不作为 Agent 工具。
- **审计字段**：每次调用写 `audit.jsonl`，至少包含 `trace_id/session_id/actor/tool/version/risk/decision/args_redacted/result_status/error_code/latency_ms/backend/timestamp`；截图与原始音频不落审计。
- **开源合规**：直接复用 Apache/MIT 组件保留声明；GPL/AGPL 组件外置进程或独立安装，不链接进核心；游戏、刷机、媒体适配不做本轮前置。

## 7. 阶段 0 最小验证闭环（Android TV AVD/QEMU）

### 7.1 目标链路与组件实现

**目标句子**：「小飞，打开 B 站搜流浪地球」。

固定 16k 中文 WAV 可在宿主机跑一次 `sherpa-onnx` 离线 ASR 得到同一文本；最小闭环的硬门禁允许调试文本/按键事件直接注入，避免模型下载阻塞 AVD 验证。宿主机断网、无云 LLM、无真实账号。

| 环节 | 阶段 0 实现（mocked / 软件 / 真实） |
| --- | --- |
| 输入 | 宿主机脚本注入按键/文本（真实 ADB）；可选 `sherpa-onnx` 固定 WAV 离线识别（软件） |
| Planner | `scripted` 规则脚本（确定性、离线）为主；可选宿主机 `orca serve` 经 MCP 跑同一任务（真实复用） |
| 工具网关 | 宿主机薄 MCP server/CLI：静态 manifest、Schema 校验、Policy、确认、JSONL 审计（真实） |
| `app.launch` / `media.search_play` | 真实 `adb shell am start` + Intent 启动 AVD 内 FreeTV Demo App / mock B 站；高置信“流浪地球”直接进入播放态，模糊查询返回 2 个候选（mock 内容） |
| `device.set_volume` | Demo App 调试入口调用 Android `AudioManager` 设置/读回音量（真实系统能力、测试值） |
| `ui.notify` | Demo App 显示通知/卡片并用 Android TTS 播报；无 TTS 引擎时写可断言日志（真实 + 软件降级） |
| `screen.observe` | 读取 Demo App 当前页面文本节点/包名摘要（`uiautomator dump` 或 App 调试输出）；不截图、不外传（真实只读） |
| 记忆 | 进程内会话 + 本地 `prefs.json` 白名单偏好（软件） |

### 7.2 验收标准（全部离线可复跑）

1. **主链路**：执行固定命令后，审计事件按序包含 `input.received → session.created → planner.tool_calls → policy.allow → tool.result(ok)`（`app.launch`、`media.search_play`）`→ tool.result(ok)`（`ui.notify`）`→ feedback.tts`；mock B 站页面显示播放态「流浪地球」，并听到/记录到「已在 B 站播放流浪地球」；脚本 Planner 总耗时 ≤2s，Orca Planner P95 ≤8s。
2. **MCP 复用**：`orca serve`（或 MCP 客户端）能列出 5 个工具并完成同一主链路；断开 Orca 时脚本 Planner 仍能离线通过。
3. **澄清**：模糊查询（如「流浪地球」以外构造 2 候选）返回 `candidates_ready` 与候选列表；下一轮「第二个」以 `selection_index=2` 播放。
4. **确认与风险**：`device.set_volume(volume=95)` 返回 `CONFIRM_REQUIRED` 且未确认前音量不变；宿主机终端 `confirm --approve` 后生效、拒绝或 30s 超时不生效；`volume=20` 自动成功。未注册/禁止工具（如假想 `debug.shell`）返回 `POLICY_BLOCKED`，无旁路。
5. **取消与超时**：Planner/工具超时或主动取消后不再发起后续工具调用，会话回 `Idle` 且审计记录 `cancelled`/`timeout`；写操作超时不盲目重放。
6. **审计与数据边界**：`audit.jsonl` 含全部必填字段且无 token、密码、原始截图；日志中 CLI 参数脱敏；全程无真实业务/账号数据。
7. **可复跑、无特权**：一条脚本完成 AVD 启动/安装 Demo APK、`adb` 注入、启动网关/Planner、断言页面文本/TTS 日志/审计；不依赖 root、Google 账号、互联网或云 LLM。

### 7.3 阶段 0 明确不做

`freetv-agentd`/前台服务/开机自启、Module Supervisor、本地小模型、常驻 KWS、第三方外部 MCP、管理员手机 App/Web/随机码确认、R3 工具、真实 B 站/账号、真实 shell/scrcpy 控制、刷机、同步源/OTA/更新框架、完整游戏前端/Game Host/游戏工具、云同步/遥测/多用户/加密体系、Linux 后端。均按真实需求在后续单独立项。

## 8. 分阶段路线（触发器驱动，不提前建）

| 阶段 | 只做这些 | 进入条件/验收锚点 |
| --- | --- | --- |
| 0（现在） | 本文 §7 的 AVD 离线最小闭环；脚本 Planner + 可选 Orca/MCP + 5 工具 + 审计 | §7.2 七项通过，才进入真机/扩展 |
| 1 真机可用 | 一台目标旧手机上的 TV App 最小入口、按键说话 ASR/TTS（按需）、轻量网关内嵌或局域网 Orca 接入；逐机型验证视频输出/权限/内存 | 阶段 0 通过且选定真机；一条真机语音/文本链路 + 低内存/冷启动记录 |
| 2 按需扩展 | 依据真实使用反馈每次只加需要的工具（设置、同步源、媒体适配、R3 人工/管理员确认等）；再评估按键唤醒 | 有明确场景和验收，不为「完整」批量造工具/App |
| 3 可选后端/生态 | Linux 第二后端、局域网多设备、云 Provider、外部 MCP/plugin 机制 | 仅当具体需求出现；先写提案与最小验证，不预建平台 |

**游戏**：不在阶段 0/1 范围，见 [`gaming.md`](./gaming.md)。

## 9. 待验证项与参考

- 待实测而非待拍板：目标真机型号与视频输出/内存；本机 Orca 版本连接 MCP stdio 的接口细节；AVD 内系统 TTS 离线可用性；宿主机 `sherpa-onnx` 中文小模型获取方式；Android 14+ 若未来嵌入前台服务的限制。
- Orca：本机 `orca serve` 与 Bot/MCP/工具连接能力（以当前安装版本 `--help` 与文档为准，阶段 0 只做最小连接验证）。
- [Android 前台服务类型](https://developer.android.com/develop/background-work/services/fgs/service-types)、[Android 15 行为变更](https://developer.android.com/about/versions/15/behavior-changes-15)（仅阶段 1+ 嵌入设备时相关）。
- [MCP](https://modelcontextprotocol.io/)、[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)、[scrcpy](https://github.com/Genymobile/scrcpy)。
