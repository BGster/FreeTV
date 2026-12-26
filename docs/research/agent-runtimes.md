---
title: FreeTV Linux VM Agent Runtime 调研（Pi Agent / Orca CLI / Magpie）
状态: 已纠偏为 Magpie → Pi → Orca 三层组合栈
---

## 目标

为 FreeTV Linux VM 提供可观测、可切换、可配置的智能体后端（Agent Runtime），通过 FreeTV MCP / 工具网关真实控制电视（查频道、换台、遥控、音量、媒体搜索/播放），并在组件不可用时清晰降级到本地 `rules` 规则规划器。

## 调研结论

### Pi Agent

- 宿主机 `~/.pi/agent/bin/pi` 为 Pi 官方 POSIX 启动器，读取 `~/.pi/agent/install/current-version`（实测 `1.11.0`），真实 npm 包是 `@earendil-works/pi-coding-agent`（v1.11.0，bin `pi` → `dist/bundle/cli.js`）；任务描述中的旧名 `@mariozechner/pi-coding-agent` 在 npm 上为 v0.73.1，属于旧发布名。
- 安装方式：
  1. `curl -fsSL https://pi.dev/install.sh | sh`
  2. `npm install -g --ignore-scripts @earendil-works/pi-coding-agent`
- 依赖 Node.js >= 22.19；Ubuntu 24.04 ARM64 VM 自带 Node v18.19.1 且无 npm，因此默认不强行安装，脚本输出明确安装指引，可在具备 Node 22 时通过 `--install` 安装。
- 非交互调用：`pi --print --mode text --no-session --agent-dir <dir> <prompt>`；`--mode json` 输出 JSONL。可用 `--no-builtin-tools --no-extensions --no-skills --no-prompt-templates --no-mcp` 等参数隔离环境。
- MCP 配置：Pi 读取 `~/.pi/agent/mcp.json` 与项目 `.pi/mcp.json`（项目级需要 trust），格式 `{"mcpServers": {"freetv": {"command": "...", "args": [...], "env": {...}}}}`。FreeTV 通过 `--mcp-config <file>` 注入只读 `python -m freetv --state-dir <state> mcp --read-only` 服务，并把用户已有 `auth.json`/`models.json` 链接到隔离 agent-dir，避免污染全局配置。
- 认证：需要 Pi 登录态或 `FREETV_PI_MODEL` + `FREETV_PI_API_KEY`（或复制 `auth.json`）；未配置凭据时探针标记为 installed=true、available=false，并给出原因。

### Orca CLI

- 宿主机 Orca 桌面应用自带 `/Applications/Orca.app/Contents/Resources/bin/orca`（v1.4.322）；现有 FreeTV 规划链路并非直接调用 `orca` 二进制，而是复用 `freetv/orca_planner.py` 以 `opencode --standalone run --format json`（宿主机 opencode v2.6.7）作为 runner，通过 `opencode_mcp_config` 注入 FreeTV MCP server。
- Linux VM 中既无 Orca 桌面应用也无 opencode，因此 `probe_orca` 同时检查 `FREETV_ORCA_CLI`（默认 `orca`）和 `FREETV_ORCA_COMMAND`（默认 `opencode`，测试可用 `python` 等替换）；runner 不存在时 available=false，并提供安装/配置指引。
- 保留既有 `--planner orca` 兼容语义，同时纳入统一 `FREETV_AGENT_BACKEND=orca`。

### Magpie

- 上游为 `yetone/magpie`（GitHub ★约 5.2 万，Go 实现，主页 https://usemagpie.ai），定位是本地 AI 网关/订阅计划池：把多个已付费 AI 订阅汇入本机 OpenAI/Anthropic 兼容端点，供任意 agent（含 Pi）使用；支持 macOS/Windows/Linux、CLI/TUI/Web/Docker/Termux。
- 安装：`curl -fsSL https://usemagpie.ai/install.sh | sh`、`go install github.com/yetone/magpie@latest` 或 releases。CLI 有 `magpie serve/tui/web/daemon/doctor --json/ls/tool/agent config/gateway-key` 等。
- 本地网关默认 `http://127.0.0.1:3425/v1`（OpenAI 兼容 `/v1/chat/completions`），认证使用 `MAGPIE_GATEWAY_KEY` 等网关密钥；MCP 工具可经 `magpie tool <name>` 或 `/mcp/...` 调用。
- 限制：没有单轮 prompt CLI 子命令；必须已配置 provider 账号/密钥且 gateway 在运行。宿主机与 VM 均未安装 magpie 二进制，因此实现标准化适配器：
  - 模式 A（可执行 CLI）：`FREETV_MAGPIE_COMMAND` 指向封装脚本/CLI，FreeTV 通过 stdin 传入 prompt 并按 FreeTV planner JSON 协议解析；
  - 模式 B（网关 HTTP）：`FREETV_MAGPIE_GATEWAY`（默认 `http://127.0.0.1:3425/v1`）+ `FREETV_MAGPIE_MODEL` + `FREETV_MAGPIE_API_KEY`/`MAGPIE_GATEWAY_KEY`，调用 `/v1/chat/completions`，探针先请求 gateway 健康端点；
  - 不可用时 `freetv doctor` 与 `/api/agent/status` 显示未安装/未配置及安装说明，不硬报错，自动降级到 `rules`。

