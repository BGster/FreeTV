---
feature: technical-routes
状态: 完成
---

## 背景

用户提出两条候选技术路线并希望调研验证：
1. 直接开发/改造一个 TV 系统（Android 系）；
2. 先刷 Linux 系统，再开发/安装 TV 应用。

## 范围与验收

- 调研两条路线的代表项目、生态现状、硬件前提、成本与风险。
- 给出路线建议与阶段路径；路线选型由用户确认后写入决策台账（已完成）。

## 决策（决定 + 理由 + 否决方案）

> 2026-12-21 用户确认采用推荐方案：**A1 主 + B1 次**，已写入 `ledger/decisions.md`。

- **主线 A1（已确认）**：改造现成 Android 发行版（LineageOS/AOSP TV + FreeTV 桌面/AI 层），不从头造 AOSP；可用 A0（不刷机 Launcher）和 A2（Treble GSI）降低门槛。
- **第二后端 B1（已确认）**：Linux（Nura/原 postmarketOS、Ubuntu Touch 等 + Plasma Bigscreen/Kodi/flutter_tv，Waydroid 补 Android 应用）作为抽象层的第二实现长期预研。
- **理由**：Android 侧驱动/应用生态/调试链路（ADB、scrcpy、fastboot/EDL/BROM）最成熟；Linux 侧可控性与低配/AI 友好但机型移植和应用生态是硬瓶颈。
- **否决方案**：从零 AOSP 造系统（维护成本过高）；纯 Linux 作为唯一主线（兼容与生态风险过大）；只做不刷机 Launcher（系统能力上限太低，但保留为低成本形态）。

## 证据与 commit

- 调研报告：`docs/research/technical-routes.md`
- 上游台账补充：`ledger/upstreams.md`
