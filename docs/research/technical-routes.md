# 技术路线调研：Android TV 系统改造 vs Linux + TV 应用

- **日期**：初稿 2026-12-21；当前路线更新 2026-12-24
- **状态**：**Owner 已于 2026-12-24 决定切换为 Linux TV 主线，开发先在 macOS 的 Linux VM 中完成。** Android 保留为归档第二后端。下文 2026-12-21 的「A1 主 + B1 次」及阶段安排保留为当时调研快照，不再表示当前优先级。

## 0. 当前采用边界（2026-12-24）

- **主线**：Lima + Ubuntu 24.04 arm64 VM，复用 Kodi TV UI/媒体中心和 JSON-RPC，mpv 仅作白名单兜底；首版不重写 Launcher 或播放器。
- **控制面**：复用 FreeTV 五工具 Gateway、R0–R4 Policy、R2 本机终端确认和 JSONL 审计，新增 Linux `DeviceTransport`；提供离线中文 Planner、CLI、MCP stdio 和 8090 Web Remote。
- **验收**：真实生成并播放本地媒体，验证音量、通知、播放状态、宿主机端口与审计；host fake 不能替代 VM 证据。
- **后续**：先按真实使用选择 Jellyfin/IPTV/本地影视库等单一增量，再考虑语音、Orca Planner 和具体硬件移植。Android 代码与既有 AVD 证据保留，但不继续作为当前主线。
- **详细决策**：[`ledger/decisions.md`](../../ledger/decisions.md) 2026-12-24 条目；运行手册为 [`../runbooks/linux-vm-tv.md`](../runbooks/linux-vm-tv.md)。

## 历史调研快照（2026-12-21）

> 以下路线对比、GitHub 数据和旧阶段顺序用于保留决策依据。其中「Android 主线 / Linux 第二后端」「Linux 延后到阶段 3」均已被上述 2026-12-24 决策取代。

- **原阶段 0**：仅 Android TV AVD/QEMU + 宿主机脚本 Planner（可选 `orca serve`）+ 薄 ADB/Intent 网关 + 5 个工具（`app.launch`、`media.search_play`、`device.set_volume`、`ui.notify`、`screen.observe`），见 [`agent-runtime.md`](../design/agent-runtime.md)。
- **A1/B1 定位**：A1（Android TV 系统改造）是长期主线、B1（Linux）是后续第二后端；两者都不进入阶段 0 验收，不先铺开跨 OS 接口。阶段 0 只有一个最小 `DeviceTransport` 实现（ADB/Intent 固定模板）。
- **刷机/桌面/远程调试**：fastboot/EDL/BROM、MTK/高通刷机、完整 Launcher、scrcpy Web 台、手机 App/Web 远程控制均延后；人工调试可用 ADB/`scrcpy`，不向 Agent 暴露任意 shell/root/刷机能力。
- 下文路线对比、GitHub 快照与硬件约束保留作为长期选型依据；旧“阶段 0 验证桌面+scrcpy+sherpa / 阶段 1 刷机”推进顺序已作废。
- **问题**：把旧手机变成 AI 电视盒子，是「直接开发/改造一个 TV 系统」，还是「先刷 Linux 再装 TV 应用」？
- **检索方法**：GitHub 优先（`gh search repos` / `gh api` 核验 stars、license、最近推送），网页检索补官方发布与社区现状；数据为 2026-12-21 快照。

## 1. 结论摘要

