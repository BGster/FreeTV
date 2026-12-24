# FreeTV Tool 系统设计（最小集与按需扩展稿）

> 状态：2026-12-21 按「最小开发、降低复杂度」收敛，取代前版数十个工具与完整 schema 清单。当前只定义**阶段 0 的 5 个最小工具**及最小统一契约；其余分组仅保留“按需再加”的候选，不实现、不进入阶段 0 验收。
> 当前实现（2026-12-24）：五工具契约与 Policy 边界复用到 Linux VM 主线；Linux 使用 `manifest.linux.json` 与 Kodi JSON-RPC，Android 文件保留为归档后端。运行方式见 [`../runbooks/linux-vm-tv.md`](../runbooks/linux-vm-tv.md)。
> 关联：[`agent-runtime.md`](./agent-runtime.md)、[`gaming.md`](./gaming.md)、[`../../ledger/decisions.md`](../../ledger/decisions.md)。

## 1. 结论先行

- **阶段 0 只有 5 个工具**：`app.launch`、`media.search_play`、`device.set_volume`、`ui.notify`、`screen.observe`。够跑通「打开 B 站搜流浪地球」一条离线闭环即可。
- **内部静态清单 + MCP 边界**：canonical 名称用点号，MCP/OpenAI 导出名将 `.` 换成 `_`（如 `app.launch` → `app_launch`）；一份 JSON Schema 同时生成 MCP 工具与 OpenAI function 定义。阶段 0 由宿主机薄网关通过 MCP stdio 暴露给 Orca，脚本 Planner 走同语义 CLI。
- **Policy 在本地，不交给模型**：风险等级、确认升级规则、工具白名单写死在本地 manifest；Planner/LLM 只提交参数，不能自报风险或跳过确认。
- **确认先人工，不造 App**：R0/R1 自动；R2 由宿主机终端 `confirm` 命令人工确认；R3 阶段 0–1 不注册、直接拒绝，阶段 2+ 再设计；R4 永禁。
- **不接第三方外部 MCP（阶段 0–2）**；游戏不在当前范围，不设 `game.*` 工具（直接使用 RetroArch 官方 MCP 属用户手动行为，见 [`gaming.md`](./gaming.md)）。

## 2. 最小 Tool 接口规范

### 2.1 工具元数据（静态 manifest）

每个工具注册项只保留执行与治理必需的字段：

| 字段 | 说明 |
| --- | --- |
| `id` / `version` | canonical 名（`^[a-z][a-z0-9]*(\.[a-z][a-z0-9_]*)+$`）与语义化版本；导出名由 `id.replace(".", "_")` 得到 |
| `title` / `description` | 中文/英文短说明，供 Planner 理解用途与边界；不写实现细节 |
| `input_schema` / `output_schema` | JSON Schema Draft 2020-12；输入 `additionalProperties: false` |
| `risk` | 基线风险等级 `R0`–`R4` |
| `risk_escalation` | 可选静态规则，如参数超过阈值升级风险；只支持声明式比较，不接受脚本 |
| `permissions` | 所需权限标签（如 `app.launch`、`audio.write`、`ui.observe`）；供宿主机审计与未来 Android 权限映射，阶段 0 不做运行时授权框架 |
| `confirmation` | `auto` 或 `manual`；R2 必须 `manual` |
| `timeout_ms` / `idempotent` | 默认执行超时；是否语义幂等 |
| `backends` | 支持后端，阶段 0 固定为 `["android-adb"]`；Linux 等后续再加 |
| `handler` | 本地实现绑定（进程内注册的固定适配函数），不是用户可传参数 |

### 2.2 调用信封与返回

调用（MCP/CLI 内部统一结构）：

```json
{
  "protocol": "freetv-tool/0.1",
  "call_id": "7f4c2e9a-6b1a-4d7e-9d07-2a5d0a8c1e11",
  "trace_id": "turn-20261221-0001",
  "session_id": "sess-0001",
  "tool": "device.set_volume",
  "version": "1.0.0",
  "arguments": { "volume": 20, "stream": "media" },
  "actor": { "type": "user", "id": "remote" },
  "context": { "source": "scripted|voice|text|orca", "locale": "zh-CN" }
}
```

成功返回 `{"ok":true,"call_id":"...","tool":"...","version":"1.0.0","data":{...},"meta":{"backend":"android-adb","latency_ms":123}}`；失败返回 `{"ok":false,"call_id":"...","error":{"code":"...","message":"...","user_message":"...","retryable":false,"details":{...}}}`。`message` 面向日志，`user_message` 简短可播报，不含路径、token 或堆栈。

### 2.3 同步/异步、超时、幂等与错误码

