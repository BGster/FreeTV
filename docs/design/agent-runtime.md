# FreeTV 常驻 AI Bot 与运行时设计（评审定稿）

> 状态：**评审完成，决定已落档**（2026-12-21）。全局决策见 [`../../ledger/decisions.md`](../../ledger/decisions.md)；首个游戏真机仍待阶段 1 前选定。
> 关联设计：[`tools.md`](./tools.md)；上游调研来源见 [`../research/open-source-landscape.md`](../research/open-source-landscape.md)。

## 1. 结论先行

| 问题 | 已定方案 | 理由 |
| --- | --- | --- |
| Bot 在哪运行 | **设备侧常驻守护进程 `freetv-agentd` + 本地策略/工具网关**；默认规划链为本地规则 → 本机/局域网 Orca → 云端（默认关闭、手动开启） | 旧手机是 2–8GB 内存设备，不能假设常驻 Electron/Node；同时不能把工具执行权交给网络对端 |
| Orca Runtime 怎么用 | **Linux/PC 盒子内置 `orca serve` 作为控制面；Android 旧手机只跑轻量 `freetv-agentd`，按需连回本机/局域网 Orca** | 复用 Orca 的会话、MCP、自动化与移动配对能力；不采用 Android 直接运行 Orca CLI 作为控制面 |
| 工具协议 | **内部规范以 MCP 为兼容基线；FreeTV 通过 MCP server 向 Orca 暴露内置工具；阶段 0–2 不接第三方外部 MCP server** | 保留生态兼容与本地细粒度策略；后续外部工具按需按只读白名单、管理员逐项授权接入 |
| 输入与交互 | 助手名为 **小飞**；默认按键/遥控器唤醒说话，常驻语音监听默认关闭、按需手动开启；语音、手机 App/Web、截屏/UI 树统一进 `Input Gateway` | 降低耗电与常驻内存；所有通道共享同一会话与确认策略 |
| 低内存策略 | `Module Supervisor` 懒加载/自动卸载 ASR、TTS、视觉与游戏辅助；空闲回落到本地规则；本地小模型不纳入当前实现 | 常驻不等于所有模块常驻；2–4GB 设备优先保底按键说话、遥控与远程能力 |
| 游戏系统模式 | 游戏是一等能力；阶段 0/1 由 `game.launch` 拉起已安装的外置 RetroArch，独立 GPL Game Host 放后续阶段 B；阶段 0/1 Linux 不引入 ES/Pegasus | 先复用成熟引擎验证统一游戏库、会话和工具闭环，避免过早自建引擎与维护多个前端 |
| 阶段 0 验收 | 在 Android TV AVD 上通过按键说话/调试文本跑通「打开 B 站搜〈某电影〉」：本地规则或宿主 Orca → 内置 MCP 工具 → 本地 Policy → 模拟器动作 → TTS 回执 | 单条链路覆盖输入、规划、策略、工具、反馈与审计；不依赖常驻 KWS、外部 MCP 或真实云 LLM |

**核心边界**：小飞的大脑可插拔，设备工具执行与权限判断永远在本地；当前实现不在旧手机运行本地小模型，仅在 Provider 接口保留远期可选槽位。

## 2. 定位与边界

### 2.1 产品定位

FreeTV 的常驻 Bot 名为 **小飞**，是运行在旧手机改造 AI 电视盒子上、随系统启动常驻的语音/遥控/远程助手：

- **电视场景**：找片、切应用、调音量/亮度/输入源、IPTV 直播与媒体库播放控制、投屏、提醒。
- **设备管家**：同步源刷新、应用安装卸载（需授权）、网络/蓝牙设置、日志诊断（调试模式）。
- **娱乐扩展**：复古游戏模式、旧手机作为手柄/副屏/游戏主机时的游戏会话控制。
- **远程入口**：手机 App/Web 通过局域网或配对连接发起指令、看状态、处理高危确认。

它**不是**通用桌面 Agent：不提供无限文件系统/任意 shell 能力，不默认定时外联云端，不替用户静默安装来源不明软件。

### 2.2 与 FreeTV 其他层的关系

```mermaid
flowchart TB
  UI[FreeTV 桌面 / Launcher] -->|卡片、焦点、弹窗| Agent[freetv-agentd]
  Input[语音 / 遥控器 / 手机 App/Web] --> Agent
  Agent -->|能力调用| Cap[Capability Adapter Layer]
  Cap --> AB[Android Backend]
  Cap --> LB[Linux Backend]
  AB --> Dev[Android 设备能力 / MediaSession / Accessibility / Intent]
  LB --> LDev[systemd / D-Bus / udev / CLI 白名单]
  Agent -.可插拔规划.-> Planner[本地规则 / Orca Runtime / 云端 LLM（默认关闭）]
  Planner -.MCP.-> Agent
  Cap --> Ext[外置媒体与游戏组件]
  Ext --> Media[TVBox/FongMi、Jellyfin、Kodi]
  Ext --> Game[Game Frontend / RetroArch 等]
```

