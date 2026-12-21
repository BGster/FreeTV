# 技术路线调研：Android TV 系统改造 vs Linux + TV 应用

- **日期**：2026-12-21
- **状态**：已完成调研；**2026-12-21 用户确认采用「A1 主 + B1 次」（推荐方案）**，决策见 `ledger/decisions.md`
- **问题**：把旧手机变成 AI 电视盒子，是「直接开发/改造一个 TV 系统」，还是「先刷 Linux 再装 TV 应用」？
- **检索方法**：GitHub 优先（`gh search repos` / `gh api` 核验 stars、license、最近推送），网页检索补官方发布与社区现状；数据为 2026-12-21 快照。

## 1. 结论摘要

- **两条路线都成立，但不必二选一**：建议以**路线 A（Android 系 TV 系统改造）为主线**，**路线 B（Linux + TV 应用）为第二后端/长期方向**。底层抽象层按「设备能力接口」设计，上层能力不绑定 OS，Android 与 Linux 各提供一套实现——这与 FreeTV「硬件实现 + 软件实现」的既有架构天然一致。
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

## 5. 推荐路径（2026-12-21 已确认：A1 主 + B1 次）

1. **先确认路线组合**：主线 A1（Android TV 系统改造，可先用 A0/A2 降低门槛）+ 预留 B1 作为第二后端；抽象层在 v0 就定义跨 OS 的设备能力接口（显示、输入、音频、存储、包管理、调试、刷机、网络/源同步、语音采集与 AI 执行）。
2. **阶段 0（PoC，QEMU/AVD）**：用 Android AVD 验证 FreeTV 桌面 + scrcpy 控制 + sherpa-onnx 语音闭环；同时挑 1 台支持视频输出、BL 可解锁的真机做 LineageOS TV/GSI 可行性验证。
3. **阶段 1（MVP，Android 主线）**：基于 LineageOS（或 AOSP TV）做 TV 化底座 + FreeTV 桌面/AI 服务；沿用现成刷机链路（fastboot / EDL / BROM）做「快速刷机适配」。
4. **阶段 2（Linux 第二后端预研）**：在 QEMU arm64 上跑 Nura/Ubuntu Touch 镜像，评估 Plasma Bigscreen/Kodi/flutter_tv + Waydroid 组合，接入同一套抽象接口。
5. **持续跟踪**：将 `cheip-os`、`plasma-bigscreen`、`Waydroid-ATV`、`flutter_tv`、`ponces/treble_aosp` 等加入 `ledger/upstreams.md`，按既定每周巡检跟随。

## 6. 风险与待验证问题

- **机型准入**：视频输出（DP Alt Mode/MHL）、bootloader 可解锁、SoC 是否在 LineageOS/Nura 支持列表、是否 Project Treble（≥Android 8）。
- **A1 具体形态**：LineageOS 官方 TV 构建主要面向 TV Box/开发板；手机做 TV 化需要选型/自构建（GSI 或设备树），需在 QEMU + 真机做 spike 验证。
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
