# Linux VM TV 运行手册

本文是当前主线的操作入口。Android 代码仍按 [Stage 0 运行手册](stage0-demo.md) 独立保留。

## 1. 组件与边界

| 组件 | 选择 | 用途 |
| --- | --- | --- |
| VM | Lima `freetv-linux`，Ubuntu 24.04 LTS arm64（`release-20261213`，镜像 SHA-256 固定；中大镜像下载），`vmType: vz`，4 CPU / 4 GiB / 20 GiB | 可重复创建的真实 Linux 环境 |
| TV UI / 播放 | Kodi apt 包，Xvfb `:99` + 固定 Xauthority + Mesa 软件 GL | TV UI、本地媒体、音量、通知和状态 |
| 实时画面 | `x11vnc` 附加 Xvfb `:99` + `websockify` 提供 noVNC | 宿主机浏览器实时查看/操作真实 TV 画面，替代黑盒 Xvfb |
| 直播源 | `freetv/iptv_sync.py`（`freetv iptv-sync`） | 从 iptv-org 拉取免费公开 M3U，并发探活后原子写入 `/var/lib/freetv/iptv/live.m3u` |
| 兜底播放器 | mpv apt 包 | 白名单 `app.launch` 启动；首版主链路仍用 Kodi |
| 媒体 | ffmpeg 生成的真实 MP4 + 可配置本地媒体库 + 真实网络 IPTV 直播源 + 可选 Jellyfin 薄适配 | 本地演示媒体可离线复用；直播台来自 iptv-org 真实可播流，不再用本地假 mp4 冒充频道 |
| 离线语音 | WAV 校验 + 可插拔 ASR 命令 + 本地 TTS（`espeak-ng` 或命令式 Piper 等） | 按键说话（按需上传/读取 WAV），无常驻麦克风/KWS 守护进程 |
| Fcitx5 语音输入 | `fcitx5` + `fcitx5-voice-input`（火山引擎豆包流式 ASR） | 桌面/Web 场景语音直接上屏；Web Remote 增加语音文本直输区。不部署本地 ASR 模型；上游暂无 arm64 预编译包时按脚本指引源码编译 |
| 健康诊断 | `freetv doctor [--json]` | 只读检查 Kodi、Web Remote、Jellyfin、TTS、ASR、Fcitx5、systemd；关键项失败非零退出 |
| 助手 | Python 3.11 标准库 + FreeTV 五工具 Gateway | 中文 Planner、Policy、审计、CLI/MCP/Web |

```mermaid
flowchart TD
    H[macOS 宿主机浏览器 / curl] -->|127.0.0.1:8090| W[FreeTV TV 一体化控制台]
    H -->|127.0.0.1:6080 noVNC| N[x11vnc :5900 + websockify]
    N -->|Xvfb :99| K
    H -.->|127.0.0.1:8080| J[Kodi JSON-RPC]
    C[CLI / MCP stdio / freetv voice --wav] --> G[FreeTV Gateway]
    W -->|/api/remote /api/iptv/sync /api/library| S[Linux Session + scripted Planner]
    V[WAV 上传 / 本地 WAV] --> ASR[离线 ASR 命令] --> S
    S --> G
    G --> P[Policy R0-R4 + Audit]
    P --> T[Linux DeviceTransport]
    T --> J
    J --> K[Kodi on Xvfb / 软件 GL]
    T --> M[本地媒体库 / 真实 IPTV live.m3u]
    I[iptv-org 公共 M3U + 并发探活] --> M
    T -.->|可选| JF[Jellyfin REST + 直链 stream]
    T --> TTS[espeak-ng / 本地 TTS] --> A[aplay 非阻塞播放]
    V2[Fcitx5 语音输入上屏 / 网页文本框] -->|POST /api/command| W
```

Kodi 通过 systemd 服务 `freetv-kodi.service` 运行，独立用户为 `freetv`，图形显示为 `:99`。首版没有 GPU 硬解、云端模型、任意 shell、任意文件路径或公网认证体系。

## 2. 一键创建与启动

宿主机要求：macOS Apple Silicon、`limactl`、Python 3.11+、`curl`。首次运行会下载 Ubuntu cloud image 并执行 apt，耗时取决于网络。

```bash
./scripts/linux-vm-start.sh
```

脚本依次执行：

1. 创建或启动 `freetv-linux`，并把当前仓库绝对路径注入挂载配置；
2. 把仓库以 `/tmp/freetv` 挂入 VM，校验挂载后运行 `linux-vm/provision.sh`；
3. 安装 Kodi、mpv、Xvfb、ffmpeg、`espeak-ng`、`x11vnc`、`novnc`、`websockify` 与 Python，创建独立用户、固定 Xauthority（`/var/lib/freetv/state/Xauthority`）、配置和演示媒体；
4. 写入 Kodi Web/JSON-RPC 与 ALSA 配置，启动 `freetv-kodi.service`（固定 `DISPLAY=:99`）；
5. 写入 `/etc/freetv/freetv.env`（仅首次，生成合成 Jellyfin API key；权限 0640 `root:freetv`）并安装 `/opt/freetv/bin/freetv`、`freetv-web.service`；
6. 安装 `fcitx5` 基础包并运行 `scripts/install-fcitx5-voice-input.sh --install`（幂等：检测/安装 `fcitx5-voice-input`、写入 `~/.config/fcitx5/conf/voiceinput*.conf` 骨架；arm64 无预编译包时打印手动编译步骤并跳过，不中断 provision）；
7. 安装 `freetv-vnc.service`（`After=freetv-kodi.service`，启动 x11vnc + websockify），provision 末尾执行一次真实 `freetv iptv-sync --max-channels 15 --timeout 6` 写入真实频道；
8. 重启服务，检查 6080 端口转发并执行真实 guest/host 验收。