- **FreeTV 桌面/布局**：只消费 Agent 的 UI 事件（卡片、通知、确认弹窗），不承载业务逻辑；无桌面进程时 Agent 仍可通过 TTS/通知工作。
- **既有抽象层**：继续作为设备能力唯一入口。Agent 不直接写 Android API 或 shell，而是调用 `Capability Adapter Layer` 暴露的统一方法。
- **sherpa-onnx**：作为可选音频 Provider（KWS/ASR/TTS），由 `Module Supervisor` 管理；默认用按键/遥控器触发短时 ASR，常驻 KWS 默认关闭、按需手动开启；未加载时语音入口降级为按键导航或远程文字。
- **scrcpy / ya-webadb / androidtvremote2**：是远程/镜像/配对适配器，不是 Agent 内核；scrcpy 仅作短时镜像是调试工具，不作为默认屏幕感知手段。
- **TVBox/FongMi、Jellyfin、Kodi、IPTV**：作为媒体内容源与播放器适配器；Agent 只调用“搜索/播放/暂停/切台”等领域工具，不内嵌其业务代码。
- **GPL/AGPL/非 OSI 组件**（如游戏前端、部分复古系统、归档分发仓库）：保持独立进程/独立安装包/独立仓库边界，通过命令行、HTTP、Intent 或 MCP 适配；不把 GPL 代码链接进 Apache/MIT 风格的 Agent 核心。具体许可证以组件随附文件为准。

## 3. 运行形态与生命周期

### 3.1 部署形态

| Profile | 典型硬件 | 常驻主角 | 规划位置 | 说明 |
| --- | --- | --- | --- | --- |
| `tv-appliance` | Android 旧手机 4–8GB，接电视 | Android 前台服务 + `freetv-agentd` | 本地规则快路径；按需连局域网 Orca；云端默认关闭、手动开启 | 默认面向存量旧手机；不要求 root |
| `tv-lite` | Android 2–4GB | 同上，精简模块 | 本地规则；按需连局域网 Orca；云端手动开启 | 不常驻 KWS/视觉，ASR/TTS 仅语音会话按需加载 |
| `linux-box` | x86/ARM SBC Linux 盒子 | `systemd` 管理的 `freetv-agentd` + 内置 `orca serve` | 本机 Orca 为默认控制面，不可用时回落规则；云端手动开启 | 复用 Linux 后端；不采用 Android 直接运行 Orca CLI 作为控制面 |
| `handheld-game` | 旧手机横向改掌机/主机 | 与 `tv-appliance` 共用守护进程 + Game Session/Game Host | 同上 | 进入游戏模式时启动游戏会话、手柄/性能/投屏能力 |

### 3.2 进程模型

```mermaid
flowchart LR
  subgraph Android[Android 设备]
    FGS[FreeTvAgentService 前台服务 Kotlin]
    GW[freetv-agentd 核心 Rust/Kotlin]
    ACC[AccessibilityService]
    MS[MediaSession / NotificationListener]
    MOD[模块子进程: ASR/TTS/视觉/KWS（按需）]
    FGS --> GW
    ACC --> GW
    MS --> GW
    GW -.按需启动/卸载.-> MOD
  end
  subgraph Linux[Linux 设备]
    SD[systemd: freetv-agent.service]
    GW2[freetv-agentd]
    ADB[D-Bus / udev / 白名单命令]
    SD --> GW2 --> ADB
  end
  GW <-->|MCP over localhost/LAN/Tailnet| ORCA[本机/局域网 Orca Runtime，按需]
  GW -->|本地规则快路径| GW
```

**进程边界原则**：

- 控制面与重模型分进程：ASR、TTS、视觉分析、可选 KWS 运行在可被杀死的子进程或独立服务中；核心守护进程保持小而稳。
- Android 壳负责系统集成（前台服务通知、开机广播、AccessibilityService、MediaSession、TextToSpeech、Intent），核心暴露稳定的工具/策略接口。
- Linux 侧无 Android 依赖，用 `systemd` 管理，通过 D-Bus/udev/白名单 CLI 落到设备。

### 3.3 启动、崩溃与降级

