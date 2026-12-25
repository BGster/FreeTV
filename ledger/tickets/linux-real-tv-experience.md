---
feature: linux-real-tv-experience
状态: 完成（真实 Lima/Kodi 验收通过；host 122 测试通过；待协调人集成）
日期: 2026-12-25
---

# 工单：Linux VM 升级为真实可看、可播、可控的 TV 基础体验

## 背景

上一版 Linux VM TV 被用户评价为 toy：Kodi 跑在黑盒 Xvfb `:99` 里，8090 只有简陋表单，看不到电视画面；`freetv-sample.m3u` 用本地假 mp4 冒充 CCTV 频道，没有真实网络 IPTV；缺少实体遥控器与直观控制反馈。本工单把三块缺口补齐为真实、可验收的基础体验。

## 范围与验收

- [x] **实时可见 TV 画面**：`linux-vm/provision.sh` 安装 `x11vnc`、`novnc`、`websockify`；Kodi 使用固定 `DISPLAY=:99` 与固定 Xauthority `/var/lib/freetv/state/Xauthority`；新增 `linux-vm/freetv-vnc.service`（`After=freetv-kodi.service`）由 `linux-vm/freetv-vnc.sh` 启动 x11vnc 与 `websockify --web=/usr/share/novnc 0.0.0.0:6080 127.0.0.1:5900`。
- [x] `linux-vm/freetv.lima.yaml` 增加 `6080 -> 6080` 端口转发；`scripts/linux-vm-start.sh` 对已有 `freetv-linux` 检查 mounts 与 6080 转发，缺失时自动 `limactl edit` 补齐；保留 `freetv.yaml -> freetv.lima.yaml` 兼容软链。
- [x] **真实 IPTV 直播源同步与探活**：新增 `freetv/iptv_sync.py`、`freetv iptv-sync`、`scripts/sync-iptv.sh`；从 iptv-org 中文/中国/全量 M3U 拉取候选（支持 `--source-url` / `FREETV_IPTV_SOURCE_URLS`），并发 HTTP + `ffprobe` 探活过滤死链/403/HTML/地理封锁，按中文/新闻/纪录片/国际免费台优先排序后原子写入 `/var/lib/freetv/iptv/live.m3u`；源全失败或无可播流时结构化报错且保留既有 live.m3u。
- [x] 移除 `linux-vm/freetv-sample.m3u` 假频道安装；无可用频道时明确提示运行 `freetv iptv-sync` 或配置自定义 M3U。provision 末尾执行 `freetv iptv-sync --max-channels 15 --timeout 6`。
- [x] **真实 TV 遥控控制**：`freetv/linux.py`、`freetv/manifest.linux.json`、`freetv/web.py` 增加 `Input.Up/Down/Left/Right/Select/Back/Home/ContextMenu/Info`、`Player.Stop`、`Application.SetMute`、`Player.Seek` 及播放/音量/上下台动作；新增 `POST /api/remote` 低延迟入口（仍走审计与白名单）；`GET /api/library` 返回真实 `channels`（`name/group/stream`）与 `media`；新增 `POST /api/iptv/sync` 一键刷新。
- [x] **一体化控制台** `freetv/web.html`：16:9 主屏内嵌 noVNC（`autoconnect=true&resize=scale&view_only=false`）并提供全屏/新窗口与连接状态；实体感遥控器（方向盘+OK、返回、主页、信息、播放/暂停、停止、音量 -/+/静音、上一台/下一台、键盘方向键/Enter/ESC）；真实 IPTV 频道列表点击换台与刷新；保留 AI 助手小飞（文字、Fcitx5 语音直输、WAV 语音兜底）。
- [x] **单测与真实验收**：新增 `tests/test_iptv_sync.py`（10 项：mock HTTP/ffprobe 探活筛选、失败降级、原子写入、边界参数）与 `tests/test_remote.py`（10 项：Kodi 遥控映射与 Web API `/api/remote`、`/api/iptv/sync`、控制台标记）；`tests/kodi_fake.py` 扩展 Input/Stop/Mute/Seek。`linux-vm/acceptance.py` 与 `scripts/linux-vm-acceptance.sh` 升级为真实频道动态选台、6080/服务检查、`/api/remote` 与 Xvfb 截图验证。
- [x] 更新 `docs/runbooks/linux-vm-tv.md`、`ledger/tickets/README.md` 与本工单。