## 选型与设计决策

1. **统一抽象放在 `freetv/agent_runtime.py`**，保留 `freetv/planner.py` 的 `ScriptedPlanner` 与 `freetv/orca_planner.py` 的既有行为；`AgentRuntime` 负责后端探测、自动优先级（`orca > pi > magpie > rules`）、切换持久化（`<state-dir>/agent-config.json`）、超时/不可用降级与可观测状态（used/requested/fallback_reason/tool 摘要）。
2. **零依赖兜底**：`rules` 永远可用，任何智能体组件缺失、认证缺失、超时、返回非法协议都自动降级并在响应中暴露原因，避免电视控制不可用。
3. **配置源优先级**：显式 `POST /api/agent/backend` 持久化值 > 环境变量 `FREETV_AGENT_BACKEND` > 默认 `auto`；测试/隔离通过 `state_dir` 与 env 注入。
4. **不硬装重型依赖**：VM 默认探测 + 指引；可通过 `FREETV_INSTALL_AGENT_RUNTIMES=1` 触发脚本尝试安装 Pi（需 Node >= 22.19）与 Magpie（`--with-magpie`），失败不阻塞 provision。

## 参考

- Pi Agent 文档：https://pi.dev / npm `@earendil-works/pi-coding-agent`
- Orca：https://github.com/yetone/orca（宿主应用内置 CLI）
- Magpie：https://github.com/yetone/magpie / https://usemagpie.ai

## 架构纠偏（2026-12-26）：Magpie → Pi → Orca 三层组合栈

此前实现把 `orca / pi / magpie` 当成三选一互斥后端（`AUTO_PRIORITY = ("orca", "pi", "magpie")`），属于理解偏差。用户明确三者是**组合栈**：Magpie 汇总模型订阅并暴露本地兼容端点，Pi 作为真正的 Agent 运行时消费 Magpie 端点并挂载 FreeTV MCP 执行工具调用，Orca 作为 Agent 包装/会话编排层统一入口、信封与追踪；组合栈任一必需层不可用时显式上报原因并降级到离线确定性 `rules`。

### 组合关系

```mermaid
flowchart TB
  User[用户 / Web / CLI] --> Orca[Orca 包装层：会话入口 + 请求/响应信封 + stack_trace]
  Orca --> Pi[Pi 运行时层：models.json + mcp.json + --print --mode json]
  Pi --> Magpie[Magpie 模型网关层：本地 /v1 OpenAI 兼容端点]
  Magpie --> Subs[多个模型订阅]
  Pi --> MCP[FreeTV MCP server：5 个白名单工具]
  Orca -. 任一层未就绪/超时/协议错误 .-> Rules[rules 离线确定性规划器]
```

### 分层契约

1. **MagpieLayer（模型网关层）**：探测 `FREETV_MAGPIE_COMMAND` / `magpie` 与本地网关 `/v1/models`（或 `/health`），产出给 Pi 消费的 provider / `base_url` / `api_key_env` / `model` 配置；默认端点 `http://127.0.0.1:3425/v1` + `MAGPIE_GATEWAY_KEY`，模型由 `FREETV_MAGPIE_MODEL` 指定。
2. **PiRuntimeLayer（运行时层）**：在隔离 `agent-dir` 写入 `models.json`（自定义 OpenAI 兼容 provider 指向 Magpie）与 `mcp.json`（挂载 `python -m freetv --state-dir <state> mcp --read-only`），以 `pi --print --mode json --no-session ... --agent-dir ... --mcp-config ...` 执行，解析 JSONL 中的 planner JSON 并校验。Magpie 不可用但 Pi 有原生登录凭据（`auth.json` 或 `FREETV_PI_MODEL` + `FREETV_PI_API_KEY`）时允许直连，状态明确标记 `model_source="pi_native"` 而非 `magpie`。
3. **OrcaWrapperLayer（包装/编排层）**：封装会话入口与统一响应信封，追踪 `stack_trace`（每层状态、耗时、模型来源与降级原因）。`FREETV_ORCA_WRAPPER_MODE=auto|cli|direct`：`auto` 在 Orca CLI/runtime 可用时走 `cli`，否则使用内建轻量 wrapper（`direct`）直接驱动 Pi+Magpie；保留 `--planner orca` 与 `FREETV_ORCA_COMMAND` 兼容。
4. **兜底层 `rules`**：离线确定性规则规划器，始终可用；组合栈失败时平滑降级并在响应与状态中保留准确 `degrade_reason`（如 `PI_UNAVAILABLE` / `MAGPIE_UNAVAILABLE` / `ORCA_UNAVAILABLE` / `TIMEOUT` / `PLANNER_INVALID_RESPONSE`）。

