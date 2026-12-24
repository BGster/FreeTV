# Linux VM TV 运行手册

本文是当前主线的操作入口。Android 代码仍按 [Stage 0 运行手册](stage0-demo.md) 独立保留。

## 1. 组件与边界

| 组件 | 选择 | 用途 |
| --- | --- | --- |
| VM | Lima `freetv-linux`，Ubuntu 24.04 LTS arm64（`release-20261213`，镜像 SHA-256 固定；中大镜像下载），`vmType: vz`，4 CPU / 4 GiB / 20 GiB | 可重复创建的真实 Linux 环境 |
| TV UI / 播放 | Kodi apt 包，Xvfb + Mesa 软件 GL | TV UI、本地媒体、音量、通知和状态 |
| 兜底播放器 | mpv apt 包 | 白名单 `app.launch` 启动；首版主链路仍用 Kodi |
| 媒体 | ffmpeg 生成的真实 MP4 + 可配置本地媒体库 + IPTV M3U | 离线、可重复、无版权素材依赖；支持接入真实媒体目录和频道列表 |
| 助手 | Python 3.11 标准库 + FreeTV 五工具 Gateway | 中文 Planner、Policy、审计、CLI/MCP/Web |

```mermaid
flowchart TD
    H[macOS 宿主机浏览器 / curl] -->|127.0.0.1:8090| W[VM Web Remote]
    H -.->|127.0.0.1:8080| J[Kodi JSON-RPC]
    C[CLI / MCP stdio] --> G[FreeTV Gateway]
    W --> S[Linux Session + scripted Planner]
    S --> G
    G --> P[Policy R0-R4 + Audit]
    P --> T[Linux DeviceTransport]
    T --> J
    J --> K[Kodi on Xvfb / 软件 GL]
    T --> M[固定目录中的本地媒体]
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
3. 安装 Kodi、mpv、Xvfb、ffmpeg 与 Python，创建独立用户、配置和演示媒体；
4. 写入 Kodi Web/JSON-RPC 与 ALSA 配置，启动 `freetv-kodi.service`；
5. 安装 `/opt/freetv/bin/freetv` CLI 包装脚本和 `freetv-web.service`；
6. 重启服务，检查转发端口并执行真实 guest/host 验收。

资源为 4 CPU、4 GiB 内存、20 GiB 磁盘。镜像已配置 `/tmp/freetv` writable mount；provision 也显式验证此挂载，失败就停止。

已 provision 的 VM 仍需执行幂等 provision，但可跳过验收：

```bash
./scripts/linux-vm-start.sh --skip-acceptance
```

重复运行完整 start 会重复验收；apt 与 ffmpeg 媒体生成是幂等的。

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
| `http://127.0.0.1:8090/` | FreeTV Web Remote | 中文命令、候选、音量、状态与最近审计 |

停止脚本同时停止宿主端口转发；不会删除 VM。再次启动使用上面的 start 命令。不要把这两个无认证服务直接暴露到 LAN/公网。

## 4. 使用「小飞」

### Web Remote

宿主机浏览器打开 <http://127.0.0.1:8090>。页面无外部 JS/CSS 资源，可用于手机尺寸浏览器；默认只绑定宿主机 loopback，因此其他设备需自行建立受控 SSH 隧道。页面会读取 `/api/library` 展示本地媒体与 IPTV 频道，点击即可一键播放；多候选时可在输入框发送序号（如 `第二个`）。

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

### 本地媒体库与 IPTV M3U