资源为 4 CPU、4 GiB 内存、20 GiB 磁盘。镜像已配置 `/tmp/freetv` writable mount；provision 也显式验证此挂载，失败就停止。

已 provision 的 VM 仍需执行幂等 provision，但可跳过验收：

```bash
./scripts/linux-vm-start.sh --skip-acceptance
```

重复运行完整 start 会重复验收；apt、espeak-ng 与 ffmpeg 媒体生成是幂等的。`/etc/freetv/freetv.env` 首次创建后保留，不覆盖已有 Jellyfin key。

## 3. 状态、停止与端口

```bash
./scripts/linux-vm-status.sh
./scripts/linux-vm-stop.sh
limactl shell --workdir /tmp freetv-linux -- systemctl status freetv-kodi --no-pager
```

| 宿主机地址 | VM 服务 | 说明 |
| --- | --- | --- |
| `http://127.0.0.1:8080/jsonrpc` | Kodi JSON-RPC | HTTP POST，首版无认证，只转发到宿主机 loopback |
| `http://127.0.0.1:8080/` | Kodi Web UI（镜像提供 Chorus2 时） | 与 JSON-RPC 共用 Kodi Web 服务；不额外开放 8081 |
| `http://127.0.0.1:8090/` | FreeTV TV 一体化控制台 | 主屏内嵌 noVNC 实时画面、实体感遥控器、真实 IPTV 频道列表、AI 助手（文字/Fcitx5 语音直输/WAV 兜底） |
| `http://127.0.0.1:6080/vnc.html` | noVNC（x11vnc + websockify） | 宿主机浏览器实时查看 Kodi Xvfb `:99` 画面；支持 `autoconnect=true&resize=scale` 嵌入与全屏/新窗口打开 |

停止脚本同时停止宿主端口转发；不会删除 VM。再次启动使用上面的 start 命令。如果 `freetv-linux` 已存在但缺少 `6080 -> 6080` 转发，`scripts/linux-vm-start.sh` 会自动检查并通过 `limactl edit` 补齐。不要把这三个无认证服务直接暴露到 LAN/公网。

## 4. 使用「小飞」

### Web Remote

宿主机浏览器打开 <http://127.0.0.1:8090>。页面是一体化 TV 控制台：左侧/上方 16:9 主屏通过 iframe 内嵌 `http://127.0.0.1:6080/vnc.html?autoconnect=true&resize=scale&view_only=false` 实时显示 Kodi 画面，提供全屏与新窗口打开按钮及连接状态提示；右侧/下方依次为：

1. **实体感 TV 遥控器（Google TV Chromecast G9N9N 造型）**：修长圆角白色鹅卵石机身、顶部环形方向圆盘（上/下/左/右 + 中央 OK）、中上返回（`←`）与小飞语音 / Assistant 键、中排主页（`⌂`）与静音、快捷媒体牌键（IPTV 直播 / Jellyfin 影库 / 游戏模式）、播放暂停/停止/信息/菜单、频道与快进退、底部电源（停止播放或退出游戏待机）与输入源（TV↔游戏模式），右侧边为标志性凸起音量翘板（Vol + / Vol −，实时显示当前音量）。所有按键调用 `/api/remote`、`/api/volume` 与 `/api/gaming/*`，左侧 16:9 noVNC 实时画面同步反馈；支持方向键、Enter、Esc/Backspace、H、I、M、空格、+/- 等键盘快捷键。
2. **三套可切换游戏手柄 UX（Xbox / Nintendo Switch / PlayStation）**：控制区切换到「游戏手柄」标签页（进入游戏模式时自动推荐切换），支持鼠标、触控（Pointer Events，按住连发/长按持续）与键盘映射（方向键/WASD + J/K/U/I + Q/E + Z/C + Enter/Backspace + M/F/R/5/9 等，可在输入框外开启「游戏键盘直通」，带键位对照浮层）；偏好保存到 `localStorage`（键 `freetv.gamepad.layout`）。三套布局均完整还原实体造型与键位映射：
   - **Xbox**：非对称双摇杆（左摇杆在上、十字键在下），右侧 A（绿，下）/ B（红，右）/ X（蓝，左）/ Y（黄，上），中央 View / Xbox Home / Menu，顶部 LB / RB 与 LT / RT。
   - **Nintendo Switch（Pro 手柄）**：非对称双摇杆；右侧物理位置为 B（下）/ A（右）/ Y（左）/ X（上），与 Xbox 键位互换但发给 RetroArch 的逻辑动作仍为对应 `a/b/x/y`；中央 `−`（Select）/ Capture / Home / `+`（Start），顶部 L / R 与 ZL / ZR（映射为 `l2`/`r2`）。
   - **PlayStation（DualSense / DualShock）**：对称下置双摇杆；右侧 ✕（下，蓝）/ ○（右，红）/ □（左，粉）/ △（上，绿），中央 Create / Touchpad（Select 快捷菜单）/ PS Home / Options，顶部 L1 / R1 与 L2 / R2。
   - **HTML5 Gamepad API 物理手柄转发**：自动轮询 `navigator.getGamepads()`，有实体手柄时在界面显示「已检测到实体手柄 · <id>」并把面键/肩键/方向键/摇杆转发到 `/api/gaming/input`，无实体手柄时静默无报错。
