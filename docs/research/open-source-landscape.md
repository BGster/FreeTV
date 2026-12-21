# 开源项目调研：可复用地图与上游跟随策略

- **状态**：调研完成，作为候选项目地图保留。**2026-12-21 全系统最小化最终收敛**：阶段 0 只实际使用 Android Emulator（AVD）、ADB/Intent 固定模板，可选宿主机 `orca serve` 与固定 WAV 的 `sherpa-onnx`；其余项目按真实需求再立项做薄适配/外置工具，不批量引入，不预建通用适配层/插件宿主。
- **日期**：2026-12-21
- **目的**：为 FreeTV 五大能力 + 底层抽象层盘点可复用开源项目，并建立「持续跟随上游更新并适配」的机制。
- **检索方法**：GitHub 优先（`gh search repos` + `gh api` 核验 star / license / 最近推送时间），网页搜索仅作补充；数据为 2026-12-21 快照，后续以 [`ledger/upstreams.md`](../../ledger/upstreams.md) 跟踪为准。

## 1. 结论摘要（先看这里）

- **阶段 0 最小组合（只保留必需）**：Android Emulator（AVD，Google，专有 SDK 条款）+ platform-tools 的 ADB/Intent 固定模板（Apache-2.0）；Planner 默认宿主机脚本规则，可选 `orca serve` + MCP；固定 WAV 离线 ASR 可选 `k2-fsa/sherpa-onnx`（Apache-2.0）。不接真实媒体/同步源/设置/刷机/Linux 后端，不做常驻 KWS。
- **候选池（按需引入，不代表阶段 0 交付）**
  - 调试/远程：`Genymobile/scrcpy`（Apache-2.0，158.7k★）人工调试可用，后续做投屏/远程控制时再评估集成；Web 端 `yume-chan/ya-webadb`（MIT）、TV 网络遥控 `tronikos/androidtvremote2`（Apache-2.0）均为候选。`KDE/kdeconnect-android` 仅协议参考。
  - 刷机适配：`bkerler/mtkclient`（联发科，GPL-3.0）与 `bkerler/edl`（高通，GPL-3.0）作为刷写引擎候选（以独立进程/外部工具集成隔离 GPL）；`ssut/payload-dumper-go`（Apache-2.0）处理 OTA payload；fastboot 作为标准路径。
  - 语音控制：`k2-fsa/sherpa-onnx`（Apache-2.0，16.8k★）阶段 0 仅可选固定 WAV 离线 ASR（宿主机软件验证），不做常驻 KWS/Android 集成；`ggml-org/whisper.cpp`（MIT）等为备选；`78/xiaozhi-esp32` 等只作交互/协议参考，不引入编排框架。
  - 自动同步源：`ImranR98/Obtainium`（GPL-3.0）的「GitHub Releases / 源跟踪更新」模型最贴近需求，可借鉴其源解析与更新逻辑（独立进程或重写核心）；应用商店可参考 `whyorean/AuroraStore`、F-Droid；媒体服务器/客户端参考 `jellyfin/jellyfin`、`jellyfin/jellyfin-androidtv`、`xbmc/xbmc`。
  - 媒体播放 / TV 生态：`FongMi/TV`（GPL-3.0，11.2k★）是 TVBox 播放器主力参考；`Guovin/iptv-api`（26.7k★）、`youhunwl/TVAPP`（Apache-2.0，31.7k★）、`qist/tvbox`（无 license，仅参考）可作片源与配置源生态。
  - Launcher / 电视桌面：`LeanBitLab/LtvLauncher`（GPL-3.0，536★，活跃，FLauncher 活跃分支）与 `osrosal/flauncher`（GPL-3.0，维护趋缓）；`Null9797/halo-tv`（1.8k★，Other）、`fk0u/once-home`（GPL-3.0）。`Projectivy`（`spocky/miproja1`）**闭源**，只可参考交互，不可改造分发。
  - 旧手机改 TV 的同题项目：`ersinkoc/phonebox`（MIT，18.8k★，2026-12-21 活跃）最值得拆解架构与交互；`zgenmedia/phone-tv`（GPL-3.0，GPL 的旧手机→TV launcher）、`mfelisberto90/hybridbox`（MIT，早期）、`MrCloudy2/phonekit-os`（无标准 license，仅参考）体量很小。
