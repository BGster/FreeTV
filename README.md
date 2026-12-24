# FreeTV

FreeTV 是一个高自由度、高易用性、高兼容性的开源 **AI TV 系统**。当前主线是 Linux TV：先在一键创建的 Linux VM 中运行 Kodi 和助手「小飞」，后续再移植到迷你主机、树莓派、Armbian 或旧手机。

- **高自由度**：复用 Kodi/mpv、Lima 与本地工具，不绑定云服务。
- **高易用性**：一条命令创建并验收 VM；中文文本、CLI、MCP 和 Web Remote 共用同一运行时。
- **高兼容性**：只保留 Planner、Tool Gateway、DeviceTransport 三个真实扩展点。

## 当前重点（2026-12-25 真实媒体源 + Orca Planner）

- **真实 TV 底座**：Ubuntu 24.04 arm64 VM + Kodi + Xvfb/软件 GL，生成真实本地演示媒体，不用 mock 冒充播放。
- **真实媒体源**：本地媒体库支持多目录递归（`FREETV_MEDIA_DIRS`），IPTV 支持 M3U/M3U8（`FREETV_IPTV_PLAYLIST` 及默认 `/var/lib/freetv/iptv/*.m3u`），随仓库提供离线 sample M3U；模糊匹配返回候选并支持 `第二个` 多轮选择。
- **最小 AI 闭环**：默认离线确定性「小飞」中文 Planner，也可切 `--planner orca` 接入 Orca/OpenCode 一次性规划器与只读 MCP stdio，失败自动回退 `scripted`。
- **五工具与三种入口**：`app.launch`、`media.search_play`、`device.set_volume`、`ui.notify`、`screen.observe`；CLI、MCP stdio、手机尺寸 Web Remote（含媒体库/IPTV 浏览与一键播放）。
- **本地安全边界**：R0/R1 自动，R2 本机终端确认，R3 拒绝，R4 永久禁止；没有任意 shell/root/任意路径工具。
- **Android 归档保留**：既有 Demo、ADB/Intent、AVD 脚本和测试不变，作为第二后端而非当前主线。

```mermaid
flowchart LR
    U[中文文本 / Web Remote / MCP] --> P[scripted 或可选 Orca Planner]
    P --> G[五工具 Gateway + Policy + Audit]
    G --> L[Linux DeviceTransport]
    L --> K[Kodi / mpv / 本地媒体库 / IPTV M3U]
    G -.归档保留.-> A[Android ADB / Intent]
```

## Linux VM 快速开始

macOS Apple Silicon 宿主机需先安装 `limactl`、Python 3.11+ 和 `curl`；provision 需要 Ubuntu apt 网络。

```bash
# 创建或启动 freetv-linux，安装 Kodi/mpv/ffmpeg，生成媒体并执行真实验收
./scripts/linux-vm-start.sh

# 重复 provision 并启动，但跳过验收
./scripts/linux-vm-start.sh --skip-acceptance

# 查看状态或停止；脚本不会删除 VM
./scripts/linux-vm-status.sh
./scripts/linux-vm-stop.sh
```

启动后在宿主机打开 <http://127.0.0.1:8090>。Kodi JSON-RPC 转发到 <http://127.0.0.1:8080/jsonrpc>。两个端口都只绑定宿主机 loopback。

VM 内也可直接使用 CLI：

```bash
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '小飞，打开 Kodi'
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '播放 流浪地球'
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '播放 CCTV-1'
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '播放 流浪'
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '第二个'
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '音量调到 37'
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '现在播放状态'
```

完整 provision、媒体库/IPTV 配置、Orca Planner、R2 确认、MCP、验收证据和故障排查见 [Linux VM 运行手册](docs/runbooks/linux-vm-tv.md)。当前工单见 [`ledger/tickets/linux-media-and-orca.md`](ledger/tickets/linux-media-and-orca.md)，首版记录见 [`ledger/tickets/linux-vm-tv.md`](ledger/tickets/linux-vm-tv.md)。

## Android 第二后端（归档）

原阶段 0 host fake/AVD 闭环仍可独立运行，Linux 改动不删除或改变它：

```bash
scripts/verify-stage0.sh
python3 -m freetv --state-dir /tmp/freetv-stage0-demo demo --wake-key enter
```

Android 运行与 AVD 证据见 [Stage 0 运行手册](docs/runbooks/stage0-demo.md) 和 [`ledger/tickets/stage0-avd-verification.md`](ledger/tickets/stage0-avd-verification.md)。

## 文档

- 当前目标与阶段：[`docs/goals.md`](docs/goals.md)
- Linux VM 运行手册：[`docs/runbooks/linux-vm-tv.md`](docs/runbooks/linux-vm-tv.md)
- 技术路线与历史调研：[`docs/research/technical-routes.md`](docs/research/technical-routes.md)
- Agent 与五工具设计：[`docs/design/agent-runtime.md`](docs/design/agent-runtime.md)、[`docs/design/tools.md`](docs/design/tools.md)
- 研发工作流程：[`docs/workflow.md`](docs/workflow.md)
- 工单与决策：[`ledger/tickets/README.md`](ledger/tickets/README.md)、[`ledger/decisions.md`](ledger/decisions.md)

## 状态

Linux VM 的实现与最新验证状态以 [`ledger/tickets/linux-media-and-orca.md`](ledger/tickets/linux-media-and-orca.md) 为准。当前缺口包括 Jellyfin/Emby 接入、在线影视搜索、语音 ASR/TTS、账号体系、GPU 硬解和真实硬件适配；Web/MCP 是 loopback 单用户入口，不是带认证的公网服务。
