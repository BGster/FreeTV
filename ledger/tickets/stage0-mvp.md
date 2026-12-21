---
feature: stage0-mvp
状态: 已完成（host fake；AVD/真机未验收）
日期: 2026-12-21
---

# 工单：阶段 0 最小离线闭环（stage0-mvp）

关联：[`agent-design`](agent-design.md)、[`../../docs/design/agent-runtime.md`](../../docs/design/agent-runtime.md)、[`../../docs/design/tools.md`](../../docs/design/tools.md)、[`../../docs/runbooks/stage0-demo.md`](../../docs/runbooks/stage0-demo.md)。

## 背景

把已定稿的阶段 0 设计落成最小可运行链路。只验证「输入/按键触发 → 确定性 Planner → 5 工具 → mock 设备动作 → TTS/日志 → JSONL 审计」，不恢复已砍掉的常驻服务、重型框架、外部 MCP、真实媒体或云能力。

## 执行清单

- [x] 建立静态 manifest，只注册 `app.launch`、`media.search_play`、`device.set_volume`、`ui.notify`、`screen.observe`；提供同语义 CLI 与 MCP stdio。
- [x] 实现参数化脚本 Planner，支持「小飞，打开 B 站搜流浪地球」、模糊候选与「第二个」；云端默认关闭且无云端实现。
- [x] 实现薄网关：Schema 校验、R0/R1 自动、R2 30s 人工确认、R3/R4 拒绝、超时/取消、调用去重与审计。
- [x] 实现 `DeviceTransport`、固定 ADB/Intent 模板和测试用持久化 fake 传输；mock 媒体、音量、通知与文本感知均不联网。
- [x] 提供最小 Android Demo 源码与 ADB 状态回读契约；没有 Android 工具链时明确保留构建/AVD 验证缺口。
- [x] 提供命令/按键触发入口、host-log TTS 回退、JSONL 审计与本地白名单会话状态。
- [x] 自动化覆盖 `agent-runtime.md` §7.2 的七项验收；另覆盖 5 工具清单、Schema、R2 批准/拒绝/超时、R3/R4、通知去重与 `screen.observe`。
- [x] 检查 adb/SDK/AVD/QEMU；本机均不可用，未下载大型镜像并记录缺口。
- [x] 编写 `docs/runbooks/stage0-demo.md`，同步 README、workflow、决策与工单索引。
- [x] 运行测试及改动文件质量检查，提交 feature 分支并按任务授权以 `--no-ff` 集成 develop。

## 实现决策

1. **决定**：宿主机使用 Python 标准库，不引入第三方运行时依赖。**理由**：本机已有 Python，离线可复跑，足以承载 JSON Schema 子集校验、JSON-RPC/MCP stdio 与 CLI。**否决方案**：Node/Python 重型 Agent、MCP 或 Policy 框架会增加安装与维护成本。
2. **决定**：fake 传输将设备态、确认态和审计写入调用者指定的本地状态目录。**理由**：分离 CLI 进程仍能验证 R2 确认与通知去重，且测试全部使用临时合成数据。**否决方案**：只保存在内存会无法演示独立 `confirm` 命令；真实业务数据不属于本阶段。
3. **决定**：MCP 使用标准输入输出的逐行 JSON-RPC，canonical 工具名仅在导出边界由 `.` 转为 `_`。**理由**：符合 stdio 传输且实现最薄。**否决方案**：引入外部 MCP Hub、网络服务或第三方 MCP。
4. **决定**：ADB 传输只执行固定的 Demo 包名、Activity/Receiver 与 `run-as` 状态文件模板，不接收任意命令。**理由**：落实 R4 永禁与无 root 边界。**否决方案**：暴露 shell、Intent URI 或任意包名。
5. **决定**：工具 data 严格采用 `tools.md` §5 的字段；`screen.observe` 为 R0，低音量基线为 R1，`volume>80` 才升 R2。**理由**：初版自测虽通过但返回结构偏离权威文档，复核后以设计为源真相修正。**否决方案**：保留自定义 `ok/nodes/title` 返回字段会造成 ADB、MCP 与后续调用方分裂。
6. **决定**：Android 通知在阶段 0 使用文档允许的 `host-log` 回退并如实返回 `spoke=false`。**理由**：避免用未验证的异步 TTS 状态伪报发声成功；文本通知足够验证闭环。**否决方案**：在无 AVD 实测时宣称 Android TTS 成功。

