# 工单：Agent / Tool 最小化设计与全系统收敛（agent-design）

状态: 设计收敛完成（最小化最终版），待阶段 0 实现
日期: 2026-12-21
关联: [`../../docs/design/agent-runtime.md`](../../docs/design/agent-runtime.md)、[`../../docs/design/tools.md`](../../docs/design/tools.md)、[`../../docs/design/gaming.md`](../../docs/design/gaming.md)、[`../decisions.md`](../decisions.md)

## 背景
FreeTV 需要长期在旧手机改造电视盒子上提供常驻助手「小飞」与安全可扩展的工具能力。2026-12-21 用户明确总原则「最小开发、降低复杂度、聚焦重点、不自研已有能力」，并对游戏给出最终降级要求。本轮据此撤销前序重型设计，将系统统一收敛为「阶段 0 AVD 离线最小 MVP + 最小可扩展接口按需演进」，同时记录全系统最小化复盘结论。

## 范围
- 仅文档交付：重写/收敛 Agent 运行时、Tool 系统与游戏方向说明，同步 README、goals、workflow、参考调研（reference-systems/technical-routes/open-source-landscape）、上游台账、决策台账、本工单及工单索引。
- **阶段 0 只做**：Android TV AVD/QEMU 上一条断网最小闭环——输入/脚本 Planner（可选宿主机 `orca serve` + MCP）→ 宿主机薄 MCP/ADB 工具网关 → 5 个最小工具 → mock Demo TV/媒体动作 → TTS/日志 + JSONL 审计。
- **阶段 0 明确不做**：`freetv-agentd`/设备侧前台服务/开机自启/Module Supervisor/本地小模型/常驻 KWS/独立 Policy 引擎/多端确认 App/第三方外部 MCP/插件宿主/完整游戏功能/真实媒体与同步源适配/Linux 后端。
- 不实现业务代码；后续阶段 0 实现单独立项。

## 最终决策（均已落 [`../decisions.md`](../decisions.md)）
1. **规划链**：脚本/本地确定性规则（离线硬门禁）→ 本机/局域网 Orca → 云端（默认关闭、手动开启）；旧手机不做本地小模型。
2. **阶段 0 运行形态**：不造 `freetv-agentd`；宿主机按需运行脚本 Planner/可选 Orca 与薄 MCP/ADB 网关，AVD 只跑最小 Demo TV/mock 媒体 App；真机阶段再按需评估 TV App 内嵌轻量网关。
3. **语音与助手**：名「小飞」；默认按键/遥控器输入，常驻 KWS 默认关闭；阶段 0 文本/按键注入为硬门禁，宿主机 `sherpa-onnx` 固定 WAV 离线 ASR 可选。
4. **工具最小集**：仅 `app.launch`、`media.search_play`、`device.set_volume`、`ui.notify`、`screen.observe` 5 个工具；内部静态 manifest + MCP/OpenAI 导出名适配（`.`→`_`）；其余仅保留按需候选表。
5. **MCP 边界**：阶段 0–2 不接第三方外部 MCP server；FreeTV 通过 MCP server 向 Orca 暴露自身工具；外部 MCP 阶段 3+ 有需求再立项。
6. **权限确认**：R0/R1 自动；R2 阶段 0 由宿主机终端人工确认（30s 超时拒绝）；R3 阶段 0–1 不注册/直接拒绝，阶段 2+ 再设计确认体系（不先造手机 App/随机码）；R4 永远禁止（任意 shell/root/刷机/凭据等）。
7. **媒体行为**：高置信匹配直接播放，多候选返回列表并支持「第二个」式二轮选择。
8. **游戏最终版（非重点，最小开发）**：阶段 0/1 不开发任何游戏专用代码、不设游戏验收；需要时直接安装 RetroArch；官方 master 有内嵌 MCP Server（默认关闭、本机 55357 + Bearer token，正式 v1.22.2 未包含、目标构建待验证）时由用户手动直接用，**不做适配层/Game App/插件壳/Game Host/自研 Game MCP**；此前游戏方案全部作废，旧游戏待定项 deferred。
9. **延后项**：设备侧常驻网关/前台服务（阶段 1+ 按真机）、R3 确认（阶段 2+）、真实媒体/同步源/设置适配、Linux 后端、云 Provider/外部 MCP/插件 SDK/多 App、云同步/镜像 OTA/遥测/复杂权限审计加密/多用户、长期记忆/向量库、手机 App/Web 远程控制。

## 验收与交付
- [x] `agent-runtime.md` 收敛为阶段 0 AVD 离线最小闭环设计（含架构图、链路时序图、5 工具、R 分级、7 项可复跑验收）。
- [x] `tools.md` 从 700+ 行压到最小契约 + 5 个完整 JSON Schema + 按需候选表；确认协议、错误码、MCP 映射明确。
- [x] `gaming.md` 重写为非重点短说明；游戏工具/前端/Host/适配层全部移除或 deferred。
- [x] `decisions.md` 记录游戏最终版与全系统最小化复盘（砍/延后/保留 + 理由 + 否决）。
- [x] README/goals/workflow/reference-systems/tickets 同步；参考系统调研标注为背景参考，不据此排期。
- [x] 相对 Markdown 链接可解析、全部 JSON 代码块（6 个）可解析、全文旧重型设计残留检查通过。
- [ ] 后续按阶段 0 工单拆分，完成 AVD 断网端到端实现与验收（本轮不写代码）。

## 验证与提交
- 本轮只改文档；不读取真实数据文件、不安装依赖、不触碰 main/不建 PR/tag/部署。
- 分支 `feature/agent-design-minimal`（基于 `origin/develop`），提交后 rebase 对齐、`--no-ff` 合入 `develop` 并 push `origin develop`；提交与合并哈希见 `git log`。