## 决策（决定 + 理由 + 否决方案）

1. **决定**：Kodi 与 x11vnc 共享固定 Xauthority `/var/lib/freetv/state/Xauthority`，x11vnc 由独立 `freetv-vnc.service` 托管并在脚本内同时启动 x11vnc + websockify。**理由**：动态查找 Xvfb `-auth` 参数在重启/竞态下不稳定，固定路径彻底消除 x11vnc 认证失败；单服务脚本便于 systemd 统一启停和验收 `active`。**否决方案**：运行时 grep Xvfb 命令行找 auth 文件，或拆成两个无依赖的 systemd unit。
2. **决定**：真实直播源采用成熟公开的 iptv-org M3U + 本机并发 HTTP/`ffprobe` 探活筛选，provision 异步同步 15 个可用台；删除假 sample M3U。**理由**：用户明确反对本地假 mp4 冒充直播频道；探活保证列表中的频道当前网络真实可拉流，过滤死链/403/HTML/地理封锁；原子写入避免刷新中断导致坏库。**否决方案**：内置固定频道清单（易失效），或保留假 mp4 作为默认频道。
3. **决定**：遥控动作经 `LinuxDeviceTransport.remote()` 白名单映射到 Kodi JSON-RPC，Web 新增 `/api/remote`；不开放任意 JSON-RPC 方法透传。**理由**：保持 Policy/审计边界和低延迟，前端按键与物理遥控语义一一对应，避免公网/Web 端成为任意 Kodi 控制通道。**否决方案**：前端直连 8080 JSON-RPC，或透传任意 method。
4. **决定**：Web 主屏通过 iframe 嵌入本地 noVNC `vnc.html`，并保留全屏/新窗口入口；不自行实现视频转码/WebRTC 推流。**理由**：Xvfb 上 x11vnc + noVNC 是 Ubuntu 24.04 apt 原生、低依赖、毫秒级反射 Kodi 画面与遥控反馈的方案，可直接操作真实桌面。**否决方案**：ffmpeg 屏幕采集 + HLS/MJPEG（延迟高、交互弱），或仅提供截图轮询。
5. **决定**：`freetv.lima.yaml` 作为主配置文件，`freetv.yaml` 保留为指向它的兼容软链。**理由**：任务约定 `freetv.lima.yaml` 路径，同时不破坏既有文档/脚本对 `freetv.yaml` 的引用。**否决方案**：删除旧路径导致历史验收命令失败。

## 证据与 commit

