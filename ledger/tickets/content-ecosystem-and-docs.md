---
feature: content-ecosystem-and-docs
状态: 完成（离线单测全绿；VM 联调待协调者验收）
---

## 背景

P0-A（Magpie → Pi → Orca 组合栈）与 P0-B（语音链路闭环）已合入 `develop` 后，P1-B 补齐内容生态与体验：IPTV 源健康巡检缓存与故障降级、Jellyfin 媒体库分页/音轨字幕/播放控制、RetroArch ROM 与存档管理，并同步修正过时文档。

本工单与并行任务 P1-A（`peripherals.py`、`remote-g9n9n.js`、`gamepad-ux.js`、`console.js`）严格文件隔离，不修改 `freetv/web.py`、`freetv/peripherals.py`、`freetv/linux.py` 与上述前端静态文件。

## 范围与验收

1. **IPTV 健康巡检、缓存与降级（`freetv/iptv_sync.py`；`freetv/cli.py` 最小增量）**
   - `<state-dir>/iptv-health.json` 记录频道最近探活时间、连续失败次数、延迟均值与状态（`healthy` / `degraded` / `dead`）及隔离标记，原子写入。
   - `check_channels_health(...)` 支持增量巡检、按延迟均值排序健康频道、连续失败达到阈值隔离、成功后自动恢复。
   - `sync_iptv(...)` 在上游拉取/探测失败时回退复用缓存健康频道而不清空 `live.m3u`；本轮刚探测失败的频道不参与回退；保留原有错误码与返回结构；CLI 增加 `--health-check`、`--cache-path` 并保持向后兼容。
2. **Jellyfin 扩展与播放控制（`freetv/jellyfin.py`、新增 `freetv/media_controls.py`）**
   - `browse_library(limit=20, start_index=0, media_type=None, search=None)` 返回 `items` + `total_count` + `start_index` + `limit`，响应严格脱敏。
   - `get_media_streams(item_id)` 解析 `MediaSources[].MediaStreams` 的 Audio / Subtitle 流（索引、语言、编解码、显示名、默认/强制标记）。
   - `build_stream_url(...)` 支持可选 `AudioStreamIndex` / `SubtitleStreamIndex`，错误与返回值继续脱敏。
   - `MediaControls` 封装 Kodi JSON-RPC：`Player.GetProperties(time, totaltime, percentage, audiostreams, subtitles)`、`Player.Seek`、`Player.SetAudioStream`、`Player.SetSubtitle`，避免触碰 P1-A 的 `freetv/linux.py`。
3. **ROM 与存档管理（新增 `freetv/rom_library.py`；`freetv/gaming.py` 衔接）**
   - 白名单扩展名 `.nes/.sfc/.smc/.gb/.gbc/.gba/.md/.gen/.bin` → libretro 核心映射；阻止绝对路径、`..` 穿越与符号链接；统计大小与 SHA256。
   - 扫描 RetroArch `.state` / `.state1..9` / `.srm` 按游戏分组，支持元数据查询与安全相对路径删除；`GamingManager` 暴露 `rom_library()` / `roms()` / `save_groups()`。
4. **文档同步（`README.md`、`docs/goals.md`）**
   - 反映 Linux TV 主线、noVNC 实时画面、真实 IPTV 与健康降级、Jellyfin 扩展、Magpie→Pi→Orca 组合栈、Fcitx5 豆包语音 + WAV 语音、RetroArch 游戏与 ROM/存档管理、G9N9N 遥控器 + Xbox/Switch/PS 手柄 UX、默认发布分支 `master`；消除「语音延后」「不做游戏」等过时矛盾描述。
5. **测试**
   - 新增 `tests/test_iptv_health.py`、`tests/test_jellyfin_extended.py`、`tests/test_rom_library.py`，并扩展本地 fake Jellyfin/Kodi 服务以覆盖分页、详情流与媒体控制。
   - 实跑：`python3 -m unittest discover -s tests`（261 tests OK）、`python3 -m compileall -q freetv tests`、`git diff --check` 全部通过。

## 决策（决定 + 理由 + 否决方案）

- **播放器控制独立成 `freetv/media_controls.py`**：理由是与并行 P1-A 的 `freetv/linux.py` 完全隔离，降低合并冲突；否决直接扩 `linux.py`。
- **回退缓存排除本轮刚失败频道**：理由是本轮全部探测失败时若把刚降级的频道当回退结果，会在无可用源时错误报告成功；否决直接复用全部非隔离缓存。
- **健康缓存采用原子写（临时文件 + fsync + replace）**：理由是 VM 突然断电/重启时不留下半写 JSON；损坏缓存按空缓存降级；否决直接覆盖写。
- **ROM/存档路径校验拒绝符号链接与越出根目录**：理由是游戏目录可能由外部同步写入，必须防止读取/删除根目录外文件；否决只做字符串 `..` 检查。
- **Jellyfin 返回结构只暴露脱敏元数据，不带 `location` / `api_key`**：理由是与既有审计/网关脱敏约定一致；否决返回原始条目。
- **`GamingManager.rom_library()` 默认以 `games_dir` 作为存档目录**：理由是 RetroArch 默认在 ROM 同目录写入 `.state`/`.srm`，无需额外配置；否决强依赖固定 `/var/lib/freetv/state` 路径。

## 证据与 commit

- 分支：`BGster/content-ecosystem-and-docs`（worktree 隔离，未 push、未建 PR、未合并 `develop`/`master`，未启动/改动 Lima VM）。
- 离线测试：新增 24 项（`tests/test_iptv_health.py` 8、`tests/test_jellyfin_extended.py` 8、`tests/test_rom_library.py` 8）；全量 `python3 -m unittest discover -s tests` 261 tests OK。
- 静态检查：`python3 -m compileall -q freetv tests`、`git diff --check` 通过。
- 验收边界：全部为 host 离线单测与本地 fake HTTP 服务验证；Lima VM 实机联调（真实 IPTV 上游波动、Kodi 音轨/字幕切换、RetroArch 存档读写）由协调者后续验收。