| 场景 | Android 侧 | Linux 侧 |
| --- | --- | --- |
| 开机自启 | 用户解锁后由 `BOOT_COMPLETED` / 默认 Launcher 拉起 `FreeTvAgentService`；特权/root 场景可由 init 服务启动 | `systemd` `WantedBy=multi-user.target`（或用户会话服务） |
| 前台可见性 | 常驻通知“FreeTV 助手运行中”，提供静音/停止入口；Android 14+ 明确声明前台服务类型（如 `specialUse`，需要麦克风时在用户前台操作后启动并声明 `microphone`） | 不需要前台通知；状态由 `systemctl status` 展示 |
| 崩溃重启 | `START_STICKY` + 指数退避 `AlarmManager`/看门狗重启；连续崩溃进入安全模式（只开规则快路径） | `Restart=on-failure`、`WatchdogSec`、启动退避；超过阈值停在 failed 并记录审计 |
| 低内存 | 监听 `onTrimMemory`/`ActivityManager` 内存等级；先卸载视觉、TTS、ASR（保留按键/规则/网络），KWS 本就不默认常驻 | 监听 cgroup memory 压力；停用可选模块，保留核心与远程通道 |
| 离线 | 本地规则快路径；局域网 Orca 与云不可达时，复杂请求明确播报/展示“当前离线，无法完成” | 同左；记录降级事件 |
| 升级 | 独立版本化包/OTA 通道；升级前检查配置兼容；失败回滚上一版本 | 包管理器 + systemd 单元重载 |

> Android 14/15 对开机启动前台服务、麦克风/媒体投影等类型和 while-in-use 权限有额外限制（如 `specialUse`、`FOREGROUND_SERVICE_MICROPHONE`、`BOOT_COMPLETED` 限制）。阶段 0 不依赖开机自启；真机阶段必须逐机型验证，root/Device Owner 只是可选增强，不作为默认前提。参考：Android 前台服务类型与 Android 15 行为变更官方文档（https://developer.android.com/develop/background-work/services/fgs/service-types 、https://developer.android.com/about/versions/15/behavior-changes-15 ）。

### 3.4 三层响应链与远期 Provider 槽位

默认链为 **本地规则 → 本机/局域网 Orca → 云端（默认关闭、手动开启）**：

| 层级 | 何时用 | 示例 | 约束 |
| --- | --- | --- | --- |
| L0 本地规则 | 离线、低内存、高频确定性指令 | “小飞，音量调到 20”“返回”“暂停”“打开设置” | 本地意图表 + 简单槽位；不经 LLM |
| L1 本机/局域网 Orca | 默认复杂任务规划入口：同 LAN 有 Linux/PC 主机或设备可达 Orca 时 | 多步任务、跨应用搜索、对话澄清 | 走 MCP + 本地 Policy；网络断开自动回落 L0 并提示 |
| L2 云端 LLM | 用户显式开启、本地规则与 Orca 均不可用或无法处理 | 复杂规划、长上下文问答 | 默认关闭；仅发送最小化上下文，截图/语音/记忆默认不出设备，需单独授权 |

Provider 接口统一为：`plan(turn, tools_subset, session_state) -> plan | tool_calls | clarification | final`，支持流式输出、取消信号、超时、工具 Schema 校验与成本/令牌预算。接口可保留远期本地小模型选择项，但**当前实现不在旧手机运行本地小模型，也不把它列为活跃层或阶段交付**。

## 4. 主链路与会话模型

### 4.1 端到端主链路

```mermaid
sequenceDiagram
  participant U as 用户/遥控器/手机
  participant I as Input Gateway
  participant S as Session Orchestrator
  participant P as Planner
  participant R as Tool Router
  participant Pol as Policy & Permission
  participant C as Capability Adapter
  participant O as 反馈(TTS/UI/动作)
  participant M as Memory/Audit
  U->>I: 语音/按键/文字/截屏请求
  I->>S: normalize(event)
  S->>S: 创建/恢复会话，加载短上下文
  S->>P: plan(turn, tools, state)
  P-->>S: tool_call(s) / clarify / answer
  S->>R: dispatch(tool_call)
  R->>Pol: authorize(tool, args, context)
  alt 需要确认
    Pol->>O: 展示确认卡片/播报确认项
    U-->>S: 确认/拒绝/超时
  end
  Pol-->>R: allow / deny / confirm
  R->>C: execute(args, idempotency_key)
  C-->>R: result / error
  R-->>S: tool_result
  S->>P: 继续规划或生成最终答复
  S->>O: TTS + 卡片/通知 + 设备动作
  S->>M: 记录审计/会话摘要
```

### 4.2 输入通道

- **按键说话与可选 KWS**：默认用遥控器语音键/桌面按钮/手机端触发“小飞”短时 ASR；常驻语音监听与 `sherpa-onnx` 关键词检测默认关闭，需用户在设置中手动开启并明确显示麦克风常驻状态。
- **ASR**：流式识别 + 端点检测；输出文本、置信度、语言；低置信度触发复述或结构化澄清。
- **遥控器**：方向/确认/返回/语音键/快捷键；焦点在桌面卡片时可直接确认或选择候选项。
- **手机 App/Web**：文字/语音输入、查看会话、接收确认请求、管理权限与记忆；配对后走局域网加密通道，远程访问需 user token。
- **截屏/UI 树感知**：`screen.observe` 工具按需触发，仅在任务需要时申请；默认返回压缩摘要（应用包名、关键文本节点），不长期保存原图。

