---
feature: linux-agent-runtimes
状态: 完成
---

## 背景

FreeTV Linux VM 已支持本地/远程工具控制、IPTV、Jellyfin、语音与 Web 控制台，但智能体规划只有 `scripted` 与宿主机 `orca`（opencode runner）两条链路，缺少 Pi Agent、Magpie 以及统一的可观测/可切换后端抽象。需要把 Pi Agent、Orca CLI 与 Magpie 集成为 Linux VM 中可探测、可切换、可配置的 Agent Runtime，并保证组件不可用时清晰降级。

## 范围与验收

- 调研 Pi Agent（`@earendil-works/pi-coding-agent`）、Orca CLI 与 Magpie（`yetone/magpie`），结论写入 `docs/research/agent-runtimes.md`。
- 新增 `freetv/agent_runtime.py` 与探测辅助 `freetv/agent_runtime_probe.py`：
  - 后端 `rules` / `orca` / `pi` / `magpie` / `auto`，自动优先级 `orca > pi > magpie > rules`；
  - `FREETV_AGENT_BACKEND` 环境变量与 Web 控制台切换，持久化到 `<state-dir>/agent-config.json`；
  - 超时/不可用/非法响应自动降级到 `rules`，结果中保留 requested/used/fallback_reason 与工具调用摘要。
- Web API：`GET /api/agent/status`（各后端安装状态/路径/版本、当前激活后端、MCP 工具数与安装指引）与 `POST /api/agent/backend`。
- Web 控制台（`freetv/web.html`）：AI 助手区域后端状态胶囊、下拉切换（Auto/Orca/Pi Agent/Magpie/Rules）与本次指令命中的后端/工具摘要。
- `freetv/doctor.py` 增加 `orca`、`pi`、`magpie`、`mcp_server` 探测项，不可用为 warn 不硬报错。
- `scripts/install-agent-runtimes.sh` 支持探测与可选安装，并接入 `linux-vm/provision.sh` 与 `/etc/freetv/freetv.env`（`FREETV_AGENT_BACKEND=auto`）。
- 单测 `tests/test_agent_runtime.py` 覆盖探测、自动选择、切换持久化、超时/不可用降级、Magpie/ Pi / Orca fake 往返与 Web API；宿主全套单测、compileall、`bash -n`、`git diff --check` 通过；Lima VM `freetv-linux` 部署与 `./scripts/linux-vm-acceptance.sh` 全绿。

## 决策（决定 + 理由 + 否决方案）

1. **保留既有 `ScriptedPlanner` 与 `OrcaPlanner`，在其上包一层 `AgentRuntime`**：不破坏已验收的 `--planner scripted|orca` 行为与 `tests/test_web_library.py` 默认 `planner=scripted` 断言。否决直接重写 planner 接口（回归风险大）。
2. **Pi 采用 `pi --print --mode text --agent-dir <isolated> --mcp-config <state>`**：隔离全局扩展/技能并用 FreeTV 只读 MCP 注入工具；复用宿主 `auth.json`/`models.json` 只读链接。否决依赖项目 `.pi/mcp.json` trust 的项目级配置（VM 服务用户不可交互 trust）。
3. **Magpie 采用“可执行 CLI 或 OpenAI 兼容网关”双模式适配器**：上游无单轮 prompt CLI 且需要账户/网关；网关模式直接 POST `/v1/chat/completions` 并校验 FreeTV planner JSON 协议。否决强行把 Magpie 作为硬依赖安装（Ubuntu 24.04 ARM64 headless VM 无保证，且无凭据时本不可用）。
4. **VM 默认只探测不自动安装 Pi/Magpie**：VM 自带 Node v18.19.1 无 npm，不满足 Pi 的 Node >= 22.19；provision 通过 `FREETV_INSTALL_AGENT_RUNTIMES=1` 可选安装，失败仅告警并由 `rules` 兜底。否决 provision 中无条件下载 Node/npm 导致慢且脆。

## 证据与 commit

- 调研：`docs/research/agent-runtimes.md`
- 代码：`freetv/agent_runtime.py`、`freetv/agent_runtime_probe.py`、`freetv/cli.py`、`freetv/doctor.py`、`freetv/web.py`、`freetv/web.html`、`freetv/errors.py`、`scripts/install-agent-runtimes.sh`、`linux-vm/provision.sh`
- 测试：`tests/test_agent_runtime.py`、`tests/test_doctor.py`
- 文档：`docs/runbooks/linux-vm-tv.md`
- 验收证据：
  - host：`python3 -m unittest discover -s tests` → 148 tests OK；`python3 -m compileall -q freetv tests`、`bash -n scripts/install-agent-runtimes.sh linux-vm/provision.sh scripts/linux-vm-acceptance.sh`、`git diff --check` 全绿。
  - VM `freetv doctor --json`：`ok=true`，`orca=warn`、`pi=warn`、`magpie=warn`、`mcp_server=ok`（5 工具），其余既有检查与 fcitx5 通过/告警不变。
  - VM Web：`GET /api/agent/status` 返回 configured=auto / active=rules / backends 4 项 + mcp_tool_count=5；`POST /api/agent/backend` 切换 `rules` 与 `auto` 均成功并持久化到 `/var/lib/freetv/state/agent-config.json`。
  - VM 自然语言控电视（auto → rules 自动降级，`fallback_reason=NO_AGENT_RUNTIME`）：“音量调到 30” → `device.set_volume` + “音量已调到 30%”；“换到 CCTV” → `media.search_play(selection_index=1)` 播放 `CCTV+ 2 (600p) [Not 24/7]` + “已在 Kodi 播放CCTV+ 2 (600p) [Not 24/7]”。
  - VM `./scripts/linux-vm-acceptance.sh`：退出 0，全部断言通过（gateway 验收、doctor、agent API、语音/遥控/播放）。
  - 备注：VM 内 Orca/Pi/Magpie 均未安装，按设计告警降级；Pi 需 Node >= 22.19（VM 当前 Node 18.19.1）与凭据，Magpie 需本地网关与模型配置。
