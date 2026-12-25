---
feature: linux-channel-switch-latency
状态: 完成
---

## 背景

用户实测 `http://127.0.0.1:8090` 电视画面后反馈：“换台的延迟有点高”。目标是在 Lima VM `freetv-linux` 上先实测拆分换台链路（T1 Web API -> Kodi `Player.Open` 返回、T2 开播到时间推进、T3 出画到 noVNC 可见），再针对性优化并做优化前后对比。

## 范围与验收

- IPTV 源测速排序与慢源过滤：`freetv/iptv_sync.py` 记录 `probe_ms`（HTTP + ffprobe），超过阈值（默认 4000ms，可 `FREETV_IPTV_MAX_PROBE_MS` / `--max-probe-ms` 覆盖）的源降级为回填，`live.m3u` 按 `probe_ms` 升序写入并带 `probe-ms` 扩展属性；`/api/library` 返回 `latency_ms`，前端展示快/中/慢标签。
- 播放列表轻量缓存：`freetv/linux.py` 按 `(path, mtime_ns, size)` 缓存解析结果；按钮切换不再重读全量文件。
- Kodi 低延迟：`linux-vm/provision.sh` 写入 `advancedsettings.xml`（`curlclienttimeout`/`curllowspeedtime`/`curlretries`、低延迟 `cache`）；`freetv/linux.py` 切台直接 `Player.Open`（不再先 `Player.Stop`），同频道跳过重复 `Player.Open`，慢源按 `latency_ms` 自适应延长等待（7s 起步，上限 25s），`media.search_play` 超时上调到 30s。
- Web 交互：`freetv/web.py` 轻量切台通道；`freetv/web.html` 切台时乐观高亮 + “切换中…/SWITCHING…” 状态反馈，不阻塞后续按键。
- noVNC 刷新：`linux-vm/freetv-vnc.sh` 的 x11vnc 增加 `-wait 5 -defer 5`，降低批量刷屏等待。
- 验收修复：`linux-vm/acceptance.py` 的 Jellyfin 用例等待 `/Videos/jf-movie-1/stream` 成为当前播放项，避免被真实 IPTV 频道名抢先匹配。
- 验收结果：宿主机 132 单测通过、`compileall`、`bash -n`、`git diff --check` 通过；VM 内 `./scripts/linux-vm-acceptance.sh` 全绿（rc=0，Jellyfin/TTS/ASR/systemd ok，fcitx5 为已知 warn）。

## 实测对比（Lima VM `freetv-linux`）

分段定义：`t1` = Web API 调用返回耗时；`open` = Kodi 报告当前播放文件为目标频道的时刻；`clock` = Kodi 播放时间实际推进（真正出画）时刻；`rfbint` = noVNC/RFB 帧间隔；`t3` = X11 画面变化到 RFB 帧可见的中位延迟。时间均相对点击开始，单位 ms。

### 优化前基线

| 频道 | t1 | open | clock | rfbint |
| --- | ---: | ---: | ---: | ---: |
| Chifeng | 2987.8 | 2967.4 | 5278.8 | 34–46 |
| ABC News India | 3162.8 | 3121.4 | 16596.6 | 34–46 |
| CGTN | 1699.3 | 1637.2 | 1764.2 | 34–46 |
| CCTV+2 | 4236.8 | 7889.5 | 11678.2 | 34–46 |
| CGTN Global Biz | 778.1 | 821.5 | 11763.5 | 34–46 |

结论：瓶颈主要在 T2（HLS 建连+预缓冲，5–17s 才真正出画），T1 随 `Player.Open` 等待放大；T3 帧间隔约 34–46ms。

### 优化后（最终部署）

| 频道 | probe_ms | t1 | open | clock | t2(API 后到出画) | rfbint | t3 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Chuxiong News | 1802 | 2810.1 | 2806.3 | 3367.9 | 557.9 | 37.8 | 1.8 |
| CCTV+2 | 3127 | 913.3 | 918.6 | 4850.4 | 3937.1 | 19.5 | -3.3 |
| CCTV+1 | 3560 | 185.1 | 192.3 | 立即 playing（position 12s） | — | 17.1 | -3.4 |
| CCTV-First Theater | 3693 | 7119.2 | 7063.2 | 7714.6 | 595.4 | 33.8 | -2.9 |
| CGTN Global Biz | 7453 | 5820.0 | 5805.7 | 10777.0 | 4956.9 | 18.6 | -3.3 |

同频道前后对比：CCTV+2 出画 `11678.2 → 4850.4ms`（-58%）；CGTN Global Biz 出画 `11763.5 → 10777.0ms`（-8%，受源站建连限制）；`rfb` 帧间隔基线 34–46ms 降到约 17–38ms。x11vnc 参数对照（独立 Xvfb :98 上 10 次画面翻转）基线中位 14.4ms、调优后中位 14.6ms（无回归，差异在噪声内）。

## 决策（决定 + 理由 + 否决方案）

- 决定：慢源不是直接全丢，而是降级为回填，按 `probe_ms` 排序放最后。
  - 理由：快源不足时保留可看频道数量；用户仍能从 `latency_ms` 标签识别慢台；测试覆盖“快源不足时慢源回填”。
  - 否决：全部丢弃慢源（会显著减少可用频道，且真实源列表波动大）。
- 决定：切台直接 `Player.Open` 覆盖旧流，不做 `Player.Stop` + `Player.Open`。
  - 理由：实测 `Stop` 只增加一次串行 JSON-RPC 往返和旧流释放等待；直接 `Open` 容器替换更快。
- 决定：慢源等待时长随 `latency_ms` 自适应（`max(7, min(25, latency+8s))`），并将 `media.search_play` 工具超时提到 30s。
  - 理由：7s 固定超时会让 probe 7–8s 的慢源返回 TIMEOUT 但 Kodi 随后仍播放；自适应可覆盖慢源建连，同时不影响快源。
  - 否决：把所有源超时统一拉长到 30s（快源失败反馈过慢）。
- 决定：x11vnc 使用 `-wait 5 -defer 5` 替代默认 20/30ms 批处理窗口。
  - 理由：降低画面批量等待；实测延迟无回退，CPU 在 Xvfb 小屏上开销可接受。
  - 否决：移除 `-noxdamage` 依赖 XDamage（Xvfb 环境兼容性不确定，收益无实测支撑）。

## 证据与 commit

- 分支：`BGster/linux-channel-switch-latency`（基线 `a7115da`）
- `839dfea` feat(iptv): rank channels by probe latency and filter slow sources
- `fb4c41b` perf(linux): low-latency channel switch, playlist cache and switch feedback
- `fb9f5e5` chore(linux-vm): low-latency Kodi/VNC defaults and robust Jellyfin acceptance
- `3956c2d` fix(linux): order IPTV library channels fastest-first by probe latency
- `cb9457e` fix(linux): allow slow IPTV sources extra switch timeout
- `a757352` fix(linux): extend media timeout for slow IPTV backfill sources
- 单测：`python3 -m unittest discover -s tests` 132 tests OK；新增 `tests/test_iptv_sync.py` 延迟排序/慢源过滤/回填、`tests/test_linux.py` 播放列表缓存/同频道跳过 Open/切换 Open/慢源自适应超时。
- VM 验收：`./scripts/linux-vm-acceptance.sh` rc=0（证据目录 `.freetv-evidence`）。

## 遗留

- `CGTN Global Biz` 等慢源仍受上游 HLS 建连时间限制（约 10s 出画），已通过 `latency_ms` 标签提示用户优先选择快台。
- 真实 IPTV 源列表由外部上游提供，延迟数据随网络与源站状态波动。
