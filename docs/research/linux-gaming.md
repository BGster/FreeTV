# Linux 游戏组件选型调研（RetroArch vs 替代方案）

结论先行：**选择 RetroArch** 作为 FreeTV Linux VM 的游戏组件。它在无 GPU 的 Xvfb/软件渲染环境、手柄映射自由度、低延迟音视频调优、apt 开箱可用性四个维度上都是唯一全部满足的方案；替代方案要么面向整库管理（重 UI、低性能）、要么依赖真实 GPU/音频栈、要么在 Ubuntu arm64 上需要自行编译。

## 候选对比（Ubuntu 24.04 ARM64 / Lima VM / Xvfb :99 / noVNC 实时画面）

| 方案 | 定位 | 无 GPU/Xvfb 适配 | 手柄/按键映射 | 配置自由度 | apt arm64 可用性 | 结论 |
| --- | --- | --- | --- | --- | --- | --- |
| **RetroArch 1.18** | libretro 前端（模拟器+内置小游戏核心） | ✅ `video_driver="gl"`（GLX/Mesa 软渲染）在无 WM 的 Xvfb 上可创建真全屏窗口；`network_cmd_enable` 原生 UDP 远程控制 | ✅ 每键可配（`input_player1_*`），键盘→手柄映射成熟，配合 `xdotool` XTEST 注入即可远程操控 | ✅ 数百个配置键，均可持久化到单一 `retroarch.cfg` | ✅ `universe` 直接提供 retroarch + libretro-nestopia/gambatte/mgba/snes9x 等核心 | **选定** |
| ES-DE (EmulationStation Desktop Edition) | 游戏库前端 UI | ❌ 主打整库浏览 UI，强调 GPU 加速与窗口管理器；headless Xvfb 下收益为零 | ➖ 依赖底层模拟器（仍需 RetroArch/emulator core） | ➖ 前端主题配置多、性能参数少 | ❌ 无官方 apt 包，需第三方仓库 | 否决：只做"壳"，仍绕不开 RetroArch，且加重 UI 负担 |
| Pegasus | 游戏库前端 UI | ❌ 同上，QML/OpenGL UI 在软件渲染下帧率差 | ➖ 同上 | ➖ 元数据/主题为主 | ❌ 无 noble arm64 apt 包 | 否决：同 ES-DE |
| Mednafen | 多系统模拟器（命令行） | ✅ headless 可跑 | ➖ 手柄映射可用但配置分散（每系统独立配置文件） | ➖ 无统一 cfg、无网络命令接口 | ❌ noble 无 arm64 包（需源码编译） | 否决：无网络控制、无包；单模拟器不如多核心前端 |
| Ares | 高精度多系统模拟器 | ❌ 定位精度优先、面向桌面 GPU（OpenGL 3.2+/Vulkan），软件渲染下性能差 | ✅ 有 | ✅ 有 | ❌ 无 apt 包，需自行构建 | 否决：性能取向与无 GPU VM 相反 |
| Steam/Lutris/Proton 等 | 3A 游戏平台 | ❌ 依赖 GPU/I_GU、体积大、版权内容 | — | — | ❌ | 否决：与 TV 盒子场景不符且涉及版权内容 |

## 关键实测依据（Lima VM `freetv-linux`，Ubuntu 24.04 arm64）

- apt 可用核心：`libretro-nestopia`（1.52.0）、`libretro-gambatte`、`libretro-mgba`、`libretro-snes9x`、`libretro-genesisplusgx`、`libretro-beetle-*`、`libretro-bsnes-mercury-*`、`libretro-desmume`、`libretro-core-info`；核心落在 `/usr/lib/aarch64-linux-gnu/libretro/`。**没有** `libretro-2048` / `libretro-mrboom` 包。
- 视频驱动实测：`x11` 不是 1.18 的有效驱动名（可用：`vulkan`/`gl`/`sdl2`）；`vulkan` 无 ICD 直接失败；`sdl2` 在无窗口管理器的 Xvfb 上只创建 1x1 窗口（fullscreen 靠 WM 处理）；**`gl`（GLX + Mesa 软渲染 + `LIBGL_ALWAYS_SOFTWARE=1`）可创建 1280x720 真全屏窗口**，Nestopia 正常出画。
- 控制：`network_cmd_enable=true`（UDP 55355）实测 `MENU_TOGGLE`/`PAUSE_TOGGLE`/`QUIT` 生效（`QUIT` 需要连发两次确认）；键名必须用小写（`up/left/right/down/x/z/return/backspace`），大写或 `enter` 会被 RetroArch 改写为 `nul`。
- RetroArch 退出时会整文件重写 `retroarch.cfg`，必须设 `config_save_on_exit = "false"` 才能让 FreeTV 托管的调优配置保持权威。
- 无版权风险的游戏内容：apt 没有 2048/mrboom 这类内置游戏核心，第三方 ROM 有版权风险，因此仓库自带 `scripts/make-homebrew-rom.py` 生成自制开源 NES homebrew ROM（iNES mapper 0，16KB PRG + 8KB CHR，6502 手柄控制 sprite + 换色反馈），由 nestopia 核心启动，完全无第三方版权。
- 输入注入：`xdotool windowfocus <wid>` + XTEST `keydown/keyup` 实测可驱动游戏内手柄（改配置后方向键/A 键均可见移动画面）。

## 与 FreeTV 的集成形态

- Kodi 与 RetroArch 共用 Xvfb `:99`：进入游戏模式时经 Kodi JSON-RPC 暂停播放并 `windowunmap` Kodi 窗口，RetroArch 全屏接管，noVNC 主屏立即显示游戏；退出时 UDP `QUIT`×2 优雅退出、`windowmap` 恢复 Kodi 并恢复播放。
- 调优配置由 `scripts/install-gaming.sh` 写入 `/var/lib/freetv/.config/retroarch/retroarch.cfg`（`video_driver=gl`、关垂直同步/平滑、低延迟音频、`network_cmd_*`、全套 `input_player1_*`），Web/CLI 可经白名单读写并持久化。