## 模块与文件

- `freetv/manifest.json`、`freetv/manifest.py`：五工具白名单、权威输入/输出 Schema、超时与风险元数据。
- `freetv/gateway.py`、`freetv/confirmations.py`、`freetv/policy.py`、`freetv/audit.py`：策略、确认、去重、取消/超时与审计。
- `freetv/planner.py`、`freetv/session.py`、`freetv/cli.py`：脚本规划、有限会话与一次性按键/命令入口。
- `freetv/transport.py`、`freetv/adb.py`：DeviceTransport、持久化 fake 与固定 ADB/Intent 实现。
- `freetv/mcp.py`：仅 stdio 的五工具 MCP 导出。
- `android-demo/`：固定 Activity/Receiver 的本地 mock TV 源码；无网络权限与真实媒体依赖。
- `bin/freetv-tool`、`scripts/verify-stage0.sh`、`scripts/avd-stage0.sh`：一键入口与验证脚本。
- `tests/`：22 项自动化测试；`docs/runbooks/stage0-demo.md`：完整运行手册。

## 验收记录

执行命令：

```bash
scripts/verify-stage0.sh
sh -n scripts/verify-stage0.sh scripts/avd-stage0.sh
python3 -m json.tool freetv/manifest.json >/dev/null
```

真实结果（2026-12-21）：测试返回码 0，`Ran 22 tests`，`OK`；shell 语法与 manifest JSON 检查通过。七项设计验收的对应证据：

| 设计验收 | 自动化证据 |
| --- | --- |
| 冷启动主链路、播放、通知/TTS、审计、2s 内 | `test_main_chain_has_required_events_media_tts_and_latency`、`test_one_key_cli_demo_replays_with_minimal_environment`（含一次按键注入） |
| 模糊词候选与第二次选择 | `test_ambiguous_query_then_second_uses_pending_candidate` |
| 低音量自动、高音量 R2 | `test_low_volume_is_r1_high_volume_needs_approval_and_receipt_prevents_replay` |
| `screen.observe` 文本状态、截断、无截图 | `test_screen_observe_is_text_only_and_truncates`、`test_observe_summary_is_text_only` |
| 可选 MCP 同语义，断连不影响脚本 | `test_mcp_lists_exactly_five_and_disconnect_does_not_affect_script`、`test_real_mcp_stdio_process_runs_same_tool_semantics` |
| 审计字段与敏感值/媒体/URI query 脱敏 | `test_audit_has_required_fields_and_redacts_secrets_media_and_uri_query` |
| R2 批准、拒绝、30s 超时；R3/R4 拒绝 | `test_terminal_confirm_works_across_independent_cli_processes`、`test_r2_deny_has_no_side_effect`、`test_r2_expires_after_exactly_30_seconds_and_cannot_be_approved`、`test_r3_r4_and_unregistered_tools_are_fail_closed` |

本机工具链检查：`adb`、`emulator`、`avdmanager`、`sdkmanager`、`qemu-system-aarch64` 均不在 PATH，`$HOME/Library/Android/sdk` 不存在。未安装大型 SDK/镜像，**未完成 Android APK 编译、AVD 或真机验证**；host fake 结果不冒充设备证据。

运行演示与 commit/merge 信息见 [`../../docs/runbooks/stage0-demo.md`](../../docs/runbooks/stage0-demo.md) 和最终集成回执；本工单不以臆造 hash 填充历史记录。