3. **真实 IPTV 频道列表**：只展示探活通过的真实网络频道（含频道名、分组、stream 类型），点击即通过 Gateway 换台；「刷新直播源」按钮调用 `POST /api/iptv/sync` 重新拉流并探活。
4. **AI 助手（小飞）**：中文文字指令、Fcitx5 语音文本直输与 WAV 语音兜底发送后，可在主屏实时看到 Kodi 响应与通知；同时保留本地媒体/Jellyfin 列表一键播放与多轮候选（发送 `第二个`）。

前端按模块拆分：`freetv/web.html` 只保留语义化结构，样式在 `/static/console.css`，脚本在 `/static/console.js`、`/static/remote-g9n9n.js`、`/static/gamepad-ux.js`，由 `freetv/web.py` 的 `/static/<filename>` 路由只读提供（严格防路径穿越，返回正确 Content-Type 与 `X-Content-Type-Options: nosniff`）。页面无第三方外部 JS/CSS 资源（noVNC 静态资源由 VM 本地 6080 提供），默认只绑定宿主机 loopback，因此其他设备需自行建立受控 SSH 隧道。

页面还提供「语音文本直输（Fcitx5）」区：在桌面环境用 Fcitx5 + `fcitx5-voice-input` 把豆包语音识别文本上屏到文本框（或直接键入），按 Enter 发送到 `/api/command`；勾选「自动发送」或访问 `/?autosend=1` 后，停止输入约 0.8 秒自动提交。默认关闭自动发送，避免误触发。

可尝试：

- `小飞，打开 Kodi`
- `播放 流浪地球`
- `播放 流浪` 后发送 `第二个`（多轮候选选择）
- `播放 CCTV-1`（IPTV 频道）
- `音量调到 37`
- `现在播放状态`

音量高于 80 是 R2。页面只显示确认票据，真正的批准必须在 VM 本机终端执行；Web 不能替代确认。

### CLI

```bash
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '播放 流浪地球'
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '播放 CCTV-1'
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '播放 流浪'
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '第二个'
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '音量调到 37'
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '现在播放状态'
```

高音量确认示例：

```bash
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '音量调到 90'
# 从返回的 confirmation_id 取值；30 秒内执行：
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv confirm '<confirmation_id>' --approve
# 重新发送同一业务操作；确认只消费一次，不能重放执行：
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv run --text '音量调到 90'
```

### MCP stdio

```bash
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv mcp
```

进程使用逐行 JSON-RPC 2.0，支持 `initialize`、`tools/list`、`tools/call`。五个工具名和 JSON Schema 来自 `manifest.linux.json`。MCP 只是另一个本地入口，不绕过 Policy/R2/Audit。

### 本地媒体库与真实网络 IPTV

- **本地媒体库**：默认扫描 `/var/lib/freetv/media`；额外目录可用 `--media-dirs` 或 `FREETV_MEDIA_DIRS`（路径分隔符 `:`，支持嵌套子目录）追加，也可用 `FREETV_MEDIA_DIR` / `--media-dir` 覆盖默认根目录。支持 `.mp4/.mkv/.avi/.webm/.m4v/.mov/.mp3/.flac/.m4a`；不跟随符号链接，不接受调用方传入任意路径。provision 生成 `流浪地球.mp4`、`流浪地球-预告.mp4` 和 `星际穿越.mp4` 作为离线验收素材。
- **IPTV M3U/M3U8**：默认读取 `/var/lib/freetv/iptv/*.m3u`，provision 通过 `freetv iptv-sync --max-channels 15 --timeout 6` 生成 `/var/lib/freetv/iptv/live.m3u`。也可通过 `--iptv-playlist` 或 `FREETV_IPTV_PLAYLIST` 指定一个或多个 M3U 文件（路径分隔符 `:`）。解析 `#EXTINF` 的标题、`tvg-name`、`group-title` 以及相对/绝对流地址。**仓库不再安装用本地假 mp4 充当 CCTV 频道的 sample M3U**；无任何可用频道时 Web/CLI 会明确提示运行 `freetv iptv-sync` 或配置自定义 M3U。
- **真实直播源同步与探活**：`freetv iptv-sync`（封装脚本 `scripts/sync-iptv.sh`）默认并发拉取 `https://iptv-org.github.io/iptv/languages/zho.m3u`、`countries/cn.m3u`、`index.m3u`，可通过 `--source-url` 或 `FREETV_IPTV_SOURCE_URLS` 自定义；对候选 URL 做 HTTP 200 + 短超时 `ffprobe` 流探测，过滤死链、403、HTML 与地理封锁源，按中文/新闻/纪录片/国际台等优先级排序，取前 N 个（默认 10~20，provision 用 15）并原子写入 `/var/lib/freetv/iptv/live.m3u`。源全部失败或无可播频道时返回结构化错误且保留既有 live.m3u 不破坏当前库。VM 内示例：

