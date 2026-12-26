# 决策台账

按时间倒序记录全局决策与流程变更。

## 2026-12-26 · Agent Runtime 纠偏为 Magpie → Pi → Orca 三层组合栈，`rules` 兜底（P0-A）

- **决定**：推翻「`orca / pi / magpie` 三选一互斥、按 `AUTO_PRIORITY` 择一」的实现，改为明确的组合栈：① **Magpie**（模型订阅聚合网关，本地 OpenAI/Anthropic 兼容端点，默认 `http://127.0.0.1:3425/v1` + `MAGPIE_GATEWAY_KEY`）→ ② **Pi**（`@earendil-works/pi-coding-agent` Agent 运行时，消费 Magpie 生成的隔离 `models.json`，通过 `mcp.json` / `--mcp-config` 挂载 FreeTV MCP）→ ③ **Orca**（Agent 包装/编排层：统一会话入口、请求/响应信封与 `stack_trace`，支持 `cli` 调用运行中 Orca CLI/runtime，也支持无桌面二进制时 `direct` 轻量 wrapper 直连 Pi+Magpie）→ ④ **`rules`**（离线确定性规划器，始终兜底）。`AgentRuntime` 与 Web 默认模式改为 `stack`；CLI 未显式指定 planner 时保留历史默认 `scripted`（避免破坏既有确定性 demo 契约），并保留 `auto / rules / pi / orca / magpie` 旧枚举向后兼容。
- **理由**：三者职责互补而非竞争：Magpie 解决模型订阅聚合与本地兼容端点，Pi 解决真实 Agent 多步决策与 MCP 工具调用，Orca 解决调用入口/会话/追踪封装；逐层探测与 `effective_chain` / `degrade_reason` / `stack_trace` 让故障定位精确到层；Pi 在 Magpie 不可用但已有原生凭据时允许 `model_source="pi_native"` 直连；无 Orca CLI 时 `direct` wrapper 让 Linux VM 仍可跑完整 Pi+Magpie 栈；安装脚本改为下载上游预编译二进制（`magpie-linux-arm64/amd64` + `SHA256SUMS`）并给出 Node 22 + Pi 安装路径，无需 VM 端编译。
- **否决方案**：维持三选一互斥与 `AUTO_PRIORITY`（掩盖组合关系、丢失逐层状态）；要求三层全部就绪才启用智能规划（无 Orca CLI 的 VM 永远只能 `rules`）；强制 Magpie 忽略 Pi 原生登录凭据（增加无谓故障点）；`go install` 源码编译 Magpie（VM 无 Go 且预编译已足够）；只写文档不补耦合单测（无法离线验证降级矩阵）。
- **降级契约**：任一层失败保留准确 `degrade_reason` 并降级 `rules`；显式 `stack` 缺失 Pi/Node 报 `PI_UNAVAILABLE`、Magpie 不可用且无原生凭据报 `MAGPIE_UNAVAILABLE`、超时报 `TIMEOUT`、畸形输出报 `PLANNER_INVALID_RESPONSE`；`GET /api/agent/status` 暴露 `architecture="stack"`、`layers`、`effective_chain`、`degrade_reason`、`stack_trace` 并保留 `backends` / `active_backend`。
- **落档与验证**：见 [`../docs/research/agent-runtimes.md`](../docs/research/agent-runtimes.md)、[`tickets/agent-stack-magpie-pi-orca.md`](tickets/agent-stack-magpie-pi-orca.md)；离线单测覆盖 Mock HTTP Magpie 网关 + Stub Pi CLI + Orca wrapper 端到端、各层故障/降级矩阵、doctor/web API 契约与安装脚本 `--check/--dry-run`。VM 联调（真实 Magpie 网关与预编译二进制安装）待合入 develop 后由协调者统一验收。

---

## 2026-12-25 · Linux 默认底座维持 Ubuntu 24.04 LTS，不切 Arch