- **本地媒体库**：默认扫描 `/var/lib/freetv/media`；额外目录可用 `--media-dirs` 或 `FREETV_MEDIA_DIRS`（路径分隔符 `:`，支持嵌套子目录）追加，也可用 `FREETV_MEDIA_DIR` / `--media-dir` 覆盖默认根目录。支持 `.mp4/.mkv/.avi/.webm/.m4v/.mov/.mp3/.flac/.m4a`；不跟随符号链接，不接受调用方传入任意路径。provision 生成 `流浪地球.mp4`、`流浪地球-预告.mp4` 和 `星际穿越.mp4` 作为离线验收素材。
- **IPTV M3U/M3U8**：默认读取 `/var/lib/freetv/iptv/*.m3u`（provision 安装 `linux-vm/freetv-sample.m3u` 为 `sample.m3u`，指向 VM 内本地演示文件以保证离线验收不依赖公网）。也可通过 `--iptv-playlist` 或 `FREETV_IPTV_PLAYLIST` 指定一个或多个 M3U 文件（路径分隔符 `:`）。解析 `#EXTINF` 的标题、`tvg-name`、`group-title` 以及相对/绝对流地址。
- **搜索与多轮选择**：`media.search_play` 支持 `provider=auto|local|iptv`。精确或唯一匹配直接 `Player.Open`；模糊匹配返回结构化候选列表，下一轮发送 `第二个` / `选择 2` 触发 `selection_index=2`；`打开科幻片` 等中文命令会进入同一搜索链。
- **接入公网 IPTV**：可下载 [iptv-org](https://github.com/iptv-org/iptv) 的 M3U 到 VM 或挂载路径，然后设置 `FREETV_IPTV_PLAYLIST=/path/to/playlist.m3u` 或 `--iptv-playlist`。公网频道可用性取决于上游与 VM 网络，离线验收仍使用随仓库提供的 sample M3U。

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

其中 Linux 测试只 mock 外部 Kodi HTTP 边界，Gateway/Policy/Session/MCP/Web 使用真实代码；Android 既有测试保持运行。静态检查：

```bash
bash -n scripts/linux-vm-start.sh scripts/linux-vm-stop.sh \
  scripts/linux-vm-status.sh scripts/linux-vm-acceptance.sh linux-vm/provision.sh
python3 -m py_compile freetv/*.py linux-vm/acceptance.py tests/*.py
limactl validate linux-vm/freetv.yaml
```

真实 VM 验收：

```bash
FREETV_EVIDENCE_DIR=/private/var/folders/0j/f3m673v518s6c7_sgrfwftd40000gn/T/opencode/freetv-linux-media-evidence \
  ./scripts/linux-vm-acceptance.sh
```

验收链覆盖：Kodi Ping/版本 → 中文启动和本地媒体播放并验证播放位置前进 → 模糊候选与 `第二个` 多轮选择 → IPTV sample M3U 频道真实 `Player.Open` 与播放位置前进 → 音量 37 真实回读 → 高音量 R2 无确认拒绝 → Input 暂停/继续及 speed 0/1 → Kodi 通知 → 状态读取 → 真实 MCP stdio → JSONL 审计 → 宿主机 8080/8090 调用（含 `/api/library` 浏览与 `/api/tool` 一键播放 IPTV 频道）。结果写入 `acceptance.json`，原始日志、服务状态、版本和宿主机响应保存到证据目录。

查看运行数据：

```bash
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv cat /var/lib/freetv/state/acceptance.json
limactl shell --workdir /tmp freetv-linux -- sudo -u freetv tail -n 20 /var/lib/freetv/state/audit.jsonl
limactl shell --workdir /tmp freetv-linux -- journalctl -u freetv-kodi -n 100 --no-pager
```

## 6. 常见问题

- **首次启动停在镜像下载**：检查 `curl -IL https://mirror.sysu.edu.cn/ubuntu-cloud-images/releases/24.04/release-20261213/ubuntu-24.04-server-cloudimg-arm64.img`；配置固定了 SHA-256，下载完成前不要宣称 VM 已 provision。
- **Kodi 未就绪**：查看 `freetv-kodi.service`、journal 和 `/var/lib/freetv/.kodi/temp/kodi.log`；首版在无音频设备 VM 中通过 `KODI_AE_SINK=ALSA` 和 null ALSA 配置运行，确认 Xvfb、软件 GL 与 8080 服务均启动。
- **Web 可连但命令失败**：8090 可用不代表 Kodi 已就绪；调用 `screen.observe` 和 Kodi `JSONRPC.Ping` 分别定位。
- **R2 超时/拒绝**：这是预期 fail-closed 行为，超时或拒绝不会触碰 Kodi。
- **通知/TTS**：首版通知是 Kodi 原生通知；文本日志是回执，不代表已发声。语音与 TTS 是后续能力。

## 7. 已知限制与下一步

当前已支持本地媒体库（多目录递归）、IPTV M3U/M3U8 播放列表、多轮候选选择、可选 Orca Planner 与 Web Remote 媒体库浏览/一键播放。仍没有 Jellyfin/Emby 接入、在线影视搜索、语音 ASR/TTS、账号体系、GPU 硬解或真实硬件适配；公网 IPTV 播放依赖上游流和 VM 网络，离线验收只保证 sample M3U 指向的本地流。建议下一步优先选择 Jellyfin 做薄适配（复用同一五工具/Policy 边界），随后接入固定 WAV ASR + TTS，最后针对选定硬件验证显示、硬解、音频和遥控。