### 配置、兼容与可观测性

- `AgentRuntime` 与 Web 控制台默认模式改为 `stack`（`FREETV_AGENT_BACKEND` / Web 切换 / `--planner stack`）；`freetv` CLI 未显式指定 planner 时保留历史默认 `scripted`，以免改变旧 CLI 行为与既有确定性 demo 测试。同时保留 `auto`、`rules`、`pi`、`orca`、`magpie` 旧枚举值，不破坏既有调用。
- `GET /api/agent/status` 返回 `architecture: "stack"`、`layers: {magpie, pi, orca}`、`effective_chain`（如 `["orca", "pi", "magpie"]` / `["orca", "pi"]` / `["rules"]`）、`degrade_reason`、`stack_trace`，并保留 `backends` / `active_backend` 向后兼容；`POST /api/agent/backend`、`/api/command` 与 CLI/Web 控制面板同步展示三层状态。
- `freetv doctor` 按组合栈报告 `magpie`（Magpie 模型网关层）、`pi`（Pi Agent 运行时层）、`orca`（Orca 包装/编排层）与 `agent_stack`（端到端组合就绪度），缺失均非关键项 `warn` 并给出安装指引。

### 降级矩阵

| 场景 | 生效链路 | 说明 / degrade_reason |
| --- | --- | --- |
| 三层全部就绪 | `orca → pi → magpie` | `model_source="magpie"` |
| Magpie 不可用但 Pi 有原生凭据 | `orca → pi` | `model_source="pi_native"`，跳过 Magpie |
| Pi 缺失或 Node < 22.19 | `rules` | `PI_UNAVAILABLE` |
| Orca CLI 缺失（`auto`） | `orca(direct) → pi → magpie` | 自动走轻量 wrapper 驱动 Pi+Magpie |
| Pi 超时 | `rules` | `TIMEOUT` |
| Pi 输出畸形/非协议 JSON | `rules` | `PLANNER_INVALID_RESPONSE` |
| 显式 `rules` / `magpie` / `pi` / `orca` | 兼容原语义 | 旧测试与旧接口不回归 |

### 安装方式（零编译优先）

`scripts/install-agent-runtimes.sh` 升级为预编译二进制优先：Magpie 按 `uname -m` 从 `yetone/magpie` Release 直接下载 `magpie-linux-arm64` / `magpie-linux-amd64` 并校验 `SHA256SUMS`（支持 `--dry-run` / `--check` / `--magpie-url`）；Node 检测 >= 22.19，不足时给出 NodeSource `setup_22.x` 或官方预编译 tarball 指引；Node 就绪后 `npm install -g @earendil-works/pi-coding-agent`；并生成仅含环境变量占位符的示例 `models.json`、`mcp.json`，不落任何真实密钥。

### 否决方案

- **维持互斥三选一 + `AUTO_PRIORITY`**：与「Magpie 供模型、Pi 跑 Agent、Orca 做包装」的真实组合关系不符，也丢失每层可观测与逐层降级信息。
- **要求三层全部安装才允许启用智能规划**：会让无 Orca 桌面二进制的 Linux VM 永远只能 `rules`；轻量 `direct` wrapper 可在无 Orca CLI 时照常驱动 Pi+Magpie。
- **强制 Magpie 而忽略 Pi 原生凭据**：用户已有 Pi 登录态时无谓增加故障点；允许 `pi_native` 并在状态标明来源。
- **源码编译 Magpie（`go install`）**：VM 无 Go 工具链且编译慢，上游已提供 arm64/amd64 预编译二进制与校验和。
- **只改文档不做单测**：本次以 Mock HTTP Magpie 网关 + Stub Pi CLI + 降级矩阵 + doctor/web/API 契约 + 安装脚本契约单测覆盖，不依赖运行中的 VM。