### 4.3 会话状态机

```mermaid
stateDiagram-v2
  [*] --> Idle
  Idle --> Listening: 按键说话/远程输入/手动开启的 KWS
  Listening --> Transcribing: 语音结束
  Listening --> Idle: 取消/超时
  Transcribing --> Planning: 得到文本
  Planning --> Clarifying: 信息不足/歧义
  Clarifying --> Planning: 用户补充
  Planning --> AwaitingConfirm: 需二次确认
  AwaitingConfirm --> Executing: 授权通过
  AwaitingConfirm --> Idle: 拒绝/超时
  Planning --> Executing: 自动允许
  Executing --> Responding: 工具完成/失败
  Responding --> Idle: 输出完成
  Planning --> Responding: 直接回答
  Executing --> Planning: 多步继续
```

- **中断**：任意阶段收到停止键/新输入（或手动开启 KWS 后收到唤醒词），发出 `cancel(token)`；正在执行的不可取消工具（如安装）只停止后续步骤，并显示当前状态；可取消的播放/TTS 立即停止。
- **多轮澄清**：Planner 输出 `clarify(question, options, timeout)`；默认 8 秒无响应转文本卡片，30 秒超时回 `Idle`；澄清状态有 TTL，过期不污染新会话。
- **超时**：ASR 静音 2 秒结束；单工具超时按工具定义（默认 10 秒，安装/同步等长任务转异步任务）；规划总超时 15 秒（云）/8 秒（本地），超时给出可行动失败提示。
- **并发**：同一设备默认单活跃前台会话；后台任务（同步、安装、下载）发 `task.started/progress/completed` 事件，可被状态查询工具读取；高危工具不并发执行。

### 4.4 反馈

1. **TTS**：短句确认 + 结果；失败时说明原因/下一步；可由用户静音或切“仅卡片”。
2. **桌面卡片/弹窗**：确认矩阵、搜索结果候选、媒体播放控制、安装/同步进度；由 FreeTV 桌面渲染，Agent 只发结构化 payload。
3. **设备动作**：音量/亮度/输入源/启动应用/播放控制等直接经适配层执行。
4. **手机端**：远程会话镜像、确认审批、通知。

### 4.5 记忆

- **短期会话记忆**：当前会话最近 N 轮（默认 20 轮/4k tokens 预算）与工具调用摘要，存本地内存，进程重启可丢失（可选落加密 SQLite 恢复未完成任务）。
- **长期偏好记忆**：本地结构化存储（SQLite/JSON），只存明确偏好与事实（如“默认播放器是 Kodi”“常用频道 CCTV-1”“音量上限 30”），带来源、时间、置信度、过期策略；支持用户查看/编辑/删除/关闭。
- **写入规则**：仅当用户明确表达或确认后写入；敏感信息（账号、密码、Wi-Fi 密码）不写入普通记忆，放系统凭据存储；云端 Provider 默认只收到“与当前任务相关的记忆切片”，由本地组装和脱敏。

## 5. 架构组件与模块边界

```mermaid
flowchart TB
  IG[Input Gateway] --> SO[Session Orchestrator]
  SO --> PL[Planner / Provider Router]
  SO --> TR[Tool Router]
  TR --> REG[Tool Registry / MCP Hub]
  TR --> POL[Policy & Permission]
  TR --> CAP[Capability Adapter Layer]
  TR --> MEM[Memory]
  SO --> FB[Feedback Dispatcher]
  FB --> TTS[TTS / UI Cards / Notifications]
  POL --> AUD[Audit & Observability]
  CAP --> AUD
  MS[Module Supervisor] -.启停/监控.-> IG
  MS -.启停/监控.-> PL
  MS -.启停/监控.-> FB
  MS -.启停/监控.-> CAP
```

