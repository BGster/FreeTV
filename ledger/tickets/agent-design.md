---
feature: agent-design
状态: 草案待用户评审
---

## 背景

用户要求为 FreeTV 设计常驻 AI Bot（运行在旧手机改造的 AI 电视盒子上）及 Bot 可调用的 Tool 系统；后续补充要求：优先评估/复用 Orca Runtime、优先兼容 MCP 工具生态、模块按需主动启停省内存、游戏系统作为一等能力，并参考 EmuELEC 等开源系统形成可落地方案。本轮交付设计草案供评审，不写业务实现代码，不代替用户拍板。

## 范围与验收

- [`docs/design/agent-runtime.md`](../../docs/design/agent-runtime.md)：常驻 Bot 定位边界、Android/Linux 双后端进程与生命周期、Orca Runtime 复用/替代评估、离线规则→本地小模型→局域网 Orca→云 Provider 快路径、主链路与状态机、组件架构、模块按需启停、安全隐私、阶段 0 AVD 闭环与验收。
- [`docs/design/tools.md`](../../docs/design/tools.md)：内部 Tool 契约与 MCP/OpenAI tools 兼容取舍、分类清单（设备/应用/媒体/设置/同步源/调试/刷机/感知/交互/记忆/游戏）、8 个关键 Tool 完整 JSON Schema、权限确认矩阵、开源组件映射、阶段 0 最小 7 工具与验收。
- [`docs/research/reference-systems.md`](../../docs/research/reference-systems.md)：GitHub 优先核验 EmuELEC、Batocera.linux、CoreELEC、LibreELEC、Lakka、Recalbox、RetroPie 及补充系统的定位、设备、构建升级、自启、License、活跃度与 FreeTV 复用边界。
- [`docs/design/gaming.md`](../../docs/design/gaming.md)：游戏一等能力架构，Android/Linux 双后端，RetroArch/libretro 与前端选型，Game Host 和桌面/媒体/Bot 协作，手柄、ROM/存档、资源分档、镜像更新、合规及阶段 0–5 工单。
- 更新根 README 文档入口与 `ledger/tickets/README.md` 索引；修正设计引用中的上游仓库名。
- 阶段 0 方案适配旧手机 2–8GB 内存、离线可用与低成本定位，可直接拆任务实现。

## 决策或待评审要点

本轮仅为草案建议，**尚未形成全局决策**；待用户评审确认后再写入 `ledger/decisions.md`。主要建议与取舍：