- **长期不二选一，当前只走最小验证**：以**路线 A（Android 系 TV 系统改造）为长期主线**、**路线 B（Linux + TV 应用）为第二后端**；但阶段 0 只验证 AVD 上的 Agent 离线最小闭环，不预建双后端抽象矩阵。后续引入新后端时再落最小 `DeviceTransport` 接口。
- **推荐主线 A 的理由**：老手机驱动与硬件兼容靠 Android 厂商 HAL 兜底；Android TV 应用/片源生态最成熟（TVBox、FongMi/TV、IPTV、Jellyfin 客户端等）；FreeTV 的刷机/调试/远程控制（fastboot/EDL/BROM、ADB、scrcpy）全部原生面向 Android。改造起点可复用 **LineageOS 24（Android 17，2026-10 发布，约 175 台设备）+ Android TV 目标 / GSI**，而不是从零写系统。
- **不建议一上来就 AOSP 从零造 TV 系统**：系统代码量、机型维护、安全补丁成本极高；更务实的是「**LineageOS/AOSP TV 底座 + FreeTV 桌面/AI/服务层 + 适配层**」。甚至可先做「**不刷机的 TV Launcher + 设备管理 App**」（A0 形态，phonebox/LtvLauncher/Projectivy 同类）作为最低门槛验证，再升级到刷机版。
- **路线 B 的真实价值**：完全开源可控、极低配友好（`cheip-os` 在 1GB 内存上跑 Rust 桌面）、Linux AI 工具链（llama.cpp / whisper.cpp / sherpa-onnx / Python）最顺；代表生态 2026 年仍在进步（postmarketOS 于 2026-09-27 更名 **Nura**，约 458 个设备型号可启动，Ubuntu Touch 24.04 支持 100+ 机型）。但**门槛与风险明显更高**：每台机型要内核/驱动移植（Nura 只有少数机型进入 Main/日常可用级），Android 应用只能靠 Waydroid（依赖 binder，Android TV 版 Waydroid 镜像当前主要面向 x86-64 PC），电视桌面壳生态还很早期（Plasma Bigscreen、Kodi、flutter_tv、LinuxTV 均小众）。
- **路线选的不是「能不能输出到电视」**：旧手机能否接电视取决于硬件 **USB-C DP Alt Mode / MHL / 无线投屏**，中低端机常不支持视频输出，这点与 OS 无关，必须写进机型适配准入条件；bootloader 能否解锁（尤其 MTK/厂商限制）同样是两条路线共同前置条件。

## 2. 路线拆解

### 路线 A：Android 系 TV 系统（开发/改造系统）

| 形态 | 做法 | 代表项目/依据 | 评价 |
| --- | --- | --- | --- |
| **A0 不刷机 TV 化** | 保留原 Android，安装 TV 桌面/管理 App，靠 Device Owner/ADB/无障碍增强控制 | `ersinkoc/phonebox`（MIT，18.8k★）、`LeanBitLab/LtvLauncher`（GPL-3.0，536★）、`fk0u/once-home`（GPL-3.0，224★）、`Null9797/halo-tv`（1.8k★） | 成本最低、任何旧手机可用、不赌驱动；系统级能力受限（无法真正替换系统、依赖原厂 Android 版本） |
| **A1 改造现成 Android 发行版** | 基于 LineageOS/AOSP TV 做 TV 化系统镜像 + FreeTV 桌面/服务 | LineageOS 24（Android 17，2026-10-11，约 175 设备；Changelog 28/29/32 支持构建 GSI 的 mobile / **Android TV** / Automotive 配置） | **推荐主线**：驱动成熟、社区维护、机型可扩展；需要为机型构建/挑选镜像 |
| **A2 通用 Android TV GSI** | 刷通用 GSI（安卓 8+ 且支持 Project Treble 的机型） | 社区 LineageOS TV GSI（如 `nevasaris/x88pro13-lineageos-tv`）；TrebleDroid 社区构建脚本 `ponces/treble_aosp`（Apache-2.0，312★，活跃）；`phhusson/treble_experimentations`（3,555★，**2025-01 已归档**） | 一次构建多机通用、适配成本低；TV 侧 GSI 仍偏极客、硬件差异 bug 多、老旧/非 Treble 机不支持 |
| **A3 从零 AOSP TV 开发** | 自己维护系统 fork | AOSP TV 源码 | 维护成本最高，不建议作为起点 |

### 路线 B：先刷 Linux，再装/开发 TV 应用

