---
feature: agent-stack-magpie-pi-orca
状态: 完成
---

## 背景

此前 `freetv/agent_runtime.py` 将 `orca / pi / magpie` 实现为三选一互斥后端（`AUTO_PRIORITY = ("orca", "pi", "magpie")`），与用户明确的真实关系不符：Magpie 是底层模型订阅聚合网关、Pi 是中层 Agent 运行时、Orca 是上层包装/会话编排层，三者组合成栈；只有当组合栈必需层不可用时才降级到离线确定性 `rules`。本次 P0-A 负责架构纠偏、逐层可观测与降级、预编译安装路径与离线单测全覆盖。

## 范围与验收

- 重构 `freetv/agent_runtime.py` 与 `freetv/agent_runtime_probe.py`：新增 `MagpieLayer`、`PiRuntimeLayer`、`OrcaWrapperLayer`，`AgentRuntime`/Web 默认模式 `stack`（CLI 未显式指定时保留历史默认 `scripted`），保留 `auto / rules / pi / orca / magpie` 旧枚举；`GET /api/agent/status` 输出 `architecture: "stack"`、`layers: {magpie, pi, orca}`、`effective_chain`、`degrade_reason`、`stack_trace`，保留 `backends` / `active_backend`；Pi 消费隔离 `agent-dir` 的 `models.json` + `mcp.json`，Magpie 不可用但 Pi 有原生凭据时标记 `model_source="pi_native"`；Orca 包装层支持 `FREETV_ORCA_WRAPPER_MODE=auto|cli|direct` 与 `FREETV_ORCA_COMMAND` 兼容。
- 更新 `freetv/doctor.py`、`freetv/web.py`、`freetv/web.html`、`freetv/static/console.js`、`freetv/cli.py`、`freetv/session.py`：doctor 按组合栈报告 `magpie`（Magpie 模型网关层）、`pi`（Pi Agent 运行时层）、`orca`（Orca 包装/编排层）、`agent_stack`（端到端组合就绪度）；Web 控制台展示三层状态、生效链路与降级原因并保留切换控件。
- 升级 `scripts/install-agent-runtimes.sh`：Magpie 从 `yetone/magpie` Release 下载预编译 `magpie-linux-arm64` / `magpie-linux-amd64` 并校验 `SHA256SUMS`（`--dry-run` / `--check` / `--magpie-url`）；Node >= 22.19 检测与 NodeSource `setup_22.x` / 官方预编译 tarball 指引；`npm install -g @earendil-works/pi-coding-agent`；生成仅含环境变量占位符的示例 `models.json` + `mcp.json`。
- 单测覆盖：Mock HTTP Magpie 网关（`/v1/models` + `/v1/chat/completions`）+ Stub Pi CLI + Orca 包装层端到端；各层单独故障/降级矩阵（Magpie 挂但 Pi 原生凭据、Pi 缺失、Orca CLI 缺失走 direct wrapper、超时、畸形输出）；`doctor`、Web API（`/api/agent/status`、`/api/agent/backend`、`/api/command`）与安装脚本 `--check/--dry-run` 契约。
- 验收命令全绿：`python3 -m unittest discover -s tests`、`python3 -m compileall -q freetv tests`、`node --check freetv/static/console.js`、`bash -n scripts/install-agent-runtimes.sh`、`git diff --check`。
- 边界：仅在本 worktree 的 feature 分支提交；不 push、不建 PR、不合并 develop/master、不启动/改动 Lima VM。

## 决策（决定 + 理由 + 否决方案）

- **决定**：将 Agent 架构改为 `Magpie → Pi → Orca` 三层组合栈，默认模式 `stack`，保留旧模式兼容；任一层故障显式上报 `degrade_reason` 并降级 `rules`。**理由**：符合三者真实职责分工与逐层可观测，Linux VM 无 Orca CLI 时可由 `direct` 轻量 wrapper 继续驱动 Pi+Magpie，Pi 已有原生凭据时无需强依赖 Magpie。**否决方案**：维持互斥三选一与 `AUTO_PRIORITY`；要求三层全部就绪才允许智能规划；忽略 Pi 原生凭据；用 `go install` 源码编译 Magpie。
- **决定**：安装优先使用上游预编译二进制并与 `SHA256SUMS` 校验；示例 Pi 配置只写 `${MAGPIE_GATEWAY_KEY}` 等环境变量占位符。**理由**：VM 无 Go 工具链，预编译最快且可校验；遵循凭据安全红线不落真实密钥。**否决方案**：VM 内编译 Go 源码；把网关密钥写入示例配置或工单。
- **决定**：单测使用本地 Mock HTTP Magpie 网关与 Stub Pi CLI 覆盖端到端与降级矩阵，不依赖运行中的 VM 或真实模型订阅。**理由**：离线可重复、不引入密钥和网络不确定性；真实 VM 联调在合入 develop 后统一进行。**否决方案**：只做探针单测或依赖外部服务的手工验收。

## 证据与 commit

- 架构纠偏文档：[`../../docs/research/agent-runtimes.md`](../../docs/research/agent-runtimes.md)、决策台账 [`../decisions.md`](../decisions.md)。
- 主要文件：`freetv/agent_runtime.py`、`freetv/agent_stack.py`、`freetv/agent_runtime_probe.py`、`freetv/doctor.py`、`freetv/web.py`、`freetv/web.html`、`freetv/static/console.js`、`freetv/cli.py`、`freetv/session.py`、`scripts/install-agent-runtimes.sh`、`tests/test_agent_runtime.py`、`tests/test_agent_stack.py`、`tests/test_agent_stack_install.py`、`tests/test_doctor.py`。
- 提交：本 worktree `feature/agent-stack-magpie-pi-orca` 分支提交（未 push、未建 PR）；VM 联调（真实 Magpie 网关与预编译二进制安装）待合入 develop 后由协调者统一验收。
- 验收证据（host 实测，2026-12-26）：
  - `python3 -m unittest discover -s tests` → `Ran 192 tests in 74.400s` / `OK`（新增 `tests/test_agent_stack.py` 12 项、`tests/test_agent_stack_install.py` 6 项，并增强 `tests/test_doctor.py`）。
  - `python3 -m compileall -q freetv tests` → 通过。
  - `node --check freetv/static/console.js` → 通过。
  - `bash -n scripts/install-agent-runtimes.sh` → 通过。
  - `git diff --check` → 通过。
