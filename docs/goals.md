# FreeTV 项目目标

> 一句话：做一版可用且好用的开源 AI TV 系统，内置助手「小飞」。
> 当前原则（2026-12-24）：**Linux TV 为主线，先在 macOS 的 Linux VM 中运行和验收；最小开发、复用成熟开源组件、不重复造轮子。**

## 1. 定位

- **当前载体**：macOS 宿主机上的 Ubuntu Linux VM；后续按真实需求移植迷你主机、树莓派、Armbian 或旧手机。
- **形态**：以 Kodi 为 TV UI/媒体中心，以本地「小飞」运行时连接 AI 指令和真实设备能力，而不是自研完整 Launcher。
- **策略**：复用 Kodi/mpv、Lima、Python 标准库及既有 FreeTV 五工具网关；云端默认关闭。
- **目标**：高自由度、高易用性、高兼容性；每一阶段都必须有真实运行证据。

## 2. 当前能力地图

1. **AI 助手「小飞」（当前重点）**
   - 默认文本/遥控入口，常驻唤醒关闭；离线确定性中文 Planner 可独立工作。
   - 规划链保持：本地确定性规则 → 可选本机/局域网 Orca → 云端（默认关闭、显式开启）。
   - 当前只开放 5 个工具：`app.launch`、`media.search_play`、`device.set_volume`、`ui.notify`、`screen.observe`。
2. **Linux TV 系统与播放器（主线）**
   - Lima VM 一键创建、provision、启动和验收；Kodi 在 Xvfb/软件 GL 中真实运行。
   - 本地媒体搜索、播放、音量、通知与状态读取通过 Kodi JSON-RPC 完成；mpv 是白名单兜底。
3. **遥控与远程入口**
   - 当前提供 CLI、MCP stdio 和无框架 Web Remote（宿主机 `127.0.0.1:8090`）。
   - 语音 ASR/TTS、按键说话与手机独立 App 延后；Web 页面已适配手机尺寸。
4. **媒体与生态（按需扩展）**
   - 首版使用 provision 生成的真实本地演示媒体，不伪装在线搜索。
   - IPTV、Jellyfin、TVBox/FongMi、同步源、真实影视库等后续各写薄适配器，不一次铺开。
5. **Android 第二后端（归档保留）**
   - 既有 Android Demo、ADB/Intent transport、AVD 脚本和测试保留，不删除、不改变行为。
   - Android 不再是当前主线；只有明确设备需求才重新激活其迭代。
6. **最小扩展接口**
   - 保留 `Planner`、静态 manifest + JSON Schema 的 `Tool Gateway`、`DeviceTransport` 三个真实扩展点。
   - Linux 与 Android 共用五工具语义，但使用各自白名单 manifest；不预建通用插件平台。

```mermaid
flowchart LR
    U[文本 / Web Remote / MCP] --> P[离线 scripted Planner]
    P --> G[五工具 Gateway + Policy + Audit]
    G --> L[Linux DeviceTransport]
    L --> K[Kodi / mpv / 本地媒体]
    G -.归档保留.-> A[Android ADB / Intent 第二后端]
```

## 3. 设计原则

- **最小可用优先**：先让文字指令转化为可观察的真实播放、音量和通知，再扩生态。
- **复用成熟开源项目**：保留许可声明；Kodi 等 GPL 组件作为独立进程/外置服务集成，不复制其代码。
- **安全边界本地兜底**：不信任模型或 HTTP 调用方自报风险；R0/R1 自动，R2 本机终端确认并超时拒绝，R3 不注册，R4 永久禁止。
- **离线可用**：本地媒体、scripted Planner、CLI、MCP 与 Web Remote 不依赖云服务。
- **真实证据**：host fake 只能证明契约，不能冒充 VM/硬件验收；每次主链路保存原始日志和 JSONL 审计。
- **开源协作**：决定、理由、否决方案和验证边界写入 `ledger/` 与 `docs/`，凭据只写键名。

## 4. 里程碑（触发器驱动）

- **Linux VM 首版（当前）**：一键 provision；真实 Kodi/本地媒体；五工具 + Policy/R2/Audit；中文 Planner、CLI、MCP、Web Remote；host 与 guest 自动化验收。
- **下一阶段（真实使用反馈后）**：接入用户本地影视库/Jellyfin 或 IPTV 中最有价值的一项，补必要播放控制，不扩无关工具目录。
- **语音与 Orca（按需）**：固定 WAV 离线 ASR、轻量 TTS、Orca Planner 分别验证，均不是离线首版前置条件。
- **真实硬件（选定设备后）**：先检查显示输出、GPU 硬解、音频、遥控与电源，再做最小移植；不预建机型矩阵。
- **Android（归档第二后端）**：保留既有 host fake/AVD 验证成果；只有明确 Android 设备需求才恢复开发。
- **游戏**：非重点，需要时直接安装 RetroArch，不开发 FreeTV 游戏专用框架。