| 组件 | 职责 | 边界/不做什么 | 建议语言与阶段 |
| --- | --- | --- | --- |
| `Input Gateway` | 汇聚按键说话/可选 KWS/ASR/遥控器/App/Web/调试输入，标准化为 `AgentEvent`，处理去抖、VAD、打断 | 不做业务规划；不直接调设备工具 | 阶段 0：Android 壳 + 按键/调试文本输入；ASR 软件适配器 |
| `Session Orchestrator` | 会话状态机、队列、澄清、取消、超时、并发策略、上下文组装 | 不做权限判断；不实现具体 Provider | Rust（核心）或 Kotlin（阶段 0 Android 原型） |
| `Planner / Provider Router` | 按本地规则 → 本机/局域网 Orca → 云端（默认关闭）选择；生成工具调用或答复；预算控制 | 不直接执行工具；不能绕过 Policy | Provider 接口 Rust；Orca 适配用 TypeScript/配置 |
| `Tool Registry / MCP Hub` | 工具发现、版本、Schema 校验、向 Orca 暴露内置 MCP server、OpenAI tools 导出；外部 MCP 客户端阶段 0–2 关闭 | 不信任外部工具自报的风险等级；后续外部 MCP 需只读白名单与管理员逐项授权 | Rust + JSON Schema；阶段 0 内嵌 5–8 个工具 |
| `Tool Router` | 参数校验、幂等键、超时、重试/错误归一、结果裁剪、并行/串行调度 | 不执行确认 UI；不记录完整敏感参数明文 | Rust |
| `Policy & Permission` | 根据工具风险、调用者身份、模式、上下文做 allow/confirm/deny；确认票据与超时 | 不依赖模型自评安全；默认拒绝未知工具 | Rust 规则引擎；阶段 0 代码内配置 |
| `Capability Adapter Layer` | Android/Linux 双后端统一设备能力；把领域工具映射到系统 API/Intent/MediaSession/Accessibility/D-Bus/外置服务 | 不包含对话逻辑；不暴露任意 shell | Android Kotlin 壳 + Linux Rust D-Bus/CLI；阶段 0 Android mock |
| `Module Supervisor` | 按 Profile、内存压力、频率启动/停止/重启可选模块；健康检查与资源配额 | 不杀核心守护进程；不自动下载未授权模型；不调度本地小模型 | Rust；阶段 0 可仅内存开关 mock |
| `Memory` | 会话短期上下文、长期偏好、记忆工具、导出/删除 | 不隐式上传；不存凭据明文 | Rust + SQLite；阶段 0 内存/JSON mock |
| `Feedback Dispatcher` | TTS、桌面卡片/弹窗、通知、手机端回执 | 不拼业务文案的最终事实；只渲染结构化事件 | Android/Kotlin + 桌面协议；阶段 0 TTS + mock 卡片 |
| `Observability/Audit` | 结构化日志、工具审计事件、指标、脱敏、本地环形缓冲 | 默认不上传遥测；日志不含密钥/密码 | Rust tracing + 本地文件；阶段 0 JSONL 审计 |

### 5.1 语言与工程取舍

- **推荐**：`freetv-agentd` 核心用 **Rust**（单二进制、可控内存、无 GC 抖动、便于 Android NDK 与 Linux 共用），Android 系统集成层用 **Kotlin**（前台服务、Accessibility、MediaSession、TTS 最顺），Orca 适配/插件用 **TypeScript** 跟随 Orca 生态。
- **阶段 0 务实简化**：允许先用 Kotlin 在 AVD 中实现 `AgentService + 内嵌 MCP 网关 + mock 工具`，把协议、Schema、Policy 与验收跑通；Rust 核心在阶段 1 按模块迁移，避免一上来同时背 NDK 构建、模型下载与桌面集成风险。若团队决定直接 Rust 跨端，阶段 0 可把 Rust 守护进程跑在宿主机、通过 adb 转发控制 AVD 上的薄 Kotlin 壳。
- **不选 Python 作为设备常驻主进程**：依赖与内存占用不适合旧手机常驻；可作为离线评测/工具脚本。

## 6. 安全与隐私

### 6.1 信任边界

| 边界 | 默认 | 开启条件 |
| --- | --- | --- |
| 设备本地 | 可信执行域；工具必须经本地 Policy | 始终 |
| 局域网（手机 App / Orca / Web） | 需配对 token，TLS/局域网加密，按来源限权 | 用户配对后 |
| 云端 LLM | 仅出站 HTTPS；只发送最小上下文 | 用户显式启用 Provider 并可查看数据范围 |
| 外部 MCP 服务 | 阶段 0–2 不接第三方 server；后续按需只读白名单、管理员逐项授权 | 管理员在设置中逐项启用并授权 |
| 调试/刷机通道 | 默认关闭；shell/scrcpy/日志仅白名单；R4 刷机/root/恢复出厂始终禁止 | 本地调试模式 + 管理员确认，自动过期 |

### 6.2 权限分级与确认矩阵

详见 [`tools.md`](./tools.md) §4。运行时要落实：

- 每条工具调用带 `caller`（语音/遥控器/手机管理员/Orca/调试）、`session_id`、`risk`、`args_hash`；Policy 不只看工具名，还看参数（例如音量 95 与 20、安装来源不同风险）。
- 高危操作必须二次确认；**R3 以管理员手机端确认为主，电视端随机码 + 遥控器确认为备用**；备用通道默认关闭、需管理员单独开启。语音“确认”只适用于中风险且无歧义场景；R3 不能仅凭一句语音放行（防电视里广告/他人声音误触）。R4 始终禁止任意 shell/root/刷机/恢复出厂等操作。
- 确认票据一次性、绑定 `session_id + tool + args_hash`，60 秒过期；参数变更需重新确认。

### 6.3 数据出设备边界