- **阶段 0 全部同步短调用**（≤8s），不建任务队列/异步任务框架；底层耗时操作以后需要时再加 `202 Accepted + task_id` 协议扩展。
- **超时与取消**：默认单工具 8s；Planner 取消时网关中止尚未开始的调用并记录 `CANCELLED`。写操作超时不得自动重放；只读/幂等调用是否重试由 Planner 显式决定并沿用同一 `call_id`。
- **幂等**：`app.launch`、`device.set_volume`、`screen.observe` 语义幂等；`media.search_play` 对同一 `(provider, query, selection_index)` 幂等；`ui.notify` 非幂等（同 `call_id` 在网关去重窗口内只投递一次）。
- **阶段 0 错误码**：`INVALID_ARGUMENT`、`UNSUPPORTED_BACKEND`、`NOT_FOUND`、`PERMISSION_DENIED`、`POLICY_BLOCKED`、`CONFIRM_REQUIRED`、`CONFIRM_DENIED`、`CONFIRM_EXPIRED`、`TIMEOUT`、`CANCELLED`、`CONFLICT`、`INTERNAL`。仅 `TIMEOUT`/`CONFLICT` 可标记 `retryable:true`，且写操作仍不自动重试。
- **确认协议（R2）**：网关不执行，返回 `CONFIRM_REQUIRED`，`details` 含 `confirm_id`、`expires_at` 与待执行参数摘要；操作用 `freetv-tool confirm <confirm_id> --approve|--deny` 在宿主机终端确认（默认有效 30s）。批准后调用方用**完全相同参数**重试一次，网关校验批准记录、参数哈希与过期时间后消费并执行；拒绝/过期返回对应错误码。不建手机确认 App、随机码配对或多端确认服务。

### 2.4 发现与版本化

- 阶段 0 工具清单随网关代码静态打包；启动时校验 manifest（重名、Schema、风险/确认配置不变量），`tools/list` 只返回当前已启用工具（阶段 0 即上述 5 个）。
- `version` 遵循 semver；新增可选字段升 minor，删除/语义变化升 major。审计记录实际 `tool + version`。不做动态插件注册/热加载；后续扩展仍先改静态清单。
- **MCP / OpenAI 取舍**：不另造 MCP server 框架，采用「内部 canonical manifest → 适配导出」。MCP 使用 `tools/list`（`inputSchema`）与 `tools/call`；OpenAI tools 使用 `tools:[{"type":"function","function":{"name":"app_launch","description":"...","parameters":{...}}}]`。点号转下划线只做传输层命名适配，参数仍由本地 Schema 校验。

## 3. 阶段 0 最小工具清单（唯一实现范围）

| Tool | 能力 | 输入要点 | 输出要点 | 风险/确认 | 阶段 0 后端 | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| `app.launch` | 启动白名单已安装应用 | `app_id`（仅 `mock_bilibili`）；可选白名单 `route` | 是否前台、应用显示名、mock 包名 | R1 自动 | Android AVD（`am start` + Intent） | 不接受任意包名/Intent URI |
| `media.search_play` | 在 mock 媒体 App 搜索并播放/列出候选 | `query`、`provider`、可选 `selection_index`、`autoplay` | `playing` 或 `candidates_required` + 候选列表 | R1 自动 | Android AVD（Intent extra → mock B 站 Activity） | 内容全为本地 fixture，不联网 |
| `device.set_volume` | 设置媒体/通知/闹钟流音量 | `volume` 0–100、`stream` | 设置后音量、旧值、流类型 | 基线 R1；`volume > 80` 升 R2 需人工确认 | Android AVD（Demo App `AudioManager`，ADB 触发） | 不依赖 root/隐藏 API |
| `ui.notify` | 电视卡片/通知 + 可选 TTS 播报 | `text`（≤200 字）、`speak`、`kind`、`duration_ms` | 投递方式、是否播报、sink、message_id | R1 自动 | Android AVD（Demo App 展示 + 系统 TTS；失败可降级日志 sink） | 不接收文件路径/富媒体 |
| `screen.observe` | 只读感知当前应用与页面文本摘要 | `detail`（`summary`/`ui_text`）、`max_nodes` | 当前应用/页面状态、文本节点、是否截断 | R0 自动 | Android AVD（Demo App 调试输出或 `uiautomator dump`） | 阶段 0 不截屏、不持久化原始文本 |

## 4. 权限模型与确认矩阵（最小版）

