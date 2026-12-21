# 上游项目台账（持续跟随更新）

登记 FreeTV 关注/引入的外部开源项目，用于持续跟随上游更新与适配。

- **核验日期**：2026-12-21（初始快照，star/license/最近推送以 GitHub API 为准）
- **跟踪渠道**：`Releases` = GitHub Releases；`commits` = 默认分支最近推送
- **状态**：`候选`（未引入，仅跟踪）/ `已引入`（需补版本、commit、适配层位置）/ `已放弃`（写明决策）
- **复核节奏**：每周巡检一次；每季度重跑开源项目调研

| 项目 | 能力域 | 复用方式 | License | ★（快照） | 最近推送 | 状态 | 跟踪渠道 | 已引入版本/commit | 适配层位置 | 最近核验 | 下次复核 |
| --- | --- | --- | --- | ---: | --- | --- | --- | --- | --- | --- | --- |
| `Genymobile/scrcpy` | 调试接口 / 远程控制 | 直接集成（首选） | Apache-2.0 | 158,728 | 2026-12-21 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `yume-chan/ya-webadb` | 调试接口（Web） | 集成 | MIT | 3,329 | 2026-12-17 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `tronikos/androidtvremote2` | 远程控制（TV 协议） | 集成/协议参考 | Apache-2.0 | 142 | 2026-11-12 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `bkerler/mtkclient` | 刷机适配 | 外置工具集成 | GPL-3.0 | 1,762 | 2026-11-25 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `bkerler/edl` | 刷机适配 | 外置工具集成 | GPL-3.0 | 2,780 | 2026-11-26 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `ssut/payload-dumper-go` | 刷机适配 | 集成/参考 | Apache-2.0 | 3,688 | 2026-09-23 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| Android Emulator（AVD，Google） | QEMU 软件实现 | 直接使用 | 专有 SDK 条款 | — | — | 候选 | Android SDK Release Notes | — | 待定 | 2026-12-21 | 2026-12-28 |
| `k2-fsa/sherpa-onnx` | 语音控制 | 直接集成（首选） | Apache-2.0 | 16,750 | 2026-12-20 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `ggml-org/whisper.cpp` | 语音控制 | 集成/备选 | MIT | 56,309 | 2026-12-11 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `dscripka/openWakeWord` | 语音控制（唤醒词） | 谨慎评估 | Apache-2.0 | 3,030 | 2025-12-30 | 候选 | commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `xinnan-tech/xiaozhi-esp32-server` | 语音控制 | 参考 | MIT | 11,654 | 2026-12-21 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `livekit/agents` | 语音/AI 编排 | 参考 | Apache-2.0 | 15,932 | 2026-12-21 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `ImranR98/Obtainium` | 自动同步源 | 模型借鉴/独立集成 | GPL-3.0 | 22,893 | 2026-12-18 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `FongMi/TV` | 媒体/源生态 | 参考/独立集成 | GPL-3.0 | 11,181 | 2026-12-21 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `Guovin/iptv-api` | 自动同步源 | 源生成参考 | Other | 26,703 | 2026-10-14 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `youhunwl/TVAPP` | 应用源 | 参考 | Apache-2.0 | 31,712 | 2026-12-21 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `ersinkoc/phonebox` | 旧手机改造同题 | 架构拆解 | MIT | 18,784 | 2026-12-21 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `leanbitlab-org/LtvLauncher` | TV 桌面 | 集成/参考（GPL 外置） | GPL-3.0 | 536 | 2026-12-21 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `Null9797/halo-tv` | TV 桌面 | 观察 | Other | 1,796 | 2026-12-21 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `cheipstudio-cmyk/cheip-os` | Linux 手机（旧手机复活） | 架构参考 | GPL-3.0 | 1,406 | 2026-12-11 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `WayDroid-ATV/waydroid-androidtv-builds` | Linux + Android TV 容器 | 参考 | GPL-3.0 | 640 | 2026-04-04 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `KDE/plasma-bigscreen` | Linux TV 桌面 | 集成/参考 | 无 SPDX | 519 | 2026-12-21 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `ponces/treble_aosp` | Android TV GSI 构建 | 参考 | Apache-2.0 | 312 | 2026-12-15 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `coderJohnZhang/flutter_tv` | Android/Linux TV 桌面 | 参考 | Apache-2.0 | 105 | 2026-10-09 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `xbmc/xbmc` | Linux/Android 媒体中心 | 参考/集成 | GPL-2.0 | 21,653 | 2026-12-21 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `EmuELEC/EmuELEC` | 游戏参考系统 | Buildroot 设备层/发布借鉴，不整体集成 | GPL-2.0（仓库，逐包另核） | 2,976 | 2026-11-17 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `batocera-linux/batocera.linux` | 游戏参考系统 | 设备树、Initramfs/自启、升级回滚借鉴 | Other（原创代码 LGPL-3.0，逐包另核） | 3,352 | 2026-12-21 | 候选 | 官网 Changelog + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `CoreELEC/CoreELEC` | Amlogic 精简 Linux | Kodi 底座、镜像构建与 OTA 参考 | GPL-2.0 | 1,983 | 2026-12-20 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `LibreELEC/LibreELEC.tv` | 精简 Linux | Kodi 底座、只读系统与升级参考 | GPL-2.0 | 2,908 | 2026-12-21 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `libretro/Lakka-LibreELEC` | 游戏参考系统 | RetroArch 直通/手柄/网络启动参考 | Other（逐包核 License） | 2,073 | 2026-12-20 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `recalbox/recalbox` | 游戏参考系统 | 仅架构观察，不复用原创代码 | Other（含 NC/ND 限制） | 773（GitLab） | 2026-12-21 | 候选 | Tags | — | 不集成 | 2026-12-21 | 2026-12-28 |
| `RetroPie/RetroPie-Setup` | 游戏参考系统 | Raspberry Pi 安装脚本与分层参考 | Other（脚本 GPL-3.0，组件混合） | 10,469 | 2026-12-16 | 候选 | Releases + commits | — | 待定 | 2026-12-21 | 2026-12-28 |
| `libretro/RetroArch` | 模拟器前端 | 外置 Game Host/进程级集成 | GPL-3.0（核心另核） | 14,888 | 2026-12-21 | 候选 | Releases + commits | — | GameHostAdapter | 2026-12-21 | 2026-12-28 |
| `libretro/libretro-2048` | 阶段 0 游戏验收内容 | 无 ROM 软件闭环直接集成候选 | Unlicense | 20 | 2026-08-19 | 候选 | commits | — | 待定 | 2026-12-21 | 2026-12-28 |

## 变更记录

- 2026-12-21：补充游戏/参考系统 9 项（EmuELEC、Batocera.linux、CoreELEC、LibreELEC、Lakka、Recalbox、RetroPie-Setup、RetroArch、libretro-2048），活跃度、License 与复用边界见 [`docs/research/reference-systems.md`](../docs/research/reference-systems.md)。

- 2026-12-21：Agent 设计调研核验更正 `LtvLauncher` 仓库归属为 `leanbitlab-org/LtvLauncher`；设计新增参考见 [`docs/design/agent-runtime.md`](../docs/design/agent-runtime.md) §10。

- 2026-12-21：补充技术路线候选 6 项（cheip-os、Waydroid-ATV、plasma-bigscreen、treble_aosp、flutter_tv、xbmc），见 [`docs/research/technical-routes.md`](../docs/research/technical-routes.md)。

- 2026-12-21：初始台账，登记高优先级候选 19 项（[`docs/research/open-source-landscape.md`](../docs/research/open-source-landscape.md)）。
