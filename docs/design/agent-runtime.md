# FreeTV 常驻 AI Bot：Agent Runtime 设计草案

> 状态：草案待用户评审（2026-12-21）。本文是评审与阶段 0 拆任务的输入，不代表实现已完成或用户已拍板。
>
> 配套设计：[Tool 系统设计](tools.md) · [技术路线](../research/technical-routes.md) · [开源地图](../research/open-source-landscape.md) · [工单 `agent-design`](../../ledger/tickets/agent-design.md)

## 1. 结论先行

FreeTV 需要一个**常驻在盒子上的设备助手**，而不是一个独立聊天页面：它接受遥控器、手机、语音和桌面入口的指令，在用户授权范围内理解意图、调用受控工具，最后用语音、卡片或实际动作反馈。首版优先保证**断网仍能完成高频控制**，再逐步接入本地小模型和可选的云端 LLM。

核心取舍如下：

| 议题 | 草案结论 | 为什么不走另一条路 |
| --- | --- | --- |
| 运行位置 | Android 盒子上的前台服务，属于 FreeTV 系统能力；阶段 0 在 AVD 验证 | 不先改 SystemServer 或要求 root；A1 特权系统集成留作后续增强 |
| 进程边界 | 核心服务独立于桌面 UI；语音和本地模型按需拆进程、可被系统回收 | 避免一个大而全常驻进程拖垮 2–8GB 旧手机，也不让桌面崩溃带走助手 |
| 意图与规划 | 离线规则快路径优先；Provider 可插拔；阶段 0 用脚本 Provider + 本地 OpenAI 兼容桩验证 function calling | 不让“必须先有云 Key”阻塞产品闭环，也不让 LLM 成为唯一入口 |
| 工具执行 | 所有动作统一经过 Tool Registry 和 Policy，模型只产出受 Schema 约束的工具调用 | LLM 不能直接操作设备，也不能通过 MCP 或提示词绕过权限 |
| 离线能力 | 音量、启动应用、搜索播放、基础设置、本地媒体等高频指令不依赖云；云不可用时明确降级，不暗中换供应商 | 断网、隐私和低成本是旧手机电视盒子的基本盘 |
| 默认云策略 | 默认关闭云端规划；用户配置 Provider 并同意发送范围后才可用；屏幕和原始音频不出设备除非单次明确授权 | 家庭大屏包含账号、输入内容等敏感数据，不能以“方便”为由默认外传 |
| 语音常驻 | 阶段 0 用按键说话（PTT）+ 固定音频/真实 ASR；常开唤醒词作为用户主动开启的可选能力 | Android 普通应用开机后不能在后台直接启动麦克风前台服务，设计必须兑现平台约束 |

**不做什么**（首版明确排除）：

- 不做通用闲聊陪伴、摄像头监控、儿童看护或主动监听用户对话。
- 不把刷机、解锁 Bootloader、整机擦除、任意 shell 作为 Agent 可自由调用的能力；这些属于用户显式操作的外部工具，仅允许预定义、可审计的入口。
- 不自建内容源、不绕过 DRM/会员/版权限制。媒体工具只调用已有应用、用户配置的合法源和公开接口。
- 不把屏幕截图、原始音频、长期记忆默认发送给云端，也不做跨用户画像。
- 不做多 Agent 自治、并行人格或浏览器自动化平台；阶段 0 只有一个设备上的一线会话。

---

## 2. 定位与现有系统的关系

```mermaid
flowchart LR
    subgraph Inputs[输入与入口]
        Voice[语音：PTT / 可选 KWS + ASR]
        Remote[手机 App / Web 管理员]
        DesktopUI[FreeTV 桌面卡片与遥控器]
        Screen[屏幕/UI 感知]
    end

    subgraph Agent[Agent Runtime 进程]
        Core[会话状态机 / Router / Planner]
        Registry[Tool Registry]
        Policy[Policy & Permission]
        Memory[会话与偏好记忆]
        Provider[规则 / 本地 / 云端 Provider]
    end

    subgraph Platform[能力适配层]
        Cap[统一 Capability 接口]
        Android[Android 后端]
        Linux[Linux 后端]
        External[外置可选服务适配器]
    end

    Voice --> Core
    Remote --> Core
    DesktopUI --> Core
    Core <--> Provider
    Core --> Registry --> Policy --> Cap
    Core <--> Memory
    Core --> Screen
    Cap --> Android
    Cap --> Linux
    Cap --> External
    Core --> Feedback[反馈：TTS / 桌面卡片 / 通知 / 动作]
    Feedback --> DesktopUI
    Feedback --> Voice
```

