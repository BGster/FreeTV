# FreeTV

FreeTV 是一个高自由度、高易用性、高兼容性的开源 **AI TV 系统**。当前主线是 Linux TV：先在一键创建的 Linux VM 中运行 Kodi、RetroArch 游戏与助手「小飞」，后续再移植到迷你主机、树莓派、Armbian 或旧手机。默认发布主干为 `master`，日常集成为 `develop`，需求在 `feature/<slug>` 分支开发；`develop → master` 由用户显式触发。

- **高自由度**：复用 Kodi/mpv、Lima 与本地工具，不绑定云服务。
- **高易用性**：一条命令创建并验收 VM；中文文本、CLI、MCP 和 Web Remote 共用同一运行时。
- **高兼容性**：只保留 Planner、Tool Gateway、DeviceTransport 三个真实扩展点。

## 当前重点（2026-12-26 真实 TV 体验 + 内容生态 + Agent 组合栈）

- **真实 TV 底座与实时画面**：Ubuntu 24.04 arm64 VM + Kodi + Xvfb/软件 GL，生成真实本地演示媒体；`x11vnc` + `websockify` 提供 noVNC（`127.0.0.1:6080/vnc.html`），Web 控制台主屏直接内嵌实时 Kodi 画面。
- **真实媒体源与内容生态**：本地媒体库支持多目录递归（`FREETV_MEDIA_DIRS`）；IPTV 支持 M3U/M3U8（`FREETV_IPTV_PLAYLIST` 及默认 `/var/lib/freetv/iptv/*.m3u`），带健康巡检缓存 `iptv-health.json`、上游失败回退缓存健康频道、连续失败隔离与恢复、按延迟排序（`freetv iptv-sync --health-check --cache-path`）；Jellyfin 薄适配支持分页浏览、音轨/字幕流解析与流 URL 构造、Kodi 播放进度/音轨/字幕控制（`freetv/jellyfin.py`、`freetv/media_controls.py`），API key 在审计与响应中脱敏，不可达自动降级；模糊匹配返回候选并支持 `第二个` 多轮选择。
- **语音闭环**：按需 WAV 离线语音（WAV 校验 + 可插拔 ASR 命令，Web `POST /api/voice` 与录音按钮；`ui.notify(speak=true)` 用 `espeak-ng` 或 `FREETV_TTS_COMMAND` 合成 WAV 并在可用时非阻塞 `aplay` 播放）；桌面/Web 可选 **Fcitx5 豆包语音输入**，上屏文本按 Enter 或自动发送提交 `/api/command`；`scripts/install-fcitx5-voice-input.sh` 支持安装/检测/配置骨架与 arm64 `--build-from-source`（秘钥只从环境变量注入，不落仓库），`freetv doctor [--json]` 只读诊断 Kodi/Web/Jellyfin/TTS/ASR/Fcitx5/systemd。
- **Agent 组合栈**：默认离线确定性「小飞」中文 Planner，已形成 **Magpie → Pi Agent → Orca** 三层组合栈，逐层状态/降级可见，失败自动回退 `scripted` 与只读 MCP stdio。
- **游戏与存档**：RetroArch 已接入 Linux VM，可运行自制开源 NES homebrew 并在 TV↔游戏模式切换时联动同一 Xvfb 画面；提供安全 ROM 目录扫描（白名单扩展名、libretro 核心映射、SHA256）与 RetroArch `.state`/`.srm` 存档状态管理（`freetv/rom_library.py`、`freetv/gaming.py`）。
- **遥控与手柄 UX**：Web 一体化控制台集成 Google TV G9N9N 造型遥控器 UX，以及 Xbox / Switch / PlayStation 三套游戏手柄 UX（前端模块化：`console.js`、`remote-g9n9n.js`、`gamepad-ux.js`），并支持手机尺寸访问。
- **五工具与三种入口**：`app.launch`、`media.search_play`、`device.set_volume`、`ui.notify`、`screen.observe`；CLI、MCP stdio、Web 控制台（媒体库/IPTV/Jellyfin 浏览与一键播放、语音输入、游戏模式）。
- **本地安全边界**：R0/R1 自动，R2 本机终端确认，R3 拒绝，R4 永久禁止；没有任意 shell/root/任意路径工具；Jellyfin key 与语音数据不落审计，ROM/存档操作拒绝路径穿越与符号链接。
- **Android 归档保留**：既有 Demo、ADB/Intent、AVD 脚本和测试不变，作为第二后端而非当前主线。

```mermaid
flowchart LR
    U[中文文本 / WAV 语音 / Fcitx5 上屏文本 / Web Remote / G9N9N 遥控器 / 手柄 / MCP] --> ASR[可选离线 ASR 命令]
    U --> P[scripted 或 Magpie→Pi→Orca 组合栈]
    ASR --> P
    P --> G[五工具 Gateway + Policy + Audit]
    G --> L[Linux DeviceTransport]
    L --> K[Kodi / mpv / 本地媒体库 / IPTV M3U / Jellyfin]
    L --> V[noVNC 实时画面 :6080]
    L --> R[RetroArch 游戏与 ROM/存档管理]
    L --> T[本地 TTS espeak-ng / 命令 -> WAV + aplay]
    G -.归档保留.-> A[Android ADB / Intent]
```

## Linux VM 快速开始

macOS Apple Silicon 宿主机需先安装 `limactl`、Python 3.11+ 和 `curl`；provision 需要 Ubuntu apt 网络。

