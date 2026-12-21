# 工单：Agent 与 Tool 系统设计定稿（agent-design）

状态: 评审完成，决定已落档，可进入阶段 0 实现
日期: 2026-12-21
关联: [`../../docs/design/agent-runtime.md`](../../docs/design/agent-runtime.md)、[`../../docs/design/tools.md`](../../docs/design/tools.md)、[`../../docs/design/gaming.md`](../../docs/design/gaming.md)、[`../decisions.md`](../decisions.md)

## 背景
FreeTV 定位为旧手机改造的 AI 电视盒子与 AI 掌机/复古游戏主机，需要开机常驻的语音/遥控/远程助手，以及安全、可扩展、适配 Android 与 Linux 的工具系统。设计评审已于 2026-12-21 完成，七项决定已写入全局决策并同步到设计、研究和入口文档。

## 范围
- 常驻 Bot 的进程模型、会话状态机、Provider 链、记忆、权限、审计、降级与阶段 0 验收。
- Tool 协议、分类清单、关键 JSON Schema、确认矩阵、后端适配与阶段 0 最小集。
- 一等游戏能力：FreeTV 统一游戏库、外置 RetroArch、后续独立 GPL Game Host、首批核心与真机待定项。
- 本轮仅交付文档，不实现业务代码；全局决策见 [`../decisions.md`](../decisions.md)「Agent / 游戏系统设计评审定稿」。

## 已定决策
1. Provider 默认链为本地规则 → 本机/局域网 Orca → 云端（默认关闭、手动开启）；不在旧手机实现本地小模型，仅保留远期 Provider 槽位。
2. Android 仅运行轻量 `freetv-agentd` + 本地 Policy/工具网关；Linux/PC 内置 `orca serve`，不采用 Android 直接运行 Orca CLI 控制面。
3. 助手名为「小飞」；默认按键/遥控器说话，常驻 KWS 默认关闭、按需开启。
4. 阶段 0–2 不接第三方外部 MCP server；保留 FreeTV 向 Orca 暴露自身 MCP 工具，后续外部接入仅走只读白名单与管理员逐项授权。
5. R3 默认管理员手机端强确认，电视随机码备用通道默认关闭；R4 始终禁止。
6. `media.search_play` 高置信直接播放，模糊/多候选让用户选择；APK 安装与整机/未知包更新为 R3，常规已识别更新为 R2。
7. 阶段 0/1 使用外置 RetroArch 与 FreeTV 游戏库，不引入 ES/Pegasus；独立 GPL Game Host 放阶段 B；首批核心为 NES/SNES/GBA/世嘉 MD/PS1，PSP/N64 等真机验证后再定。

## 验收与交付
- [x] 两份 Agent/Tool 设计及游戏设计均完整，含模块边界、最小闭环、Tool Schema 与确认矩阵。
- [x] 七项决定全文一致，无旧 Provider、唤醒、外部 MCP、媒体或风险口径残留。
- [x] 全局决策、工单索引、README 与研究文档同步。
- [x] 相对 Markdown 链接可解析，JSON 代码块解析通过。
- [ ] 按阶段 0 工单拆分实现，完成 AVD/QEMU 端到端验收。

## 后续与待定项
首个游戏真机**待定**：阶段 0 固定使用 AVD/QEMU；阶段 1 前选定一台真机，记录 SoC/GPU/内存/ABI，再验证首批核心。除此之外，本轮七项设计决定已关闭；若上游接口或真机结果推翻前提，按新决策记录修订，不直接覆盖历史定稿。

## 验证与提交
- 全文检索旧 Provider 顺序、默认常驻 KWS、旧助手名、早期外部 MCP、旧确认通道、旧媒体默认行为与首批重型核心表述；保留的 PSP/N64 仅为“真机验证后再定”。
- 使用 Python 标准库校验 8 个变更文档的相对 Markdown 链接与全部 JSON 代码块；`git diff --check` 通过。
- 本轮只改文档；commit 见分支 `feature/agent-design-decisions` 的定稿提交及 develop 的 `--no-ff` 合并提交。