- **虚拟设备 / 软件实现（QEMU 路线）**
  - 本机 macOS arm64 可直接用 **Google Android Emulator（AVD，基于 QEMU，Apple Silicon HVF）** 作为「QEMU 模拟设备」，无需自编译 QEMU。
  - `Ccccccccvvm/qemu-android-arm64`（17★，无 license，仅参考，展示了 Apple Silicon HVF / Linux KVM 上三种引擎：Google Emulator、上游 QEMU + Waydroid/Redroid、Cuttlefish）与 `rexim/qemu-android-x86-runner`（旧）可作脚本参考。
  - `waydroid/waydroid`（GPL-3.0，12.7k★）、`remote-android/redroid-doc`（7.4k★）、`google/android-cuttlefish`（778★）依赖 Linux KVM/binder，只适合 Linux 主机，作为未来 Linux 版软件实现参考；`qemu/qemu`（14.3k★）为上游基础。
- **不建议直接集成**：AI TV 概念类小项目（`frosty-sys/rnatv` 2★、`yavuz21/agentic-tv` 0★、`ansfidine/OllamaOnTV` 1★、`Ichiro786/TV-Pilot` 0★、`chadakenn/Kellies-Voice` 26★）均处极早期，只适合参考思路；`dscripka/openWakeWord`（Apache-2.0）自 2025-12 后无推送，选型前需确认维护状态。
- **许可红线**：优先 Apache-2.0 / MIT / BSD；GPL/AGPL 组件以独立进程、外置工具或可选模块方式集成，改造分发前做合规评估；**无 license 的仓库（Projectivy、TVBoxOSC、qist/tvbox、Monet-Launcher、phonekit-os、qemu-android-arm64 等）不得直接复制代码**，仅作思路参考。

## 2. 分层项目清单

> ★ = 2026-12-21 快照的 GitHub stars；活跃度看「最近推送」。

### 2.1 远程控制 / 调试接口

| 项目 | ★ | License | 最近推送 | 复用方式 | 说明 |
| --- | ---: | --- | --- | --- | --- |
| `Genymobile/scrcpy` | 158,728 | Apache-2.0 | 2026-12-21 | 人工调试/后续候选（阶段 0 不接入） | 投屏、按键/触控/文本、剪贴板、文件拖拽、录屏；含 `scrcpy-server` 可嵌入 |
| `yume-chan/ya-webadb` | 3,329 | MIT | 2026-12-17 | 集成 | 浏览器/Node 上的 ADB 实现，适合做 Web 遥控/调试台 |
| `NetrisTV/ws-scrcpy` | 2,644 | MIT | 2026-11-16 | 参考/可选 | WebSocket 版 scrcpy Web 前端 |
| `barry-ran/QtScrcpy` | 33,377 | Apache-2.0 | 2026-10-15 | 参考 | 桌面 GUI 封装 scrcpy 的做法 |
| `rom1v/sndcpy` | 3,571 | MIT | 2026-07-15 | 可选集成 | 音频转发（scrcpy 官方同作者） |
| `kde/kdeconnect-android` | 1,569 | GPL-2.0 | 2026-12-21 | 参考（协议/体验） | 局域网设备互联（通知、剪贴板、遥控） |
| `tronikos/androidtvremote2` | 142 | Apache-2.0 | 2026-11-12 | 集成/协议参考 | Android TV Remote v2 协议（网络遥控、无 ADB） |
| `rustdesk/rustdesk` | 136,672 | AGPL-3.0 | 2026-12-21 | 不推荐改造 | 广域网远程桌面重实现，AGPL 负担大 |

### 2.2 快速刷机适配

| 项目 | ★ | License | 最近推送 | 复用方式 | 说明 |
| --- | ---: | --- | --- | --- | --- |
| `bkerler/mtkclient` | 1,762 | GPL-3.0 | 2026-11-25 | 外部工具集成 | 联发科 MTK 刷写/BROM/预加载器 |
| `bkerler/edl` | 2,780 | GPL-3.0 | 2026-11-26 | 外部工具集成 | 高通 EDL（9008）刷写 |
| `ssut/payload-dumper-go` | 3,688 | Apache-2.0 | 2026-09-23 | 集成/参考 | Android OTA payload.bin 解包 |
| `LineageOS/android_external_heimdall` | 7 | MIT | 2023-10-18 | 仅参考 | Heimdall（三星 Odin 协议）已陈旧 |
| fastboot / adb（AOSP platform-tools） | — | Apache-2.0 | — | 标准工具 | 通用刷写与设备识别基础，不重复实现 |
| LineageOS / postmarketOS 机型树 | — | 多 | — | 模式借鉴 | 「设备配置 + 适配模板」的机型扩展接口范式 |