| 形态 | 做法 | 代表项目/依据 | 评价 |
| --- | --- | --- | --- |
| **B1 刷 Linux 手机发行版 + TV 应用** | Nura（原 postmarketOS）/ Ubuntu Touch / Droidian / Mobian 刷机，再装 Plasma Bigscreen/Kodi/Flutter TV 或自研壳 | Nura：2026-09-27 由 postmarketOS 更名，2026-12-18 发布 Nura 26.1218，约 458 个设备型号支持（按 wiki 分类 main/community/testing/downstream，Main 才是日常可用级）；Ubuntu Touch 24.04 支持 100+ 手机平板（Halium 复用 Android 驱动）；Droidian/Mobian 同样走 Halium/libhybris；`cheip-os`（GPL-3.0，1.4k★，主线和 postmarketOS/Nura 上 Rust 写的旧手机复活系统，支持 Waydroid 跑 Android 应用） | 完全开源可控、轻量、Linux AI 栈顺；但**机型移植是最大瓶颈**，GPU/硬解/音频因机而异，应用生态薄 |
| **B2 Linux TV 桌面/播放器** | 在 Linux 上做/复用 TV shell 与播放器 | `KDE/plasma-bigscreen`（519★，TV 用 Plasma shell，2026 年重启活跃并随 Plasma 6.7 更新）；`xbmc/xbmc` Kodi（21.7k★，GPL-2.0）；`LibreELEC/LibreELEC.tv`（2.9k★，"Just enough OS for KODI"）；`coderJohnZhang/flutter_tv`（Apache-2.0，105★，一套 Dart UI 同时做 Android TV 与 Linux TV OS）；`guruswarupa/LinuxTV`（35★，TV 优先应用启动器） | Linux 侧有可复用底座，但仍无 Android TV 级的应用生态与成熟度 |
| **B3 Linux + Waydroid 兼容 Android** | Linux 上跑 Android 容器/Waydroid 补应用 | `waydroid/waydroid`（GPL-3.0，12.7k★，需 binder，主要面向 Linux 桌面/手机后装）；`WayDroid-ATV/waydroid-androidtv-builds`（GPL-3.0，640★，**Android TV 13 / LineageOS 20**，VA-API、内含 libhoudini、Widevine L3，**目标 x86-64 PC**） | 能补齐部分 Android TV 应用，但 ARM 手机上的 Android TV 容器组合尚不成熟，DRM 受限（Widevine L3） |
| **B4 Android 内跑 Linux（不刷机）** | Termux + proot/chroot + Termux:X11 跑 Linux 应用 | `termux/termux-app`（67.6k★）、`termux/termux-x11`（5.4k★）、`termux/proot-distro`（3.7k★）、`orailnoor/DroidDesk`（5.1k★）、`AndronixApp/AndronixOrigin`（3.1k★） | 不是 TV 系统，但可作为**混合方案**：Android TV 底座 + Termux 侧车跑 Linux AI 服务 |

## 3. 对比矩阵

| 维度 | A0 不刷机 Launcher | A1/A2 Android TV 系统（推荐主线） | B1 Linux 手机发行版 + TV 应用 | B3 Linux + Waydroid |
| --- | --- | --- | --- | --- |
| 老手机硬件兼容 | 最好（沿用原系统） | 好（靠 LineageOS 机型树 / Treble；非 Treble/无维护机受限） | 差~中（Nura 458 型号可启动，日常级少；Ubuntu Touch 100+；每机需移植） | 同 B1 + 需 binder/内核支持 |
| 应用/片源生态 | 中（装 APK，含 TVBox/播放器） | **最好**（Android TV 应用、TVBox/FongMi、Jellyfin、IPTV、串流） | 弱（Kodi/Jellyfin/Web/自研，Android 应用靠 Waydroid） | 中（能跑部分 Android TV 应用，DRM 弱） |
| AI 能力落点 | 好（Android App/JNI、Termux） | 好（sherpa-onnx Android、llama.cpp JNI、Termux） | **最好**（原生 Linux：whisper.cpp / sherpa-onnx / Ollama / Python） | 好 |
| 系统可控/自由度 | 低 | 中~高（可改 AOSP/LineageOS 源码，受 Android/厂商约束） | **最高**（纯开源栈） | 高 |
| 调试/远程控制 | ADB + scrcpy 可用（需授权） | **原生 ADB + scrcpy**，与 FreeTV 规划一致 | 需 SSH/VNC/自研代理，scrcpy 不可用 | ADB 在 Waydroid 内受限 |
| 刷机/适配成本 | 最低（不刷机） | 中（复用现有 ROM/GSI 与 fastboot/EDL/BROM 工具） | 高（内核/驱动移植，Nura 设备树、Halium） | 高 |
| 长期维护 | 跟随 App 更新 | 跟随 LineageOS/AOSP 社区（活跃：LineageOS 24、TrebleDroid 构建） | 跟随 Nura/Ubuntu Touch 社区；TV shell 项目普遍小众 | 社区项目依赖 |
| 与 QEMU 模拟器衔接 | 模拟器可测 App | **Android AVD 直接测** | QEMU 可跑 Nura/Linux arm64 镜像，链路更长 | 需带 binder 的内核 |
| 适合阶段 | 立即 PoC / 低端机兜底 | **MVP 主线 / 主流方案** | 第二后端 / 高可控极客向 | Linux 后端的补充 |