| 等级 | 阶段 0 行为 | 确认/约束 | 例子 |
| --- | --- | --- | --- |
| `R0` | 自动、记审计 | 仅只读非敏感字段 | `screen.observe` |
| `R1` | 自动、记审计 | 参数白名单内、可逆、影响当前界面/播放/音量 ≤80 | `app.launch`、`media.search_play`、`ui.notify`、`device.set_volume(≤80)` |
| `R2` | 挂起等宿主机终端人工确认，30s 超时拒绝 | 用户/操作者明确批准后同参数重试一次 | `device.set_volume(>80)`；后续设置修改 |
| `R3` | **阶段 0–1 不注册、不可调用**，`POLICY_BLOCKED` | 阶段 2+ 按真实需求再定人工/管理员确认，不预建手机 App | 安装/卸载/侧载、整机 OTA、任意文件删除、受控调试/日志 |
| `R4` | **永远禁止 Agent** | 仅外置工具由用户人工操作 | 任意 shell/root、刷机、恢复出厂、凭据访问、支付 |

所有权限标签只是审计/校验元数据；阶段 0 不实现独立授权中心。约束：模型不能改变工具 manifest 或风险升级规则；`app_id`、`provider`、`stream` 均用枚举/白名单；任何未注册工具名直接拒绝并审计。

## 5. 五个工具的完整接口 Schema

以下为 `input_schema` / `output_schema` 的权威定义（JSON Schema Draft 2020-12）；字段与 §3 表格和 §6 验收一致。

### 5.1 `app.launch`（v1.0.0，R1，timeout 8000ms，idempotent）

```json
{
  "id": "app.launch",
  "description": "启动已安装且在 FreeTV 白名单中的应用。阶段0仅支持 mock_bilibili。",
  "risk": "R1",
  "permissions": ["app.launch"],
  "confirmation": "auto",
  "backends": ["android-adb"],
  "input_schema": {
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "app_id": { "type": "string", "enum": ["mock_bilibili"], "description": "白名单应用标识" },
      "route": { "type": "string", "enum": ["home", "search"], "description": "白名单入口，默认 home" }
    },
    "required": ["app_id"]
  },
  "output_schema": {
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "launched": { "type": "boolean" },
      "app_id": { "type": "string" },
      "display_name": { "type": "string" },
      "package": { "type": "string" },
      "foreground": { "type": "boolean" }
    },
    "required": ["launched", "app_id", "display_name", "package", "foreground"]
  }
}
```

### 5.2 `media.search_play`（v1.0.0，R1，timeout 8000ms，幂等按参数）

```json
{
  "id": "media.search_play",
  "description": "在指定媒体应用中搜索关键词；高置信匹配可直接播放，多候选时返回候选等待用户选择。",
  "risk": "R1",
  "permissions": ["media.play"],
  "confirmation": "auto",
  "backends": ["android-adb"],
  "input_schema": {
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "query": { "type": "string", "minLength": 1, "maxLength": 80 },
      "provider": { "type": "string", "enum": ["mock_bilibili"], "default": "mock_bilibili" },
      "selection_index": { "type": "integer", "minimum": 1, "maximum": 20, "description": "候选序号；二轮澄清时使用" },
      "autoplay": { "type": "boolean", "default": true }
    },
    "required": ["query"]
  },
  "output_schema": {
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "status": { "type": "string", "enum": ["playing", "candidates_required"] },
      "provider": { "type": "string" },
      "query": { "type": "string" },
      "candidates": {
        "type": "array",
        "maxItems": 20,
        "items": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "index": { "type": "integer", "minimum": 1 },
            "title": { "type": "string" },
            "year": { "type": "integer" },
            "subtitle": { "type": "string" }
          },
          "required": ["index", "title"]
        }
      },
      "playback": {
        "type": "object",
        "additionalProperties": false,
        "properties": {
          "state": { "type": "string", "enum": ["playing"] },
          "title": { "type": "string" },
          "position_sec": { "type": "integer", "minimum": 0 }
        },
        "required": ["state", "title", "position_sec"]
      }
    },
    "required": ["status", "provider", "query"]
  }
}
```

### 5.3 `device.set_volume`（v1.0.0，R1，`volume > 80` 升 R2，timeout 5000ms，idempotent）

```json
{
  "id": "device.set_volume",
  "description": "设置设备音量。音量大于80需要用户人工确认。",
  "risk": "R1",
  "risk_escalation": [
    { "when": "arguments.volume > 80", "to": "R2", "reason": "高音量可能打扰他人" }
  ],
  "permissions": ["audio.write"],
  "confirmation": "auto",
  "backends": ["android-adb"],
  "input_schema": {
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "volume": { "type": "integer", "minimum": 0, "maximum": 100 },
      "stream": { "type": "string", "enum": ["media", "notification", "alarm"], "default": "media" }
    },
    "required": ["volume"]
  },
  "output_schema": {
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "volume": { "type": "integer", "minimum": 0, "maximum": 100 },
      "previous_volume": { "type": "integer", "minimum": 0, "maximum": 100 },
      "stream": { "type": "string", "enum": ["media", "notification", "alarm"] },
      "muted": { "type": "boolean" }
    },
    "required": ["volume", "previous_volume", "stream", "muted"]
  }
}
```