- **决定**：FreeTV 的 Linux VM 与后续真实硬件默认底座保持 Ubuntu 24.04 LTS（Debian 系），不改为 Arch Linux。`fcitx5-voice-input` 等仅存于 AUR 的上游插件通过源码编译或自建预编译包接入，不因单个插件更换发行版底座。
- **理由**：电视盒子优先要求长期稳定与免维护（5 年 LTS 周期、Kodi/音视频栈/systemd 行为稳定）；面向树莓派、Armbian、迷你主机、旧手机等 ARM 硬件移植时 Debian/Ubuntu 的官方镜像与驱动支持更广；Arch 的 AUR 优势可在 Ubuntu 侧用一次编译/打包补齐。
- **否决方案**：把 Arch 作为默认底座（滚动更新维护成本高、ARM 硬件支持面窄）；为每个新插件切换发行版（破坏系统一致性）。仅保留「用户在 x86 迷你主机个人折腾」时可选 Arch 的非默认路径。

---

## 2026-12-25 · 语音输入改走 Fcitx5 + 火山引擎豆包流式 ASR，不自部署本地 ASR 模型

- **决定**：不再引入 sherpa-onnx / whisper.cpp 模型权重；Linux 桌面与 Web 场景的语音输入改用 `fcitx5-voice-input` 插件 + 火山引擎豆包流式 ASR（识别结果直接上屏到当前输入框）。Web Remote 增加「语音文本直输」区，支持 Enter 手动发送与可选自动提交 `/api/command`。现有 `freetv voice --wav` / `POST /api/voice` 的 WAV command ASR 保留为离线兜底与验收链路，两条链路共用 Planner/Gateway/Policy/Audit。
- **理由**：豆包流式云端识别直接上屏，无需托管模型权重与 arm64 推理维护，体验与复杂度优于自部署；WAV command 链路继续保证离线可测与无常驻监听边界。
- **否决方案**：自部署 sherpa-onnx / whisper.cpp 模型权重（体积、下载、硬件与更新成本）；自研 KWS/常驻唤醒（误唤醒、功耗与维护成本高）；将火山 key 落盘仓库或明文 provision（违反凭据红线）。
- **边界与降级**：火山 ASR 依赖公网与用户账号额度；秘钥仅从环境变量注入，配置文件权限 0600，文档/日志只写变量名。上游 Release 目前无 Ubuntu arm64 预编译包，VM provision 安装 `fcitx5` 并写入配置骨架，插件未匹配时打印手动编译步骤并跳过（退出码 3）；`freetv doctor` 将 `fcitx5` 作为非关键项 `warn` 展示。
- **落档**：[`../docs/research/fcitx5-doubao-voice.md`](../docs/research/fcitx5-doubao-voice.md)、[`tickets/fcitx5-doubao-voice.md`](tickets/fcitx5-doubao-voice.md)、[`../docs/runbooks/linux-vm-tv.md`](../docs/runbooks/linux-vm-tv.md)。

---

## 2026-12-24 · 主路线切换为 Linux TV，先在 macOS Linux VM 验收

- **决定**：主技术路线从 Android TV 改造切换为 **Linux TV 系统**；首版使用 Lima + Ubuntu 24.04 arm64 VM，复用 Kodi 作为 TV UI/媒体中心，mpv 仅作白名单兜底。「小飞」复用既有五工具 Gateway/Policy/Audit，并提供离线中文 Planner、CLI、MCP stdio 与轻量 Web Remote。Android Demo、ADB/Intent transport、AVD 脚本和测试作为归档第二后端保留。
- **理由**：当前目标是尽快做出可用且好用的开源 AI TV 系统；Linux VM 可重复创建、直接运行成熟播放器与本地 AI 控制面，避免首版被刷机、机型驱动和自研 Launcher 阻塞。VM 能提供真实 Kodi/媒体/状态证据，而不是扩大 mock。
- **否决方案**：自研完整 TV Launcher/播放器（重复造轮子）；删除或继续同步扩张 Android 双后端（增加维护面）；首版直接适配多种真实硬件（无法先建立稳定软件基线）；把云端 LLM 作为基本功能前置（破坏离线可用）。
- **安全与运行边界**：仅五个白名单工具；R0/R1 自动，R2 本机终端 30 秒 fail-closed 确认，R3 拒绝，R4 永久禁止；宿主机端口转发只绑定 loopback，MCP 仅使用 stdio，不开放任意 shell、文件路径或未经登记的 JSON-RPC。
- **证据与替代关系**：实现、验证和遗留项见 [`tickets/linux-vm-tv.md`](tickets/linux-vm-tv.md) 与 [`../docs/runbooks/linux-vm-tv.md`](../docs/runbooks/linux-vm-tv.md)。本条取代 2026-12-21 的「A1 主线、Linux 第二后端」当前优先级；历史调研与 Android 实测结论保留，不代表继续作为主线推进。

