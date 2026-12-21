# 决策台账

按时间倒序记录全局决策与流程变更。

## 2026-12-21 技术路线选型：A1 主线（Android TV 改造）+ B1 第二后端（Linux）

- **决定**：用户确认采用「A1 主 + B1 次」：主线改造现成 Android 发行版（LineageOS/AOSP TV 底座 + FreeTV 桌面/AI/服务层 + 适配层），A0 不刷机 Launcher、A2 Treble GSI 作为降低门槛的形态；Linux（Nura/原 postmarketOS、Ubuntu Touch + Plasma Bigscreen/Kodi/flutter_tv，Waydroid 补 Android 应用）作为抽象层的第二后端长期预研，与 Android 共用跨 OS 设备能力接口抽象层。
- **理由**：Android 侧驱动/HAL、TV 应用生态与 ADB/scrcpy/fastboot/EDL 调试刷机链路最成熟；Linux 侧可控、对低配与 AI 友好，但机型移植和生态是硬瓶颈；抽象层设计让两者可统一接入。初期继续先用 Android 模拟器（AVD/QEMU）验证桌面、scrcpy、sherpa-onnx，并挑 1 台真机做刷机/部署 spike。
- **否决方案**：从零造 AOSP TV 系统（体量与维护成本过高）；纯 Linux 作为唯一主线（兼容与生态风险过大）；只做不刷机 Launcher（系统能力上限低，仅保留为 A0 低成本形态）。
- **调研产物**：`docs/research/technical-routes.md`；工单 `ledger/tickets/technical-routes.md`。

## 2026-12-21 开源复用与上游跟随策略

- **决定**：开源项目检索以 GitHub 为主（`gh search repos` / `gh api` 核验 stars、license、活跃度、archived），网页搜索补充；复用策略为核心能力优先选 Apache-2.0 / MIT / BSD 项目并直接集成，GPL/AGPL 以独立进程或外置工具集成，无 license/闭源仅参考交互不复制代码；采用适配层隔离上游 API，并建立 `ledger/upstreams.md` 台账 + 每周巡检上游 Releases/commits + 每季度重跑调研。
- **理由**：降低合规与升级牵连风险，满足「持续跟随上游更新并适配」的要求。
- **否决方案**：直接耦合上游代码到业务层（许可不可控、升级成本高）；只做一次性调研不建跟踪台账（无法持续跟随）。
- **调研产物**：`docs/research/open-source-landscape.md`；工单 `ledger/tickets/open-source-landscape.md`。

## 2026-12-21 初期开发先用 QEMU 模拟器

- **决定**：初期开发阶段先用 QEMU 模拟器（虚拟 Android 设备）做开发与验证，不依赖真机；抽象层的软件实现优先面向 QEMU 落地。
- **理由**：无真机即可开发、调试与回归，降低早期验证成本；同时验证「接口 + 软件实现」的抽象设计。
- **否决方案**：初期直接采购/适配真机或只做 mock（QEMU 比纯 mock 更接近真实运行环境）。

## 2026-12-21 项目创建与立项

- **决定**：创建开源项目 `BGster/FreeTV`（public），定位为面向旧手机刷机改造的 AI 电视盒子系统。
- **必须支持的能力**：快速刷机适配、调试接口、自动同步源、远程控制、语音控制；底层抽象层预留机型扩展接口，并支持硬件实现与软件实现。
- **理由**：复用、改造、集成成熟开源项目；抽象按真实扩展点设计（决定 + 理由 + 否决方案）。
- **否决方案**：不做逐机型写死的适配；不为抽象而抽象。
- **流程**：研发流程借鉴 MXBC 语义平台迭代 Bot：立项 → 澄清 → 派发 → 核验 → 集成 → 发布；`feature → develop` 自动集成，`develop → main` / PR / tag / 部署须用户显式触发。