```bash
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv /opt/freetv/bin/freetv iptv-sync --max-channels 15 --timeout 6
# 或宿主机挂载脚本
FREETV_VM_NAME=freetv-linux ./scripts/sync-iptv.sh --max-channels 15 --timeout 6
```

- **搜索与多轮选择**：`media.search_play` 支持 `provider=auto|local|iptv|jellyfin`。精确或唯一匹配直接 `Player.Open`；模糊匹配返回结构化候选列表，下一轮发送 `第二个` / `选择 2` 触发 `selection_index=2`；`打开科幻片` 等中文命令会进入同一搜索链。
- **Web API**：`POST /api/remote` 接收 `{"action": "up|down|left|right|select|back|home|info|context_menu|play_pause|stop|volume_up|volume_down|mute|seek_forward|seek_backward|previous_channel|next_channel", "session_id": "..."}`，低延迟映射到 Kodi `Input.*` / `Player.Stop` / `Application.SetMute` / `Player.Seek` 等 JSON-RPC。`GET /api/library` 返回 `channels`（含 `name`、`group`、`stream` 类型）与 `media`（本地媒体）；`POST /api/iptv/sync` 在界面一键刷新真实直播源并返回频道数。所有动作仍经审计，不接受任意 Kodi 方法。

### Jellyfin 薄适配（可选）

`freetv/jellyfin.py` 通过标准 Jellyfin REST API 搜索媒体并生成直链 stream URL（Kodi 执行 `Player.Open`）：

- 配置（环境变量或 CLI 同名参数）：`FREETV_JELLYFIN_URL`（如 `http://127.0.0.1:8096`）、`FREETV_JELLYFIN_API_KEY`（鉴权用 `X-Emby-Token`，错误与审计中自动脱敏）、可选 `FREETV_JELLYFIN_USER_ID`（改用 `/Users/{id}/Items`）。
- 请求：`GET /Items` 或 `/Users/{userId}/Items`，带 `SearchTerm`、`IncludeItemTypes=Movie,Episode,Video,Audio`、`Recursive=true`、`Limit=20`。
- 播放：`/Videos/{id}/stream?static=true&api_key=...` 或 `/Audio/{id}/stream?static=true&api_key=...`；stream URL 只在 transport 内部交给 Kodi，不进入工具返回值、`/api/library` 或审计。
- 降级：Jellyfin 未配置或不可达时，`provider=auto` 仍正常使用本地媒体与 IPTV；`provider=jellyfin` 返回结构化 `UNAVAILABLE`。`/api/library` 的 `jellyfin` 列表在未配置/不可达时返回空数组，不影响本地媒体和 IPTV。
- VM 首次 provision 会生成合成 key 写入 `/etc/freetv/freetv.env`（0640 `root:freetv`），`freetv-web.service` 与 `/opt/freetv/bin/freetv` 自动加载；**不要把真实 key 写入仓库或文档**。接入真实服务器时修改该文件中的 URL 与 key 并重启 `freetv-web.service`。

### 离线中文语音（按需 WAV ASR + 本地 TTS）

保持按键说话设计：没有常驻麦克风监听或 KWS。所有 WAV 先校验（RIFF/WAVE、非空、时长 ≤ 30s、大小 ≤ 5 MiB），再交给可插拔 ASR 命令，转写文本进入同一 Planner/Gateway/Session，来源标记为 `source="voice"`。

- **ASR 配置**：`FREETV_ASR_BACKEND=auto|command|none`（默认 `auto`）、`FREETV_ASR_COMMAND`（支持 `{wav}` 占位符；未写占位符时 WAV 路径追加为最后一个参数；命令把转写文本打印到 stdout）、`FREETV_ASR_TIMEOUT`（默认 60 秒）。`auto` 优先使用已配置命令，否则探测 `whisper-cli` / `sherpa-onnx`（需遵循「接收 WAV 路径、stdout 输出文本」契约）。
- **CLI**：`freetv voice --wav <path> [--session-id <id>]`。
- **Web**：`POST /api/voice`，支持原始 WAV（`Content-Type: audio/wav`）或 JSON `{"wav_base64": "...", "session_id": "..."}`；超限返回 413/400 结构化错误。
- **TTS 配置**：`FREETV_TTS_BACKEND=auto|espeak|command|none`、`FREETV_TTS_COMMAND`（支持 `{text}` / `{out}` 占位符；无 `{text}` 时文本经 stdin 传入，便于 Piper 等工具）、`FREETV_TTS_PLAY=1|0`、`FREETV_TTS_VOICE`（默认 `cmn`）。`ui.notify(speak=true)` 在 Kodi 通知之外尝试合成 WAV 到状态目录 `tts/`，有 `aplay` 时非阻塞播放；不可用时降级为 `spoke=false`，Kodi 通知仍送达。审计事件 `feedback.tts` 记录 `spoke`、`backend`、`artifact`、`bytes`。
- **VM 默认配置**：provision 安装 `espeak-ng`，验收可验证真实离线中文 TTS（非空 WAV、`spoke=true`、`feedback.tts` 审计）和真实 `aplay` 调用。`/etc/freetv/freetv.env` 中的 `FREETV_ASR_COMMAND` 默认指向 `tests/fake_asr.py`，仅作为无模型的离线演示/验收占位；它保留为按键说话/离线兜底链路，与 Fcitx5 云端语音输入互不替代。
- 示例：