- 默认**本地优先**：原始音频、截图、完整 UI 树、完整记忆、设备标识不出设备。
- 需云端规划时，只发送：规范化文本、可用工具名/摘要、必要且脱敏的会话片段；截图需用户单次确认或开启“允许视觉上云”并清晰标识。
- 云端 Provider 返回后仍在本地做 Schema/Policy 校验与确认。
- 日志审计本地环形保存（默认 7 天/容量上限），字段脱敏；用户可一键导出/清除。

### 6.4 shell 与调试限制

- 不提供 `shell.exec(command: string)` 这类任意命令工具给 Agent/LLM。
- 仅调试模式下提供有限白名单工具，如 `debug.logs.tail`、`debug.scrcpy.session`（限时、需确认、仅管理员）、`debug.cmd.run_allowlisted`（固定命令 ID，不接受任意参数拼接）；禁止 root/sudo/刷写分区/卸载系统应用。
- 刷机、fastboot、Root、安装第三方系统镜像属于外置桌面工具，不由常驻 Bot 执行；R4 始终禁止，Bot 最多提供文档引导与状态查询。

### 6.5 审计与可观测

审计事件至少包含：`timestamp, trace_id, session_id, actor, tool, version, risk, args_redacted, decision, confirm_id, result_status, latency_ms, backend`。可选指标：意图命中率、工具成功率、确认拒绝率、降级次数、各模块 RSS、云端 token/费用。

## 7. 模块按需启停（低内存与主动检测）

`Module Supervisor` 启动时执行设备画像：`total_mem / avail_mem / low_ram / abi / 是否有麦克风 / 是否接电视 / 是否 root / 网络 / 温控`，生成 Profile 与模块计划：

| 模块 | 默认状态（2–4GB） | 默认状态（6–8GB） | 触发加载 | 空闲卸载 |
| --- | --- | --- | --- | --- |
| 核心守护 + 规则 + MCP 网关 | 常驻 | 常驻 | 开机 | 不卸载 |
| KWS / 常驻语音监听 | 默认关闭 | 默认关闭 | 用户按需手动开启 | 关闭开关后卸载 |
| ASR/TTS 本地模型 | 语音会话按需加载 | 语音会话按需加载 | 按键说话/语音会话 | 空闲 5–10 分钟或内存告警 |
| 视觉/UI 树分析 | 按需子进程 | 按需 | `screen.observe` | 任务结束立即释放 |
| 游戏会话 / Game Host | 无会话时停止，保留游戏库入口 | 无会话时停止，保留游戏库入口 | 用户启动游戏/进入游戏模式 | 保存并退出、异常退出后释放 |
| 媒体源索引/同步 | 定时/按需 | 定时/按需 | 打开媒体页或同步任务 | 任务结束 |
| 语音输出/醒目的 TTS | 按需 | 按需 | 回复 | 可以系统 TTS，省内存 |

- 检测到低内存/热节流时自动降级：先停视觉 → 停本地 TTS 改用系统 TTS，停本地 ASR 改远程文字输入 → 只保核心+规则，并在 UI 明确提示“已进入省内存模式”。本地小模型不纳入当前调度与内存分档，仅在 Provider 接口保留远期槽位。
- 模块通过统一接口 `start/stop/health/metrics` 管理；模型文件版本、校验和、下载来源需审计，禁止自动拉取未批准模型。

## 8. 阶段 0 最小验证闭环（Android 模拟器 AVD/QEMU）

### 8.1 目标链路

在 Android TV AVD（API 33+ 优先，若无 TV 镜像则用手机 AVD + FreeTV mock 桌面）上验证：

> 用户按键说话/输入「小飞，打开 B 站搜〈某电影〉」→（按键说话/离线软件 ASR 或调试文本注入）→ 本地规则或本机/局域网 Orca（阶段 0 可用脚本化 Planner）生成工具调用 → Android 设备内置 MCP 网关（Policy）→ `app.launch` + `media.search_play`（mock B 站，高置信示例直接播放）→ 桌面/模拟器可见搜索/播放动作 → TTS 播报「已在 B 站播放〈某电影〉」→ 审计日志落盘。

**关键点**：规划可在宿主机 Orca，但工具执行与 Policy 在 AVD 内；即使 Planner 换成脚本或云模型，链路和审计不变。

### 8.2 组件实现策略