### 2.3 QEMU / 虚拟设备（软件实现）

| 项目 | ★ | License | 最近推送 | 复用方式 | 说明 |
| --- | ---: | --- | --- | --- | --- |
| Android Emulator（AVD，Google） | — | 专有组件（SDK 条款） | — | 直接使用 | 基于 QEMU，macOS arm64 用 HVF 跑 ARM 镜像，初期开发环境首选 |
| `qemu/qemu` | 14,259 | GPL-2.0（NOASSERTION） | 2026-12-21 | 底层依赖 | 上游 QEMU；Android 定制版见 AOSP external/qemu |
| `Ccccccccvvm/qemu-android-arm64` | 17 | 无 | 2026-10-16 | 仅参考脚本 | Apple Silicon HVF / Linux KVM 示例 |
| `waydroid/waydroid` | 12,720 | GPL-3.0 | 2026-12-19 | Linux 阶段参考 | 容器化 Android（需 host binder），非 QEMU |
| `remote-android/redroid-doc` | 7,358 | 无 SPDX | 2026-05-17 | Linux 阶段参考 | Docker 中运行 Android |
| `google/android-cuttlefish` | 778 | NOASSERTION | 2026-12-20 | Linux 阶段参考 | AOSP 官方虚拟设备（KVM） |
| `rexim/qemu-android-x86-runner` | 247 | MIT | 2021-12-12 | 仅参考 | Android-x86 in QEMU 旧脚本 |
| `sickcodes/dock-droid` | 1,391 | GPL-3.0 | 2026-12-19 | 仅参考 | Docker 内 QEMU Android |
| `maxgfr/andro` | 7 | MIT | 2026-09-04 | 仅参考 | macOS 命令行跑 AVD 安装 APK 的小工具 |

### 2.4 语音控制 / AI 交互

| 项目 | ★ | License | 最近推送 | 复用方式 | 说明 |
| --- | ---: | --- | --- | --- | --- |
| `k2-fsa/sherpa-onnx` | 16,750 | Apache-2.0 | 2026-12-20 | 阶段 0 可选（固定 WAV 离线 ASR） | 离线 ASR/TTS/关键词唤醒；阶段 0 仅宿主机固定 WAV 转文本，不做常驻 KWS，阶段 1+ 再评估按键说话 |
| `ggml-org/whisper.cpp` | 56,309 | MIT | 2026-12-11 | 集成/备选 | 离线 Whisper 转写，准确率高、资源占用较高 |
| `alphacep/vosk-api` | 15,335 | Apache-2.0 | 2026-12-15 | 备选 | 轻量离线 ASR，模型生态成熟 |
| `dscripka/openWakeWord` | 3,030 | Apache-2.0 | 2025-12-30 | 谨慎 | 唤醒词；近一年无更新，需评估或自训模型 |
| `78/xiaozhi-esp32` | 34,874 | MIT | 2026-12-21 | 端侧参考 | 小智语音助手端侧协议与交互 |
| `xinnan-tech/xiaozhi-esp32-server` | 11,654 | MIT | 2026-12-21 | 服务端参考 | 语音会话、ASR/LLM/TTS 编排 |
| `xinnan-tech/xiaozhi-mobile` | 0 | MIT | 2026-12-19 | 移动端参考 | 手机端客户端 |
| `livekit/agents` | 15,932 | Apache-2.0 | 2026-12-21 | 实时编排参考 | 实时语音 Agent 框架 |
| `pipecat-ai/pipecat` | 18,000 | BSD-2-Clause | 2026-12-21 | 实时编排参考 | 另一套实时语音/多模态编排 |
| `rhasspy/wyoming` | 431 | MIT | 2026-12-18 | 协议参考 | Home Assistant 本地语音协议 |

### 2.5 自动同步源 / 媒体生态