| 已有或规划组件 | 与 Agent 的关系 | 不被替代的边界 |
| --- | --- | --- |
| FreeTV 桌面 | 提供语音入口、状态指示、意图确认卡片、结果通知和设置页 | 桌面不实现规划与权限；Agent 也负责不了桌面渲染 |
| 底层抽象层 | Agent 通过 `Capability` 调用设备、媒体、设置、同步等能力，不直接绑定具体机型或应用 | 抽象层管“设备怎么做”，Policy 管“Agent 能不能做” |
| sherpa-onnx | 作为 `VoiceAdapter` 的本地 ASR/TTS/KWS 实现，优先完全离线 | 语音框架不是 Agent 会话或工具调度器，模型生命周期由语音进程管理 |
| scrcpy / ya-webadb / androidtvremote2 | 远程镜像、按键、文本注入等能力的适配来源之一；远程管理链路也复用其通道 | 镜像通道不等于授权；不能把隐藏的 ADB shell 暴露给 LLM |
| 同步源 / Obtainium 类组件 | 经 `source_*` 工具触发检查、刷新、安装等动作 | Agent 不自行信任新源，不绕过签名校验和用户确认 |
| 云端 LLM | 可插拔 Provider，只看到本次所需最小上下文和已授权的工具声明 | 不直接访问设备 API、数据库、密钥或任意网络地址 |

---

## 3. 运行形态与生命周期

### 3.1 进程模型

阶段 0 不一次上很多进程。先保证边界正确，再在真机内存压力下拆分：

| 进程 / 组件 | 职责 | 默认是否常驻 | 说明 |
| --- | --- | --- | --- |
| FreeTV 桌面进程 | 桌面前台、卡片、语音按钮、设置页 | 随桌面显示启动 | 崩溃不带走 Agent；通过本机 IPC 调用 Runtime |
| `:agent` 核心进程 | 前台服务、会话状态机、Tool Registry、Policy、Memory、规则路由、Provider 调度、审计 | 是 | 进程内不加载 ASR/TTS/LLM 大模型，不持有截图 Bitmap |
| `:voice` 可选进程 | sherpa-onnx ASR、TTS、用户开启后的 KWS；模型和音频缓冲 | 仅在语音启用/识别时绑定 | 作为绑定服务运行；崩溃只影响语音，释放内存可回收 |
| `:model` 可选进程 | 本地小模型推理（后续） | 否，按需加载 | 阶段 0 不做；内存不足时最先卸载，不阻挡核心控制 |

- **Android 壳用 Kotlin**，以普通应用 + 前台服务交付；`VoiceInteractionService`、Device Owner 等系统身份是后续可选增强，不作为阶段 0 前提。
- 本机通信使用同一个 `CommandEnvelope` 语义：桌面走 Binder/AIDL 包装；手机/Web 走局域网配对连接，默认关闭；阶段 0 调试入口可走 `adb forward` 到 loopback，不能作为正式安全边界。
- Linux 后端不在阶段 0 实现；后续作为独立 `freetv-agent` systemd 服务，复用工具 JSON 契约和 Capability 语义，不强行复用 Android 进程内对象。

### 3.2 Android 启动、重启与平台限制

Android 的普通应用做不到“安装后永远在后台开麦克风”。设计直接适配这一限制：

1. **首次安装/升级后至少打开一次桌面**：接收 `BOOT_COMPLETED` 前应用不能处于 stopped state；设置页引导授予必要权限和关闭厂商省电限制。无法自动绕过，不诱导用户滥用无障碍弹窗。
2. **开机启动核心服务**：`BOOT_COMPLETED` 后启动 `:agent` 前台服务，类型为不依赖 while-in-use 权限的设备助手服务（候选 `specialUse`，在目标 SDK 上做实测并写清用途声明）；它只恢复文本/遥控/手机通道和本地规则，不假装已有麦克风。
3. **麦克风/语音按可见交互启用**：
   - 普通安装下，用户在桌面点击“启用语音”或按住语音键时启动 `microphone` 前台服务；Android 14+ 禁止从后台创建该 while-in-use 服务。
   - 开机后语音显示“待激活，请按遥控器语音键”；一次可见交互即可启用，不要求每次说话都回桌面。
   - 若设备后续进入 A1 模式并授予特权 `VoiceInteractionService` 或 Device Owner 豁免，才评估开机自动恢复常开 KWS；仍以系统实际策略和用户开关为准。
