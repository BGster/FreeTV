# FreeTV

FreeTV 是一个高自由度、高易用性、高兼容性的开源 **AI 电视盒子系统**：把闲置旧手机改造成电视盒子，并提供随系统常驻的 AI 助手「小飞」（语音/遥控/远程）。

- **高自由度**：开源、可定制，尽量复用、改造和集成成熟开源项目。
- **高易用性**：面向旧手机低成本改造，优先复用 Orca、ADB/Intent、系统 TTS 等现成能力。
- **高兼容性**：底层只保留真实扩展点，机型差异通过最小接口按需适配。

## 当前重点（2026-12-21 最小化收敛）

当前按「**最小开发、降低复杂度、聚焦重点、不自研已有能力**」推进：

- **阶段 0 只做一条离线最小闭环**：Android TV AVD/QEMU 上，「打开 B 站搜流浪地球」→ 输入/脚本化 Planner（或可选宿主机 `orca serve`）→ 5 个最小工具（`app.launch`、`media.search_play`、`device.set_volume`、`ui.notify`、`screen.observe`）→ mock TV/媒体动作 → TTS/日志 + JSONL 审计。
- **不先造重型框架**：阶段 0 没有 `freetv-agentd` 常驻守护/前台服务/插件宿主/多端确认 App/本地小模型/常驻唤醒；云端 LLM 默认关闭；第三方外部 MCP 阶段 0–2 不接入。
- **游戏不是当前重点**：最小开发，阶段 0/1 不开发专用代码；需要时直接安装 RetroArch（官方 MCP 如目标构建支持则由用户手动使用，不做 FreeTV 适配层/Game App/插件/自研 MCP）。
- **其余能力按真实需求延后/逐项加入**：刷机适配、调试接口、同步源、真实媒体适配、手机远程控制、Linux 第二后端等均不拖慢阶段 0 MVP。

长期能力方向（非阶段 0 必建清单）：

```mermaid
flowchart LR
    U[阶段0 最小闭环：输入 → Planner → 5 工具 → Demo TV/媒体 → 反馈/审计]
    U --> I[最小扩展接口：Planner / Tool Gateway / DeviceTransport]
    I --> A[阶段0 唯一实现：ADB + Intent]
    I -.按需.-> L[Linux/真机/其他后端]
```

## 阶段 0 快速开始

`stage0-mvp` 已实现最小离线闭环：单次按键/命令触发、脚本 Planner、严格五工具网关、host fake / ADB Intent transport、mock B 站播放、文本通知与 host-log 回退、JSONL 审计，以及 R0–R4 强制执行。

```bash
# Python 3.11+，无第三方依赖、账号或网络
scripts/verify-stage0.sh
python3 -m freetv --state-dir /tmp/freetv-stage0-demo demo --wake-key enter
```

完整运行、R2 确认、可选 stdio MCP 与 AVD 命令见 [Stage 0 运行手册](docs/runbooks/stage0-demo.md)。host fake 的 22 项自动化测试已通过；Android APK/AVD/真机尚未实测。

## 文档

- 项目目标与阶段：[`docs/goals.md`](docs/goals.md)
- 研发工作流程：[`docs/workflow.md`](docs/workflow.md)
- 豆包语音输入法安装与验证边界：[`docs/runbooks/doubao-ime.md`](docs/runbooks/doubao-ime.md)
- 最小化 Agent 运行时设计（阶段 0 AVD 闭环）：[`docs/design/agent-runtime.md`](docs/design/agent-runtime.md)
- Tool 系统设计（阶段 0 最小 5 工具 + 按需候选）：[`docs/design/tools.md`](docs/design/tools.md)
- 游戏方向说明（非重点、最小开发）：[`docs/design/gaming.md`](docs/design/gaming.md)
- 开源项目调研与上游跟随策略：[`docs/research/open-source-landscape.md`](docs/research/open-source-landscape.md)
- 技术路线调研（Android TV 改造 vs Linux + TV 应用）：[`docs/research/technical-routes.md`](docs/research/technical-routes.md)
- 参考系统调研（背景参考，不据此排期）：[`docs/research/reference-systems.md`](docs/research/reference-systems.md)
- 上游项目台账：[`ledger/upstreams.md`](ledger/upstreams.md)
- 工单与决策台账：[`ledger/`](ledger/)、[`ledger/decisions.md`](ledger/decisions.md)

## 状态

阶段 0 最小代码闭环已完成 host fake 验证（2026-12-21）：22 项离线自动化测试通过，主链路可一键运行；Android APK、AVD 与真机验证仍是明确缺口。详见 [`ledger/tickets/stage0-mvp.md`](ledger/tickets/stage0-mvp.md) 和 [运行手册](docs/runbooks/stage0-demo.md)。全系统最小化设计见 [`ledger/decisions.md`](ledger/decisions.md) 与 [`ledger/tickets/agent-design.md`](ledger/tickets/agent-design.md)；游戏、更多工具、R3 确认、真机常驻、Linux/云/外部 MCP 仍由真实验收需求触发后再立项。