## 4. 关键证据

### GitHub 快照（2026-12-21）

| 项目 | ★ | License | 最近推送 | 归类 |
| --- | ---: | --- | --- | --- |
| `termux/termux-app` | 67,564 | 自定义（Apache/GPL 混合） | 2026-12-19 | B4 |
| `xbmc/xbmc` | 21,653 | GPL-2.0 | 2026-12-21 | B2 |
| `waydroid/waydroid` | 12,720 | GPL-3.0 | 2026-12-21 | B3 |
| `termux/termux-x11` | 5,391 | GPL-3.0 | 2026-12-21 | B4 |
| `termux/proot-distro` | 3,716 | GPL-3.0 | 2026-12-01 | B4 |
| `phhusson/treble_experimentations` | 3,555 | 无 | 2025-01-27（已归档） | A2 |
| `LibreELEC/LibreELEC.tv` | 2,908 | 无 SPDX | 2026-12-21 | B2 |
| `cheipstudio-cmyk/cheip-os` | 1,406 | GPL-3.0 | 2026-12-11 | B1 参考 |
| `WayDroid-ATV/waydroid-androidtv-builds` | 640 | GPL-3.0 | 2026-04-04 | B3 |
| `KDE/plasma-bigscreen` | 519 | 无 SPDX | 2026-12-21 | B2 |
| `ponces/treble_aosp` | 312 | Apache-2.0 | 2026-12-15 | A2 |
| `coderJohnZhang/flutter_tv` | 105 | Apache-2.0 | 2026-10-09 | A/B 共用 UI |
| `guruswarupa/LinuxTV` | 35 | 无 | 2026-10-18 | B2 |

### 社区与发布事实（网页检索）

- **LineageOS 24**：2026-10-11 发布（Android 17），首批约 174~177 台设备；官方 Changelog 28/29/32 提到可用同一套 target 构建 **mobile / Android TV / Android Automotive** 的 GSI。
- **Nura（原 postmarketOS）**：2026-09-27 宣布更名（postmarketOS → Nura）；2026-12-18 发布更名后首个版本 Nura 26.1218；截至 2026-11 维基百科约 **458 个设备型号**支持（含可启动级）。
- **Ubuntu Touch**：24.04 版本，UBports 称支持 100+ 手机和平板，通过 Halium 复用 Android 驱动；Android 应用只能通过 Waydroid。
- **Plasma Bigscreen**：2026 年仍在维护并随 KDE Plasma 6.7 获得更新（2026-12 有媒体实测文章），但定位仍是极客/DIY。
- **旧手机视频输出**：手机需支持 USB-C **DisplayPort Alt Mode**（或旧机 MHL / 无线投屏）；多数中低端机未实现，是两条路线的共同硬件约束。

## 5. 演进路径（2026-12-21 已确认长期方向；最终按最小化节奏推进）