---

## 2026-12-21 · stage0-mvp 最小实现取舍

- **决定**：阶段 0 宿主机实现采用 Python 3.11 标准库、确定性脚本 Planner、文件态 fake transport、逐行 JSON-RPC stdio MCP 和固定 ADB/Intent 模板。**理由**：完全离线、无安装依赖、足以验证五工具与风险闭环。**否决方案**：引入 Agent/Policy/MCP 框架、网络服务或常驻进程。
- **决定**：实现复核以 `docs/design/tools.md` §5 为接口源真相，统一 host fake 与 Android Demo 的返回 Schema；低音量 R1、高音量 R2，`screen.observe` R0。**理由**：初版测试发现不了自定义字段与权威契约的偏差，必须同时校验结构与策略。**否决方案**：为了保留初版代码而修改已批准设计。
- **决定**：Android 端阶段 0 采用文本通知和 `host-log` TTS 回退，未实测前不宣称发声。**理由**：符合设计允许的降级路径并避免异步状态误报。**否决方案**：以 `spoke=true` 假报未经 AVD 验证的 TTS。
- **验证边界**：22 项 host fake 自动化测试通过；本机没有 adb/Android SDK/emulator/QEMU，未下载大型镜像，APK/AVD/真机仍未验收。详见 [`tickets/stage0-mvp.md`](tickets/stage0-mvp.md) 与 [`../docs/runbooks/stage0-demo.md`](../docs/runbooks/stage0-demo.md)。

---

## 2026-12-21 · 全系统最小化复盘与最终定稿（取代同日前序评审稿）

**背景**：用户明确总原则为「最小开发、降低复杂度、聚焦重点、不自研已有能力」，要求通盘审查设计而不是只砍游戏。本小节是 2026-12-21 设计评审的最终版；同日前序评审稿中关于 `freetv-agentd`、管理员手机确认、游戏方案等表述均被本小节取代。

**保留的用户已拍板方向**：
1. **默认规划链**：本地确定性规则/脚本 → 本机/局域网 Orca → 云端（默认关闭、手动开启）；旧手机不做本地小模型，不做多层 Provider 路由器。
2. **语音与助手**：助手名「小飞」；默认按键/遥控器说话，常驻唤醒默认关闭、阶段 0 不做常驻 KWS；阶段 0 以文本/按键注入为硬门禁，宿主机 `sherpa-onnx` 固定 WAV 离线 ASR 可选。
3. **外部 MCP**：阶段 0–2 仅开放 FreeTV 内置工具，不接第三方外部 MCP server；FreeTV 自身通过 MCP server 向 Orca 暴露工具。后续确需接入时另立项做白名单与授权。
4. **媒体行为**：`media.search_play` 高置信匹配直接播放最佳结果，模糊/多候选返回候选列表并支持「第二个」式选择。

