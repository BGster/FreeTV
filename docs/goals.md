# FreeTV 项目目标

> 一句话：做一版可用且好用的开源 AI TV 系统，内置助手「小飞」。
> 当前原则（2026-12-26）：**Linux TV 为主线，在 macOS 的 Linux VM 中运行和验收，并按需移植迷你主机/树莓派；最小开发、复用成熟开源组件、不重复造轮子。**
> 分支与发布：`feature/<slug>` → `develop` → `master`，默认发布主干为 **`master`**；`develop → master`、建 PR、tag 与部署由用户当次显式触发。

## 1. 定位

- **当前载体**：macOS 宿主机上的 Ubuntu Linux VM；后续按真实需求移植迷你主机、树莓派、Armbian 或旧手机。
- **形态**：以 Kodi 为 TV UI/媒体中心，以本地「小飞」运行时连接 AI 指令和真实设备能力，而不是自研完整 Launcher。
- **策略**：复用 Kodi/mpv、RetroArch、Lima、Python 标准库及既有 FreeTV 五工具网关；云端默认关闭。
- **目标**：高自由度、高易用性、高兼容性；每一阶段都必须有真实运行证据。

## 2. 当前能力地图

1. **AI 助手「小飞」与 Agent 组合栈**
   - 默认文本/遥控/Fcitx5 上屏文本/WAV 语音入口；离线确定性中文 Planner 可独立工作。
   - 已形成 **Magpie → Pi Agent → Orca** 三层组合栈，逐层状态与降级可见，失败自动回退 `scripted`；云端（默认关闭、显式开启）保留为后续选项。
   - 当前只开放 5 个工具：`app.launch`、`media.search_play`、`device.set_volume`、`ui.notify`、`screen.observe`。
2. **Linux TV 系统与真实画面（主线）**
   - Lima VM 一键创建、provision、启动和验收；Kodi 在 Xvfb/软件 GL 中真实运行，`x11vnc` + `websockify` 提供 noVNC 实时画面（宿主机 `127.0.0.1:6080`），Web 控制台主屏直接内嵌。
   - 本地媒体搜索/播放、音量、通知与状态读取通过 Kodi JSON-RPC 完成；mpv 是白名单兜底。
   - 媒体库与播放扩展：本地多目录、真实网络 IPTV（健康巡检缓存 `iptv-health.json`、上游失败回退、连续失败隔离与恢复、按延迟排序）、Jellyfin 分页浏览/音轨字幕流/播放进度与音轨字幕控制。
3. **遥控、手柄与语音入口**
   - CLI、MCP stdio 与无框架 Web 一体化 TV 控制台（宿主机 `127.0.0.1:8090`），集成 Google TV G9N9N 造型遥控器 UX 与 Xbox / Switch / PlayStation 三套手柄 UX，支持手机尺寸访问。
   - 语音已闭环：Fcitx5 豆包语音输入（含 arm64 源码构建指引与配置校验）+ 按需 WAV 离线语音（命令式 ASR + espeak-ng/命令式 TTS）；原始语音不落审计。手机独立 App 尚未启动。
4. **游戏与媒体生态**
   - RetroArch 已接入 Linux VM：自制开源 NES homebrew、TV↔游戏模式切换、统一 Xvfb `:99` 画面联动；提供安全 ROM 目录扫描（白名单扩展名、核心映射、SHA256）与 RetroArch `.state`/`.srm` 存档状态管理。
   - IPTV、Jellyfin 已可用；TVBox/FongMi、在线影视搜索、同步源等按需各写薄适配器，不一次铺开。
5. **Android 第二后端（归档保留）**
   - 既有 Android Demo、ADB/Intent transport、AVD 脚本和测试保留，不删除、不改变行为。
   - Android 不再是当前主线；只有明确设备需求才重新激活其迭代。
6. **最小扩展接口**
   - 保留 `Planner`、静态 manifest + JSON Schema 的 `Tool Gateway`、`DeviceTransport` 三个真实扩展点。
   - Linux 与 Android 共用五工具语义，但使用各自白名单 manifest；不预建通用插件平台。

```mermaid
flowchart LR
    U[文本 / WAV 语音 / Fcitx5 上屏文本 / Web Remote / G9N9N 遥控器 / 手柄 / MCP] --> P[scripted 或 Magpie→Pi→Orca 组合栈]
    P --> G[五工具 Gateway + Policy + Audit]
    G --> L[Linux DeviceTransport]
    L --> K[Kodi / mpv / 本地媒体 / 真实 IPTV / Jellyfin]
    L --> V[noVNC 实时画面 :6080]
    L --> R[RetroArch 游戏与 ROM/存档管理]
    G -.归档保留.-> A[Android ADB / Intent 第二后端]
```

## 3. 设计原则

- **最小可用优先**：先让文字/语音/遥控指令转化为可观察的真实播放、音量和通知，再扩生态。
- **复用成熟开源项目**：保留许可声明；Kodi、RetroArch 等 GPL 组件作为独立进程/外置服务集成，不复制其代码。
- **安全边界本地兜底**：不信任模型或 HTTP 调用方自报风险；R0/R1 自动，R2 本机终端确认并超时拒绝，R3 不注册，R4 永久禁止；ROM/存档操作拒绝路径穿越与符号链接。
- **离线可用**：本地媒体、scripted Planner、CLI、MCP 与 Web Remote 不依赖云服务；上游 IPTV/远端故障优先复用本地健康缓存。
- **真实证据**：host fake 只能证明契约，不能冒充 VM/硬件验收；每次主链路保存原始日志和 JSONL 审计。
- **开源协作**：决定、理由、否决方案和验证边界写入 `ledger/` 与 `docs/`，凭据只写键名。

## 4. 里程碑（触发器驱动）

- **Linux VM 首版（已完成）**：一键 provision；真实 Kodi/本地媒体；五工具 + Policy/R2/Audit；中文 Planner、CLI、MCP、Web Remote；host 与 guest 自动化验收。
- **真实 TV 体验与内容生态（已完成主体）**：noVNC 实时画面、一体化控制台、真实 IPTV 与健康缓存降级、Jellyfin 分页/音轨字幕/播放控制、Fcitx5 豆包语音 + WAV 语音、Magpie→Pi→Orca Agent 组合栈、RetroArch 游戏与 ROM/存档管理、G9N9N 遥控器 + 三平台手柄 UX。
- **下一阶段（真实使用反馈后）**：补齐 Jellyfin 转码/账号体系、在线影视搜索与可选媒体生态；打磨手机端与实体遥控/手柄硬件适配。
- **真实硬件（选定设备后）**：先检查显示输出、GPU 硬解、音频、遥控与电源，再做最小移植；不预建机型矩阵。
- **Android（归档第二后端）**：保留既有 host fake/AVD 验证成果；只有明确 Android 设备需求才恢复开发。