```bash
# VM 内 CLI：先用 espeak-ng 生成一个输入 WAV
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv espeak-ng -w /var/lib/freetv/state/voice.wav --stdin <<< '测试语音'
# 使用命令式 ASR（示例用仓库内占位脚本，真实环境换成 whisper.cpp/sherpa-onnx 包装命令）
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv env \
  FREETV_ASR_BACKEND=command \
  FREETV_ASR_COMMAND='python3 /tmp/freetv/tests/fake_asr.py' \
  /opt/freetv/bin/freetv voice --wav /var/lib/freetv/state/voice.wav
```

### Fcitx5 豆包语音输入（桌面 / Web 直输）

面向有桌面会话和麦克风的 Linux 环境：`fcitx5-voice-input` 通过火山引擎豆包流式 ASR 识别语音，并把文本直接 commit 到当前焦点输入框；在 Web Remote 中焦点落在「语音文本直输（Fcitx5）」文本框时即可上屏后按 Enter 发送。

```bash
# 检测 + 安装（幂等；账号密钥不落仓库）
scripts/install-fcitx5-voice-input.sh --check
scripts/install-fcitx5-voice-input.sh --install --home "$HOME" --user "$USER"
# 仅重写配置骨架（API Key 来自环境变量，不会回显）
FREETV_VOLC_API_KEY="$FREETV_VOLC_API_KEY" \
  scripts/install-fcitx5-voice-input.sh --config-only --force-config
```

- **配置**：写入 `~/.config/fcitx5/conf/voiceinput.conf`（`ActiveBackend=volcengine`）和 `voiceinput-volcengine.conf`（默认 `Endpoint=wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_async`、`ResourceId=volc.seedasr.sauc.duration`；密钥模式 `FREETV_VOLC_AUTH_MODE=api_key|app_access_key`，对应 `FREETV_VOLC_API_KEY` 或 `FREETV_VOLC_APP_KEY`+`FREETV_VOLC_ACCESS_KEY`，文件权限 0600）。
- **平台差异**：上游 Release 仅提供 amd64 `.deb`/rpm，Ubuntu/Debian arm64 暂无预编译包。脚本会安装 `fcitx5` 基础包、写入配置骨架，并在无匹配资产时打印源码编译/ONNX Runtime 手动步骤、以退出码 3 跳过插件安装；`freetv doctor` 中 `fcitx5` 报 `warn`。
- **验证**：装好插件后重启 fcitx5/会话，确认 `fcitx5 --version`、`/usr/lib/*/fcitx5/voice-input-addon.so` 与配置存在；真实语音上屏需桌面会话的 PulseAudio/PipeWire 麦克风与公网可达的火山 ASR 额度，headless Lima VM 无法验证真实上屏。
- **与 WAV ASR 的关系**：Fcitx5 负责桌面/Web 的语音转文本，WAV `POST /api/voice` / `freetv voice --wav` 继续作为按键说话与离线兜底；两条链路最终都进入同一 Planner/Gateway/Policy/Audit。

### 健康诊断 `freetv doctor`

```bash
freetv doctor            # 人读文本，任一关键项失败返回非零
freetv doctor --json     # 机器可读 JSON（验收脚本使用）
```

只读检查项：Kodi JSON-RPC Ping（关键）、Web Remote `/api/status`（关键）、Jellyfin 配置/可达性（可选，不泄露 key）、TTS（`espeak-ng` 或命令，可选）、ASR（command/auto/none，关键）、Fcitx5 + voiceinput 插件与配置（可选）、systemd 服务状态（`systemctl is-active freetv-kodi.service freetv-web.service`，无 systemd 时优雅 `skipped`）。

### 游戏模式（RetroArch）

Kodi 与 RetroArch 共用 Xvfb `:99`：进入游戏模式时 FreeTV 会先暂停 Kodi 播放并隐藏 Kodi 窗口，再在 `:99` 上全屏启动 RetroArch，noVNC 主屏（`:6080`）立即切换到真实游戏画面；退出时优雅退出 RetroArch 并恢复 Kodi 电视画面与播放。