1. **阶段 0（当前，AVD 离线最小闭环）**：Android TV AVD/QEMU + 宿主机脚本 Planner（可选 `orca serve`）+ 薄 ADB/Intent 网关 + 5 个最小工具 + mock Demo TV/媒体 App + TTS/日志/JSONL 审计；不造桌面/刷机/常驻服务，不要求真机。
2. **阶段 1（真机可用，选定一台旧手机后）**：做最小 TV 入口、按键说话 ASR/TTS 与低内存/冷启动验证；届时再评估在 TV App 内嵌轻量网关，不预建通用插件/前台服务体系。
3. **阶段 2（按真实需求扩工具/能力）**：每次只加经过真实场景验证的工具或薄适配（设置、同步源、媒体适配等）；R3 确认体系与多端入口此时再设计，不预建手机 App/随机码系统。
4. **阶段 3+（可选后端/生态）**：需要时再验证 A1 系统改造/刷机、B1 Linux 第二后端（Nura/Ubuntu Touch + Plasma Bigscreen/Kodi/flutter_tv + Waydroid）、局域网多端、云 Provider 或插件/MCP 扩展；每项单独立项提案。
5. **跟踪**：`cheip-os`、`plasma-bigscreen`、`Waydroid-ATV`、`flutter_tv`、`ponces/treble_aosp` 等保留在 [`ledger/upstreams.md`](../../ledger/upstreams.md) 作为候选，不据此提前开发；正式引入时再补版本、复用边界与薄适配。

## 6. 风险与待验证问题

- **机型准入**：视频输出（DP Alt Mode/MHL）、bootloader 可解锁、SoC 是否在 LineageOS/Nura 支持列表、是否 Project Treble（≥Android 8）。
- **阶段 0 不验证硬件**：AVD/QEMU 作为软件实现先行；真机准入项（视频输出、bootloader、SoC 支持）在阶段 1 选定真机后再逐项验证，不拖慢阶段 0。
- **A1 具体形态**：LineageOS 官方 TV 构建主要面向 TV Box/开发板；手机做 TV 化需要选型/自构建（GSI 或设备树），需在后续 spike + 真机验证。
- **B1 日常可用性**：Nura 的 458 型号里 Main/日常级占比小；GPU 硬解、音频路由、HDMI 输出需逐机确认。
- **DRM/流媒体**：Widevine 等级（L3 vs L1）限制 Netflix 等高清流媒体，两条路线都受影响。
- **Android TV 应用在 ARM Linux 上**：Waydroid-ATV 镜像当前以 x86-64 为主，ARM 手机上行不行需单独验证。

## 7. 参考来源

- LineageOS 24 发布与设备数：<https://lineageos.org/Changelog-32>、<https://wiki.lineageos.org/devices/>、<https://www.xiaomifirmware.com/roms/lineageos-24-xiaomi-redmi-poco-devices>、<https://thecustomrom.com/news/lineageos-24-android-17-released>
- Nura 更名与发布：<https://postmarketos.org/blog/2026/09/27/nura-rename>、<https://nura.eco/>、<https://wiki.postmarketos.org/wiki/Devices>、<https://en.wikipedia.org/wiki/Nura_(operating_system)>
- Ubuntu Touch / Droidian：<https://ubports.com/reference-devices-1>、<https://ubports.com/switch-to-ubuntu-touch>、<https://docs.droidian.org/docs/faq/>
- Plasma Bigscreen：<https://plasma-bigscreen.org/>、<https://www.newinlinux.com/trying-kde-plasma-bigscreen-in-december-2026/>
- Waydroid Android TV：<https://github.com/WayDroid-ATV/waydroid-androidtv-builds>
- Linux 旧手机项目：<https://github.com/cheipstudio-cmyk/cheip-os>、<https://github.com/android2linux/android2linux>
- DisplayPort Alt Mode：<https://usbctohdmi.com/guides/does-my-phone-support-usb-c-to-hdmi>、<https://uperfect.com/blogs/wikimonitor/list-of-smartphones-with-displayport-alt-mode>