| 组件 | 阶段 0 实现 | 说明 |
| --- | --- | --- |
| Android 壳 | Kotlin 前台服务 + 简单调试 Activity | `adb` 安装；不要求开机自启/root |
| `freetv-agentd` | 先做 AVD 内 Kotlin `AgentGatewayService`；暴露 localhost HTTP MCP（通过 `adb forward` 给宿主 Orca） | 协议与 Policy 先跑通；Rust 核心阶段 1 替换 |
| 输入 ASR | 基线：`sherpa-onnx` 在宿主机跑固定 16k 中文测试 wav；同时支持按键说话模拟事件与调试文本输入 | 不依赖 Google 在线语音；阶段 0 不做常驻 KWS，按键/调试事件模拟遥控语音键 |
| Planner | 优先接宿主机 Orca（本地/已配置 LLM）；不可用时走本地规则；CI 用 `scripted` Planner 断言相同工具序列 | 真实 LLM 非确定性不进硬门禁；云端默认关闭 |
| 工具 | 最小集：`app.launch`、`media.search_play`、`device.set_volume`、`screen.observe`、`ui.notify`（mock/真实混合，见 tools.md） | 5 个工具全部有 Schema/Policy/审计 |
| 媒体/App | mock B 站 Activity 接收 `Intent`；高置信查询显示“搜索：某电影”后进入播放态，模糊查询显示候选 | 不装真实 B 站、不依赖账号/网络；验证定稿后的直播/候选分支 |
| 屏幕感知 | `screen.observe` 返回 Accessibility 节点摘要（mock 页面含“搜索：某电影”） | 用于验证结果反馈，不保存截图 |
| TTS | Android `TextToSpeech` 或宿主机 `say` 适配器；不可用时 `TTS:...` 事件写日志 | 验收检查事件与可听输出至少一条 |
| 记忆 | 内存会话 + JSON 文件偏好（如默认播放器） | 不接真实账号数据 |
| 审计 | 本地 JSONL 输出每条事件 | 验收检查字段完整、参数脱敏 |

### 8.3 验收标准

1. **主链路**：执行一条固定命令，事件序列包含 `input.received → session.created → planner.tool_calls → policy.allow → tool.result(ok) → feedback.tts`，总耗时（不含首次模型加载）目标 P95 ≤ 8 秒（脚本化 Planner ≤ 2 秒）。
2. **设备动作**：AVD 中 mock B 站高置信示例进入播放态，页面可见片名；`media.search_play` 返回 envelope `status=ok`、`data.status=playing`、`window=org.freetv.mockbili`；模糊示例返回候选并可通过“第二个”续播。
3. **策略**：将 `device.set_volume` 设为 95 或调用 `settings.set` 高风险参数时，必须触发确认流程；未确认时设备状态不变且有 `policy.confirm_required` 审计。
4. **取消/超时**：执行中按“停止”或发送取消事件，后续工具不再执行，会话回 `Idle`，审计记录 `cancelled`。
5. **离线/降级**：关闭 Orca 后，规则命令“音量调到 20”仍能在本地执行并 TTS/日志反馈；复杂命令返回明确离线提示。
6. **审计**：JSONL 至少记录 `trace_id/session_id/actor/tool/risk/decision/result/latency_ms`；不含 token、密钥或完整截图。
7. **可复跑**：一条脚本完成 AVD 安装、`adb forward`、Fake ASR/Planner 注入、断言日志与 UI 节点；可在无网络环境跑通脚本化 Planner 路径。

### 8.4 阶段 0 不做

真机开机自启与权限适配、常驻 KWS、本地小模型、第三方外部 MCP server、真实 B 站/账号登录、真实 shell/scrcpy 控制、刷机功能、完整游戏前端、长期记忆云同步、多设备并发。

## 9. 里程碑与任务拆分建议

| 阶段 | 交付 | 验收锚点 |
| --- | --- | --- |
| 0（当前设计后） | AVD 最小闭环；游戏 2048 经外置 RetroArch 的最小验证 | 本文 §8.3 七项；游戏验收见 [gaming.md](gaming.md) |
| 1 | Rust 核心守护进程 + Android/Linux 适配层雏形 + Linux 内置 `orca serve`/MCP 接入 + 外置 RetroArch 游戏流程 | 默认链规则→Orca→云（云默认关）；同一工具在 AVD 与 Linux 主机走同一 Schema；首个游戏真机在阶段 1 前选定并验证首批五类核心 |
| 2 | 按键说话语音全链路（ASR/TTS；常驻 KWS 仅手动开启）+ 手机配对 + 确认 UI | 按键说话离线识别/播报；R3 管理员手机端确认为主，TV 随机码+遥控备用默认关闭 |
| 3 | 媒体/IPTV/同步源/感知工具扩展；后续按需评估独立 GPL Game Host 与外部只读 MCP 白名单 | 真机 4GB 设备运行 24h 内存与恢复测试；外部 MCP 仍须管理员逐项授权 |
| 4 | 可选云 Provider、发布与合规清单；本地小模型仍为远期可选项，不纳入本阶段实现 | 许可证清单、隐私开关、审计导出 |

## 10. 开源与实现参考