```bash
# 安装（provision 自动执行；可单独重跑）
sudo bash /tmp/freetv/scripts/install-gaming.sh

# 状态 / 启动 / 输入 / 停止 / 配置（CLI）
/opt/freetv/bin/freetv gaming status
/opt/freetv/bin/freetv gaming launch --game freetv-homebrew --core nestopia
/opt/freetv/bin/freetv gaming input --action right
/opt/freetv/bin/freetv gaming stop
/opt/freetv/bin/freetv gaming config --set video_vsync=false

# Web API
curl -s http://127.0.0.1:8090/api/gaming/status | python3 -m json.tool
curl -s -X POST http://127.0.0.1:8090/api/gaming/launch -H 'Content-Type: application/json' -d '{"game":"freetv-homebrew"}'
curl -s -X POST http://127.0.0.1:8090/api/gaming/input  -H 'Content-Type: application/json' -d '{"action":"right","hold_ms":150}'
curl -s -X POST http://127.0.0.1:8090/api/gaming/stop
```

- **核心与游戏**：核心来自 apt（`libretro-nestopia/gambatte/mgba/snes9x/genesisplusgx`，路径 `/usr/lib/aarch64-linux-gnu/libretro/`）；ROM 只认 `/var/lib/freetv/games/` 下的白名单后缀（`.nes/.gba/.sfc/...`）。首版权游戏是仓库 `scripts/make-homebrew-rom.py` 生成的自制开源 NES homebrew ROM（`freetv-homebrew.nes`，方向键移动角色、A 键换背景色），零第三方版权。
- **输入双通道**：游戏键位（up/down/left/right/a/b/x/y/l/r/l2/r2/l3/r3/start/select）经 `xdotool` XTEST 注入；系统动作（`pause/menu/home/reset/save_state/load_state/fast_forward/screenshot`）走 RetroArch UDP 网络命令（`network_cmd_port=55355`）。`POST /api/gaming/input` 的 `action` 既接受上述标准动作名，也接受布局无关别名（`lt/zl→l2`、`rt/zr→r2`、`lb/l1→l`、`rb/r1→r`、`fastForward→fast_forward`、`rewind`、`saveState/loadState`、`home` 等），并支持动作数组批量提交（返回 `method=batch`、`actions` 与逐项 `results`）。
- **配置托管**：`retroarch.cfg` 位于 `/var/lib/freetv/.config/retroarch/`，已设 `config_save_on_exit=false`（RetroArch 退出会整文件重写配置，必须关闭才不会被覆盖）。无 GPU 调优：`video_driver=gl`（实测 `sdl2` 在无 WM 的 Xvfb 下只创建 1x1 窗口、`vulkan` 无 ICD）、关垂直同步/平滑、低延迟音频。Web/CLI 只能改白名单键（驱动/宽高比/垂直同步/平滑/帧延迟/刷新率/网络命令端口等），并持久化回文件。
- **诊断**：`freetv doctor` 新增 `retroarch`（安装与版本）与 `retroarch_cores`（核心/游戏数量）两项可选检查。

### Orca Planner（可选）

默认 planner 为离线确定性的 `scripted`（可离线、可重复、作为 Orca 不可用时的兜底）。Linux 后端可使用之前已验证的 Orca/OpenCode 一次性规划器与只读 MCP stdio：

```bash
# CLI 单轮使用 Orca Planner
/opt/freetv/bin/freetv --backend linux run --text '播放 CCTV-1' --planner orca --orca-command opencode
# 查看隔离的 OpenCode MCP 配置（只暴露 FreeTV 工具 schema，planner 调用受只读限制）
/opt/freetv/bin/freetv --backend linux mcp-config
```

可用环境变量：`FREETV_PLANNER=orca`、`FREETV_ORCA_COMMAND`、`FREETV_ORCA_MODEL`、`FREETV_PLANNER_TIMEOUT`；`FREETV_PLANNER_FALLBACK=0` 或 `--no-planner-fallback` 可关闭失败回退。Orca 不可用/超时/输出不合法时默认回退 `scripted` 并写入 `planner.fallback` 审计事件。Web Remote 默认 `scripted`，启动时传 `--planner orca`（或给 `freetv-web.service` 增加对应环境/参数）即可切换。MCP stdio 支持 `initialize`、`tools/list`、`tools/call`，`--read-only` 仅返回 schema 并拒绝 `tools/call`。

## 5. 自动化与真实验收

宿主机运行全部 Python 测试：

```bash
python3 -m unittest discover -s tests -t . -v
```

其中 Linux/Jellyfin/Voice 测试只 mock 外部 HTTP 边界（Kodi、Jellyfin）与本地命令，Gateway/Policy/Session/MCP/Web 使用真实代码；Android 既有测试保持运行。静态检查：

```bash
bash -n scripts/linux-vm-start.sh scripts/linux-vm-stop.sh \
  scripts/linux-vm-status.sh scripts/linux-vm-acceptance.sh linux-vm/provision.sh \
  linux-vm/freetv-vnc.sh scripts/sync-iptv.sh scripts/install-fcitx5-voice-input.sh
python3 -m py_compile freetv/*.py linux-vm/acceptance.py tests/*.py
limactl validate linux-vm/freetv.lima.yaml
```

真实 VM 验收：

```bash
FREETV_EVIDENCE_DIR=/private/var/folders/0j/f3m673v518s6c7_sgrfwftd40000gn/T/opencode/freetv-linux-jellyfin-voice-evidence \
  ./scripts/linux-vm-acceptance.sh
```