- **控制面优先复用 Orca，执行边界留在设备**：Linux/PC 盒子可用 `orca serve` 无头常驻作为规划/会话/MCP 控制面；Android 旧手机跑轻量 `freetv-agentd` + 本地 Policy/工具网关，可连回同局域网 Orca，并保留规则/本地小模型/云 Provider 替代。理由：复用已有会话、MCP、自动化、移动配对能力，又不把 2GB 旧手机硬塞 Electron/Node。否决方案：从零造完整控制面，或把设备写权限交给远端规划器。
- **内部 Registry 为唯一事实源，MCP 为兼容基线**：工具以内部契约（风险/权限/确认/超时/幂等/审计）注册，自动生成 MCP `tools/list/call` 描述与 OpenAI tools 导出；Policy 不采信工具自报风险；外部 MCP 默认隔离、只读、逐项授权。否决方案：纯 MCP 无策略层，或纯私有协议失去生态。
- **风险分级 + 参数升级 + 管理员强确认**：R0 只读/R1 自动/R2 确认/R3 管理员强确认/R4 禁止；音量 ≥80、网络代理/DNS、`apply_updates` 等按参数升级；任意 shell、root、刷机、恢复出厂、读密码对 Agent 禁止。否决方案：仅靠模型提示词约束。
- **常驻核心 + 模块按需启停**：核心守护常驻；ASR/TTS/视觉/本地小模型/游戏辅助/媒体同步由 Module Supervisor 按内存、模式、使用频率与空闲时间加载/卸载；低内存自动降级到规则快路径。否决方案：所有模型与游戏模块随开机常驻。
- **交互与感知统一入口**：KWS/ASR、遥控器、手机 App/Web、截屏/UI 树统一进 Input Gateway；TTS、桌面卡片、系统通知与设备动作统一反馈；会话状态机支持中断、取消、多轮澄清、超时。
- **游戏系统是一等能力，运行组件仍按需启停**：FreeTV 桌面提供统一游戏库，独立 Game Host/RetroArch 承载模拟器会话；`GameHostAdapter` 只保留 Mock 与 RetroArch 两个初期目标。电视、媒体、游戏共享导航、账号、数据和 Bot 策略，退出游戏回到原上下文。否决方案：把游戏做成可删去的附属 profile，或将 GPL 前端/模拟器并入 Agent 核心。
- **参考系统只复用设备树与发布经验，不整体照搬**：EmuELEC/Batocera 的 Buildroot 设备层、Kodi→EmulationStation 自启链和只读镜像+A/B/回滚最值得借鉴；Recalbox 原创代码受 non-commercial/ND 限制，不进入 FreeTV；RetroPie 不生成现成设备镜像。详见参考系统逐项结论。
- **游戏阶段 0 不依赖真实 ROM**：在 AVD/QEMU 用 Unlicense 的 `libretro-2048` 或 Mock Host 跑通库扫描/列表、启动、手柄、暂停保存、异常恢复、退出回桌面、五个游戏 Tool 与审计；随后再扩 Android 真机、PSP/N64 核心与 Linux 直出镜像。
- **阶段 0 在 AVD 跑最小闭环**：固定命令「打开 B 站搜〈某电影〉」经文本/离线软件 ASR → Orca（或脚本化 Planner）→ MCP 工具调用 → 设备 Gateway 策略校验 → mock App/模拟器动作 → TTS 回执 + 审计；不依赖真机、真实账号、root、唤醒词与真实云 LLM。

待用户拍板的关键问题（详见两份设计文档末尾）：

1. 默认规划 Provider：局域网/本机 Orca 优先、云 LLM 手动开启，还是默认云直连或纯离线本地小模型？
2. Orca 边界：是否接受 Linux 盒子内置 Orca 控制面、Android 旧手机轻量守护进程按需连回，还是要求旧手机离线独立完成多步对话？
3. 语音唤醒：默认常驻 `sherpa-onnx` KWS，还是默认按键/遥控器唤醒、语音开关按需启用？
4. 外部 MCP 接入时间表与权限上限；是否阶段 0 仅内置工具？
5. 高危确认默认通道：手机端管理员，还是接受 TV 随机码 + 遥控器确认？
6. `media.search_play` 默认自动播放还是先出候选；`app.install`/`apply_updates` 风险定级。
7. 游戏首个真机与核心范围；阶段 0 先外置 RetroArch 还是直接构建独立 GPL Game Host；Linux 是否同时维护 ES/Pegasus 适配（草案建议阶段 0–2 仅 FreeTV 游戏库）。

## 证据与 commit

- 设计草案：`docs/design/agent-runtime.md`（372 行）、`docs/design/tools.md`（700 行）、`docs/design/gaming.md`（358 行）；参考系统对比：`docs/research/reference-systems.md`（103 行）。
- 文档入口与索引：`README.md` 新增参考系统/游戏设计入口与核心能力；`ledger/tickets/README.md` 已含 `agent-design` 有效入口，本次继续复用该工单。
- 上游台账：`ledger/upstreams.md` 新增 9 个游戏/参考系统候选；Recalbox 标记为不集成原创代码。
- 调研依据（2026-12-21）：仓库既有目标、流程、技术路线与决策台账；GitHub API 核验 stars/License/最近推送/Release，EmuELEC `packages/sx05re`、Batocera `Config.in` 与升级脚本、Lakka/RetroPie 构建文档逐项复核；Recalbox 最近推送日期用 GitLab Tags API 复核。所有来源链接见参考系统文档。
- 校验：`docs/design/tools.md` 10 个 JSON 代码块通过 `json.loads`；本批文档本地相对链接全部存在；`git diff --check` 通过。
- commit：见本次分支提交 `docs(design): 增加游戏系统与参考系统设计草案`。