- 实现 commit：`46cd8252e148e2b203ebb2e11c4949188ce1ac9c`（branch `BGster/linux-real-tv-experience`，基于 `develop` `b7b41ab`）。本工单与索引随后单独提交。
- 改动文件：新增 `freetv/iptv_sync.py`、`linux-vm/freetv-vnc.service`、`linux-vm/freetv-vnc.sh`、`linux-vm/freetv.lima.yaml`、`scripts/sync-iptv.sh`、`tests/test_iptv_sync.py`、`tests/test_remote.py`；修改 `freetv/cli.py`、`freetv/linux.py`、`freetv/manifest.linux.json`、`freetv/web.py`、`freetv/web.html`、`linux-vm/provision.sh`、`linux-vm/freetv-kodi.service`、`linux-vm/acceptance.py`、`scripts/linux-vm-start.sh`、`scripts/linux-vm-acceptance.sh`、`tests/kodi_fake.py`、`docs/runbooks/linux-vm-tv.md`；删除 `linux-vm/freetv-sample.m3u`（`freetv.yaml` 转为兼容软链）。
- Host 测试：`python3 -m unittest discover -s tests -t .` → `Ran 122 tests in 43.497s / OK`（新增 20 个 IPTV sync/remote 测试，既有 102 个保持通过）。
- 静态检查：`python3 -m compileall -q freetv tests linux-vm/acceptance.py`、`bash -n scripts/linux-vm-start.sh scripts/linux-vm-stop.sh scripts/linux-vm-status.sh scripts/linux-vm-acceptance.sh linux-vm/provision.sh linux-vm/freetv-vnc.sh scripts/sync-iptv.sh scripts/install-fcitx5-voice-input.sh`、`limactl validate linux-vm/freetv.lima.yaml` 与 `linux-vm/freetv.yaml`、`git diff --check` 全绿。
- 真实 Lima VM 验收：`./scripts/linux-vm-start.sh --skip-acceptance` provision + `bash ./scripts/linux-vm-acceptance.sh` 退出码 0，证据目录 `.freetv-evidence/`（含 `host-acceptance.json`、`guest-acceptance.json`、`host-novnc.html`、`tv-screen.png`、`host-web-library.json` 等）。
- 实时画面证据：宿主机 `curl -fsS http://127.0.0.1:6080/vnc.html` 返回 HTTP 200（15212 bytes）；VM 内 `systemctl is-active freetv-kodi freetv-vnc freetv-web` 为 `active active active`；固定 Xauthority 下 x11vnc 正常附加 `:99`。
- 真实 IPTV 证据：`freetv iptv-sync --max-channels 15 --timeout 6` 探测 27 个候选（`failed=12`）并写入 15 个可播频道（`/var/lib/freetv/iptv/live.m3u`，31 行 / 1893 bytes）；来源 `languages/zho.m3u` 249 条、`countries/cn.m3u` 165 条、`index.m3u` 11478 条；样例频道包括 `CCTV+ 2 (600p) [Not 24/7]`（News，`https://cd-live-stream.news.cctvplus.com/live/smil:CHANNEL2.smil/playlist.m3u8`）、`CCTV-1 (720p)`（General，`http://74.91.26.218:82/live/cctv1hd.m3u8`）、`CCTV-13 (720p)`（News）、`CCTV-4 Asia (720p)`、`CCTV-Weapon & Technology (1080p)`（Documentary）。
- 播放与遥控证据：通过 Web API `media.search_play` 真实播放探活频道 `CCTV+ 2 (600p) [Not 24/7]`，Kodi `Player.GetActivePlayers` 返回 `video`，播放位置 `12.546s -> 15.202s`（speed=1）；Xvfb `:99` 抓帧 `tv-screen.png`（612710 bytes，1280x720），`signalstats` `YAVG=71.8165` 非纯黑，人工查看为真实 CCTV+ 直播画面；`POST /api/remote` 发送 `home/right/select` 均返回 `Input.Home`/`Input.Right`/`Input.Select` `OK`，`play_pause` 返回 `Input.ExecuteAction OK`。
- 环境：Lima VM `freetv-linux`（既有项目挂载 `/tmp/freetv` 已由 `linux-vm-start.sh` 对齐当前 worktree）；`/etc/freetv/freetv.env` 保留首次生成的合成 key（0640 `root:freetv`），仓库与文档未写入凭据值。
- 已知限制：公网 IPTV 流依赖 iptv-org 上游与网络，部分源可能临时失效或被地理封锁，需要重新运行 `freetv iptv-sync`；noVNC/Web/Kodi 仅绑定 loopback 且无认证；Xvfb 为软件渲染，不支持 GPU 硬解；Fcitx5 arm64 语音插件与真实物理遥控器硬件仍待实机验证。
