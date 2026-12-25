---
feature: linux-gaming-retroarch
状态: 完成
---

## 背景

FreeTV Linux VM（Ubuntu 24.04 ARM64 + Xvfb `:99` + noVNC `:6080` + Web 控制台 `:8090`）已有可看的 TV 体验，但还没有真实可玩的游戏组件。目标：集成性能与可配置性优先的游戏方案（RetroArch 首选，对比 ES-DE / Pegasus / Mednafen / Ares），在实时 TV 画面中可直接游玩并可控。

## 范围与验收

- 选型文档 `docs/research/linux-gaming.md`：四维度对比 + 实测依据，结论选 RetroArch。
- `scripts/install-gaming.sh`（provision 调用）：安装 retroarch + apt 可用的 libretro 核心（nestopia/gambatte/mgba/snes9x/genesisplusgx）+ xdotool；生成仓库自制开源 NES homebrew ROM（`scripts/make-homebrew-rom.py` → `/var/lib/freetv/games/freetv-homebrew.nes`，无第三方版权）；写入无 GPU 调优 `retroarch.cfg`（`video_driver=gl`、关垂直同步/平滑、低延迟音频、`network_cmd_*`、全键位 `input_player1_*`、`config_save_on_exit=false`）。
- `freetv/gaming.py`：TV↔游戏模式切换（Kodi JSON-RPC 暂停播放 + `windowunmap`，RetroArch 全屏接管 `:99`；退出时 UDP `QUIT`×2 优雅退出 + `windowmap` + 恢复播放）、核心/ROM 扫描、`/api/gaming/status|launch|stop|input|config`、UDP 网络命令 + xdotool XTEST 双通道输入、配置白名单读写持久化。
- 接入 `freetv/web.py`（5 个 API 路由 + WebRemote 方法）、`freetv/cli.py`（`freetv gaming status|launch|stop|input|config`）、`freetv/doctor.py`（`retroarch` 与 `retroarch_cores` 两项探测）。
- `freetv/web.html` 新增「游戏模式」面板：模式状态、核心/游戏库、一键启动/返回电视、手柄按键区、性能与显示配置表单。
- `linux-vm/acceptance.py` `gaming_check()` 与 `scripts/linux-vm-acceptance.sh`：真实启动 freetv-homebrew（nestopia）、Xvfb `:99` 抓帧非黑校验、方向/按键/UDP 输入、配置持久化、退出恢复 Kodi 播放、证据 `game-screen.png` 落盘。
- `tests/test_gaming.py`：状态探测、核心/ROM 扫描、配置校验与持久化、启动命令与 Kodi 让出、UDP/xdotool 输入、优雅退出、Web API 全路由、CLI、web.html 入口、ROM iNES 头校验。

## 决策（决定 + 理由 + 否决方案）

- 决定：选 RetroArch（`video_driver="gl"`）。
  - 理由：实测无 GPU/Xvfb 无 WM 环境下唯一能创建真全屏窗口的驱动（`sdl2` 只得到 1x1 窗口、`vulkan` 无 ICD、`x11` 不是 1.18 有效驱动名）；apt arm64 直接有包与核心；`network_cmd` 原生 UDP 控制。
  - 否决：ES-DE / Pegasus（纯前端壳、依赖 GPU 与 WM、无 apt 包）；Mednafen / Ares（无 arm64 包或性能取向相反、无网络控制）。
- 决定：游戏内容用仓库自制的开源 NES homebrew ROM，不用第三方 ROM。
  - 理由：apt 无 2048/mrboom 内置游戏核心；自制 ROM 零版权风险、可离线复现、可测手柄输入（sprite 移动 + A 键换背景色可见反馈）。
  - 否决：下载网上 freeware ROM（来源与授权不可控）。
- 决定：游戏模式不杀 Kodi/Xvfb 进程，而是暂停播放 + `windowunmap`。
  - 理由：Xvfb 由 `xvfb-run` 随 Kodi 服务生死，杀掉会连累 noVNC；unmap/map 让画面切换干净且恢复确定。
  - 否决：systemd stop/start freetv-kodi（画面黑屏窗口期长，Xvfb 重建）。
- 决定：RetroArch 配置文件设 `config_save_on_exit=false`，由 FreeTV 白名单托管读写。
  - 理由：实测 RetroArch 退出时会整文件重写配置，托管键会被覆盖。
- 决定：输入走双通道——系统级动作（pause/menu/reset/存档/QUIT）走 UDP 55355，游戏键位走 xdotool XTEST。
  - 理由：RetroArch 网络命令不含手柄键；XTEST 实测可驱动核心手柄。

## 证据与 commit

- 分支：`BGster/linux-gaming-retroarch`（基线 `develop` `f10d195`）
- `558879c` feat(linux): integrate RetroArch gaming mode with TV switch, input and config
- host 单测：`python3 -m unittest discover -s tests` 165 tests OK（含新增 `tests/test_gaming.py` 17 tests）
- VM 实测（`freetv-linux`，Ubuntu 24.04 arm64，retroarch 1.18.0 + 5 个 libretro 核心：gambatte/genesis_plus_gx/mgba/nestopia/snes9x）：
  - `/api/gaming/launch` 真实启动 `freetv-homebrew`（nestopia 核心，pid 4971），Xvfb `:99` 抓帧非黑（`game_frame_mean=150.22`，证据 `.freetv-evidence/game-screen.png`，30039 B）；
  - `/api/gaming/input` 发送 `right/down/a`（xdotool）与 `pause`（retroarch-udp）无报错；单独实测方向键移动 sprite（画面变化 1094 px）、A 键换背景色（画面变化 48880 px）；
  - `/api/gaming/config` 更新 `video_vsync=false` 持久化回 `retroarch.cfg`，`config_save_on_exit=false` 在退出后仍保持托管键（`input_player1_start=return`）；
  - `/api/gaming/stop` 优雅退出（UDP QUIT×2 → SIGTERM 兑底）并恢复 Kodi 播放（`kodi_resumed=true`），host 侧 `/api/gaming/status` 回到 `mode=tv`；
  - `scripts/linux-vm-acceptance.sh` rc=0 全绿（guest doctor 新增 `retroarch=ok`、`retroarch_cores=ok`）。
- 静态检查：`compileall`、`bash -n`、`git diff --check` 全绿。

## 遗留

- 游戏库目前只有 1 个自制 homebrew ROM + 5 个模拟核心；后续可按核心扩展合法 homebrew ROM 包。
- 手柄（Xbox/Switch/PS）物理接入需 udev/SDL joystick 直通，VM 内未验收；当前输入通道已为手柄 UX 预留 `/api/gaming/input`。