### 5.4 `ui.notify`（v1.0.0，R1，timeout 5000ms，非幂等但同 call_id 去重）

```json
{
  "id": "ui.notify",
  "description": "在电视上显示简短卡片/通知，并可选择语音播报。",
  "risk": "R1",
  "permissions": ["ui.notify", "audio.speak"],
  "confirmation": "auto",
  "backends": ["android-adb"],
  "input_schema": {
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "text": { "type": "string", "minLength": 1, "maxLength": 200 },
      "speak": { "type": "boolean", "default": false },
      "kind": { "type": "string", "enum": ["toast", "card", "log"], "default": "card" },
      "duration_ms": { "type": "integer", "minimum": 1000, "maximum": 10000, "default": 4000 }
    },
    "required": ["text"]
  },
  "output_schema": {
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "delivered": { "type": "boolean" },
      "kind": { "type": "string", "enum": ["toast", "card", "log"] },
      "spoke": { "type": "boolean" },
      "sink": { "type": "string", "enum": ["android-tts", "host-log"] },
      "message_id": { "type": "string" }
    },
    "required": ["delivered", "kind", "spoke", "sink", "message_id"]
  }
}
```

### 5.5 `screen.observe`（v1.0.0，R0，timeout 5000ms，idempotent）

```json
{
  "id": "screen.observe",
  "description": "只读获取当前前台应用与页面文本摘要，不截图、不持久化原始文本。",
  "risk": "R0",
  "permissions": ["ui.observe"],
  "confirmation": "auto",
  "backends": ["android-adb"],
  "input_schema": {
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "detail": { "type": "string", "enum": ["summary", "ui_text"], "default": "summary" },
      "max_nodes": { "type": "integer", "minimum": 1, "maximum": 100, "default": 40 }
    }
  },
  "output_schema": {
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "current_app": {
        "type": "object",
        "additionalProperties": false,
        "properties": {
          "app_id": { "type": "string" },
          "display_name": { "type": "string" },
          "package": { "type": "string" }
        },
        "required": ["package"]
      },
      "page": {
        "type": "object",
        "additionalProperties": false,
        "properties": {
          "title": { "type": "string" },
          "state": { "type": "string" }
        }
      },
      "ui_text": { "type": "array", "items": { "type": "string" }, "maxItems": 100 },
      "node_count": { "type": "integer", "minimum": 0 },
      "truncated": { "type": "boolean" },
      "captured_at": { "type": "string", "format": "date-time" }
    },
    "required": ["current_app", "node_count", "truncated", "captured_at"]
  }
}
```

## 6. 按需扩展的候选工具（全部不在阶段 0）

下列仅是未来按真实场景拆分的候选方向，**当前不提供 Schema、不实现、不注册、不进入验收**；每次新增都必须重新过一遍最小化评审并补风险/确认/审计。

| 分组 | 候选（仅名称与边界提示） | 默认安排 / 风险 |
| --- | --- | --- |
| 系统控制 | `device.set_brightness`、`device.set_input`、`device.keyevent`、`device.power` | 阶段 1+ 按需；`power` 关机/重启属 R3，阶段 2+ 再议 |
| 应用管理 | `app.list`、`app.stop`、`app.install`、`app.uninstall` | 列表可随阶段 1 需求加；安装/卸载/侧载为 R3，阶段 0–1 禁用 |
| 媒体与内容 | `media.pause/resume`、`media.cast`、`iptv.channel`、`library.search` | 阶段 1+ 逐个接；TVBox/FongMi、Jellyfin、Kodi 仅作后续适配器候选 |
| 设置与网络 | `settings.get/set`、Wi-Fi/蓝牙切换 | R2/R3；阶段 2+ 有真需求再做 |
| 同步源 | `source.list`、`source.refresh`（Obtainium 类自动同步） | 阶段 2+；涉及安装 APK 按 R3/管理员控制，不默认做自动更新框架 |
| 远程与调试 | 受白名单约束的日志快照；**不提供任意 shell/scrcpy 工具** | 调试能力仅人工外置工具；阶段 2+ 如确需受控日志再评估 R3 |
| 刷机与设备管理 | 无 Agent tool | 永远外置人工操作；不设计自动刷机/root/恢复出厂工具 |
| 视觉感知 | `visual.screenshot`（可选、显式授权） | 阶段 2+ 慎评；阶段 0 仅 `screen.observe` 文本摘要，不截屏 |
| 交互与提醒 | 更多卡片/弹窗、提醒事项 | 阶段 0 仅 `ui.notify`；提醒按阶段 2+ 真实需求加 |
| 记忆 | `memory.remember` 等白名单偏好 | 阶段 0 仅本地 `prefs.json`；阶段 2+ 再做显式记忆，禁止存凭据 |
| 游戏 | 无 `game.*` 工具 | 非重点；不写核心/适配器/插件，需要时用户手动用 RetroArch 官方 MCP |