**最终收敛（砍掉 / 延后 / 保留）**：
- **砍掉（阶段 0 不做）**：`freetv-agentd` 常驻守护、Android 前台服务/开机自启/Module Supervisor、Rust 核心、多层 Provider/内存分档/独立 Policy 引擎、旧手机本地小模型、常驻 KWS、管理员手机 App/随机码/多端确认体系、重型工具目录（原几十个工具与 700 行 schema）、独立 Game Host/Game App/游戏插件/自研 Game MCP/适配层、阶段 0 的第三方外部 MCP 与插件宿主。
- **阶段 0 采用极简形态**：Android TV AVD + 宿主机 `scripted` 规则 Planner（离线硬门禁）或可选本机 `orca serve` + **宿主机薄 MCP/ADB 工具网关** + 最小 Demo TV App；不要求 AVD 内常驻进程或开机启动。真正需要脱离宿主机时（阶段 1+ 真机）再评估在 TV App 内嵌轻量网关；Linux 盒子继续以 `orca serve` 为控制面。
- **权限与确认**：R0/R1 自动；R2 阶段 0 用宿主机终端人工确认（30s 超时拒绝），不造电视/手机确认 App；R3 阶段 0–1 不注册、直接 `POLICY_BLOCKED`，阶段 2+ 按需再设计管理员/人工确认；R4 永远禁止 Agent（任意 shell/root、刷机、恢复出厂、凭据访问等）。screencap/scrcpy 仅人工调试，不注册为 shell/任意调试工具。
- **工具最小集**：阶段 0 只有 5 个工具——`app.launch`、`media.search_play`、`device.set_volume`、`ui.notify`、`screen.observe`；内部静态 manifest + MCP/OpenAI 导出命名适配（点转下划线）；其余工具仅保留「按需再加」候选表。`game.*` 从核心工具文档删除。
- **游戏最终版（此前方案全部作废）**：游戏不是当前重点，最小开发——阶段 0/1 **不开发任何游戏专用代码、不设游戏验收**；需要时直接安装 RetroArch。RetroArch 官方 master 文档已有内嵌 MCP Server（默认关闭、本机 `127.0.0.1:55357`、Bearer token，Streamable HTTP），但最新正式 release v1.22.2（2025-11-20）早于该特性，目标构建是否包含待验证；需要时由用户手动开启并用通用 MCP 客户端直接连接，**不做 FreeTV 适配层/Game App/插件壳/Game Host/自研 Game MCP**。首个真机、核心清单等旧游戏待定项全部 deferred。
- **延后（真实需求出现再单独立项）**：设备侧常驻网关/前台服务（阶段 1+ 按真机需求）、R3 确认体系（阶段 2+）、真实媒体/同步源/设置适配器（TVBox/FongMi、Jellyfin、Kodi、Obtainium 类）、Linux 第二后端、云 Provider/外部 MCP/插件 SDK/多 App 生态（阶段 3+）、云同步、镜像更新/OTA、遥测、复杂权限/审计/加密/多用户、长期记忆/向量库、手机 App/Web 远程控制。
- **保留的扩展接口**：`Planner`（`scripted`/`orca`/显式云端）、`Tool Gateway` 静态 manifest+JSON Schema+Policy/人工确认+JSONL 审计、`DeviceTransport`（阶段 0 仅 ADB/Intent 模板）、本地 `prefs.json`；接口最小但可替换，不预建框架。
- **阶段重排**：阶段 0 只验收 AVD 断网一条链路（输入→Planner→5 工具→mock 动作→TTS/日志→审计）；阶段 1 选定一台真机做按键说话/最小 TV 入口与低内存验证；阶段 2 按真实反馈逐项加工具/确认能力；阶段 3 才考虑 Linux/云/外部 MCP。

**理由**：先以最少代码验证真实闭环、复用 Orca/ADB/Intent/系统 TTS，避免为未来假设拖慢 MVP；把安全边界留在薄网关的静态规则与人工确认，成本最低且可审计。
**否决方案**：先造设备侧守护/插件平台（周期与维护成本高、无真机证据）；继续保留几十个未验证工具和游戏平台（偏离当前重点）；由 LLM 自行判断/确认高风险操作或直接暴露 shell（不可接受）。

**落档范围**：[`agent-runtime.md`](../docs/design/agent-runtime.md)、[`tools.md`](../docs/design/tools.md)、[`gaming.md`](../docs/design/gaming.md)、[`reference-systems.md`](../docs/research/reference-systems.md)、[`technical-routes.md`](../docs/research/technical-routes.md)、[`open-source-landscape.md`](../docs/research/open-source-landscape.md)、[`upstreams.md`](upstreams.md)、[`goals.md`](../docs/goals.md)、[`workflow.md`](../docs/workflow.md)、[`agent-design.md`](tickets/agent-design.md)、[`README.md`](../README.md)。
**后续约束**：后续实现若发现 Orca 接口、Android 能力或真机性能推翻前提，新增决策并说明替代关系；不恢复上述已砍/延后项，除非有明确需求与最小验证。

---

