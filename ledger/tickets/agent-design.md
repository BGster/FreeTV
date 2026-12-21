---
feature: agent-design
状态: 草案待用户评审
---

## 背景

用户要求为 FreeTV 设计常驻 AI Bot（运行在旧手机改造的 AI 电视盒子上）及 Bot 可调用的 Tool 系统；后续补充要求：优先评估/复用 Orca Runtime、优先兼容 MCP 工具生态、模块按需主动启停省内存、覆盖复古游戏系统与游戏控制。本轮交付设计草案供评审，不写业务实现代码，不代替用户拍板。

## 范围与验收

- [`docs/design/agent-runtime.md`](../../docs/design/agent-runtime.md)：常驻 Bot 定位边界、Android/Linux 双后端进程与生命周期、Orca Runtime 复用/替代评估、离线规则→本地小模型→局域网 Orca→云 Provider 快路径、主链路与状态机、组件架构、模块按需启停、安全隐私、阶段 0 AVD 闭环与验收。
- [`docs/design/tools.md`](../../docs/design/tools.md)：内部 Tool 契约与 MCP/OpenAI tools 兼容取舍、分类清单（设备/应用/媒体/设置/同步源/调试/刷机/感知/交互/记忆/游戏）、8 个关键 Tool 完整 JSON Schema、权限确认矩阵、开源组件映射、阶段 0 最小 7 工具与验收。
- 更新根 README 文档入口与 `ledger/tickets/README.md` 索引；修正设计引用中的上游仓库名。
- 阶段 0 方案适配旧手机 2–8GB 内存、离线可用与低成本定位，可直接拆任务实现。

## 决策或待评审要点

本轮仅为草案建议，**尚未形成全局决策**；待用户评审确认后再写入 `ledger/decisions.md`。主要建议与取舍：

- **控制面优先复用 Orca，执行边界留在设备**：Linux/PC 盒子可用 `orca serve` 无头常驻作为规划/会话/MCP 控制面；Android 旧手机跑轻量 `freetv-agentd` + 本地 Policy/工具网关，可连回同局域网 Orca，并保留规则/本地小模型/云 Provider 替代。理由：复用已有会话、MCP、自动化、移动配对能力，又不把 2GB 旧手机硬塞 Electron/Node。否决方案：从零造完整控制面，或把设备写权限交给远端规划器。
- **内部 Registry 为唯一事实源，MCP 为兼容基线**：工具以内部契约（风险/权限/确认/超时/幂等/审计）注册，自动生成 MCP `tools/list/call` 描述与 OpenAI tools 导出；Policy 不采信工具自报风险；外部 MCP 默认隔离、只读、逐项授权。否决方案：纯 MCP 无策略层，或纯私有协议失去生态。
- **风险分级 + 参数升级 + 管理员强确认**：R0 只读/R1 自动/R2 确认/R3 管理员强确认/R4 禁止；音量 ≥80、网络代理/DNS、`apply_updates` 等按参数升级；任意 shell、root、刷机、恢复出厂、读密码对 Agent 禁止。否决方案：仅靠模型提示词约束。
- **常驻核心 + 模块按需启停**：核心守护常驻；ASR/TTS/视觉/本地小模型/游戏辅助/媒体同步由 Module Supervisor 按内存、模式、使用频率与空闲时间加载/卸载；低内存自动降级到规则快路径。否决方案：所有模型与游戏模块随开机常驻。
- **交互与感知统一入口**：KWS/ASR、遥控器、手机 App/Web、截屏/UI 树统一进 Input Gateway；TTS、桌面卡片、系统通知与设备动作统一反馈；会话状态机支持中断、取消、多轮澄清、超时。
- **游戏系统作为可选 profile/模块**：复古游戏前端/模拟器/手柄服务按需启用，游戏 tool 走同一 Policy；GPL/非 OSI 组件进程级外置。否决方案：把游戏前端或 GPL 代码并入 Agent 核心。
- **阶段 0 在 AVD 跑最小闭环**：固定命令「打开 B 站搜〈某电影〉」经文本/离线软件 ASR → Orca（或脚本化 Planner）→ MCP 工具调用 → 设备 Gateway 策略校验 → mock App/模拟器动作 → TTS 回执 + 审计；不依赖真机、真实账号、root、唤醒词与真实云 LLM。

待用户拍板的关键问题（详见两份设计文档末尾）：

1. 默认规划 Provider：局域网/本机 Orca 优先、云 LLM 手动开启，还是默认云直连或纯离线本地小模型？
2. Orca 边界：是否接受 Linux 盒子内置 Orca 控制面、Android 旧手机轻量守护进程按需连回，还是要求旧手机离线独立完成多步对话？
3. 语音唤醒：默认常驻 `sherpa-onnx` KWS，还是默认按键/遥控器唤醒、语音开关按需启用？
4. 外部 MCP 接入时间表与权限上限；是否阶段 0 仅内置工具？
5. 高危确认默认通道：手机端管理员，还是接受 TV 随机码 + 遥控器确认？
6. `media.search_play` 默认自动播放还是先出候选；`app.install`/`apply_updates` 风险定级；游戏模式是否阶段 2 优先进入？

## 证据与 commit

- 设计草案：`docs/design/agent-runtime.md`（372 行）、`docs/design/tools.md`（696 行）。
- 文档入口与索引：`README.md`、`ledger/tickets/README.md`（此前已含设计入口，本次保持有效）；`ledger/upstreams.md` 修正 LtvLauncher 仓库归属。
- 调研依据（2026-12-21）：仓库既有 `docs/goals.md`、`docs/workflow.md`、`docs/research/open-source-landscape.md`、`docs/research/technical-routes.md`、`ledger/decisions.md`、`ledger/upstreams.md`；本机 Orca CLI `orca serve --help`、`orca skills get orca-cli --reference references/bots.md`；GitHub API 核验上游（MCP 规范、sherpa-onnx、Home Assistant、Wyoming、OpenVoiceOS、EmuELEC/Batocera/Lakka/RetroArch、LineageOS-TV-x86 等，链接见设计文档）。
- Schema 校验：`docs/design/tools.md` 中 10 个 `json` 代码块（调用信封 2 个 + 8 个完整 Tool 声明）通过 Python `json.loads` 解析（2026-12-21）。
- commit：见本次分支提交 `docs(design): 更新常驻 Agent 与 Tool 系统设计草案`。