**外部 MCP**：阶段 0–2 不接入第三方外部 MCP server；FreeTV 仅作为 MCP server 把内置工具开放给 Orca。未来若接入第三方 MCP，必须另立项做来源白名单、工具筛选、只读优先与逐项授权。

## 7. 与现有开源组件的映射

| 组件 | 阶段 0 关系 | 后续路径 |
| --- | --- | --- |
| ADB + Android Intent + 系统 TTS/AudioManager | **唯一真实后端**：`app.launch`/`media.search_play` 用固定 `am start` 模板；音量/通知/感知由最小 Demo App 暴露调试入口 | 真机阶段仍沿用；ADB 模板集中管理，禁止任意命令拼接 |
| Orca（`orca serve` + MCP + Bot） | 复用为 Planner/MCP 客户端与控制面；通过 MCP stdio 调 5 个工具 | 局域网 Orca 优先；云端只在用户显式开启时使用 |
| sherpa-onnx | 可选：宿主机把固定 WAV 转文本，不属 Tool 层 | 阶段 1+ 按键说话 ASR，无常驻 KWS 默认 |
| scrcpy / ya-webadb / androidtvremote2 | 不集成进 Agent；可人工用于排障 | 真机远程控制若有需求再评估作为传输适配器，受同一 Policy 限制 |
| LtvLauncher / phonebox | 不作为阶段 0 依赖 | 后续桌面/入口可借鉴，不作为核心框架 |
| TVBox / FongMi / Jellyfin / Kodi / Waydroid | 不接真实服务/账号；mock 媒体目录代替 | 按需各写薄适配器，GPL/第三方组件保持外置进程/独立安装 |
| RetroArch 官方 MCP | 不接入、不写适配层；需要时用户手动开启使用 | 游戏非重点，见 [`gaming.md`](./gaming.md) |
| 刷机/镜像工具 | 无映射 | 永远在 Agent 权限之外人工操作 |

## 8. 阶段 0 最小集验收

1. 网关/`tools/list` 只暴露上述 5 个工具；每个工具元数据完整且 Schema 自校验通过；不存在的工具名（含 `game.launch`、`debug.shell`）返回 `POLICY_BLOCKED` 或未知工具错误。
2. `app.launch(app_id="mock_bilibili", route="search")` + `media.search_play(query="流浪地球")` 使 AVD 中 mock B 站进入播放态；响应审计 `tool.result ok`；`selection_index=2` 可播放模糊候选第 2 项。
3. `device.set_volume(volume=20)` 自动生效并回读；`volume=95` 首次返回 `CONFIRM_REQUIRED` 且音量不变；终端 `confirm --approve` 后同参数重试生效一次，重复重试不重复扣/不重复执行；`--deny` 返回 `CONFIRM_DENIED`；超过 30s 返回 `CONFIRM_EXPIRED`。
4. `ui.notify(text="已在 B 站播放流浪地球", speak=true)` 在 AVD 展示卡片并触发系统 TTS/日志 sink；相同 `call_id` 重放不重复播报。
5. `screen.observe()` 在播放态返回当前前台包名/页面状态/文本摘要且不产生截图文件。
6. 审计字段完整、参数脱敏、无真实数据；以上均在断网环境由脚本复跑通过。

## 9. 待确认问题（不阻塞文档合并）

1. 阶段 0 是否接受「文本/按键注入为硬门禁 + 宿主机固定 WAV 离线 ASR 为可选」，还是要求阶段 0 必须内置连续语音输入？（推荐前者，后者留阶段 1 真机按键说话。）
2. 首个目标旧手机型号与验收时间点（阶段 1 入口前需定，用于验证 TV 输出、内存和系统 TTS）。
3. 阶段 1+ 是优先局域网 Orca 控制面，还是在 TV App 内嵌薄网关以脱离宿主机？（推荐先局域网 Orca，真机需要独立运行时再内嵌。）
