# FreeTV 游戏方向说明（非当前重点，最小开发）

> 状态：2026-12-21 按用户明确要求降级。此前「独立 Game Host」「独立 Game App/插件」「FreeTV 自研 Game MCP/适配层」等方案均作废，不作为当前路线或排期依据。

## 结论

- **游戏不是 FreeTV 当前重点**，阶段 0/1 不开发任何游戏专用代码，不设游戏验收项。
- **采用最小开发**：需要玩游戏时直接安装/使用 [RetroArch](https://www.retroarch.com/) 即可（Android 安装官方 APK，Linux 用发行版/Flatpak/RetroArch 包）。
- **不做**：FreeTV 游戏前端、Game App、独立插件壳、Game Host、FreeTV 自研 Game MCP、游戏适配层、模拟器集成代码、游戏工具 `game.*`、ROM 扫描/存档管理/手柄映射等游戏业务。
- FreeTV 核心只保持通用能力（阶段 0 的 5 个最小工具见 [`tools.md`](./tools.md)），不包含任何游戏业务逻辑或游戏工具。

## 官方 RetroArch MCP 的定位（用户手动能力，非 FreeTV 集成）

据 RetroArch 官方 master 文档 [`docs/mcp-server.md`](https://github.com/libretro/RetroArch/blob/master/docs/mcp-server.md)（2026-12-21 检索）：

- RetroArch 可作为内嵌 MCP server，默认关闭；在 `Settings > Network` 手动打开 `MCP Server`（配置项 `mcp_server_enable=false`、`mcp_server_port=55357`、`mcp_server_bind_address=127.0.0.1`，token 首次启动生成并保存在 keychain）。
- 默认监听 `http://127.0.0.1:55357/mcp`（Streamable HTTP，`Authorization: Bearer <token>`），也支持 `retroarch --mcp-stdio`。
- 工具为 RetroArch 网络命令的 MCP 化（状态、核心/播放列表、加载内容、存档状态、截图、输入等），带只读/破坏性提示，仅本机监听并要求 token。

**注意版本**：GitHub 最新正式 release 为 v1.22.2（2025-11-20），早于该 master 特性；目标构建是否包含官方 MCP server（或需 nightly/自建）尚未验证。

**边界**：如果目标安装包自带官方 MCP，用户需要时可自行手动开启，用任意通用 MCP 客户端直接连接；FreeTV 不发现/配置/代理/注册其工具，不做薄适配层。若目标构建没有官方 MCP，就按 RetroArch 普通应用使用或等官方发布，FreeTV 不兜底自研。

## 未来若重启

仅当用户明确把游戏列为重点并单独立项时，再评估是否作为独立项目/插件方向；首批核心（NES/SNES/GBA/世嘉 MD/PS1）、PSP/N64 验证、首个真机等旧待定项均 **deferred**，当前不排期。
