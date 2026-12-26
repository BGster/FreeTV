# FreeTV 参考系统调研：游戏、媒体与常驻服务

> 状态：**背景参考，不据此排期**（2026-12-21 最终收敛）。游戏方向当前非重点、采用最小开发：阶段 0/1 不开发游戏专用代码、不做 FreeTV 游戏前端/统一游戏库/Game App/插件/Game Host/适配层，需要时直接安装 RetroArch（官方 MCP 若目标构建支持则由用户手动使用）。下文涉及 FreeTV 游戏库、外挂引擎、Game Host 等均为历史调研设想，已作废；仅保留上游事实与工程经验参考。
> 方法：GitHub 仓库元数据、README、构建入口与 License 为主；官网只补未发布在 GitHub Releases 的版本信息。Star 和最近推送是活跃度快照，不代表适配质量。

## 结论先行

1. **FreeTV 不应从 EmuELEC、Batocera 或 Lakka fork 出一个新发行版。** 它们解决的是“整块板卡启动后只运行游戏/媒体”的问题；FreeTV 还要同时承接旧手机 Android 主线、桌面、媒体、常驻 bot、双后端与远程控制，直接换底座会丢失主线能力。
2. **游戏当前不是 FreeTV 重点，仅作背景参考。** 如果用户要玩游戏，直接安装 RetroArch 即可；FreeTV 不建设统一游戏库、不开发 Game Host/前端/插件/适配层。下列发行版的构建、自启、手柄与镜像经验只作为长期 Linux/硬件改造背景资料，不构成当前架构或排期承诺。
3. **EmuELEC 是最贴近 FreeTV 目标的参考，不是可直接复用的 Android 方案。** 它证明 Amlogic 低成本盒子上“游戏前端 + libretro + 自启 + 可更新镜像”可行；但当前主仓为 aarch64、明确不再包含 Kodi，也不提供旧手机 Android 应用兼容路径。
4. **Batocera 是设备工程与持续运营的主要样板，Lakka 是极简运行链路样板。** 前者适合借鉴板卡/SoC 分层、构建与升级，后者适合借鉴 RetroArch 直接自启和最小依赖；CoreELEC/LibreELEC 主要补媒体与 Linux 镜像底座。
5. **Recalbox 只能做架构观察，不能把其发行版原创代码默认纳入商业产品。** 当前 GitLab License 明确限制销售和商业使用。RetroPie 更适合借鉴安装脚本与配置生成，不适合作为 FreeTV 镜像底座。

## 总览对比

