---
feature: open-source-landscape
状态: 完成
---

## 背景

用户要求先调研可复用的开源项目，并建立「持续跟随上游更新并适配」的机制；检索时提高 GitHub 的搜索权重。

## 范围与验收

- 产出开源项目调研报告：覆盖五大能力 + 底层抽象层 + 虚拟设备路线，含 stars / license / 活跃度 / 复用方式。
- 建立上游跟踪台账 `ledger/upstreams.md`，明确定期复核与适配机制。
- 记录复用与许可策略决策。

## 决策（决定 + 理由 + 否决方案）

- **复用优先 + 适配层隔离**：核心能力优先集成 Apache-2.0 / MIT / BSD 项目；GPL/AGPL 以独立进程/外置工具方式集成；无 license 仅参考。理由：降低合规风险、保证可长期跟随上游升级。否决方案：每个项目直接耦合进核心代码（上游升级会牵连业务层，且许可不可控）。
- **QEMU 路线本机用 Android AVD**：macOS arm64 直接使用 Google Android Emulator（基于 QEMU，HVF），不自行编译 QEMU；Linux 主机上的 Waydroid/Redroid/Cuttlefish 仅作后续软件实现参考。
- **上游跟随机制**：按需维护 `ledger/upstreams.md` 台账并在引入/评估前核验 Releases/commits；仅为实际引入项做薄边界隔离，阶段 0 不启用自动巡检。
  - **2026-12-21 最小化收敛注记**：旧“每周巡检/季度重调研/预建适配层”方案已收敛，详见 [`open-source-landscape.md`](../../docs/research/open-source-landscape.md)。
- 详细清单与理由：[`docs/research/open-source-landscape.md`](../../docs/research/open-source-landscape.md)。

## 证据与 commit

- 调研报告：`docs/research/open-source-landscape.md`
- 上游台账：`ledger/upstreams.md`
- 检索记录：GitHub API（`gh search repos` / `gh api`）2026-12-21 快照