4. **崩溃与重启**：核心服务使用 `START_STICKY` + 系统重启；持久化会话快照在状态转换点落盘。重启后标记未完成动作，**不自动重放有副作用的工具调用**，通过卡片告知用户结果未知并可手动重查。语音绑定服务随绑定方重建；KWS 因进程死亡是否需要用户再次激活，按平台限制如实提示。
5. **不做的保活**：不搞双进程互拉、隐藏通知、无限 Alarm 或绕过电池优化。厂商杀后台时优先引导白名单和前台可见通知；通过低频 WorkManager 做健康核对，不要求秒级实时。

Linux 后续形态：`freetv-agent.service` 作为用户会话服务运行，`Restart=on-failure`、启动限速防崩溃循环；需要特权的刷机/电源动作走独立系统助手和 polkit/D-Bus，不把整个 Agent 跑成 root。具体单元在 Linux 目标启动时另立设计。

### 3.3 低内存降级

内存策略按 Android `ComponentCallbacks2`/`onTrimMemory`、可用内存和实际模型预算决策，不只看总内存标称：

| 模式 | 触发趋势 | 行为 |
| --- | --- | --- |
| 正常 | 内存充足，用户开启语音/本地模型 | 核心服务、可选 KWS、ASR/TTS；本地小模型仅在用户开启且预算满足时加载 |
| 受限 | 2GB 级设备、后台压力或 `TRIM_MEMORY_RUNNING_LOW` | 不加载本地 LLM；卸载闲置 TTS/ASR 后仅保留用户开启的轻量 KWS；限制屏幕观察频率和保留快照数 |
| 紧急 | `TRIM_MEMORY_RUNNING_CRITICAL`、系统杀进程或可用内存跌破配置阈值 | 释放截图、UI 树、模型和临时缓存；暂停 KWS，保留文本/遥控/规则快路径；卡片提示“语音暂时降级，可按语音键唤醒” |

- 任何时刻最多保留一份屏幕快照引用和最近一次 UI 树；工具结果落审计时只留摘要，不留位图。
- 正在进行的语音命令不应被无声截断：能完成则完成并立即释放模型；不能完成返回 `BUSY/RESOURCE_EXHAUSTED` 并说明，不能假装成功。
- 初始预算目标（阶段 0 实测后固化，不冒充承诺值）：2GB AVD 下核心进程不含语音/模型时 PSS ≤ 80 MiB；连续 20 轮指令 + 20 次感知不触发 OOM，内存不随轮次线性增长。

### 3.4 离线/在线策略

| 场景 | 默认行为 |
| --- | --- |
| 断网 | 规则快路径 + 本地 Capability 正常；本地小模型已安装则可用；需要云的复杂请求明确提示当前不支持，不排队后偷偷重放 |
| 云 Provider 未配置或用户关闭 | 只用规则/本地能力；不把请求发往任何第三方 |
| 云 Provider 超时/限流 | 不自动切换到另一家 Provider；可重试只读请求一次（按 provider 策略），有副作用调用不自动重试，转本地已有能力或提示失败 |
| 本地模型不可用/内存不足 | 退回规则快路径并提示；不反复重启加载模型造成抖动 |
| 本地媒体已缓存/本地库 | 搜索播放优先本地适配器，不因外网断开失败 |

---

## 4. 主链路与会话语义

### 4.1 从输入到反馈

