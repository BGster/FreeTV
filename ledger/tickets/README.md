# 需求工单索引

按时间顺序登记（最新在上）。feature 名（语义化 kebab-case）为唯一标识。

| feature | 标题 | 状态 | 最近更新 |
| --- | --- | --- | --- |
| [`content-ecosystem-and-docs`](content-ecosystem-and-docs.md) | P1-B 内容生态与体验补强：IPTV 健康巡检缓存与故障降级 + Jellyfin 分页/音轨字幕/播放控制 + ROM 与存档管理 + 文档同步 | 完成（离线单测 261 项全绿；VM 联调待协调者验收） | 2026-12-26 |
| [`peripherals-and-remote-sync`](peripherals-and-remote-sync.md) | P1-A 外设与遥控 UX 补全：G9N9N 初始音量/静音同步、实体手柄检测与 RetroArch/udev 生成、硬件移植前置体检、Gamepad API 映射可测化 | 完成（离线单测 262 项全绿；真机硬件体检待用户实跑） | 2026-12-26 |
| [`agent-stack-magpie-pi-orca`](agent-stack-magpie-pi-orca.md) | 重构 Agent 为 Magpie → Pi → Orca 三层组合栈，逐层状态/降级、预编译安装与离线单测补齐（P0-A） | 完成（离线单测 192 项全绿；VM 联调待合入 develop 后由协调者验收） | 2026-12-26 |
| [`voice-loop-closure`](voice-loop-closure.md) | P0-B 语音链路闭环：Fcitx5 arm64 安装/构建方案 + 豆包配置校验 + WAV/Web 语音全链路单测 | 已实现（219 tests 通过；待 VM 实测） | 2026-12-26 |
| [`linux-controllers-ux`](linux-controllers-ux.md) | 集成 G9N9N Google TV 遥控器 UX 与 Xbox / Switch / PlayStation 三套游戏手柄 UX，前端模块化拆分与静态资源路由 | 完成（host 174 测试通过；Lima VM 验收与浏览器截图实测通过；待协调人集成） | 2026-12-25 |
| [`linux-gaming-retroarch`](linux-gaming-retroarch.md) | 集成游戏组件（RetroArch + 自制开源 NES homebrew）到 FreeTV Linux VM，TV↔游戏模式切换与真实画面联动 | 完成（host 165 测试通过；Lima VM 实测与验收通过；待协调人集成） | 2026-12-25 |
| [`linux-agent-runtimes`](linux-agent-runtimes.md) | 集成智能体组件（Magpie / Pi Agent / Orca CLI）到 FreeTV Linux VM，统一可切换 Agent Runtime | 完成（host 148 测试通过；Lima VM 验收通过；待协调人集成） | 2026-12-25 |
| [`linux-channel-switch-latency`](linux-channel-switch-latency.md) | Linux VM IPTV 换台延迟实测剖析与低延迟优化（源测速排序、播放缓存、Kodi/VNC 调优、验收修复） | 完成（host 132 测试通过；优化前后 VM 实测与验收通过；待协调人集成） | 2026-12-25 |
| [`linux-real-tv-experience`](linux-real-tv-experience.md) | Linux VM 升级为真实可看、可播、可控的 TV 基础体验（noVNC + 真实 IPTV 同步 + 遥控控制台） | 完成（host 122 测试通过；真实 Lima/Kodi 验收通过；待协调人集成） | 2026-12-25 |
| [`fcitx5-doubao-voice`](fcitx5-doubao-voice.md) | Linux VM 接入 Fcitx5 豆包语音输入方案 + 实机可用体验打磨 | 完成（host 102 测试通过；Lima VM 验收通过；fcitx5 插件因上游无 arm64 包按指引跳过；待协调人集成） | 2026-12-25 |
| [`linux-jellyfin-and-voice`](linux-jellyfin-and-voice.md) | Linux VM 接入 Jellyfin 薄适配器 + 离线中文语音（固定 WAV ASR / TTS） | 完成（真实 Lima/Kodi 验收通过；host 93 测试通过；待协调人集成） | 2026-12-25 |
| [`linux-media-and-orca`](linux-media-and-orca.md) | Linux VM 真实媒体源（本地库 + IPTV M3U）与 Orca MCP Planner | 完成（真实 Lima/Kodi 验收通过；host 70 测试通过；待协调人集成） | 2026-12-25 |
| [`linux-vm-tv`](linux-vm-tv.md) | Linux VM 开源 AI TV 系统首版 | 完成（真实 Lima/Kodi 验收通过；host 46 测试通过；待协调人集成） | 2026-12-24 |
| [`doubao-voice-ime`](doubao-voice-ime.md) | FreeTV 豆包语音输入法自动安装 | 已完成（AVD 实测通过；实体 TV 待验收） | 2026-12-24 |
| [`stage0-avd-verification`](stage0-avd-verification.md) | 阶段 0 Android TV AVD 实测补缺 | 完成（API 36 TV AVD/APK 实测通过；host 22 测试通过；实体设备未验收） | 2026-12-22 |
| [`stage0-mvp`](stage0-mvp.md) | 阶段 0 最小离线闭环 | 完成（host fake 22 测试通过；AVD 见 stage0-avd-verification；真机未验收） | 2026-12-22 |
| [`agent-design`](agent-design.md) | Agent / Tool 最小化设计与全系统收敛（游戏 deferred） | 设计收敛完成（最终版）；阶段 0 host/AVD 闭环完成 | 2026-12-22 |
| [`technical-routes`](technical-routes.md) | 技术路线调研：Android TV 系统改造 vs Linux + TV 应用 | 完成 | 2026-12-21 |
| [`open-source-landscape`](open-source-landscape.md) | 开源项目调研：可复用地图与上游跟随策略 | 完成 | 2026-12-21 |

## 工单模板

```markdown
---
feature: <kebab-case-name>
状态: 立项 | 计划门禁 | 开发中 | 验收门禁 | 完成 | 废弃
---

## 背景
## 范围与验收
## 决策（决定 + 理由 + 否决方案）
## 证据与 commit
```
