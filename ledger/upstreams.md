# 上游项目台账（持续跟随更新）

登记 FreeTV 关注/引入的外部开源项目，用于持续跟随上游更新与适配。

- **核验日期**：2026-12-21（初始快照，star/license/最近推送以 GitHub API 为准）
- **跟踪渠道**：`Releases` = GitHub Releases；`commits` = 默认分支最近推送
- **状态**：`候选`（未引入，仅跟踪）/ `已引入`（需补版本、commit、适配层位置）/ `已放弃`（写明决策）
- **复核节奏**：按需巡检（阶段 0 不启用自动定时任务）；实际引入或重点候选在评估前核验 Releases/commit
- **2026-12-21 最小化边界**：阶段 0 只实际使用 Android Emulator、ADB/Intent 固定模板，可选宿主机 `orca serve` 与固定 WAV `sherpa-onnx`；其余均为候选，未引入前不写适配代码。游戏非当前重点：直接安装 RetroArch，不做 FreeTV 集成/适配；相关参考系统行仅作背景台账保留。

| 项目 | 能力域 | 复用方式 | License | ★（快照） | 最近推送 | 状态 | 跟踪渠道 | 已引入版本/commit | 适配层位置 | 最近核验 | 下次复核 |
| --- | --- | --- | --- | ---: | --- | --- | --- | --- | --- | --- | --- |
| `Genymobile/scrcpy` | 调试接口 / 远程控制 | 人工调试可用；集成候选（阶段 0 不接入） | Apache-2.0 | 158,728 | 2026-12-21 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `yume-chan/ya-webadb` | 调试接口（Web） | 集成 | MIT | 3,329 | 2026-12-17 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `tronikos/androidtvremote2` | 远程控制（TV 协议） | 集成/协议参考 | Apache-2.0 | 142 | 2026-11-12 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `bkerler/mtkclient` | 刷机适配 | 外置工具集成 | GPL-3.0 | 1,762 | 2026-11-25 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `bkerler/edl` | 刷机适配 | 外置工具集成 | GPL-3.0 | 2,780 | 2026-11-26 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `ssut/payload-dumper-go` | 刷机适配 | 集成/参考 | Apache-2.0 | 3,688 | 2026-09-23 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| Android Emulator（AVD，Google） | QEMU 软件实现 | 直接使用 | 专有 SDK 条款 | — | — | 候选 | Android SDK Release Notes | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `k2-fsa/sherpa-onnx` | 语音控制 | 阶段 0 可选：宿主机固定 WAV 离线 ASR；不做常驻 KWS/Android 集成 | Apache-2.0 | 16,750 | 2026-12-20 | 候选 | Releases + commits | — | —（阶段 0 仅命令行/脚本调用） | 2026-12-21 | 按需 |
| `ggml-org/whisper.cpp` | 语音控制 | 集成/备选 | MIT | 56,309 | 2026-12-11 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `dscripka/openWakeWord` | 语音控制（唤醒词） | 谨慎评估 | Apache-2.0 | 3,030 | 2025-12-30 | 候选 | commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `xinnan-tech/xiaozhi-esp32-server` | 语音控制 | 参考 | MIT | 11,654 | 2026-12-21 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `livekit/agents` | 语音/AI 编排 | 参考 | Apache-2.0 | 15,932 | 2026-12-21 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `ImranR98/Obtainium` | 自动同步源 | 模型借鉴/独立集成 | GPL-3.0 | 22,893 | 2026-12-18 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `FongMi/TV` | 媒体/源生态 | 参考/独立集成 | GPL-3.0 | 11,181 | 2026-12-21 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `Guovin/iptv-api` | 自动同步源 | 源生成参考 | Other | 26,703 | 2026-10-14 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `youhunwl/TVAPP` | 应用源 | 参考 | Apache-2.0 | 31,712 | 2026-12-21 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `ersinkoc/phonebox` | 旧手机改造同题 | 架构拆解 | MIT | 18,784 | 2026-12-21 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `leanbitlab-org/LtvLauncher` | TV 桌面 | 集成/参考（GPL 外置） | GPL-3.0 | 536 | 2026-12-21 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `Null9797/halo-tv` | TV 桌面 | 观察 | Other | 1,796 | 2026-12-21 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `cheipstudio-cmyk/cheip-os` | Linux 手机（旧手机复活） | 架构参考 | GPL-3.0 | 1,406 | 2026-12-11 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `WayDroid-ATV/waydroid-androidtv-builds` | Linux + Android TV 容器 | 参考 | GPL-3.0 | 640 | 2026-04-04 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `KDE/plasma-bigscreen` | Linux TV 桌面 | 集成/参考 | 无 SPDX | 519 | 2026-12-21 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `ponces/treble_aosp` | Android TV GSI 构建 | 参考 | Apache-2.0 | 312 | 2026-12-15 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `coderJohnZhang/flutter_tv` | Android/Linux TV 桌面 | 参考 | Apache-2.0 | 105 | 2026-10-09 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `xbmc/xbmc` | Linux/Android 媒体中心 | 参考/集成 | GPL-2.0 | 21,653 | 2026-12-21 | 候选 | Releases + commits | — | 待定（仅引入时） | 2026-12-21 | 按需 |
| `EmuELEC/EmuELEC` | 游戏背景参考（非重点，不集成） | 背景资料，不引入、不排期 | GPL-2.0（仓库，逐包另核） | 2,976 | 2026-11-17 | 候选 | Releases + commits | — | 不集成 | 2026-12-21 | 按需 |
| `batocera-linux/batocera.linux` | 游戏背景参考（非重点，不集成） | 背景资料，不引入、不排期 | Other（原创代码 LGPL-3.0，逐包另核） | 3,352 | 2026-12-21 | 候选 | 官网 Changelog + commits | — | 不集成 | 2026-12-21 | 按需 |
| `CoreELEC/CoreELEC` | 精简 Linux（长期背景参考） | 不引入；阶段 3+ 有真实需求再评估 | GPL-2.0 | 1,983 | 2026-12-20 | 候选 | Releases + commits | — | —（仅引入时） | 2026-12-21 | 按需 |
| `LibreELEC/LibreELEC.tv` | 精简 Linux（长期背景参考） | 不引入；阶段 3+ 有真实需求再评估 | GPL-2.0 | 2,908 | 2026-12-21 | 候选 | Releases + commits | — | —（仅引入时） | 2026-12-21 | 按需 |
| `libretro/Lakka-LibreELEC` | 游戏背景参考（非重点，不集成） | 背景资料，不引入、不排期 | Other（逐包核 License） | 2,073 | 2026-12-20 | 候选 | Releases + commits | — | 不集成 | 2026-12-21 | 按需 |
| `recalbox/recalbox` | 游戏背景参考（非重点，不集成） | 仅资料，不引入 | Other（含 NC/ND 限制） | 773（GitLab） | 2026-12-21 | 候选 | Tags | — | 不集成 | 2026-12-21 | 按需 |
| `RetroPie/RetroPie-Setup` | 游戏背景参考（非重点，不集成） | 背景资料，不引入、不排期 | Other（脚本 GPL-3.0，组件混合） | 10,469 | 2026-12-16 | 候选 | Releases + commits | — | 不集成 | 2026-12-21 | 按需 |
| `libretro/RetroArch` | 模拟器前端（用户自行安装） | 普通应用，FreeTV 不集成、不提供 `game.*`、不做适配层；官方 MCP 用户手动使用 | GPL-3.0（核心另核） | 14,888 | 2026-12-21 | 已放弃（不集成） | Releases + commits | — | 不集成 | 2026-12-21 | 不适用 |
| `libretro/libretro-2048` | 游戏背景参考（非重点） | 不引入、不纳入阶段 0 验收 | Unlicense | 20 | 2026-08-19 | 已放弃（不集成） | commits | — | 不集成 | 2026-12-21 | 不适用 |

