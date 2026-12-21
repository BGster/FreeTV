# 决策台账

按时间倒序记录全局决策与流程变更。

## 2026-12-21 · Agent / 游戏系统设计评审定稿

**决定（用户评审逐项拍板）**：
1. **默认规划 Provider 选 A**：默认链为「本地规则 → 本机/局域网 Orca → 云端（默认关闭、手动开启）」。旧手机不运行本地小模型，不把它列为活跃层或阶段交付；仅在 Agent Provider 接口保留远期可选槽位。理由：优先离线规则闭环，复用现有 Orca 的 Bot/MCP 能力，避免 2–8GB 设备承担本地模型内存、热与维护成本，云端保持显式授权。
2. **Orca 边界选 A**：Android 旧手机只跑轻量 `freetv-agentd` + 本地 Policy/工具网关，按需连接本机/局域网 Orca；Linux/PC 盒子内置 `orca serve` 作为控制面。不采用 Android 直接运行 Orca CLI 作为本机控制面。理由：设备执行与权限决策留在本地，控制面复用但不在受限旧手机复制重型运行时。
3. **语音唤醒选 A，助手名「小飞」**：默认按键/遥控器唤醒说话，常驻监听默认关闭、按需手动开启；阶段 0 用按键说话验证，常驻 KWS 不是默认验收项。理由：默认减少麦克风常驻带来的隐私、功耗与误唤醒，保留明确可用的无障碍入口。
4. **外部 MCP 选 A**：阶段 0–2 仅开放 FreeTV 内置工具，不接第三方外部 MCP server；后续确需接入时走只读白名单 + 管理员逐项授权。保留 FreeTV 通过 MCP server 向 Orca 暴露自身工具。理由：先固定工具契约、权限与审计面，避免第三方工具扩大执行风险，同时不损失 Orca 复用价值。
5. **高危确认选 C**：R3 以管理员手机端确认为主，电视随机码 + 遥控器为备用，备用通道默认关闭、需单独开启；R4 始终禁止（任意 shell/root、刷机、恢复出厂等）。理由：高危授权绑定管理员与短时令牌，电视物理可达不等于管理员授权，且保留可控的无手机应急路径。
6. **媒体行为选 A**：`media.search_play` 高置信匹配直接播放最佳结果，模糊或多候选时列出候选并允许“第几个”选择；APK 侧载/`app.install` 为 R3，FreeTV 或已知应用常规 `apply_updates` 为 R2，整机系统 OTA 与未知包为 R3。理由：减少高置信播放的无效轮次，保留歧义纠正；按来源与影响范围而非“更新”名称统一定级。
7. **游戏采用推荐方案**：阶段 0/1 由 `game.launch` 拉起已安装外置 RetroArch；独立 GPL Game Host 放后续阶段 B；阶段 0/1 Linux 不引入 EmulationStation/Pegasus，统一入口为 FreeTV 游戏库；首批核心 NES/SNES/GBA/世嘉 MD/PS1，PSP/N64 等真机验证后再定。首个真机待定，阶段 0 用 AVD/QEMU，阶段 1 前选定一台。理由：先复用成熟引擎验证统一游戏库、会话、手柄与工具闭环，避免多前端重复数据与权限体系，不在未验收机型上承诺重型核心。

**落档范围**：[`agent-runtime.md`](../docs/design/agent-runtime.md)、[`tools.md`](../docs/design/tools.md)、[`gaming.md`](../docs/design/gaming.md)、[`reference-systems.md`](../docs/research/reference-systems.md)、[`agent-design.md`](tickets/agent-design.md) 与 [`README.md`](../README.md)。

**后续约束**：后续实现若发现 Orca 接口、Android 能力或真机性能推翻前提，新增决策并说明替代关系，不直接改写本条历史记录。

---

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