```mermaid
sequenceDiagram
    actor U as 用户
    participant I as 输入 / 语音适配器
    participant R as Agent Runtime
    participant P as Provider（规则/本地/云）
    participant Policy as Policy
    participant T as Tool + Capability
    participant F as 反馈通道

    U->>I: 按键说话 / 遥控器 / 手机输入 / 可选唤醒
    I->>R: 规范化 CommandEnvelope +  utterance
    R->>R: 创建/恢复会话、检查打断与截止时间
    R->>P: 当地规则快路径或最小上下文 + 可用工具
    P-->>R: 文本或结构化 tool_call（含参数）
    R->>R: JSON Schema 校验 → 风险/权限评估
    alt 需要确认
        R->>F: 显示精确动作与参数，等待确认
        U->>F: 语音/遥控器/管理员手机确认或拒绝
    end
    R->>T: 执行已授权调用（带超时与取消令牌）
    T-->>R: 结构化结果/错误/异步任务句柄
    R->>P: 必要时把脱敏结果继续规划（最多 4 步）
    R->>F: TTS / 桌面卡片 / 通知 / 实际动作
    R->>R: 写摘要审计与必要记忆
```

一次指令包含 `session_id`、`turn_id`、`request_id`、`actor`（本机遥控、本机语音、已配对管理员手机、调试会话）和截止时间。所有内部状态与日志用这些 ID 关联；音频和截图不作为普通日志载荷。

### 4.2 输入通道

| 通道 | 阶段 0 状态 | 协议要点 |
| --- | --- | --- |
| 语音 PTT + ASR | 必做 | 按住语音键/桌面按钮录音，松开发送；单句硬上限 15 秒；静音超时；ASR 只交文字与置信度，不在 Runtime 保存原始 PCM |
| 语音唤醒 KWS | 可选，后续启用 | 仅当用户显式开启且麦克风服务已合法启动；本地 sherpa-onnx，命中后只开启一段有限窗口送 ASR；常驻状态必须在桌面可见、可一键关闭 |
| 遥控器文本/按键 | 必做 | 按键导航仍由桌面/系统处理；文本输入和语音键进入统一命令通道 |
| 手机 App / Web | 必做最小入口（阶段 0 可用调试桥） | 仅已配对管理员；局域网 TLS/双向身份，配对码经本机屏幕显示且一次有效；不在公网监听 |
| 屏幕/UI 树 | 工具触发 | `screen_observe`/`ui_action` 只在活跃会话中按需调用，默认不连续轮询；无障碍服务与截屏授权由用户显式开启 |
| 远程镜像/调试 | 不进入阶段 0 主链路 | scrcpy 等作为管理员调试适配器，会话限时并单独审计；不得把镜像端口等同于 Agent 授权 |

语音交互默认不保留录音；音频缓冲在识别结束后清零。TTS 文本作为会话输出可按普通日志短 TTL 保存，但用户可在设置中关闭历史保存。

### 4.3 会话状态机

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Planning: 收到有效指令
    Planning --> Clarifying: 缺少关键参数或歧义
    Clarifying --> Planning: 用户补充
    Planning --> AwaitingConfirm: 命中需确认策略
    AwaitingConfirm --> Executing: 确认通过
    AwaitingConfirm --> Idle: 拒绝/过期
    Planning --> Executing: 自动允许
    Executing --> Planning: 需要下一工具（≤4 步）
    Executing --> Responding: 完成或失败
    Planning --> Responding: 直接回答/不支持
    Clarifying --> Idle: 补充超时/取消
    Responding --> Idle: TTS/卡片完成
    Planning --> Cancelled: 取消
    Clarifying --> Cancelled: 取消
    AwaitingConfirm --> Cancelled: 取消
    Executing --> Cancelled: 取消
    Responding --> Cancelled: 新语音打断
    Cancelled --> Idle
