# FreeTV

FreeTV 是一个高自由度、高易用性、高兼容性的开源 **AI 电视盒子与复古游戏系统**：把闲置旧手机改造成电视盒子、掌机或客厅游戏主机。

- **高自由度**：开源、可定制，尽量复用、改造和集成成熟开源项目。
- **高易用性**：刷机适配、调试、片源同步、遥控、语音开箱即用。
- **高兼容性**：底层抽象隔离机型差异，新机型通过扩展接口接入。

## 核心能力

| 能力 | 说明 |
| --- | --- |
| 快速刷机适配 | 降低新机型刷机与适配成本：设备识别、刷写初始化、适配流程模板化 |
| 调试接口 | 统一日志、shell、无线调试、录屏、性能采集等调试入口 |
| 自动同步源 | 自动同步片源、应用、系统组件与配置源 |
| 远程控制 | 多端遥控：按键、触控、文本输入、应用控制 |
| 语音控制 | 语音采集、识别与自然语言指令执行 |
| 底层抽象层 | 稳定的机型扩展接口，同时支持硬件实现与软件实现 |
| 游戏系统 | 统一游戏库、RetroArch/libretro 模拟、手柄与存档管理；作为一等能力与电视、Bot 协同 |

```mermaid
flowchart TD
    U[上层能力：刷机适配 / 调试接口 / 自动同步源 / 远程控制 / 语音控制 / 游戏系统]
    U --> A[底层抽象接口层：机型扩展点]
    A --> H[硬件实现]
    A --> S[软件实现]
```

- 项目目标与范围：[`docs/goals.md`](docs/goals.md)
- 研发工作流程：[`docs/workflow.md`](docs/workflow.md)
- 开源项目调研与上游跟随策略：[`docs/research/open-source-landscape.md`](docs/research/open-source-landscape.md)
- 技术路线调研（Android TV 改造 vs Linux + TV 应用）：[`docs/research/technical-routes.md`](docs/research/technical-routes.md)
- 参考系统调研（EmuELEC、Batocera、CoreELEC、LibreELEC 等）：[`docs/research/reference-systems.md`](docs/research/reference-systems.md)
- 常驻 AI Bot 设计（评审定稿，助手「小飞」）：[`docs/design/agent-runtime.md`](docs/design/agent-runtime.md)
- Tool 系统设计（评审定稿）：[`docs/design/tools.md`](docs/design/tools.md)
- 游戏系统设计（评审定稿）：[`docs/design/gaming.md`](docs/design/gaming.md)
- 上游项目台账：[`ledger/upstreams.md`](ledger/upstreams.md)
- 工单与决策台账：[`ledger/`](ledger/)

## 状态

项目处于立项与阶段 0 实施准备阶段（2026-12-21 创建）。常驻 AI Bot、Tool 系统与一等游戏能力设计评审已完成，七项决定已写入 [`ledger/decisions.md`](ledger/decisions.md)，可进入阶段 0 AVD/QEMU 最小闭环实现；首个游戏真机仍待阶段 1 前选定。
