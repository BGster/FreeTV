---
feature: agent-design
状态: 草案待用户评审
---

## 背景

用户要求为 FreeTV 设计常驻 AI Bot（运行在旧手机改造的 AI 电视盒子上）及 Bot 可调用的工具系统。本轮交付设计草案，供用户评审后再拆分实现；不写业务代码，不代替用户拍板。

## 范围与验收

- 产出 [`docs/design/agent-runtime.md`](../../docs/design/agent-runtime.md)：常驻 Bot 的定位边界、进程/生命周期、离线与在线混合主链路、组件架构、安全隐私、阶段 0 模拟器验证闭环与可拆任务。
- 产出 [`docs/design/tools.md`](../../docs/design/tools.md)：内部 Tool 契约、OpenAI tools/MCP 兼容取舍、分类清单、8 个关键 JSON Schema 示例、权限与确认矩阵、现有开源组件映射、阶段 0 最小工具集与验收、待拍板问题。
- 更新根 README 文档入口与 `ledger/tickets/README.md` 索引。
- 阶段 0 方案必须适配旧手机 2–8GB 内存、离线可用、低成本定位，并可直接拆分为实现任务。

## 决策或待评审要点

本轮仅为草案建议，**尚未形成全局决策**；待用户评审确认后再写入 `ledger/decisions.md`。主要建议与取舍：

- **常驻核心独立进程，语音重能力可释放**：Android 阶段 0 用 Kotlin 前台服务承载 `:agent`，sherpa-onnx 放可选 `:voice` 绑定进程，本地小模型单列 `:model`；Linux 后续以 systemd user service 承载核心。理由：保护 2–8GB 设备内存，避免机器绑定。否决方案：全塞单进程或本地常驻大模型。
- **离线优先 + 可插拔 Provider**：无网络或云 Provider 不可用时，常用控制走本地规则/确定性脚本；云端 LLM 默认关闭、带预算和超时，失败快速降级；不把云端规划当唯一路径。否决方案：默认云优先或离线只返回“无网络”。
- **带策略门禁的多步受控 Agent，不让 LLM 直连系统接口**：模型只提出工具调用，Runtime 校验 Schema、风险与权限后经 Capability 层执行；同一工具契约覆盖 Android/Linux 双后端。否决方案：提示词直出 Intent/shell、全自动 unrestricted agent。
- **内部 Tool 契约为唯一事实源，阶段 0 不接 MCP**：Provider 适配 OpenAI-compatible tools；MCP 后续按需作为外置适配，外部工具默认需管理员安装和逐项授权。否决方案：以 MCP 为内部唯一协议或阶段 0 引入常驻 MCP Server。
- **高危操作强制二次确认与隔离**：R2 二次确认并绑定参数/一次消费；R3 仅管理员通道并需调试模式；任意 shell、任意 URL/Intent、刷机、解锁、支付/密码界面自动化不注册为工具；GPL 组件外置进程/应用隔离。否决方案：仅靠模型提示约束风险。
- **阶段 0 在 AVD 上做离线可复现闭环**：真实 Android 侧 Runtime/Registry/Policy/离线路径/部分工具/桌面与无障碍 Fixture + 真实 sherpa-onnx WAV 输入输出，配 MockMediaProvider 与确定性本地 Provider；不依赖真实云、唤醒词、截图与 Linux。否决方案：第一阶段就接云 LLM、KWS、全部流媒体和真机刷机。

待用户拍板的关键问题（详见两份设计文档末尾，均给出草案默认）：

1. 默认云 LLM Provider 及是否允许来自配置/用户密钥；阶段 0 是否坚持默认云关闭。
2. 语音交互阶段 0 先做按住说话还是一开始就做常开唤醒词；首个中文模型选型。
3. 阶段 0 是否坚持不接 MCP，以及未来外部 MCP 工具的信任策略。
4. 首个真实媒体后端/应用适配对象（B 站、TVBox/FongMi、Jellyfin/Kodi 等），以确定真实 `ui_action`/播放链路范围。
5. 允许 AI 自动执行的 `ui_action` 应用范围；默认仅显式启用的 app profile，阶段 0 仅 Fixture。

## 证据与 commit

- 设计草案：`docs/design/agent-runtime.md`、`docs/design/tools.md`
- 文档入口与索引：`README.md`、`ledger/tickets/README.md`
- 检索依据（2026-12-21）：仓库既有调研 `docs/research/open-source-landscape.md`、`docs/research/technical-routes.md`、`ledger/upstreams.md`、`ledger/decisions.md`；GitHub CLI 核验的 MCP Kotlin SDK（`modelcontextprotocol/kotlin-sdk`，LICENSE 正从 MIT 过渡到 Apache-2.0，阶段 0 不使用）及 [MCP Tools 规范 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)；Android 官方前台服务/麦克风与后台限制文档（Android 14/15 行为变更，具体链接见 `docs/design/agent-runtime.md`）。
- Schema 校验：`docs/design/tools.md` 内 11 个 `json` 代码块均通过 Python `json.loads` 解析（2026-12-21）。
- commit：见本次提交 `docs(design): 设计 FreeTV 常驻 Agent 与 Tool 系统`。