```

- **单设备前台会话**：同一时刻只允许一个控制会话执行或等待确认；新的管理员请求可以取代 `Responding` 的播报，但不能在未取消前并发修改设备状态。后台提醒不是控制会话。
- **默认时限**（集中配置、可在 AVD 调优）：会话空闲 5 分钟回收；澄清等待 30 秒；确认等待 30 秒；单轮规划+执行预算 30 秒；单工具超时取 Tool 声明，默认 10 秒；异步任务不占住会话，可查询或通知完成。
- **多轮澄清**：缺参数时只问一个最关键问题，最多两轮澄清；仍歧义则停止并给出可操作示例，不猜账号、不猜影视版本、不猜要删除/安装的目标。
- **打断与取消**：新触发 PTT/唤醒时先立即停 TTS，再决定取消旧任务还是开启新会话；说“取消/停下”通过取消令牌终止尚未执行的步骤。已经提交且不可取消的工具操作要如实返回“已提交/结果未知”，不能宣称撤销。不可取消操作（如关机）完成前不重复触发。
- **确认绑定**：确认的是工具名 + 规范化参数摘要的哈希，不只是“好的”。参数在确认等待期间变化必须重新确认。
- **幂等与重试**：只读工具可幂等重查；`device_set_volume` 这类设置绝对值可重复；`ui_action`、`media_search_play`、安装卸载、按键等不自动重试。超时后结果是未知时先观察或询问，不瞎重放。
- **崩溃恢复**：持久化最近会话状态、待确认和运行中调用 ID；重启后恢复为只读摘要，不自动执行 `planning` 中已生成的步骤。

### 4.4 规划与快速路径

1. **规则快路径**：精确、高置信、可模板化的指令（例如“音量调到 20”“暂停”“打开设置”“返回主页”）在本地解析为工具调用候选。目标不明确、涉及删除/安装/联网变更或参数不全时交回澄清/策略，不走“猜一个”。规则必须经过同一个 Registry 校验和 Policy，不可绕开确认。
2. **Provider 规划**：输入为系统约束（简短、固定、本地维护）、最近有限轮会话、必要设备状态和经过过滤的工具声明。模型每轮只返回最终文本或一个/一组结构化工具调用；Runtime 顺序执行、回填压缩结果，最多 4 次规划迭代，无自由 `while` 循环，不执行模型返回的代码/脚本/shell 文本。
3. **工具结果二次规划**：只回填该工具声明的摘要字段，限制长度并标记为不可信数据；屏幕文字、媒体标题、日志内容都可能包含提示注入，不能改变系统指令、权限或工具清单。
4. **工具可见性**：只把当前后端支持、已启用、当前 actor 有权限且未被隐私设置屏蔽的工具发给 Provider。确认中的工具结果不会直接把 R3 工具变成可用。
5. **本地小模型与云端**：都实现同一 Provider 接口。阶段 0 不做本地小模型；后续本地模型只有在用户安装、设备预算满足且工具调用仍经 Runtime 校验时启用。云端 Provider 不接收工具执行凭据或完整记忆库。

---

## 5. 架构组件与模块边界

### 5.1 组件职责

| 组件 | 职责 | 明确不负责 |
| --- | --- | --- |
| Agent Runtime | 会话状态机、输入归一化、打断/取消/超时、规划循环、结果拼装、重启恢复 | 不直接调用 Android API，不存原始媒体 |
| Tool Registry | 内置工具声明、JSON Schema 校验、版本/可用性过滤、结果规范化 | 不判断权限，不执行设备动作 |
| Policy & Permission | actor 身份、风险确认策略、调试模式时限、参数边界、二次确认票据 | 不信任 LLM 的文字判断；不做系统级 SELinux 替代 |
| Capability / Adapter Layer | 将工具映射到 Android/Linux/外置服务，屏蔽机型与上游差异 | 不暴露任意 Intent/shell 给上层；不自行放宽限制 |
| Memory | 短期会话窗口、用户显式偏好、遗忘与导出 | 不做暗中画像、不让模型任意写入永久记忆 |
| Provider | 规则路由、可选的 OpenAI 兼容云 Provider、未来本地 Provider、测试桩 | 不持有设备控制权，不绕过 Registry/Policy |
| Voice Adapter | ASR/TTS/KWS 生命周期及 sherpa-onnx 等实现 | 不决定工具权限，不在云端默认上传音频 |
| Observability & Audit | 结构化事件、时延、错误码、脱敏审计、健康状态 | 不记录明文密钥、截图、原始音频、完整敏感文本 |

### 5.2 建议语言与代码边界

**阶段 0 用 Kotlin 单 Android 工程起步**，避免过早把模块拆成仓库内多个 Gradle 工程。推荐以包边界隔离，而不是先建十个 artifact：

```text
agent-core/        # 纯 Kotlin：runtime、tools、policy、memory 契约、providers、规则路由
agent-platform/    # Android：前台服务、Binder/IPC、Android Capability、Keystore 存储
agent-voice/       # 可选独立进程模块：sherpa-onnx JNI 与语音生命周期
freetv-desktop/    # 桌面 UI 与确认/通知卡片（当前仓库后续实现）
fixtures/          # 阶段 0 模拟 B 站 App、测试音频、内容源假数据
```

- 核心尽量不依赖 `Context` 和 UI 框架，使用可注入时钟、存储和 Capability 接口，便于 JVM 单测与 Linux 契约复用。
- JSON 是跨组件、跨后端契约；Android 内部可用 Kotlin 数据类，外部 Provider/MCP 适配必须经过 Schema 再验证。JSON Schema 候选验证库引入前核验许可证与 Android 包体成本，不把某库写死为架构前提。
- Linux 后端后续建议 Rust 独立守护进程（体积、启动、无 JVM 依赖、systemd/DBus 友好），复用协议文档和测试向量，不共享 Android 二进制；届时再评估是否值得抽取跨语言核心。当前不为了“统一代码”提前引入 JNI/Rust 双栈复杂度。

---

## 6. Memory、可观测性与审计

### 6.1 记忆

- **短期会话**：内存中保留当前会话最近 12 轮用户/助手文本和必要槽位，超窗滚动摘要；原始 UI 树、截图、音频不进入摘要。重启可从最近检查点恢复只读上下文。
- **长期偏好**：只存用户明确要求记住的少量事实（例如“默认音量 20”“常用应用是某播放器”“不要自动播放预告”）；首版是本地键值/结构化记录，不上向量数据库。语义检索等到有真实规模需求再加。
- **写入与遗忘**：从语音/遥控器直接说“记住……”进入待确认预览；从网页/屏幕/媒体内容推导的持久化写入一律确认，防止提示注入长期污染。设置页可查看、逐条删除、全部清空；删除同时清理摘要和缓存。
- **存储**：偏好与审计本地保存，密钥和 Provider Token 只放 Android Keystore；偏好数据使用应用私有存储和系统文件加密。备份默认不带 Provider 凭据。

### 6.2 事件与审计

每条链路至少记录脱敏事件：`request_received` → `route_selected` → `tool_proposed` → `policy_decision` → `confirmation_resolved` → `tool_started` → `tool_finished` → `response_emitted`，字段含 ID、时间、工具名/版本、参数摘要哈希、风险级别、actor 类型、耗时、结果码、是否异步和取消原因。

- 原始参数仅在工具声明允许的字段中保存短 TTL 的必要摘要；密钥、密码、Wi-Fi 口令、文本输入内容、截图和原始音频禁止落审计。
- 默认保留 7 天，可配置；用户可导出诊断包（自动脱敏）或清空。审计失败不能默默放过高风险调用；至少写入系统日志降级并阻止未确认的 R3。
- 指标：命令各阶段时延、工具成功率/超时率、确认通过率、降级次数、Provider 错误率、核心/语音 PSS、重启次数。阶段 0 打印到调试面板和结构化日志，不接远程遥测。

---

## 7. 安全与隐私

详细风险分级、确认矩阵和工具白名单见 [tools.md](tools.md)，这里只列 Runtime 必须坚持的边界：

1. **身份与授权分离**：请求来自哪个通道不等于获得全部权限。语音/遥控器是家庭成员可见通道，只给日常控制；安装、卸载、调试、系统设置等高风险动作要求已配对管理员手机或物理端显式确认。调试模式需管理员开启、带过期时间、界面上有可见标识。
2. **模型不可信**：Provider、外部 MCP 服务、屏幕文字、媒体元数据都是不可信输入。工具调用必须重新做 Schema、权限、参数范围和确认校验；模型给出的“已授权”文字无效。
3. **确认可解释**：确认卡片由 Runtime 根据结构化参数生成，不用 LLM 自由总结替代；展示目标包名/应用名、搜索词、设置项和变更前值（如可用）。
4. **数据最小出设备**：云 Provider 默认关闭；首次开启需明确告知发送内容。发送给云端的上下文只包含当轮指令、必要会话摘要和经确认的偏好；屏幕、UI 树、截图、原始音频、完整日志默认禁止上传，需要单次显式动作或用户永久选择（可随时关闭）。Provider 地址、模型名和密钥由用户配置，不允许通过工具或对话改写。
5. **shell 与调试不外泄**：Agent 没有“执行任意命令”的通用工具。调试能力是预定义动作白名单，不带自由 shell 字符串；scrcpy 远程会话限时、仅管理员、可见提示并断开后回收端口。完整边界见工具文档。
6. **开源许可一致**：Apache-2.0/MIT 组件可直接适配集成；GPL/AGPL 项目通过独立应用/进程、Intent/网络/API 适配，不链接进核心；不确定许可证的 SDK 暂不引入。具体映射见 [tools.md](tools.md)。

---

## 8. 阶段 0 最小验证闭环

目标是在 Android AVD（优先 API 35，关闭网络）上证明“同一套 Runtime + 工具权限层”能把一句话变成桌面和模拟器上的真实动作，而不是先追求真机常驻或云模型效果。

### 8.1 实现范围与替身

| 部分 | 阶段 0 做法 |
| --- | --- |
| Agent Runtime / Registry / Policy / Memory | 真实实现：状态机、Schema 校验、确认票据、取消/超时、审计摘要、内存会话与本地偏好 |
| 规则快路径 | 真实实现少量中文高频命令，例如音量、打开应用、暂停、媒体搜索播放 |
| Provider | 真实 OpenAI-compatible 工具调用适配器，但只连本机测试桩；另有仅调试可用的脚本 Provider，按固定请求返回合法工具调用。无真实云 Key、无本地 LLM |
| 语音 | sherpa-onnx 本地 ASR/TTS；集成测试用固定中文 WAV 走真实 ASR，手动在有宿主音频的 AVD 上测麦克风；KWS 不在阶段 0 验收 |
| 设备与交互工具 | 真实 Android 软件实现：`app_launch`、`screen_observe`（UI 树，截图明确不支持）、`ui_action`、`device_set_volume`、`ui_notify`、`tts_speak` |
| 媒体 | 内置“模拟 B 站”Fixture App 与 `MockMediaProvider`，离线展示搜索词；不抓取真实站点、不装第三方内容应用 |
| 设置 | `settings_set` 使用内存假实现记录 Wi-Fi/蓝牙目标状态，专门验证确认、拒绝和参数绑定；不改变 AVD 真实网络 |
| 感知截图 | `screen_observe` 的截图分支返回 `UNSUPPORTED`，阶段 0 只验证 UI 树和快照生命周期边界 |
| 远程手机入口 | 通过桌面调试输入 + 本地 Binder/loopback 调试桥验证通道；局域网 TLS 配对留到真机阶段 |
| Linux 后端 | 仅保留 Capability 接口与契约测试桩，不实现业务 |

### 8.2 最小链路与验收标准

主链路：`固定中文 WAV / 桌面按语音键 → sherpa-onnx ASR → Runtime → 调试脚本 Provider 返回 tool_call → Schema/Policy → 媒体工具 → 启动模拟 B 站并显示“流浪地球”搜索结果 → screen_observe 核对 → ui_notify 卡片 + sherpa-onnx TTS 播报`。同时跑一遍规则快路径，确认不依赖 Provider 也能离线控制。

必须通过：

1. **离线完整闭环**：AVD 关闭网络和移动数据后，用真实 ASR 处理固定 WAV，经上述脚本 Provider 的 function calling 路径完成任务；模拟 B 站界面实际出现搜索词，桌面出现结果卡片，TTS 产生实际音频并可听（CI 无声环境校验 PCM/文本与事件链）。固定 WAV 识别文本允许与期望有标点差异，但工具参数必须是明确的“流浪地球”，不能靠硬编码跳过 ASR 或直接改 UI。
2. **Provider 契约与防越权**：本地 HTTP 测试桩模拟 OpenAI-compatible 工具调用，覆盖合法调用、未知工具、非法 JSON Schema、禁用工具和超时；非法调用无设备副作用且产生 `policy_denied`/`invalid_argument` 审计。真实云 Provider 不在阶段 0 验收范围。
3. **确认与取消**：对 `settings_set` 的 R2 调用，拒绝、30 秒过期和确认后参数被篡改三种情况都不能执行；确认后只改变假设置值。TTS 播报时新语音触发立即停播；执行中取消不再启动后续工具，并正确标记不可取消动作。
4. **降级与重启**：强制杀掉核心进程后服务能按系统机制重启，未完成的写入类调用不自动重放，桌面显示会话中断提示；模拟开机广播后核心启动但麦克风保持“待激活”，用户可见交互后才启动语音；工具超时后不自动重试有副作用动作。
5. **资源基线**：2GB 内存 AVD 连续 20 轮“文本/固定 WAV → 工具 → 反馈”和 20 次 `screen_observe` 无 OOM；屏幕快照引用和审计体积不随轮次线性增长；记录核心进程 PSS。初始目标为核心不含语音进程 PSS ≤ 80 MiB、文字指令到首条可见反馈 ≤ 1 秒、有效语音结束到 TTS 开始 ≤ 6 秒；首轮实测后把基线写回工单，未达标需说明预算来源。

### 8.3 可直接拆分的阶段 0 工作

- **运行时与契约**：定义 `CommandEnvelope`、`ToolSpec`、`ToolResult`、错误码和持久化快照；实现状态机、取消/超时、审计摘要和会话恢复。
- **工具注册与策略**：实现工具清单加载/Schema 校验、风险确认票据、参数摘要绑定、debug/actor 权限和 8 个最小工具的 Registry 声明。
- **Provider 与规则**：实现规则快路径、调试脚本 Provider、OpenAI-compatible 适配器；搭建本地测试桩与异常用例。
- **Android 壳与生命周期**：`specialUse` 核心前台服务、启动/重启恢复、Keystore 配置存储、本机桌面桥、调试 loopback 入口。
- **Android 工具适配器**：`app_launch`、`screen_observe`/`ui_action` 无障碍服务、真实音量、桌面卡片/通知、模拟设置后端。
- **模拟内容与语音**：模拟 B 站 Fixture、`MockMediaProvider`、固定中文 WAV 与 sherpa-onnx ASR/TTS 适配、音频产物校验。
- **验收与基线**：AVD 脚本化部署、事件链断言、断网/杀进程/低内存测试，产出一页实测报告和修订后的资源基线。

评审后若按草案继续，先实现“运行时与契约 + 工具注册 + 模拟 Fixture + Android 核心壳”这条主干，再接语音和真实适配器；不先做 Linux 后端、本地 LLM 或远程公网服务。

---

## 9. 评审待拍板问题

以下问题不阻塞本轮设计评审；未回复前，实现按表中推荐默认值推进，但不会把草案写成全局决策。

| 问题 | 推荐默认 | 需要用户确认的影响 |
| --- | --- | --- |
| 默认云 LLM 策略 | 出厂关闭，本地规则可用；用户自备 OpenAI 兼容端点和 Key 后才启用 | 是否要求开箱即连某个指定云服务，以及费用/隐私口径 |
| 常开语音唤醒 | 阶段 0 只做按键说话；后续提供“用户显式开启的本地唤醒词”，特权常开作为 A1 增强 | 是否把“开机无需再按键即可唤醒”列为阶段 0 必达；普通 Android 应用无法无条件保证 |
| 是否阶段 0 接 MCP | 不接；先以内部 Tool 契约为事实源，保留适配层，后续按真实外部工具需求接入 | 若已有必须立即复用的 MCP 工具，需要确定优先级与信任边界 |
| 首个真实媒体后端 | 阶段 0 固定使用模拟 B 站 Fixture；真实端先选“已安装 B 站客户端的受控启动/搜索”，不做内容抓取和登录绕过 | 影响后续接入顺序、测试环境和合规边界 |

## 10. 参考资料

- 仓库内：[技术路线](../research/technical-routes.md)、[开源项目调研](../research/open-source-landscape.md)、[上游台账](../../ledger/upstreams.md)
- Android 前台服务与后台启动限制：[Foreground services](https://developer.android.com/develop/background-work/services/fgs)、[Restrictions on starting foreground services from the background](https://developer.android.com/develop/background-work/services/fgs/restrictions-bg-start)、[Android 15 behavior changes](https://developer.android.com/about/versions/15/behavior-changes-15)
- sherpa-onnx 关键词唤醒：[Keyword Spotting](https://k2-fsa.github.io/sherpa/onnx/kws/index.html)、[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)
- MCP 工具规范与许可过渡：[Tools 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)、[kotlin-sdk](https://github.com/modelcontextprotocol/kotlin-sdk)
- 本地推理候选：[llama.cpp](https://github.com/ggml-org/llama.cpp)（阶段 0 不引入）