| 项目 | ★ | License | 最近推送 | 复用方式 | 说明 |
| --- | ---: | --- | --- | --- | --- |
| `ImranR98/Obtainium` | 22,893 | GPL-3.0 | 2026-12-18 | 模型借鉴/独立集成 | 跟踪 GitHub Releases / 源并更新 APK，最贴近「自动同步源」 |
| `whyorean/AuroraStore` | 3,525 | GPL-3.0 | 2026-12-17 | 参考/可选 | 匿名应用商店客户端 |
| F-Droid client（GitLab） | — | GPL-3.0 | — | 源协议参考 | GitHub 无官方仓库；仓库索引可作源格式 |
| `jellyfin/jellyfin` | 60,754 | GPL-2.0 | 2026-12-20 | 服务端集成/参考 | 自建媒体库 |
| `jellyfin/jellyfin-androidtv` | 4,836 | GPL-2.0 | 2026-12-20 | 客户端参考 | Android TV 客户端体验与遥控焦点 |
| `xbmc/xbmc` | 21,653 | GPL-2.0 | 2026-12-21 | 参考 | Kodi 媒体中心 |
| `FongMi/TV` | 11,181 | GPL-3.0 | 2026-12-21 | 播放器/源生态参考 | TVBox 播放内核（含 `FongMi/Release` 8,093★） |
| `j4Uq/TVBoxOSC`（o0HalfLife0o 同链） | 18,832 | 无 | 2026-11-12 | 仅参考 | TVBox 客户端 |
| `Guovin/iptv-api` | 26,703 | Other | 2026-10-14 | 源生成参考 | 自动生成/校验 IPTV 源 |
| `youhunwl/TVAPP` | 31,712 | Apache-2.0 | 2026-12-21 | 应用源参考 | TV 应用合集与维护 |
| `qist/tvbox` | 14,057 | 无 | 2026-12-21 | 仅参考 | TVBox 配置源合集 |
| `liu673cn/bug` | 10,284 | 无 | 2026-12-19 | 仅参考 | 影视源合集 |

### 2.6 Launcher / 旧手机改造 / AI TV

| 项目 | ★ | License | 最近推送 | 复用方式 | 说明 |
| --- | ---: | --- | --- | --- | --- |
| `ersinkoc/phonebox` | 18,784 | MIT | 2026-12-21 | 拆解架构（重点） | 旧手机改 TV 同题项目，许可最友好 |
| `zgenmedia/phone-tv` | 0 | GPL-3.0 | 2026-12-21 | 参考 | 旧手机→TV launcher |
| `mfelisberto90/hybridbox` | 5 | MIT | 2026-12-17 | 观察 | 早期同题项目 |
| `MrCloudy2/phonekit-os` | 1 | 无标准 | 2026-11-19 | 仅参考 | 同题项目 |
| `LeanBitLab/LtvLauncher` | 536 | GPL-3.0 | 2026-12-21 | 集成/参考 | FLauncher 活跃分支，传统 TV 桌面 |
| `osrosal/flauncher` | 323 | GPL-3.0 | 2025-07-27 | 参考 | 原 FLauncher，更新趋缓 |
| `Null9797/halo-tv` | 1,796 | Other | 2026-12-21 | 观察 | TV 桌面 |
| `fk0u/once-home` | 224 | GPL-3.0 | 2026-12-19 | 参考 | TV 桌面 |
| `Klevico/Monet-Launcher` | 388 | 无 | — | 仅参考 | Material 风格 TV 桌面 |
| `spocky/miproja1`（Projectivy） | 2,550 | 无 SPDX（闭源） | 2026-11-28 | 仅参考交互 | 不可改造分发 |
| `frosty-sys/rnatv` | 2 | GPL-3.0 | 2026-12-21 | 仅参考 | AI TV 概念极早期 |
| `yavuz21/agentic-tv` | 0 | 无 | 2026-12-09 | 仅参考 | AI TV 概念极早期 |
| `ansfidine/OllamaOnTV` | 1 | NOASSERTION | 2026-10-30 | 仅参考 | 本地 LLM 上 TV 概念 |
| `Ichiro786/TV-Pilot` | 0 | MIT | 2026-12-14 | 仅参考 | AI TV 遥控概念 |
| `chadakenn/Kellies-Voice` | 26 | GPL-3.0 | 2026-11-24 | 仅参考 | 语音 TV 助手 |