## 变更记录

- 2026-12-21：全系统最小化收敛：阶段 0 仅 AVD + ADB/Intent + 可选 Orca/固定 WAV sherpa-onnx，其余候选不预建适配；复核改为按需（不启用自动定时任务）。游戏最终降级为非重点/最小开发：RetroArch 用户自行安装、FreeTV 不集成，官方 master 内嵌 MCP 待目标构建验证；libretro-2048 不纳入阶段 0；游戏参考系统行仅作背景，不排期。

- 2026-12-21：补充游戏/参考系统 9 项（EmuELEC、Batocera.linux、CoreELEC、LibreELEC、Lakka、Recalbox、RetroPie-Setup、RetroArch、libretro-2048），活跃度、License 与复用边界见 [`docs/research/reference-systems.md`](../docs/research/reference-systems.md)。

- 2026-12-21：Agent 设计调研核验更正 `LtvLauncher` 仓库归属为 `leanbitlab-org/LtvLauncher`；设计新增参考见 [`docs/design/agent-runtime.md`](../docs/design/agent-runtime.md) §10。

- 2026-12-21：补充技术路线候选 6 项（cheip-os、Waydroid-ATV、plasma-bigscreen、treble_aosp、flutter_tv、xbmc），见 [`docs/research/technical-routes.md`](../docs/research/technical-routes.md)。

- 2026-12-21：初始台账，登记高优先级候选 19 项（[`docs/research/open-source-landscape.md`](../docs/research/open-source-landscape.md)）。