```bash
# 创建或启动 freetv-linux，安装 Kodi/mpv/ffmpeg/espeak-ng，生成媒体并执行真实验收
./scripts/linux-vm-start.sh

# 重复 provision 并启动，但跳过验收
./scripts/linux-vm-start.sh --skip-acceptance

# 查看状态或停止；脚本不会删除 VM
./scripts/linux-vm-status.sh
./scripts/linux-vm-stop.sh
```

启动后在宿主机打开 <http://127.0.0.1:8090>（内嵌 noVNC 实时画面），也可直接打开 <http://127.0.0.1:6080/vnc.html>。Kodi JSON-RPC 转发到 <http://127.0.0.1:8080/jsonrpc>。这些端口都只绑定宿主机 loopback。

VM 内也可直接使用 CLI：

```bash
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '小飞，打开 Kodi'
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '播放 流浪地球'
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '播放 CCTV-1'
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '播放 流浪'
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '第二个'
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '音量调到 37'
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '现在播放状态'

# 语音：先合成一个输入 WAV，再走离线 ASR -> Planner -> Gateway（示例 ASR 为仓库内占位命令）
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv espeak-ng -w /var/lib/freetv/state/voice.wav --stdin <<< '测试语音'
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv env FREETV_ASR_BACKEND=command FREETV_ASR_COMMAND='python3 /tmp/freetv/tests/fake_asr.py' /opt/freetv/bin/freetv voice --wav /var/lib/freetv/state/voice.wav

# 健康诊断（只读；关键项失败返回非零；--json 输出机器可读报告）
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv doctor
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv doctor --json
```

Fcitx5 豆包语音输入安装/检测（VM 为 Ubuntu arm64；上游当前仅发布 amd64 `.deb`，arm64 可用 `--build-from-source` 本机构建，或传 `--deb`；配置骨架仍可独立写入）：

```bash
scripts/install-fcitx5-voice-input.sh --check
scripts/install-fcitx5-voice-input.sh --install --home ~ --user "$USER"
scripts/install-fcitx5-voice-input.sh --build-from-source --dry-run
# 秘钥只放环境变量；安装脚本不会在日志中回显
FREETV_VOLC_API_KEY="$FREETV_VOLC_API_KEY" scripts/install-fcitx5-voice-input.sh --config-only --force-config
```

Web Remote 打开 <http://127.0.0.1:8090> 后，可在「语音文本直输（Fcitx5）」文本框输入（或经 Fcitx5 上屏）后按 Enter 发送；勾选「自动发送」或访问 `/?autosend=1` 后，停顿约 0.8 秒自动提交 `/api/command`。

Jellyfin 配置使用环境变量 `FREETV_JELLYFIN_URL`、`FREETV_JELLYFIN_API_KEY` 与可选 `FREETV_JELLYFIN_USER_ID`（VM 首次 provision 写入 `/etc/freetv/freetv.env`，文档与仓库不保存真实 key）。

完整 provision、媒体库/IPTV 配置、noVNC、游戏模式、Agent 组合栈、R2 确认、MCP、Fcitx5 安装与配置、验收证据和故障排查见 [Linux VM 运行手册](docs/runbooks/linux-vm-tv.md)。当前工单见 [`ledger/tickets/content-ecosystem-and-docs.md`](ledger/tickets/content-ecosystem-and-docs.md)，此前记录见 [`ledger/tickets/agent-stack-magpie-pi-orca.md`](ledger/tickets/agent-stack-magpie-pi-orca.md)、[`ledger/tickets/voice-loop-closure.md`](ledger/tickets/voice-loop-closure.md)、[`ledger/tickets/linux-controllers-ux.md`](ledger/tickets/linux-controllers-ux.md)、[`ledger/tickets/linux-gaming-retroarch.md`](ledger/tickets/linux-gaming-retroarch.md)、[`ledger/tickets/linux-real-tv-experience.md`](ledger/tickets/linux-real-tv-experience.md) 与 [`ledger/tickets/linux-vm-tv.md`](ledger/tickets/linux-vm-tv.md)。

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
- Fcitx5 豆包语音输入调研：[`docs/research/fcitx5-doubao-voice.md`](docs/research/fcitx5-doubao-voice.md)
- 技术路线与历史调研：[`docs/research/technical-routes.md`](docs/research/technical-routes.md)
- Agent 与五工具设计：[`docs/design/agent-runtime.md`](docs/design/agent-runtime.md)、[`docs/design/tools.md`](docs/design/tools.md)
- 研发工作流程：[`docs/workflow.md`](docs/workflow.md)
- 工单与决策：[`ledger/tickets/README.md`](ledger/tickets/README.md)、[`ledger/decisions.md`](ledger/decisions.md)

## 状态

Linux VM 的实现与最新验证状态以 [`ledger/tickets/README.md`](ledger/tickets/README.md) 索引及各工单为准。当前缺口包括：云端豆包语音输入需要用户账号额度与公网，上游暂无 arm64 预编译包（VM 可按脚本 `--build-from-source` 构建）；WAV ASR 的 VM 默认仍是验收占位命令，不含本地模型权重；Jellyfin 转码/账号体系、在线影视搜索、GPU 硬解、实体遥控/手柄硬件与真实 TV 硬件适配仍未覆盖；Web/MCP 是 loopback 单用户入口，不是带认证的公网服务。