## 2026-12-21 技术路线选型：A1 主线（Android TV 改造）+ B1 第二后端（Linux）

- **决定**：用户确认采用「A1 主 + B1 次」：主线改造现成 Android 发行版（LineageOS/AOSP TV 底座 + FreeTV 桌面/AI/服务层 + 适配层），A0 不刷机 Launcher、A2 Treble GSI 作为降低门槛的形态；Linux（Nura/原 postmarketOS、Ubuntu Touch + Plasma Bigscreen/Kodi/flutter_tv，Waydroid 补 Android 应用）作为抽象层的第二后端长期预研，与 Android 共用跨 OS 设备能力接口抽象层。
- **执行节奏注记（2026-12-21 最终收敛）**：上述路线保留为长期判型；阶段 0 不验证桌面/scrcpy/真机刷机，不预建双后端接口矩阵，具体按顶部「全系统最小化复盘与最终定稿」执行。
- **理由**：Android 侧驱动/HAL、TV 应用生态与 ADB/scrcpy/fastboot/EDL 调试刷机链路最成熟；Linux 侧可控、对低配与 AI 友好，但机型移植和生态是硬瓶颈；抽象层设计让两者可统一接入。初期继续先用 Android 模拟器（AVD/QEMU）验证桌面、scrcpy、sherpa-onnx，并挑 1 台真机做刷机/部署 spike。
- **否决方案**：从零造 AOSP TV 系统（体量与维护成本过高）；纯 Linux 作为唯一主线（兼容与生态风险过大）；只做不刷机 Launcher（系统能力上限低，仅保留为 A0 低成本形态）。
- **调研产物**：`docs/research/technical-routes.md`；工单 `ledger/tickets/technical-routes.md`。

## 2026-12-21 开源复用与上游跟随策略

- **决定**：开源项目检索以 GitHub 为主（`gh search repos` / `gh api` 核验 stars、license、活跃度、archived），网页搜索补充；复用策略为核心能力优先选 Apache-2.0 / MIT / BSD 项目并直接集成，GPL/AGPL 以独立进程或外置工具集成，无 license/闭源仅参考交互不复制代码；采用适配层隔离上游 API，并建立 `ledger/upstreams.md` 台账 + 每周巡检上游 Releases/commits + 每季度重跑调研。
- **执行节奏注记（2026-12-21 最终收敛）**：许可底线保留；巡检改为按需、仅在引入具体项目时做薄隔离，不预建通用适配层，按顶部最小化复盘与最新调研文档执行。
- **理由**：降低合规与升级牵连风险，满足「持续跟随上游更新并适配」的要求。
- **否决方案**：直接耦合上游代码到业务层（许可不可控、升级成本高）；只做一次性调研不建跟踪台账（无法持续跟随）。
- **调研产物**：`docs/research/open-source-landscape.md`；工单 `ledger/tickets/open-source-landscape.md`。

## 2026-12-21 初期开发先用 QEMU 模拟器

- **决定**：初期开发阶段先用 QEMU 模拟器（虚拟 Android 设备）做开发与验证，不依赖真机；抽象层的软件实现优先面向 QEMU 落地。
- **理由**：无真机即可开发、调试与回归，降低早期验证成本；同时验证「接口 + 软件实现」的抽象设计。
- **否决方案**：初期直接采购/适配真机或只做 mock（QEMU 比纯 mock 更接近真实运行环境）。

## 2026-12-21 项目创建与立项

- **决定**：创建开源项目 `BGster/FreeTV`（public），定位为面向旧手机刷机改造的 AI 电视盒子系统。
- **必须支持的能力**：快速刷机适配、调试接口、自动同步源、远程控制、语音控制；底层抽象层预留机型扩展接口，并支持硬件实现与软件实现。
- **理由**：复用、改造、集成成熟开源项目；抽象按真实扩展点设计（决定 + 理由 + 否决方案）。
- **否决方案**：不做逐机型写死的适配；不为抽象而抽象。
- **流程**：研发流程借鉴 MXBC 语义平台迭代 Bot：立项 → 澄清 → 派发 → 核验 → 集成 → 发布；`feature → develop` 自动集成，`develop → main` / PR / tag / 部署须用户显式触发。