| 项目 | 可借鉴点 | 许可/注意 |
| --- | --- | --- |
| Orca Runtime（本地安装，核对 `orca serve --help` 与 `orca skills get orca-cli --reference references/bots.md`） | headless serve、Bot 会话/记忆、MCP 连接器、移动配对、自动化 | Linux/PC 盒子内置为控制面，Android 旧手机按需连回；需评估资源占用与版本接口稳定性，不假设可嵌入 Android |
| [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) | 离线 KWS/ASR/TTS，Android/Linux 双端 | 模型许可单独核对；阶段 0 可选宿主机 ASR |
| [MCP](https://modelcontextprotocol.io/) / [specification](https://github.com/modelcontextprotocol/modelcontextprotocol) | 工具发现、JSON Schema、stdio/Streamable HTTP 传输 | 规范本身不是权限模型；保留内部风险元数据 |
| [Home Assistant](https://github.com/home-assistant/core) / [Wyoming](https://github.com/rhasspy/wyoming) | Assist pipeline、本地/远程 STT/TTS 分层、卫星设备协议 | HA 2024.12 起 Apache-2.0；Wyoming MIT 无认证，仅可信内网 |
| [OpenVoiceOS](https://github.com/OpenVoiceOS/ovos-core) | skill/intent pipeline、messagebus 与技能隔离 | Apache-2.0；可借鉴意图路由，不直接引入其重型运行时 |
| [scrcpy](https://github.com/Genymobile/scrcpy) / [ya-webadb](https://github.com/yume-chan/ya-webadb) / androidtvremote2 | 远程镜像、ADB 配对、Android TV 遥控协议 | scrcpy/ya-webadb 等 AGPL 组件保持独立进程/工具边界 |
| [LtvLauncher](https://github.com/leanbitlab-org/LtvLauncher) / [phonebox](https://github.com/ersinkoc/phonebox) | TV 桌面与旧手机改副屏/遥控交互参考 | LtvLauncher GPL-3.0 外置；phonebox MIT |
| [TVBox/FongMi](https://github.com/FongMi/TV)、[Jellyfin](https://github.com/jellyfin/jellyfin)、[Kodi](https://github.com/xbmc/xbmc) | 媒体聚合/自托管媒体库/播放器适配 | 各自许可与第三方源合规需单独评估；不内嵌抓取逻辑 |
| [EmuELEC](https://github.com/EmuELEC/EmuELEC)、[Batocera](https://github.com/batocera-linux/batocera.linux)、[Lakka](https://github.com/libretro/Lakka-LibreELEC)、[RetroArch](https://github.com/libretro/RetroArch) | 阶段 0/1 外置 RetroArch、统一游戏库、手柄生态；后续独立 GPL Game Host；详见 [gaming.md](gaming.md) | 多组件混合/GPL 系许可，进程级外置；recalbox 等自有许可不直接复用 |

## 11. 评审结论与遗留待定项

用户评审已完成，7 项决定原文与理由统一落档于 [`../../ledger/decisions.md`](../../ledger/decisions.md)「Agent / 游戏系统设计评审定稿」：

1. **默认规划 Provider**：本地规则 → 本机/局域网 Orca → 云端（默认关闭、手动开启）；本地小模型不纳入当前实现，仅保留远期接口槽位。
2. **Orca 边界**：Linux/PC 盒子内置 `orca serve` 作控制面；Android 旧手机只跑轻量 `freetv-agentd` + 本地 Policy/工具网关，按需连回 Orca；不采用 Android 直接运行 Orca CLI 作控制面。
3. **语音唤醒**：默认按键/遥控器唤醒说话；常驻语音监听默认关闭、按需手动开启；阶段 0 用按键说话验证；助手名为「小飞」。
4. **外部 MCP 接入**：阶段 0–2 只开放内置工具，不接第三方外部 server；后续按需按只读白名单 + 管理员逐项授权；保留 FreeTV 作为 MCP server 向 Orca 暴露工具。
5. **高危确认通道**：R3 以管理员手机端确认为主，电视端随机码 + 遥控器确认为备用且默认关闭、需单独开启；R4 始终禁止。
6. **媒体与安装风险**：`media.search_play` 高置信直接播放最佳结果，模糊/多候选列候选由用户说第几个；`app.install`（尤其侧载 APK）为 R3 管理员强确认；常规 `apply_updates` 为 R2 普通确认，整机系统 OTA 或未知包为 R3。
7. **游戏系统**：阶段 0/1 用 `game.launch` 拉起已安装的外置 RetroArch，独立 GPL Game Host 放后续阶段 B；阶段 0/1 Linux 不引入 EmulationStation/Pegasus；游戏入口统一 FreeTV 游戏库；首批核心 NES/SNES/GBA/世嘉 MD/PS1，PSP/N64 待真机验证后再定。

**遗留待定项**：首个游戏真机尚未指定，阶段 0 用 AVD/QEMU，**阶段 1 前选定一台真机**，当前不写死具体机型。其余待定实现参数（如音量确认阈值、调试工具是否动态注册）按本文与 tools.md 的默认安全值执行，不改变上述方向。