验收链覆盖：宿主 `curl http://127.0.0.1:6080/vnc.html` 200 与 guest `freetv-kodi/freetv-vnc/freetv-web` 均 `active` → Kodi Ping/版本 → 中文启动和本地媒体播放并验证播放位置前进 → 模糊候选与 `第二个` 多轮选择 → `/var/lib/freetv/iptv/live.m3u` 存在且从 `/api/library` 取真实探活频道并通过 `media.search_play` 真实 `Player.Open`（播放位置前进）→ `/api/remote` 发送 `Home`/`Right`/`Select` 返回 `OK`（静音切换回读）→ 音量 37 真实回读 → 高音量 R2 无确认拒绝 → Input 暂停/继续及 speed 0/1 → Kodi 通知 → 状态读取 → 真实 MCP stdio → 真实 `espeak-ng` 离线 TTS（非空 WAV、`spoke=true`、`feedback.tts` 审计）→ 真实 `freetv voice --wav`（WAV 校验、命令式 ASR、`source=voice`、会话内 TTS）→ 本机 fake Jellyfin HTTP 服务器（真实 Kodi 播放 Jellyfin stream URL 且播放位置前进、`/api/library` 展示、未启动时降级为空、API key 不入审计/响应）→ Web Remote `/api/voice` 原始 WAV 上传与 `/api/tool` Jellyfin 一键播放 → guest `freetv doctor --json`（断言各检查项与无 key 泄露）、`scripts/install-fcitx5-voice-input.sh --check` 与 Fcitx5 检测 → 宿主机 8080/8090 调用（含 `/api/library` 真实频道、`POST /api/remote`、`POST /api/command` 语音文本直输）→ 从 Xvfb `:99` 用 `ffmpeg -f x11grab` 抓一帧 PNG（证据 `tv-screen.png`）。结果写入 `acceptance.json`，原始日志、服务状态、版本、语音输入 WAV、截图和宿主机响应保存到证据目录。

查看运行数据：

```bash
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv cat /var/lib/freetv/state/acceptance.json
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv tail -n 20 /var/lib/freetv/state/audit.jsonl
limactl shell --workdir /tmp freetv-linux -- journalctl -u freetv-kodi -n 100 --no-pager
```

## 6. 常见问题

- **首次启动停在镜像下载**：检查 `curl -IL https://mirror.sysu.edu.cn/ubuntu-cloud-images/releases/24.04/release-20261213/ubuntu-24.04-server-cloudimg-arm64.img`；配置固定了 SHA-256，下载完成前不要宣称 VM 已 provision。
- **8090 页面看不到 TV 画面 / 6080 不通**：确认 `linux-vm/freetv.lima.yaml` 含 `6080 -> 6080` 转发并重新运行 `./scripts/linux-vm-start.sh`（会编辑已有 VM 配置）；VM 内检查 `systemctl status freetv-kodi freetv-vnc`，以及 `x11vnc` 是否附加 `:99`、Xauthority 固定为 `/var/lib/freetv/state/Xauthority`。手工验证：`curl -fsS http://127.0.0.1:6080/vnc.html`。
- **IPTV 频道列表为空**：说明当前网络未探活出可播流。运行 `freetv iptv-sync --max-channels 15 --timeout 6`（或 `./scripts/sync-iptv.sh`）并查看来源与探活失败统计；若离线，可设置 `FREETV_IPTV_PLAYLIST=/path/to/custom.m3u`。不再回退本地假 mp4 频道。
- **Kodi 未就绪**：查看 `freetv-kodi.service`、journal 和 `/var/lib/freetv/.kodi/temp/kodi.log`；首版在无音频设备 VM 中通过 `KODI_AE_SINK=ALSA` 和 null ALSA 配置运行，确认 Xvfb、软件 GL 与 8080 服务均启动。
- **Web 可连但命令失败**：8090 可用不代表 Kodi 已就绪；调用 `screen.observe` 和 Kodi `JSONRPC.Ping` 分别定位。
- **R2 超时/拒绝**：这是预期 fail-closed 行为，超时或拒绝不会触碰 Kodi。
- **Jellyfin 未显示**：确认 `/etc/freetv/freetv.env` 中 `FREETV_JELLYFIN_URL` 可达且 `FREETV_JELLYFIN_API_KEY` 已配置（不要在日志中打印 key），然后重启 `freetv-web.service`；不可达时 `/api/library` 的 `jellyfin` 会降级为空数组。
- **语音无转写**：检查 `FREETV_ASR_BACKEND` 与 `FREETV_ASR_COMMAND`；命令必须能从 stdout 输出非空文本并以 WAV 路径作为参数。WAV 必须是 PCM RIFF/WAVE 且不超过 30 秒/5 MiB。
- **没有语音反馈**：`ui.notify(speak=true)` 在找不到 `espeak-ng`/配置命令或合成失败时返回 `spoke=false` 并继续送达 Kodi 通知；查看审计 `feedback.tts` 的 `decision`（`allow`/`fallback`）与 `artifact`。
- **Fcitx5/voiceinput 未安装或无法语音上屏**：先跑 `freetv doctor` 和 `scripts/install-fcitx5-voice-input.sh --check`。确认 `fcitx5` 已安装、`/usr/lib/*/fcitx5/voice-input-addon.so` 与 `~/.config/fcitx5/conf/voiceinput-volcengine.conf` 存在；Ubuntu arm64 上游暂无预编译包时按脚本输出从源码编译。确认当前桌面使用 fcitx5（`im-config -n fcitx5`/重新登录）、麦克风经 PulseAudio/PipeWire 可用、`FREETV_VOLC_*` 已注入且有公网与火山 ASR 额度；运行日志里不要打印 key 值。
- **Web 语音文本没有自动发送**：确认勾选「自动发送」或 URL 带 `?autosend=1`，并在文本框停止输入约 0.8 秒；默认需按 Enter 手动发送。
- **`freetv doctor` 退出非零**：查看输出中 `[fail]` 项；关键项为 Kodi Ping、Web `/api/status`、ASR、systemd。Jellyfin/TTS/Fcitx5 为可选或告警项，不单独导致失败。