| 系统 | 定位与底座 | 前端 / 模拟器 | 原创 License 与合规提醒 | Stars / 最近活动 / 最近版本 | 对 FreeTV 的结论 |
|---|---|---|---|---|---|
| [EmuELEC](https://github.com/EmuELEC/EmuELEC) | CoreELEC + Lakka 系构建，Amlogic 为主、含 Rockchip；独立游戏镜像 | Batocera EmulationStation、RetroArch、独立模拟器 | 原创代码 GPL-2.0-or-later；含非商业模拟器，不能整体视为可商用 | 2,976 / 2026-11-17 / [v4.8，2025-11-02](https://github.com/EmuELEC/EmuELEC/releases/tag/v4.8) | **重点借鉴**：Amlogic 设备层、自启、核心组合；不直接做底座 |
| [Batocera.linux](https://github.com/batocera-linux/batocera.linux) | Buildroot external，完整只读系统 + `/userdata` | batocera-emulationstation、RetroArch/libretro、大量独立核心 | 主仓原创代码 LGPL-3.0-or-later，组件/内核/核心分别许可；不能按“整个项目一个 License”处理 | 3,352 / 2026-12-21 / [44 “Malachite”，2026-11-17](https://batocera.org/changelog#v44-2026-11-17) | **重点借鉴**：设备/构建/升级/手柄工程；可作为特定 Linux 板卡的外部启动环境 |
| [CoreELEC](https://github.com/CoreELEC/CoreELEC) | LibreELEC fork，“just enough OS for Kodi”，Amlogic 强，亦含其他项目目录 | Kodi；媒体为主 | 原创构建代码 GPL-2.0；各组件分别许可 | 1,983 / 2026-12-20 / [21.3-Omega，2025-11-04](https://github.com/CoreELEC/CoreELEC/releases/tag/21.3-Omega) | **可借鉴媒体底座**，不是游戏运行时 |
| [LibreELEC](https://github.com/LibreELEC/LibreELEC.tv) | 独立轻量 Linux/Kodi 发行版，设备面比 CoreELEC 广 | Kodi，游戏需另加组件 | 原创构建代码 GPL-2.0；各组件分别许可 | 2,908 / 2026-12-21 / [12.2.1，2025-10-31](https://github.com/LibreELEC/LibreELEC.tv/releases/tag/12.2.1)；API latest 为 [12.95.1 Beta](https://github.com/LibreELEC/LibreELEC.tv/releases/tag/12.95.1) | **可借鉴镜像分层与设备适配**，不替代 FreeTV 桌面/Agent |
| [Lakka](https://github.com/libretro/Lakka-LibreELEC) | LibreELEC 系、RetroArch 即系统 UX | RetroArch + libretro | 各组件分别许可；RetroArch 为 GPL-3.0-or-later | 2,073 / 2026-12-20 / [v6.1，2026-02-21](https://github.com/libretro/Lakka-LibreELEC/releases/tag/v6.1) | **重点借鉴最小游戏链路**，不适合承接 FreeTV 全功能桌面 |
| [Recalbox](https://gitlab.com/recalbox/recalbox) | Buildroot 单仓，完整游戏镜像 | EmulationStation、configgen、模拟器 | 当前原创 License 禁止未经授权销售/商业使用；第三方组件另计 | GitLab 773 / 2026-12-21；[最新 tag 10.1.3-jvs3，2026-12-20](https://gitlab.com/recalbox/recalbox/-/tags)，API `release=null` | **只借鉴思路**；默认不复制发行版原创代码 |
| [RetroPie](https://github.com/RetroPie/RetroPie-Setup) | 安装在 Raspberry Pi OS、OSMC、Ubuntu 等系统上的脚本，不是独立 Linux 发行版 | EmulationStation、RetroArch、独立模拟器 | 脚本 GPL-3.0；安装组件分别许可 | 10,469 / 2026-12-16 / [4.8，2022-03-14](https://github.com/RetroPie/RetroPie-Setup/releases/tag/4.8) | **借鉴安装/配置生成与手柄流程**；不作为不可变镜像底座 |

## 逐系统证据与可复用边界

### EmuELEC

- [README](https://github.com/EmuELEC/EmuELEC#readme) 明确写明：基于 CoreELEC 与 Lakka，并吸收 Batocera；使用 Batocera EmulationStation；只支持 aarch64；从 4.0 起不再包含 Kodi。
- 设备目录实际为 `Amlogic-ce`（Amlogic-ng、Amlogic-ng-dv、Amlogic-no、Amlogic-old）与 `Rockchip`（RK3288、RK3328、RK3399、RK356x 等）；示例构建为 `PROJECT=Amlogic-ce DEVICE=Amlogic-ng ARCH=aarch64 DISTRO=EmuELEC make image`。这说明它适合低成本 Amlogic 盒子，不等于支持任意 Qualcomm/Mediatek 旧手机。
- 仓内存在 [`emuelec-autostart.service`](https://github.com/EmuELEC/EmuELEC/tree/master/packages/sx05re/emuelec/system.d)、RetroArch service、各设备 `bootloader/update.sh`，可追踪“开机进前端、退出回前端、镜像升级”的具体实现。
- **直接复用**：具体补丁/脚本须逐项按 GPL 与非商业核心许可证评审后外置；设备 DTB、核心选择、性能配置可作为适配参考。
- **不适用**：不能提供 FreeTV 所需 Android APK、手机电源/基带/摄像头能力，也不应把 EmuELEC 的“无 Kodi”产品取舍带回 FreeTV。

### Batocera.linux

- [README](https://github.com/batocera-linux/batocera.linux#readme) 将其定义为 Buildroot external；[`configs/`](https://github.com/batocera-linux/batocera.linux/tree/master/configs) 覆盖 Raspberry Pi、Amlogic、Rockchip、Allwinner、Qualcomm 多档 SoC 与 x86_64。v44 变更还列出 SDM845、SM8250、SM8550 等 Qualcomm 手持设备，但这是逐机型移植，不是“Android 手机通用镜像”。
- 系统使用只读镜像与 `/userdata` 分离思路；[`batocera-upgrade`](https://github.com/batocera-linux/batocera.linux/blob/master/package/batocera/core/batocera-scripts/scripts/batocera-upgrade) 与 [`S31emulationstation`](https://github.com/batocera-linux/batocera.linux/blob/master/package/batocera/emulationstation/batocera-emulationstation/S31emulationstation) 提供升级和前端自启落点。
- 官网 v44 记录手动更新 bootloader/firmware、USB `boot.tar.xz` 升级与菜单内 torrent 升级。FreeTV 应借鉴“系统更新不覆盖用户数据”，不照搬 root 密码或开放调试面。
- [主仓 COPYING](https://github.com/batocera-linux/batocera.linux/blob/master/COPYING) 是原创部分 LGPL-3.0-or-later，并列出大量不同许可组件；[`batocera-emulationstation`](https://github.com/batocera-linux/batocera-emulationstation) 为 MIT，可单独评估，但其依赖仍须逐项检查。
- **最适合复用的是工程方法**：`board/SoC/config/package` 分层、每设备性能默认值、输入热插拔、统一 `/userdata`、核心包与系统包解耦。

### CoreELEC 与 LibreELEC

- CoreELEC [README](https://github.com/CoreELEC/CoreELEC#readme) 明确是 LibreELEC 的 minor fork 和 Kodi 专用系统；LibreELEC [README](https://github.com/LibreELEC/LibreELEC.tv#readme) 给出完整构建与设备项目入口。
- 两者均有 `kodi-autostart.service`、SquashFS 工具与项目级 `canupdate.sh/update.sh`。这正好补足 FreeTV 的“只读系统 + 可写用户分区 + 开机进桌面/媒体前端”设计证据。
- LibreELEC 的 [`projects/`](https://github.com/LibreELEC/LibreELEC.tv/tree/master/projects) 覆盖 Allwinner、Amlogic、Generic、NXP、Qualcomm、RPi、Rockchip、Samsung；CoreELEC 当前重点仍是 Amlogic。
- **适用**：Linux 后端做电视盒子镜像时，复用其设备树、媒体解码/HDMI/遥控器适配经验。
- **不适用**：Kodi 自启不是 FreeTV 游戏会话管理；不能让 Kodi、游戏前端、FreeTV 桌面三个常驻 UI 同时抢显示与输入焦点。

### Lakka

- [README](https://github.com/libretro/Lakka-LibreELEC#readme) 明确系统是 LibreELEC 系轻量发行版，直接运行 RetroArch；设备项目还覆盖 Ayn/Odin 等手持设备。
- [`retroarch-autostart.service`](https://github.com/libretro/Lakka-LibreELEC/tree/master/packages/lakka/retroarch_base/retroarch/system.d) 与 `lakka-update.sh` 是最小自启和升级参考。
- **适用（仅背景参考）**：了解轻量 Linux 镜像中 RetroArch 的最小依赖、自启与输入/音视频路径；FreeTV 当前不集成、不排期。
- **不适用**：把 RetroArch 或任何游戏前端当 FreeTV 的产品边界/统一入口；游戏由用户自行安装使用，FreeTV 核心不承载游戏业务。

### Recalbox

- 旧 GitHub `recalbox/recalbox-os` 已归档并跳转 GitLab，不能再用旧仓库判断活跃度；当前主仓是 [GitLab recalbox/recalbox](https://gitlab.com/recalbox/recalbox)。
- 当前 README 给出 Buildroot/Docker 构建、Raspberry Pi/PC/SteamDeck/Odroid/Anbernic 支持，以及 EmulationStation + configgen 的组织方式。
- [LICENSE.md](https://gitlab.com/recalbox/recalbox/-/blob/master/LICENSE.md) 明确“不得未经授权销售或用于商业产品/活动”，并要求修改再分发时提供完整源码。
- **结论**：可以研究它的游戏列表、配置生成与用户分区理念；FreeTV 默认不复制其原创实现。若只取第三方开源组件，必须回到该组件自己的仓库与 License，不经过 Recalbox “洗许可”。

### RetroPie

- [README](https://github.com/RetroPie/RetroPie-Setup#readme) 明确它是把现有系统变成复古游戏机的安装脚本；支持 Raspberry Pi、Vero4K、ODroid-C1、PC，预做镜像只覆盖部分 Raspberry Pi。
- [`scriptmodules/`](https://github.com/RetroPie/RetroPie-Setup/tree/master/scriptmodules) 将前端、libretro 核心、独立模拟器和 autostart 拆成可维护模块。
- **适用**：借鉴每核心安装清单、依赖声明、配置生成和手柄首次配置向导。
- **不适用**：直接在旧手机上运行 Debian 安装脚本，或把运行时下载编译作为 FreeTV 默认升级路径；低端盒子的安装应由可复现构建和签名包完成。

## 前端与核心组件补充

| 组件 | 核验结果 | FreeTV 用法 |
|---|---|---|
| [RetroArch](https://github.com/libretro/RetroArch) | 14,888★，2026-12-21 推送，GPL-3.0-or-later，[v1.22.2](https://github.com/libretro/RetroArch/releases/tag/v1.22.2) | 用户自行安装/打开的普通应用，FreeTV 不集成、不提供 `game.*` 工具、不做适配层；官方 master 有内嵌 MCP 文档，正式版是否包含待验证（见 [`gaming.md`](../design/gaming.md)） |
| [libretro-2048](https://github.com/libretro/libretro-2048) | Unlicense，可直接运行内容、无需用户 ROM | 仅上游许可/内容参考，不纳入 FreeTV 阶段 0 验收 |
| [Pegasus](https://github.com/mmatyas/pegasus-frontend) | 1,957★，2026-12-01 推送，GPL-3.0；Qt/QML + SDL/Qt Gamepad，README 列 Android/Linux/RPi 等 | 不纳入当前规划；用户可自行安装，FreeTV 不做集成 |
| [batocera-emulationstation](https://github.com/batocera-linux/batocera-emulationstation) | MIT，活跃维护 | 仅背景调研，不纳入当前规划；不等于整个 Batocera 都是 MIT |
| [RetroPie EmulationStation](https://github.com/RetroPie/EmulationStation) | 活跃分支，组件 License 需逐项确认 | 仅背景参考，不作为依赖、不纳入当前规划 |

## 非游戏系统的补充参照

| 项目 | 与 FreeTV 的关系 | 结论 |
|---|---|---|
| [LineageOS-TV-x86/android](https://github.com/LineageOS-TV-x86/android) | Android TV x86 设备树/系统源码集合 | 只用于 QEMU/x86 TV 镜像研究，不是旧 ARM 手机通用底座 |
| [MustardChef/Android-TV-x86](https://github.com/MustardChef/Android-TV-x86) | Android TV x86 构建项目，已归档、AGPL-3.0 | 不进入主线，仅作历史参考 |
| [Home Assistant](https://github.com/home-assistant/core) | Apache-2.0，成熟常驻自动化/语音入口生态 | 借鉴意图、实体与本地优先，不引入完整智能家居栈 |
| [OpenVoiceOS/ovos-core](https://github.com/OpenVoiceOS/ovos-core) | Apache-2.0，语音技能运行时 | 借鉴技能生命周期与离线语音边界，游戏控制仍走 FreeTV Tool/Permission |

## 背景参考：可吸取的系统级教训（不构成当前 FreeTV 游戏规划）

| 维度 | 背景观察 | 当前 FreeTV 立场（2026-12-21 最终） |
|---|---|---|
| 产品底座 | Android 主线 + Linux 后端长期预研 | 阶段 0 只用 Android TV AVD；游戏不起底座/范围作用，不 fork 复古发行版 |
| 引擎 | 复古发行版各自集成 RetroArch/libretro/core | FreeTV 不集成任何模拟器；用户需要时直接安装 RetroArch |
| 前端 | EmulationStation 等独立前端组织游戏库 | FreeTV 不做游戏前端/统一游戏库/插件；用户直接用 RetroArch 或自选前端 |
| 镜像 | 只读系统、可写 userdata、设备专属构建 | 仅长期刷机/镜像调研参考，不进入阶段 0，不据此排期 |
| 常驻服务 | 游戏运行时让出麦克风/LLM/后台下载等资源 | 阶段 0 无设备侧常驻服务；长期低内存约束可供未来真机/常驻设计参考 |
| 合规 | 逐组件 SBOM、GPL 源码交付、非商业组件隔离、ROM/BIOS 用户自备 | 保留原则：GPL/AGPL 外置隔离，不随核心分发商业 ROM/BIOS |

游戏当前定位与边界见 [gaming.md](../design/gaming.md)；本文只作背景参考，旧的首批核心/真机/Game Host 等规划均 deferred，不据此排期。
