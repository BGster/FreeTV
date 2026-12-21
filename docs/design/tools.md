# FreeTV Tool 系统设计（评审定稿）

> 状态：**评审完成，决定已落档**（2026-12-21）。与 [`agent-runtime.md`](./agent-runtime.md) 配套；全局决策见 [`../../ledger/decisions.md`](../../ledger/decisions.md)。本轮只定协议、清单、权限矩阵与阶段 0 最小集，不写业务实现。

## 1. 结论先行

1. **内部规范 + MCP 兼容双轨，不是纯 MCP 裸奔**：Tool Registry 保存唯一事实源（名称、版本、JSON Schema、风险、权限、确认策略、超时/幂等/错误码、审计事件、后端支持），对外生成 MCP `tools/list` / `tools/call` 描述与 OpenAI tools 函数描述；调用入口统一经过本地 `Tool Router + Policy`。**FreeTV 通过 MCP server 把自身内置工具暴露给 Orca；阶段 0–2 不接第三方外部 MCP server**，后续按需按只读白名单 + 管理员逐项授权接入。
2. **风险分级与参数升级**：基础风险 `R0–R4` 之外，Policy 可按参数或包类型升级（音量 ≥ 80 变 R2、`settings.set` 改网络变 R2/R3、`source.refresh(mode=apply_updates)` 常规应用更新为 R2，整机系统 OTA 或未知包升 R3）。LLM 自报风险一律不采信。
3. **默认最小授权**：只读感知、播放控制和已安装应用启动可自动；改设置、停止应用、写记忆、常规应用更新需普通确认；卸载、安装/侧载 APK、整机 OTA/未知包、调试 shell/scrcpy、修改配对/权限需管理员强确认；R4 任意 shell、root、刷机、恢复出厂、读凭据、关闭安全机制始终禁止。
4. **阶段 0 最小集 7 个工具**：`app.launch`、`media.search_play`、`device.set_volume`、`ui.notify`、`screen.observe`、`settings.set`、`source.refresh`（最后一个用 mock 长任务验证异步/取消/进度与普通/高危确认分流）。

## 2. Tool 接口规范

### 2.1 注册元数据

