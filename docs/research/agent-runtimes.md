---
title: FreeTV Linux VM Agent Runtime 调研（Pi Agent / Orca CLI / Magpie）
状态: 已采纳并实现适配器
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