## 7. 已知限制与下一步

当前已支持 noVNC 实时 TV 画面、一体化 Web 控制台（实体感遥控器 + 真实 IPTV 频道列表 + AI 助手）、本地媒体库（多目录递归）、真实网络 IPTV 同步/探活、Jellyfin 薄适配、多轮候选选择、可选 Orca Planner、按需 WAV 离线语音（命令式 ASR + espeak-ng/命令式 TTS）、Fcitx5 豆包语音输入（桌面/Web 文本直输）与 `freetv doctor` 健康诊断。公网 IPTV 可用性依赖 iptv-org 上游与 VM 网络，部分源存在地理封锁、限时或临时失效，刷新会重新探活；noVNC 为无认证 loopback 服务，不要暴露到 LAN/公网。语音没有常驻 KWS/唤醒词监听，WAV command ASR 仍是离线占位/兜底链路；Fcitx5 链路依赖用户火山引擎账号额度与公网，上游暂无 arm64 预编译包（VM 需源码编译插件），headless VM 无麦克风桌面会话无法验证真实语音上屏；Jellyfin 仅覆盖搜索、列表和直链播放；仍没有在线影视搜索、账号体系、GPU 硬解或真实硬件适配。建议下一步在真实 Linux TV 硬件上验证硬解、音频输出、物理遥控器与长时间直播稳定性。

## 8. 智能体组件（Agent Runtime：Orca / Pi Agent / Magpie / Rules）

- 后端选择：`FREETV_AGENT_BACKEND=auto|orca|pi|magpie|rules`（写入 `/etc/freetv/freetv.env`），或在 Web 控制台 AI 助手区域直接用下拉框切换；切换即时生效并持久化到 `/var/lib/freetv/state/agent-config.json`。
- 自动优先级 `orca > pi > magpie > rules`；任一后端未安装、缺少凭据、超时或返回非法协议时自动降级到 `rules`，响应与 `/api/status` 会给出 `requested` / `used` / `fallback_reason`。`rules` 永远可用，保证电视控制不中断。
- 状态 API：

```bash
curl -s http://127.0.0.1:8765/api/agent/status | python3 -m json.tool
curl -s -X POST http://127.0.0.1:8765/api/agent/backend -H 'Content-Type: application/json' -d '{"backend":"auto"}'
```

- 诊断与探测：

```bash
limactl shell --workdir /tmp freetv-linux -- /opt/freetv/bin/freetv doctor --json
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv env PYTHONPATH=/tmp/freetv bash /tmp/freetv/scripts/install-agent-runtimes.sh --probe --state-dir /var/lib/freetv/state
```

- Pi Agent：需要 Node.js >= 22.19 与 Pi 登录态/`FREETV_PI_MODEL`+`FREETV_PI_API_KEY`（或 `~/.pi/agent/auth.json`）。安装：`curl -fsSL https://pi.dev/install.sh | sh` 或 `npm install -g --ignore-scripts @earendil-works/pi-coding-agent`。FreeTV 使用隔离的 `--agent-dir` 与 `--mcp-config` 把 FreeTV MCP 只读工具注入 Pi。
- Orca CLI：默认 runner 为 `opencode`（`FREETV_ORCA_COMMAND`），可用 `FREETV_ORCA_CLI` 指定 `orca` CLI；VM 内无二者时状态显示不可用与指引，`--planner orca` 兼容旧用法。
- Magpie：安装 `curl -fsSL https://usemagpie.ai/install.sh | sh` 并启动本地网关（默认 `http://127.0.0.1:3425/v1`），配置 `FREETV_MAGPIE_GATEWAY` / `FREETV_MAGPIE_MODEL` / `FREETV_MAGPIE_API_KEY`（或网关键 `MAGPIE_GATEWAY_KEY`）；也可用 `FREETV_MAGPIE_COMMAND` 指定自定义 CLI 适配器。
- `provision.sh` 默认仅探测并打印安装指引；设置 `FREETV_INSTALL_AGENT_RUNTIMES=1` 可尝试安装 Pi（需 Node >= 22.19），再加 `--with-magpie`/`FREETV_INSTALL_MAGPIE=1` 可尝试安装 Magpie，失败不阻塞部署。