## 3. 与 FreeTV 能力的关系（候选，不预建）

| FreeTV 能力 | 候选上游 | 当前阶段立场 |
| --- | --- | --- |
| 阶段 0 输入/规划/执行 | 宿主机脚本规则、可选 Orca `orca serve`、AVD + ADB/Intent | **唯一阶段 0 实现**；只做最小闭环 |
| 语音控制 | `sherpa-onnx`（固定 WAV 文件离线 ASR 可选） | TTS 用系统能力/日志，不做常驻 KWS/本地模型；真机按键说话阶段 1 再验证 |
| 调试接口 | 人工 ADB/`scrcpy`；ya-webadb 等 | 阶段 0 不向 Agent 暴露任意 shell/scrcpy；远程调试工具后续按需 |
| 快速刷机适配 | mtkclient / edl / payload-dumper-go / fastboot | 延后；不预建机型矩阵/刷机编排/适配层 |
| 远程控制 | androidtvremote2、scrcpy、手机 App/Web | 延后；阶段 0 不开发多端配对/控制面 |
| 自动同步源 | Obtainium 模型、GitHub Releases、F-Droid、Jellyfin、FongMi/TV | 延后；不先做通用同步调度/源平台 |
| TV 桌面/体验 | LtvLauncher / phonebox 架构参考 | 阶段 0 只做最小 Demo TV Activity + mock 媒体页，不造完整 Launcher |

## 4. 许可与集成边界

- **Apache-2.0 / MIT / BSD-2**：可直接集成/改造，保留声明；FreeTV 核心优先选这类（scrcpy、sherpa-onnx、whisper.cpp、livekit/agents、pipecat、payload-dumper-go、phonebox、TVAPP）。
- **GPL-2.0 / GPL-3.0**（FongMi/TV、LtvLauncher、Waydroid、Obtainium、mtkclient、edl、Jellyfin 等）：可作为**独立进程/外置工具/可选模块**集成，避免与核心闭源/再分发产生冲突；若要修改其代码并分发，整体衍生作品需 GPL 兼容。
- **AGPL-3.0**（rustdesk）：避免改造与服务端分发。
- **无 license / 闭源**：不复制代码、不纳入构建。

## 5. 上游跟随与持续适配机制

> 用户要求：**后续持续跟随更新适配**；**搜开源项目时提高 GitHub 的搜索权重**。

1. **上游台账**：[`ledger/upstreams.md`](../../ledger/upstreams.md) 登记每个引入项目的仓库、用途、复用方式、当前版本/commit、适配层位置、跟踪渠道（Releases / commits）、最近核验与下次复核日期。
2. **薄隔离，不预建适配框架**：只有真正引入的项目才做最小进程/薄适配边界（如后来引入的独立 GPL 工具外置运行），候选阶段不写 adapter、不定义空接口；复用边界以本文和 [`ledger/upstreams.md`](../../ledger/upstreams.md) 记录。
3. **版本固定 + 升级流程**：实际引入时固定版本/commit 或校验和；升级走「发现更新 → 评估 breaking changes / license 变化 → 最小改动 → 回归测试 → 更新台账 → 决策留痕」。
4. **按需巡检**：阶段 0 不启用自动巡检任务；对实际引入或重点候选项目，在需要引入/评估前核验 GitHub Releases 与默认分支 commit，并检查安全公告与 license 变更；每季度重跑调研非强制前置。
5. **搜索口径**：新调研一律先 `gh search repos` / `gh api` 看 stars、最近推送、license、archived，再网页补充；不凭旧印象选型。

## 6. 下一步建议

- 阶段 0 只按 [`agent-runtime.md`](../design/agent-runtime.md) 搭最小闭环：AVD、脚本 Planner（可选 `orca serve`）、ADB/Intent 工具网关、5 个工具、mock Demo TV/媒体页与 JSONL 审计。
- `ledger/upstreams.md` 保留为候选台账；只有状态变成「已引入」时才补版本/commit、最小接入位置与核验日期，不为候选项目提前写适配代码。
- `sherpa-onnx` 仅在阶段 0 可选固定 WAV 离线转写验证；scrcpy/刷机/媒体/桌面等按阶段 1+ 的真实需求单独立项，不拖慢当前 MVP。