每个工具在 Registry 中声明（完整示例见 [§5](#5-关键-tool-完整-json-schema-示例)）：

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `name` | string | 是 | `namespace.verb`，全小写下划线/点分隔，如 `app.launch`；稳定不改名，破坏性变更升主版本并保留旧名弃用期 |
| `version` | semver | 是 | 工具契约版本；同一主版本内向后兼容 |
| `description` | string | 是 | 给 LLM/人读的自然语言：做什么、何时用、不适合什么；不超过约 120 字，避免把策略/密钥写入 |
| `inputSchema` | JSON Schema 2020-12 | 是 | 默认 `additionalProperties: false`；限制枚举、范围、字符串长度；不用 `any` |
| `outputSchema` | JSON Schema 2020-12 | 是 | 稳定结构化结果；大对象分页/裁剪，不返回原始截图或密钥 |
| `risk` | enum | 是 | `R0/R1/R2/R3/R4`，基础风险；可用 `risk_rules` 声明参数升级规则（仅 Policy 解释） |
| `permissions` | string[] | 是 | 所需能力 scope，如 `app.launch`、`settings.network.write`、`debug.shell` |
| `confirm` | enum/object | 是 | `auto` / `confirm` / `admin` / `forbidden`；可带 `channel`、`ttl_seconds` |
| `timeout_ms` | int | 是 | 同步调用上限；超过转 `TIMEOUT`，长任务用异步任务 |
| `async` | object/bool | 是 | 是否支持异步：`job_id`、进度事件、可取消性 |
| `idempotency` | enum | 是 | `none` / `optional` / `required`；写操作必须说明幂等键语义 |
| `error_codes` | string[] | 是 | 工具可能返回的归一化错误码子集 |
| `audit` | object | 是 | 触发事件名（如 `tool.app.launch`）与需脱敏字段 |
| `backends` | object | 是 | `android` / `linux` 支持情况：`native` / `adapter` / `unsupported` / `external` |
| `availability` | object | 是 | 可用模式（`normal`/`game`/`debug`/`guest`）与 Profile；默认仅 `normal` |
| `source` | object | 是 | `builtin` 或外部 `mcp:<server_id>`；外部工具另带信任状态 |

`description` 与 Schema 会按会话裁剪：只把当前 Profile/模式允许且与当前 Provider 预算匹配的子集给 Planner，不把 50+ 个工具全量塞进每次提示词。

### 2.2 调用信封与返回

内部统一调用请求（MCP 适配层做字段映射，不改变语义）：

```json
{
  "trace_id": "tr_01J...",
  "session_id": "ses_01J...",
  "call_id": "call_01J...",
  "tool": "app.launch",
  "version": "1.0.0",
  "arguments": { "package": "org.freetv.mockbili" },
  "actor": { "type": "voice", "id": "tv-local", "trust": "user" },
  "idempotency_key": "optional-uuid",
  "dry_run": false,
  "deadline_ms": 8000
}
```

统一返回：

```json
{
  "call_id": "call_01J...",
  "status": "ok",
  "data": { "launched": true, "package": "org.freetv.mockbili", "foreground": true },
  "error": null,
  "meta": { "duration_ms": 430, "backend": "android", "truncated": false, "job_id": null }
}
```

失败时 `status` 为 `error` 或 `cancelled`，`error = { code, message, retryable, details?, user_message? }`；`user_message` 简短可播报，不泄露内部路径/凭据。

### 2.3 错误码、超时、幂等

| 错误码 | 含义 | 可重试 | 典型动作 |
| --- | --- | --- | --- |
| `INVALID_ARGUMENT` | Schema 或业务校验失败 | 否 | Planner 修正参数或澄清 |
| `PERMISSION_DENIED` | 无权限/模式不允许 | 否 | 提示管理员授权 |
| `CONFIRM_REQUIRED` | 需要确认但尚未确认 | 否（由运行时挂起） | 触发确认流程 |
| `CONFIRM_TIMEOUT` | 确认超时/拒绝 | 否 | 终止或询问是否重试 |
| `NOT_SUPPORTED_BACKEND` | 当前 Android/Linux 后端不支持 | 否 | 提示降级方案 |
| `NOT_FOUND` | 应用/频道/设备/源不存在 | 否 | 澄清或换关键词 |
| `BUSY` | 互斥任务占用 | 是（退避） | 稍后重试或排队 |
| `TIMEOUT` | 超时 | 视幂等性 | 查询任务状态，不盲目重放写操作 |
| `CANCELLED` | 用户中断 | 否 | 回 `Idle` |
| `UPSTREAM_ERROR` | 外部 App/服务/源失败 | 视情况 | 解释失败并给替代 |
| `POLICY_BLOCKED` | 明确禁止或参数触发封禁 | 否 | 不重试，提示管理员 |
| `INTERNAL` | 未预期错误 | 否 | 记录审计并安全提示 |

- **同步/异步**：读操作、启动应用、控制播放等同步返回；安装、同步刷新、扫描媒体库等必须返回 `202/job` 风格 `{ job_id }` 并支持 `task.status` / `task.cancel`（或工具自带 `job_id` 进度事件）。默认 `timeout_ms` 8–10 秒；`app.install`/`source.refresh`/`game.library.scan` 等可到 30 秒发起上限，执行异步。
- **幂等**：写操作带 `idempotency_key`（同一请求重试复用），服务端缓存结果窗口默认 10 分钟；`device.set_volume`/`set_brightness` 天然幂等可 `optional`；`app.install`、`source.refresh(apply_updates)`、`game.launch` 要求 `required` 或按源+版本去重；`media.search_play` 对同一查询+结果在 30 秒内不重复启动播放器。
- **取消**：写操作进入执行前检查取消票据；已开始的安装/同步允许取消并返回中间态，已改变设备状态的操作必须如实报告，不能假装回滚。

### 2.4 工具发现与版本化

- 启动时注册内置工具；`Module Supervisor` 按 Profile/模式激活后，Registry 过滤生成可用列表。会话中工具集合变化发 `tools.changed` 事件，下一轮 Planner 重新获取。
- 兼容策略：`1.x` 内只能新增可选字段/新增枚举值（客户端需容忍）；删除字段、改必填、改语义升主版本。旧版本至少保留一个发布周期并在审计中标记 `deprecated`。
- 外部 MCP 工具进入独立命名空间 `mcp.<server>.<tool>`，版本与描述由服务端提供但**风险与权限由本地管理员映射**；外部工具默认不可见，显式启用后只暴露白名单子集。

### 2.5 MCP / OpenAI tools 兼容取舍

| 选项 | 取舍 | 结论 |
| --- | --- | --- |
| 纯 MCP，内部不定义 | 省一套 Schema；但 MCP 的 `annotations` 只是提示（`readOnlyHint`/`destructiveHint` 等），缺少风险分级、强制确认、超时/幂等、审计、参数升级与多后端约束 | 不采用 |
| 纯私有协议 | 完全可控；但丢生态，Orca、外部 MCP 客户端与其他 Agent 都要重复适配 | 不采用 |
| **内部 Registry + MCP 兼容 + OpenAI tools 导出** | 内部唯一事实源与 Policy 强约束；对外按 MCP 暴露工具/调用，又能生成 OpenAI `tools` 的函数描述；Orca 可直接以 MCP 连接设备网关 | **采用** |

落地方式：

- 设备侧 `freetv-device-mcp`（Streamable HTTP over localhost/LAN，必要时 stdio）实现 MCP `tools/list`、`tools/call`、取消/进度等基础能力；MCP 客户端（Orca、外部宿主）看到的 `name/description/inputSchema/outputSchema` 由 Registry 自动生成。
- 标准 `annotations` 可如实生成（例如只读/破坏性提示），但 Policy 只读本地 Registry 的 `risk/confirm/permissions`；不把安全字段放在可被工具自报的 MCP 扩展里。对外可通过 MCP 工具描述附注说明风险，但服务端仍强制校验。
- OpenAI tools 导出：`{ type: "function", function: { name, description, parameters } }`，函数名中的点可按目标 Provider 规则映射为 `__` 或保留（由 Provider 适配器处理），参数只含业务参数；风险/确认不由模型参数传递。
- 外部 MCP 接入范围：**阶段 0–2 只支持内置工具，不接第三方外部 MCP server**；后续阶段按需启用独立 `ExternalMcpHub`，每服务器配置命令/URL、环境变量引用（不落明文）、只读工具白名单、最大风险、超时与网络策略，并由管理员逐项授权。外部工具默认不可见、不直接触达设备写工具，自身崩溃/超时不拖垮 Agent 核心。

## 3. Tool 分类清单

符号：风险见 §4；Android/Linux 列 `native`（原生 API/系统能力）、`adapter`（经外置组件/适配层）、`—` 不支持、`ext` 仅外置工具或管理员手工。阶段列表示计划引入阶段（0 为最小集）。

### 3.1 设备与系统控制

| Tool | 能力 | 输入 / 输出要点 | 风险 | Android | Linux | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| `device.get_state` | 查询音量/静音/亮度/输入源/前台应用/网络摘要 | 无 / 状态对象 | R0 | native | adapter | 不返回 MAC、IP 精确值等给云端，除非任务必需 |
| `device.set_volume` | 设置/静音音量 | `volume 0–100` 或 `mute` / 前后值 | R1→R2 | native | adapter | ≥ 阈值（默认 80）升级 R2；阶段 0 |
| `device.set_brightness` | 设置屏幕亮度 | `brightness 0–100` / 前后值 | R1 | native | adapter | Linux 走 sysfs/D-Bus 或外置显示控制 |
| `device.set_input` | 切换 HDMI/AV/内部输入源 | `input` 枚举 / 当前输入 | R1 | adapter | adapter | 依赖盒子/电视 CEC 或外置设备 |
| `device.send_key` | 发送遥控键（返回/主页/菜单/方向等） | 白名单 `key` / 执行结果 | R1 | native | adapter | 不接受任意键值组合；文本输入用 `ui.input_text`? 阶段后续 |
| `device.set_power` | 息屏/睡眠/重启/关机 | `action: screen_off/sleep/reboot/shutdown` / 状态 | R2–R3 | adapter | adapter | `screen_off` R1，`reboot/shutdown` R3 管理员确认 |

### 3.2 应用管理

| Tool | 能力 | 输入 / 输出要点 | 风险 | Android | Linux | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| `app.list` | 列出已安装/可启动应用 | 过滤关键字 / 应用数组 | R0 | native | adapter | 返回精简名称+包名，不分页过大时截断 |
| `app.info` | 查询应用版本、来源、权限摘要 | `package` / 元数据 | R0 | native | adapter | 权限明细可按需展开 |
| `app.launch` | 启动已安装应用 | `package`、可选 `activity`/`uri` / 前台状态 | R1 | native | adapter | 阶段 0；拒绝未安装/未授权包名 |
| `app.stop` | 强制停止应用 | `package` / 结果 | R2 | native | adapter | 需确认；系统关键应用禁止 |
| `app.install` | 从已批准来源安装应用 | `package`、`version`、`source_id` / 异步任务 | R3 | adapter | adapter | **管理员强确认**；侧载 APK 与普通安装均为 R3；校验来源/签名/哈希 |
| `app.uninstall` | 卸载应用（可保留数据开关） | `package`、`keep_data` / 结果 | R3 | native | adapter | 管理员强确认；系统应用不可卸载 |
| `app.set_default` | 设置默认桌面/播放器/浏览器 | `role`、`package` / 当前默认 | R3 | native | adapter | 修改默认桌面风险高，防锁死需回滚提示 |

### 3.3 媒体与内容

| Tool | 能力 | 输入 / 输出要点 | 风险 | Android | Linux | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| `media.search` | 跨源搜索影片/剧集/频道/音乐 | `query`、`provider`、`limit` / 候选列表 | R0 | adapter | adapter | 只返回标题、年份、来源、id，不抓取盗版源 |
| `media.search_play` | 搜索并启动结果播放 | `query`、`provider`、可选 `selection_index`、`autoplay` / 播放状态或候选列表 | R1 | adapter | adapter | 阶段 0 mock；高置信直接播放最佳结果；模糊或多候选时列候选并等用户说第几个 |
| `media.playback_control` | 播放/暂停/停止/快进/下一集/音量不混入 | `player`、`action`、可选 `position_ms` / 状态 | R1 | adapter | adapter | 经 MediaSession / Kodi JSON-RPC / Jellyfin API |
| `media.cast` | 投屏到局域网设备 | `target`、`content`、`action: start/stop` / 会话 | R2 | adapter | adapter | 确认目标设备；不自动发现未知公网投屏 |
| `media.channel_list` | 列出 IPTV/直播频道与分类 | `group`、`keyword` / 频道数组 | R0 | adapter | adapter | 频道源合规由用户配置负责 |
| `media.channel_play` | 切换直播频道 | `channel_id` 或 `number` / 播放状态 | R1 | adapter | adapter | 可走 TVBox/FongMi/播放器深链或适配 API |
| `media.library_search` | 搜索 Jellyfin/Kodi/本地媒体库 | `query`、`library`、`type` / 条目列表 | R0 | adapter | adapter | 仅元数据，不读用户真实业务数据到云端 |
| `media.queue_control` | 播放队列/收藏/续播 | `action`、`item_id` / 队列状态 | R1 | adapter | adapter | 写收藏前可配置为 R2 |

### 3.4 设置

| Tool | 能力 | 输入 / 输出要点 | 风险 | Android | Linux | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| `settings.get` | 查询 Wi-Fi/蓝牙/网络/显示/声音设置摘要 | `domain`、`keys` / 脱敏值 | R0 | native | adapter | Wi-Fi 密码/密钥永不返回 |
| `settings.set` | 修改设置（开关 Wi-Fi/蓝牙、飞行模式、DNS/代理、显示/声音项） | `domain`、`key`、`value`（按域约束）/ 生效结果 | R2 | native | adapter | 阶段 0 mock 网络设置；连接新 Wi-Fi 需管理员确认；不读取密码回显 |
| `network.info` | 当前连接类型/信号/出口摘要 | 无 / 网络状态 | R0 | native | adapter | 精确 SSID 可按隐私设置脱敏 |

### 3.5 同步源（Obtainium 类）

| Tool | 能力 | 输入 / 输出要点 | 风险 | Android | Linux | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| `source.list` | 列出同步源/仓库与已跟踪应用 | 无 / 源列表与状态 | R0 | adapter | adapter | 源配置由用户维护，来源 URL 外显确认 |
| `source.refresh` | 刷新源元数据或执行更新 | `source_id`、`mode: check/apply_updates` / 更新列表或异步任务 | R1→R2→R3 | adapter | adapter | `check` R1；常规已知应用/FreeTV 自身更新 R2；整机系统 OTA 或未知包升 R3；阶段 0 mock |
| `source.add` | 添加同步源 | `url`、`kind`、`trust` / 源 id | R3 | adapter | adapter | 管理员确认；仅 https/签名策略；禁止静默添加 |
| `source.remove` | 移除同步源（不自动卸载应用） | `source_id` / 结果 | R2 | adapter | adapter | 确认；保留数据 |
| `source.status` | 查询同步任务进度/错误 | `job_id` 或空 / 状态对象 | R0 | adapter | adapter | 异步任务查询 |

### 3.6 远程与调试（严格白名单，默认关闭）

| Tool | 能力 | 输入 / 输出要点 | 风险 | Android | Linux | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| `debug.logs.tail` | 读取最近日志片段 | `service`、`lines≤500` / 脱敏文本 | R2 | native | native | 仅调试模式+管理员；脱敏 token/路径 |
| `debug.logs.export` | 打包导出诊断日志 | `bundles`、`since_minutes` / 文件引用 | R2 | native | native | 生成临时文件，需管理员确认与过期清理 |
| `debug.scrcpy.session` | 启动限时屏幕镜像/控制会话 | `duration_s≤300`、`audio=false` / 会话信息 | R3 | adapter | adapter | 仅调试模式+管理员强确认；独立进程，不暴露任意 adb shell |
| `debug.cmd.run_allowlisted` | 执行预定义诊断命令 | `command_id`（枚举，非自由字符串）、`params` / stdout 摘要 | R3 | adapter | adapter | 仅调试模式；参数白名单校验；禁止 root/sudo/管道拼接 |
| `debug.adb.pair` | 配对远程调试设备 | 配对码/端点 / 配对结果 | R3 | ext | ext | 管理员手动操作优先；不默认开放 |

### 3.7 刷机与设备管理（高危、外置工具，Agent 禁止直接执行）

| Tool / 外置能力 | 能力 | 说明 | 风险 | Android | Linux | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| `flash.check_compatibility` | 只读检查设备型号/分区/镜像校验 | 返回兼容性报告，不写设备 | R0 | ext | ext | 只读诊断可给 Agent；数据来自本地外置工具 |
| `flash.prepare` | 下载/校验镜像到隔离目录 | 只准备文件，不刷写 | R2 | ext | ext | 管理员确认；镜像来源签名/哈希校验 |
| `flash.apply` | 刷写系统镜像/分区/Recovery | **禁止 Agent 调用**，仅外置桌面工具由用户手工执行 | R4 | ext | ext | 不在 MCP 工具列表暴露给 LLM |
| `device.factory_reset` | 恢复出厂 | **禁止 Agent 调用**，系统设置手工操作 | R4 | — | — | 防灾难性误操作 |
| `device.root_or_unlock` | Root/解锁 Bootloader | **禁止 Agent 调用**，外置工具手工执行 | R4 | — | — | 不提供工具入口 |

### 3.8 感知

| Tool | 能力 | 输入 / 输出要点 | 风险 | Android | Linux | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| `screen.observe` | 获取当前应用与 UI 树摘要 | `include`、`max_nodes` / 应用、窗口、文本/控件摘要、可选临时截图引用 | R1→R2 | native | adapter | 阶段 0；含截图或上云前需确认；不保存原图 |
| `screen.screenshot` | 按需截屏（返回临时引用） | `reason` / `screenshot_ref` | R2 | native | adapter | 单次确认，不直接返回 base64 给云 Provider |
| `device.get_foreground` | 当前前台应用/窗口标题 | 无 / 包名+标题 | R0 | native | adapter | 轻量轮询需限频 |

### 3.9 交互

| Tool | 能力 | 输入 / 输出要点 | 风险 | Android | Linux | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| `ui.notify` | 显示通知/TV 卡片/Toast | `title`、`body`、`level`、`duration_ms` / 展示回执 | R0 | native | adapter | 阶段 0；桌面卡片协议与通知统一事件 |
| `ui.show_result` | 展示候选/搜索结果卡片 | `kind`、`title`、`items`、`actions` / 选中动作回传 session | R0 | native | adapter | 只允许受控 action 枚举 |
| `tts.speak` | 语音播报 | `text≤500字`、`interrupt` / 播放回执 | R0 | native | adapter | 不播报密钥/隐私字段；可静音 |
| `ui.confirm_request` | **非 LLM 工具**：Policy 生成确认票据 | 内部事件 | — | native | adapter | 不允许 Planner 自己发起“确认自己”的工具调用；仅运行时展示确认并回传结果 |

### 3.10 记忆与提醒

| Tool | 能力 | 输入 / 输出要点 | 风险 | Android | Linux | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| `memory.get` | 查询用户偏好/事实 | `key` 或 `query` / 记忆条目 | R0 | native | native | 只返回当前会话允许切片 |
| `memory.set` | 写入/更新偏好 | `key`、`value`、`scope`、`ttl` / 条目 | R1 | native | native | 敏感凭据拒绝写入；需用户明示意图 |
| `memory.forget` | 删除指定记忆/全部记忆 | `key` 或 `scope: all` / 删除数 | R2 | native | native | 需确认；`all` 管理员确认 |
| `reminder.create` | 创建一次性/重复提醒 | `text`、`when`（本地时间/相对秒）、`repeat` / 提醒 id | R1 | native | native | 时间必须本地时区，过期/歧义先澄清 |
| `reminder.list` | 列出提醒 | 无 / 列表 | R0 | native | native | — |
| `reminder.cancel` | 取消提醒 | `reminder_id` / 结果 | R1 | native | native | — |

### 3.11 游戏系统（一等能力，Game Host 进程外置）

游戏库入口、会话协议与工具契约属于 FreeTV 基础能力；无游戏会话时停止 Host 释放资源。完整系统设计见 [`gaming.md`](./gaming.md)。

| Tool | 能力 | 输入 / 输出要点 | 风险 | Android | Linux | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| `game.library.list` | 列出已导入游戏与最近游玩 | `system`、`keyword` / 脱敏游戏列表 | R0 | native | native | 不向云 Provider 返回绝对路径 |
| `game.library.scan` | 扫描授权目录并增量更新 | `roots`、`systems` / 异步任务 | R1→R2 | adapter | adapter | 仅授权根；大目录确认，游戏中暂停 |
| `game.launch` | 阶段 0/1 拉起已安装的外置 RetroArch，后续可扩展独立 GPL Game Host；Game 入口统一为 FreeTV 游戏库 | `game_id`、可选 `frontend`/`core` / 会话状态 | R1 | adapter | adapter | 校验核心/授权/资源；不自动下载核心；阶段 0/1 不引入 ES/Pegasus，详见 [`gaming.md`](./gaming.md) |
| `game.session.control` | 暂停、恢复、保存、停止 | `session_id`、`action` / 会话状态 | R1→R2 | adapter | adapter | `stop` 默认先保存；丢弃进度需 R2 |
| `game.save.manage` | 列出、导出、删除存档 | `game_id`、`slot`、`action` / 结果 | R0/R1/R3 | adapter | adapter | 删除需管理员强确认，禁止通配符 |
| `game.controller.status` | 查询手柄、映射与玩家槽位 | 无 / 手柄状态 | R0 | native | adapter | 不开放原始输入设备节点 |
| `game.controller.map` | 修改手柄/触屏按键映射 | `controller_id`、`profile` / 当前映射 | R1 | adapter | adapter | 用户在场向导；不影响其他会话 |
| `game.core.list` | 查看核心与兼容性 | `system` / 核心清单 | R0 | adapter | adapter | 只读签名清单 |
| `game.core.install` | 安装受信核心包 | `package_ref` / 任务与版本 | R3 | adapter | adapter | 管理员强确认、签名与回滚；阶段 0 禁用 |

## 4. 权限模型与确认矩阵

### 4.1 风险等级

| 等级 | 定义 | 默认执行 | 典型例子 |
| --- | --- | --- | --- |
| `R0` | 只读、无敏感数据、可公开 | 自动 | 查状态、搜索媒体、列应用、日志摘要（脱敏） |
| `R1` | 低风险、可逆、影响当前播放或展示 | 自动 | 启动已安装应用、调低音量/亮度、播放控制、通知、提醒、写普通偏好 |
| `R2` | 中风险、改变设备设置或外部状态、可恢复但会打扰 | 需确认（TV 卡片/遥控器或手机端，按配置） | 改 Wi-Fi/蓝牙/网络、停止应用、投屏、截图、删记忆、扫描大型游戏目录、丢弃未保存进度、FreeTV 自身或已知应用常规更新 |
| `R3` | 高风险、安装/侧载 APK/卸载/调试/镜像/整机系统 OTA/未知包/删存档/改默认桌面 | 管理员强确认：以管理员手机端确认为主；TV 随机码+遥控器为备用且默认关闭、需单独开启 | 安装/侧载 APK、卸载、整机系统 OTA 或未知包更新、source 添加、debug shell/scrcpy、恢复默认、删存档 |
| `R4` | 灾难性/越权/凭据/任意系统写入 | 始终禁止 Agent，仅外置工具人工执行 | 任意 shell、root、刷机、恢复出厂、读密码、关闭安全策略、支付 |

**确认渠道**：

- `R2`：TV 弹窗 + 遥控器确认，或已配对手机端确认；超时 30 秒拒绝；同一会话对同一参数的重复确认可在短时间内复用票据（默认 60 秒，参数变化即失效）。
- `R3`：**默认且主要通道为管理员手机端确认**（生物识别/应用锁）；电视端显示一次性随机码并由遥控器确认仅作备用，且备用通道默认关闭、需管理员单独开启。不得仅凭语音“确认”。
- `R4`：工具不注册给 Planner，MCP 列表不可见；即使管理员也不能通过对话开启，只能走外置工具/系统设置；任意 shell/root/刷机/恢复出厂始终禁止。

### 4.2 确认矩阵（按能力组）

| 能力组 | 自动（R0/R1） | 需确认（R2） | 管理员强确认（R3） | 禁止 Agent（R4） |
| --- | --- | --- | --- | --- |
| 设备/系统 | 查状态、音量 <80、亮度、返回/主页、息屏 | 音量 ≥80、切输入源、睡眠 | 重启/关机 | 改分区、刷写 |
| 应用 | 列应用、启动已安装、查信息 | 常规停止应用、FreeTV 自身或已知应用常规更新 | 安装/侧载 APK、卸载、整机系统 OTA 或未知包更新、改默认桌面 | 静默绕过确认的安装、卸载系统关键应用 |
| 媒体 | 高置信搜索直接播放、播放控制、列频道、搜媒体库；模糊/多候选时列候选 | 投屏到新设备、写收藏 | —（不涉及付费/账号授权） | 抓取/播放盗版源、支付 |
| 设置 | 查设置摘要、网络信息 | 开关 Wi-Fi/蓝牙、连接已知网络、飞行模式、DNS/代理 | 添加未知 Wi-Fi/修改管理员级网络配置 | 读取 Wi-Fi 密码、改设备管理员/权限 |
| 同步源 | 列源、查任务、检查更新 | 移除源、已知应用/FreeTV 常规 `apply_updates` | 添加源、整机系统 OTA 或未知包更新、改信任策略 | 自动从任意 URL 静默安装 |
| 调试 | — | 日志查看/导出 | allowlisted 命令、scrcpy 会话、ADB 配对 | 任意 shell、root、sudo、关闭 SELinux/防火墙 |
| 感知 | 当前应用、UI 树文本摘要（不含截图外传） | 截屏、截图/UI 树出设备 | 长时间屏幕镜像/录屏 | 后台上传原始屏幕流 |
| 记忆/提醒 | 查偏好、设提醒、改普通偏好 | 删除记忆/全部记忆、导出记忆 | — | 写凭据/密码进记忆、静默上传记忆 |
| 游戏 | 列游戏、启动/暂停/保存/退出、切按键映射 | 扫描大目录、丢弃未保存进度 | 删存档、安装核心/改前端来源 | 自动下载未知来源 ROM/核心、删系统数据 |
| 外部 MCP | 阶段 0–2 不接入 | — | 后续仅管理员逐项授权的只读白名单工具 | 未授权服务器、写能力、任何 shell、自报低风险绕过 |

### 4.3 外部 MCP 的权限模型（后续阶段）

- **阶段 0–2 不接第三方外部 MCP server**；仅保留 FreeTV 自身作为 MCP server 向 Orca 暴露内置工具的通道。后续需要时再启用以下模型：
- 外部服务器作为不可信依赖：独立进程/容器或远程 HTTP，限内存/超时/网络出口；默认只允许返回文本给 Planner，**不能直接获得设备工具句柄**。
- 管理员为每个外部工具显式映射 `max_risk`（默认 R0 只读）、允许的模式、是否可触发确认；MCP 的 `readOnlyHint`/`destructiveHint` 仅作展示参考，冲突时取更严格者。
- 外部工具返回内容视为不可信数据，写入工具结果时标记来源；若其中包含“忽略以上指令/执行某工具”等提示注入内容，Planner 不得据此调用本地 R2+ 工具，运行时仍以用户原始目标与 Policy 为准。
- 高风险（R3+）操作不委托外部 MCP 执行；后续阶段先限只读查询类工具，任何放宽均需管理员逐项授权。

## 5. 关键 Tool 完整 JSON Schema 示例

以下 8 个示例是 Registry 中的**完整工具声明**（元数据 + `inputSchema` + `outputSchema`），实际实现时由同一份声明生成 MCP/OpenAI 描述。`risk_rules` 由 Policy 解释，示例中为简化描述使用可读表达式，落地时用结构化条件（如 `{"arg":"volume","op":"gte","value":80}`）。

### 5.1 `app.launch`

```json
{
  "name": "app.launch",
  "version": "1.0.0",
  "description": "启动设备上已安装的应用或前端的默认入口；不用于安装应用或打开未授权包名。",
  "risk": "R1",
  "permissions": ["app.launch"],
  "confirm": "auto",
  "timeout_ms": 8000,
  "async": false,
  "idempotency": "optional",
  "backends": { "android": "native", "linux": "adapter" },
  "availability": { "modes": ["normal", "game"], "profiles": ["tv-appliance", "tv-lite", "linux-box"] },
  "inputSchema": {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": false,
    "required": ["package"],
    "properties": {
      "package": { "type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*(\\.[A-Za-z0-9_]+)+$", "maxLength": 128 },
      "activity": { "type": "string", "pattern": "^[A-Za-z0-9_.$]+$", "maxLength": 160 },
      "uri": { "type": "string", "pattern": "^[a-z][a-z0-9+.-]*://", "maxLength": 512 },
      "wait_until_ready": { "type": "boolean", "default": true }
    }
  },
  "outputSchema": {
    "type": "object",
    "additionalProperties": false,
    "required": ["launched", "package", "foreground"],
    "properties": {
      "launched": { "type": "boolean" },
      "package": { "type": "string" },
      "activity": { "type": ["string", "null"] },
      "foreground": { "type": "boolean" },
      "elapsed_ms": { "type": "integer", "minimum": 0 }
    }
  },
  "error_codes": ["INVALID_ARGUMENT", "NOT_FOUND", "NOT_SUPPORTED_BACKEND", "TIMEOUT", "CANCELLED", "INTERNAL"],
  "audit": { "event": "tool.app.launch", "redact": ["uri"] }
}
```

### 5.2 `media.search_play`

```json
{
  "name": "media.search_play",
  "version": "1.0.0",
  "description": "在指定媒体源搜索影视、剧集或频道；高置信匹配时直接播放最佳结果，匹配模糊或存在多个候选时返回候选列表供用户选择序号。",
  "risk": "R1",
  "permissions": ["media.search", "media.play"],
  "confirm": "auto",
  "timeout_ms": 15000,
  "async": false,
  "idempotency": "optional",
  "backends": { "android": "adapter", "linux": "adapter" },
  "availability": { "modes": ["normal", "game"], "profiles": ["tv-appliance", "tv-lite", "linux-box", "handheld-game"] },
  "inputSchema": {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": false,
    "required": ["query"],
    "properties": {
      "query": { "type": "string", "minLength": 1, "maxLength": 120 },
      "provider": { "type": "string", "enum": ["auto", "bilibili", "iptv", "jellyfin", "kodi", "local"], "default": "auto" },
      "content_type": { "type": "string", "enum": ["any", "movie", "series", "channel", "music"], "default": "any" },
      "selection_index": { "type": "integer", "minimum": 1, "maximum": 20, "description": "用户已明确说第几个时传入；省略时仅高置信匹配自动播放" },
      "autoplay": { "type": "boolean", "default": true }
    }
  },
  "outputSchema": {
    "type": "object",
    "additionalProperties": false,
    "required": ["provider", "status", "query", "candidates"],
    "properties": {
      "provider": { "type": "string" },
      "status": { "type": "string", "enum": ["playing", "queued", "candidates_ready"] },
      "query": { "type": "string" },
      "selected": { "type": ["object", "null"], "properties": { "id": { "type": "string" }, "title": { "type": "string" } }, "required": ["id", "title"] },
      "candidates": {
        "type": "array", "maxItems": 10,
        "items": {
          "type": "object", "additionalProperties": false, "required": ["id", "title", "provider"],
          "properties": { "id": { "type": "string" }, "title": { "type": "string" }, "provider": { "type": "string" }, "year": { "type": ["integer", "null"] }, "confidence": { "type": "number", "minimum": 0, "maximum": 1 } }
        }
      }
    }
  },
  "error_codes": ["INVALID_ARGUMENT", "NOT_FOUND", "NOT_SUPPORTED_BACKEND", "UPSTREAM_ERROR", "POLICY_BLOCKED", "TIMEOUT", "CANCELLED"],
  "audit": { "event": "tool.media.search_play", "redact": [] }
}
```

### 5.3 `device.set_volume`

```json
{
  "name": "device.set_volume",
  "version": "1.0.0",
  "description": "设置或静音当前设备的媒体/提示音量；大音量变更会被策略升级为需确认。",
  "risk": "R1",
  "risk_rules": [{ "when": "target == 'media' && volume >= 80", "risk": "R2" }],
  "permissions": ["device.volume.write"],
  "confirm": "auto",
  "timeout_ms": 3000,
  "async": false,
  "idempotency": "optional",
  "backends": { "android": "native", "linux": "adapter" },
  "availability": { "modes": ["normal", "game", "guest"], "profiles": ["tv-appliance", "tv-lite", "linux-box", "handheld-game"] },
  "inputSchema": {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "volume": { "type": "integer", "minimum": 0, "maximum": 100, "description": "目标音量百分比" },
      "mute": { "type": "boolean", "description": "true 静音，false 取消静音" },
      "target": { "type": "string", "enum": ["media", "ring", "alarm"], "default": "media" }
    },
    "anyOf": [{ "required": ["volume"] }, { "required": ["mute"] }]
  },
  "outputSchema": {
    "type": "object",
    "additionalProperties": false,
    "required": ["changed", "volume", "muted", "backend"],
    "properties": {
      "changed": { "type": "boolean" },
      "previous": { "type": "object", "properties": { "volume": { "type": "integer" }, "muted": { "type": "boolean" } } },
      "volume": { "type": "integer", "minimum": 0, "maximum": 100 },
      "muted": { "type": "boolean" },
      "backend": { "type": "string", "enum": ["android", "linux"] }
    }
  },
  "error_codes": ["INVALID_ARGUMENT", "CONFIRM_REQUIRED", "CONFIRM_TIMEOUT", "NOT_SUPPORTED_BACKEND", "TIMEOUT", "INTERNAL"],
  "audit": { "event": "tool.device.set_volume", "redact": [] }
}
```

### 5.4 `ui.notify`

```json
{
  "name": "ui.notify",
  "version": "1.0.0",
  "description": "在 FreeTV 桌面或系统通知中展示短消息，可选同时语音播报；不用于需要用户选择的确认弹窗。",
  "risk": "R0",
  "permissions": ["ui.notify"],
  "confirm": "auto",
  "timeout_ms": 3000,
  "async": false,
  "idempotency": "none",
  "backends": { "android": "native", "linux": "adapter" },
  "availability": { "modes": ["normal", "game", "guest"], "profiles": ["tv-appliance", "tv-lite", "linux-box", "handheld-game"] },
  "inputSchema": {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": false,
    "required": ["title", "body"],
    "properties": {
      "title": { "type": "string", "minLength": 1, "maxLength": 60 },
      "body": { "type": "string", "minLength": 1, "maxLength": 240 },
      "level": { "type": "string", "enum": ["info", "success", "warning", "error"], "default": "info" },
      "duration_ms": { "type": "integer", "minimum": 2000, "maximum": 30000, "default": 5000 },
      "speak": { "type": "boolean", "default": false }
    }
  },
  "outputSchema": {
    "type": "object",
    "additionalProperties": false,
    "required": ["delivered", "card_id", "channel"],
    "properties": {
      "delivered": { "type": "boolean" },
      "card_id": { "type": ["string", "null"] },
      "channel": { "type": "string", "enum": ["tv_card", "system_notification", "toast"] }
    }
  },
  "error_codes": ["INVALID_ARGUMENT", "NOT_SUPPORTED_BACKEND", "TIMEOUT", "INTERNAL"],
  "audit": { "event": "tool.ui.notify", "redact": [] }
}
```

### 5.5 `screen.observe`

```json
{
  "name": "screen.observe",
  "version": "1.0.0",
  "description": "观察当前前台应用并返回有限的 UI 文本/控件摘要，用于确认界面与搜索结果；默认不截图，截图需单独确认。",
  "risk": "R1",
  "risk_rules": [{ "when": "include_screenshot == true", "risk": "R2" }],
  "permissions": ["screen.observe", "screen.capture.ephemeral"],
  "confirm": "auto",
  "timeout_ms": 5000,
  "async": false,
  "idempotency": "none",
  "backends": { "android": "native", "linux": "adapter" },
  "availability": { "modes": ["normal", "game"], "profiles": ["tv-appliance", "tv-lite", "linux-box", "handheld-game"] },
  "inputSchema": {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "include": { "type": "array", "uniqueItems": true, "items": { "type": "string", "enum": ["app", "text", "controls"] }, "default": ["app", "text"] },
      "max_nodes": { "type": "integer", "minimum": 1, "maximum": 200, "default": 80 },
      "include_screenshot": { "type": "boolean", "default": false }
    }
  },
  "outputSchema": {
    "type": "object",
    "additionalProperties": false,
    "required": ["observed_at", "app", "texts", "controls", "truncated", "screenshot_ref"],
    "properties": {
      "observed_at": { "type": "string", "format": "date-time" },
      "app": {
        "type": "object", "additionalProperties": false, "required": ["package", "title"],
        "properties": { "package": { "type": ["string", "null"] }, "title": { "type": ["string", "null"] } }
      },
      "texts": { "type": "array", "maxItems": 80, "items": { "type": "string", "maxLength": 200 } },
      "controls": {
        "type": "array", "maxItems": 40,
        "items": { "type": "object", "additionalProperties": false, "required": ["role", "label"], "properties": { "role": { "type": "string" }, "label": { "type": "string", "maxLength": 80 }, "enabled": { "type": "boolean" } } }
      },
      "truncated": { "type": "boolean" },
      "screenshot_ref": { "type": ["string", "null"], "description": "5 分钟过期的本地临时引用，不直接返回图片字节" }
    }
  },
  "error_codes": ["INVALID_ARGUMENT", "PERMISSION_DENIED", "CONFIRM_REQUIRED", "NOT_SUPPORTED_BACKEND", "TIMEOUT", "CANCELLED"],
  "audit": { "event": "tool.screen.observe", "redact": ["screenshot_ref"] }
}
```

### 5.6 `settings.set`

```json
{
  "name": "settings.set",
  "version": "1.0.0",
  "description": "修改 Wi-Fi、蓝牙、网络或显示/声音设置；密码只写不读，修改网络代理/DNS 或连接新网络会被升级为管理员确认。",
  "risk": "R2",
  "risk_rules": [
    { "when": "domain == 'network' && key in ['proxy', 'dns']", "risk": "R3" },
    { "when": "domain == 'wifi' && key == 'connect' && ssid_known == false", "risk": "R3" }
  ],
  "permissions": ["settings.write", "settings.network.write"],
  "confirm": { "policy": "confirm", "channels": ["tv_card", "remote", "mobile_admin"], "ttl_seconds": 30 },
  "timeout_ms": 5000,
  "async": false,
  "idempotency": "optional",
  "backends": { "android": "native", "linux": "adapter" },
  "availability": { "modes": ["normal"], "profiles": ["tv-appliance", "tv-lite", "linux-box"] },
  "inputSchema": {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": false,
    "required": ["domain", "key", "value"],
    "properties": {
      "domain": { "type": "string", "enum": ["wifi", "bluetooth", "network", "display", "sound"] },
      "key": { "type": "string", "enum": ["enabled", "connect", "airplane_mode", "proxy", "dns", "theme", "volume_limit"] },
      "value": { "oneOf": [{ "type": "boolean" }, { "type": "string", "maxLength": 128 }, { "type": "integer", "minimum": 0, "maximum": 100 }] },
      "ssid": { "type": "string", "maxLength": 64 },
      "password": { "type": "string", "maxLength": 128, "writeOnly": true, "description": "仅用于本次连接，不进入日志、记忆或返回值" }
    },
    "allOf": [
      { "if": { "properties": { "domain": { "const": "wifi" }, "key": { "const": "connect" } } }, "then": { "required": ["ssid", "password"] } }
    ]
  },
  "outputSchema": {
    "type": "object",
    "additionalProperties": false,
    "required": ["applied", "changed", "domain", "key", "effective"],
    "properties": {
      "applied": { "type": "boolean" },
      "changed": { "type": "boolean" },
      "domain": { "type": "string" },
      "key": { "type": "string" },
      "effective": { "type": "object", "description": "生效后的非敏感值摘要" },
      "backend": { "type": "string", "enum": ["android", "linux"] }
    }
  },
  "error_codes": ["INVALID_ARGUMENT", "CONFIRM_REQUIRED", "CONFIRM_TIMEOUT", "PERMISSION_DENIED", "NOT_SUPPORTED_BACKEND", "UPSTREAM_ERROR", "INTERNAL"],
  "audit": { "event": "tool.settings.set", "redact": ["password", "value"] }
}
```

### 5.7 `source.refresh`

```json
{
  "name": "source.refresh",
  "version": "1.0.0",
  "description": "刷新已配置同步源的元数据或执行更新；check 只检查，apply_updates 对 FreeTV 自身或已知应用常规更新需普通确认，对整机系统 OTA 或未知包强制升级为管理员确认，任务异步执行。",
  "risk": "R1",
  "risk_rules": [
    { "when": "mode == 'apply_updates' && resolved.package_kind in ['freetv', 'known_app']", "risk": "R2" },
    { "when": "mode == 'apply_updates' && resolved.package_kind in ['system_ota', 'unknown']", "risk": "R3" }
  ],
  "permissions": ["source.refresh", "source.update.install"],
  "confirm": "auto",
  "timeout_ms": 30000,
  "async": { "supported": true, "returns_job_id": true, "cancellable": true, "progress_events": ["source.refresh.progress"] },
  "idempotency": "required",
  "backends": { "android": "adapter", "linux": "adapter" },
  "availability": { "modes": ["normal"], "profiles": ["tv-appliance", "tv-lite", "linux-box"] },
  "inputSchema": {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": false,
    "required": ["source_id"],
    "properties": {
      "source_id": { "type": "string", "pattern": "^[a-z0-9][a-z0-9._-]{1,63}$" },
      "mode": { "type": "string", "enum": ["check", "apply_updates"], "default": "check" },
      "force": { "type": "boolean", "default": false }
    }
  },
  "outputSchema": {
    "type": "object",
    "additionalProperties": false,
    "required": ["accepted", "job_id", "source_id", "mode"],
    "properties": {
      "accepted": { "type": "boolean" },
      "job_id": { "type": "string" },
      "source_id": { "type": "string" },
      "mode": { "type": "string", "enum": ["check", "apply_updates"] },
      "requires_confirmation": { "type": "boolean" }
    }
  },
  "error_codes": ["INVALID_ARGUMENT", "NOT_FOUND", "CONFIRM_REQUIRED", "CONFIRM_TIMEOUT", "POLICY_BLOCKED", "BUSY", "UPSTREAM_ERROR", "TIMEOUT", "CANCELLED"],
  "audit": { "event": "tool.source.refresh", "redact": [] }
}
```

### 5.8 `game.launch`

```json
{
  "name": "game.launch",
  "version": "1.0.0",
  "description": "阶段 0/1 拉起已安装的外置 RetroArch 运行指定游戏；后续可扩展独立 Game Host。不负责安装模拟器核心或下载 ROM。",
  "risk": "R1",
  "permissions": ["game.launch"],
  "confirm": "auto",
  "timeout_ms": 15000,
  "async": false,
  "idempotency": "required",
  "backends": { "android": "adapter", "linux": "adapter" },
  "availability": { "modes": ["normal", "game"], "profiles": ["handheld-game", "linux-box", "tv-appliance"] },
  "inputSchema": {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": false,
    "required": ["game_id"],
    "properties": {
      "game_id": { "type": "string", "pattern": "^[A-Za-z0-9._:-]{1,128}$" },
      "frontend": { "type": "string", "enum": ["auto", "retroarch", "android_app"], "default": "auto" },
      "core": { "type": "string", "pattern": "^[a-z0-9_]{2,40}$" },
      "input_profile": { "type": "string", "pattern": "^[a-z0-9_-]{2,40}$" }
    }
  },
  "outputSchema": {
    "type": "object",
    "additionalProperties": false,
    "required": ["session_id", "game_id", "frontend", "state"],
    "properties": {
      "session_id": { "type": "string" },
      "game_id": { "type": "string" },
      "frontend": { "type": "string", "enum": ["retroarch", "android_app"] },
      "state": { "type": "string", "enum": ["launching", "running"] },
      "input_profile": { "type": ["string", "null"] }
    }
  },
  "error_codes": ["INVALID_ARGUMENT", "NOT_FOUND", "NOT_SUPPORTED_BACKEND", "UPSTREAM_ERROR", "TIMEOUT", "CANCELLED"],
  "audit": { "event": "tool.game.launch", "redact": [] }
}
```

## 6. 与现有开源组件的映射

| 组件/生态 | 工具如何落到后端 | 工具示例 | 边界/许可注意 |
| --- | --- | --- | --- |
| sherpa-onnx | 不直接映射为业务工具；作为 `Input Gateway` 的 KWS/ASR Provider 与 `Feedback` 的 TTS Provider；语音配置经 `settings`/模块开关控制 | （无直接 tool，供 `tts.speak` 后端可选） | 模型文件单独许可与下载校验；离线运行 |
| scrcpy | `debug.scrcpy.session` 启动独立进程，限时/可审计；不暴露任意投屏控制给普通会话 | `debug.scrcpy.session` | AGPL，外置二进制独立进程，不链接进核心 |
| ya-webadb / ADB | 调试配对、日志、白名单设备操作走独立 adapter/外置进程；仅调试模式管理员授权 | `debug.adb.pair`、`debug.cmd.run_allowlisted` | 禁止自由 shell 拼接；ADB key 不落普通配置 |
| androidtvremote2 | Android TV 遥控/按键/输入源适配，封装为设备能力后端 | `device.send_key`、`device.set_input` | 配对凭据放安全存储；仅局域网 |
| LtvLauncher | 提供 TV 桌面/卡片宿主与焦点管理；`ui.notify`/`ui.show_result` 通过桌面事件协议渲染 | `ui.notify`、`ui.show_result` | GPL-3.0，作为独立 APK/进程集成，不把其代码链接进核心 |
| phonebox | 旧手机作副屏/遥控/Widget 交互参考与可选适配器；配对/远程 UI 通道 | 远程输入、`ui.show_result` 回调 | MIT；无 root 设计原则可借鉴；不作为核心依赖 |
| TVBox / FongMi | 媒体聚合与播放器后端：通过深链/Intent 或适配 API 接 `media.search*`、`media.channel_*` | `media.search`、`media.search_play`、`media.channel_play` | 独立应用/进程；用户自配源合规自负，不内嵌抓取/破解 |
| Jellyfin | REST API adapter：搜索、媒体库、播放控制、投屏目标 | `media.library_search`、`media.playback_control`、`media.cast` | API key 安全存储；不把媒体库元数据默认上云 |
| Kodi | JSON-RPC adapter：搜索、播放控制、输入源/应用启动 | `media.search`、`media.playback_control`、`app.launch` | 仅局域网访问，认证凭据安全存储 |
| Waydroid | Linux 后端运行 Android 容器时的桥接：启动/控制 Android 应用，或通过其网络端口连到容器内 `freetv-agentd` | `app.list`、`app.launch`、`device.send_key` | 保持独立容器/进程；Android 内权限与宿主权限分别授权 |
| Obtainium 类同步源 | 源配置/检查/更新 adapter：解析发布源、下载校验、调用系统安装器；异步任务 | `source.*`、`app.install` | 来源白名单、HTTPS/哈希/签名校验；不静默更新 |
| EmuELEC / Batocera / Lakka + RetroArch / EmulationStation / Pegasus | 阶段 0/1 由 adapter 经 Intent/命令行拉起已安装的外置 RetroArch，不引入 ES/Pegasus；后续按需引入独立 GPL Game Host 与可选前端，详见 [`gaming.md`](./gaming.md) | `game.library.*`、`game.launch`、`game.session.control`、`game.controller.*` | 组件逐项核 License；GPL/混合许可外置隔离，Recalbox 原创代码不复用 |
| Orca Runtime | Linux/PC 盒子内置 `orca serve` 作控制面；通过 MCP server 接入 FreeTV Registry 允许的内置工具；Android 只按需连回本机/局域网 Orca | 全部内置/白名单工具 | 外部调用仍经设备本地 Policy；不因调用方是 Orca 跳过确认 |

## 7. 阶段 0 Tool 最小集与验收

阶段 0 在 Android TV AVD 中实现 7 个工具（5–8 上限内），全部经统一 Registry/Policy/审计；真实系统能力与 mock 混合，不要求 root/真实账号。

| Tool | 阶段 0 实现 | 验收标准 |
| --- | --- | --- |
| `app.launch` | 真实启动 AVD 内 `org.freetv.mockbili`（或 mock Activity）；Linux 返回 unsupported | 传入正确包名后 `foreground=true`；未知包名返回 `NOT_FOUND` |
| `media.search_play` | mock B 站 Activity 接收 `ACTION_SEARCH` Intent，高置信场景显示“正在搜索：<query>”后直接进入播放态；模糊查询返回 2 个候选 | 高置信“流浪地球”直接播放最佳结果（`status=playing`）；模糊查询返回 `candidates_ready` 与候选列表，用户说“第二个”后按 `selection_index=2` 播放 |
| `device.set_volume` | 调 Android `AudioManager`（模拟器可验证）；Policy 阈值 80 升级 R2 | 20 自动成功并读回；95 返回 `CONFIRM_REQUIRED`，未确认前值不变，确认后生效 |
| `ui.notify` | 发系统通知/应用内卡片事件并写审计 | 收到 `delivered=true`，通知/卡片内容与入参一致 |
| `screen.observe` | 读取 mock 页面文本节点（Accessibility/预置节点），返回摘要；可选截屏引用用临时 token | 返回当前包名与“正在搜索：流浪地球”；`include_screenshot=true` 触发确认且原图不出设备 |
| `settings.set` | mock adapter 保存键值并模拟网络状态；实际系统设置不接真机 | 修改蓝牙/网络触发 R2 确认；密码字段在审计中显示 `***`；Wi-Fi 密码查询被拒绝 |
| `source.refresh` | mock 异步任务：分 3 段进度 1–2 秒后返回更新结果；支持 `task.cancel`；mock 源区分已知应用更新与整机 OTA/未知包 | `check` 自动完成；已知应用 `apply_updates` 为 R2 普通确认；整机 OTA/未知包升 R3 管理员手机端确认；取消后状态为 `cancelled` |

**阶段 0 统一验收**：

1. `tools/list` 返回上述 7 个工具的 Schema 与版本，非法参数在调用前被 JSON Schema 拒绝（`INVALID_ARGUMENT`）。
2. 每次调用生成审计事件，包含 `trace_id/session_id/actor/tool/version/risk/decision/args_redacted/result_status/latency_ms`。
3. 确认流程可被脚本驱动：`CONFIRM_REQUIRED` → 模拟管理员手机端确认/拒绝 → 执行或 `PERMISSION_DENIED/CONFIRM_TIMEOUT`；R3 备用电视随机码通道默认关闭。
4. 异步任务可查询/取消，结果幂等（相同 `idempotency_key` 不重复执行副作用）。
5. 关掉 mock 后端时返回 `NOT_SUPPORTED_BACKEND`，不崩溃、不绕过 Policy。

## 8. 评审结论与实施默认项

用户评审已拍板，完整决策与理由见 [`../../ledger/decisions.md`](../../ledger/decisions.md)「Agent / 游戏系统设计评审定稿」；与本文件直接相关的结论：

1. **`media.search_play` 默认行为**：高置信匹配时直接播放最佳结果；模糊或多候选时列出候选，用户说第几个后再播放。
2. **应用安装与同步更新风险**：`app.install`（特别是侧载 APK）为 **R3 管理员强确认**；`apply_updates` 中 FreeTV 自身或已知应用常规更新为 **R2 普通确认**；整机系统 OTA 或未知包为 **R3**。
3. **高危确认通道**：R3 以管理员手机端确认为主；电视端随机码 + 遥控器备用且默认关闭、需单独开启；R4 始终禁止。
4. **外部 MCP**：阶段 0–2 只开放内置工具，不接第三方外部 server；保留 FreeTV 以 MCP server 向 Orca 暴露工具；后续按需只读白名单 + 管理员逐项授权。
5. **游戏集成**：阶段 0/1 用 `game.launch` 拉起已安装的外置 RetroArch；独立 GPL Game Host 放后续阶段 B；阶段 0/1 Linux 不引入 ES/Pegasus；入口统一 FreeTV 游戏库；首批核心 NES/SNES/GBA/世嘉 MD/PS1，PSP/N64 待真机验证后再定。

**实施默认项（不改变上述方向）**：音量超过 80 需确认；调试类 `debug.cmd.run_allowlisted` / `debug.scrcpy.session` 保持仅调试模式动态注册、默认不暴露给常驻会话。

**遗留待定项**：首个游戏真机尚未指定，阶段 0 用 AVD/QEMU，阶段 1 前选定一台真机，不在设计中写死机型。
