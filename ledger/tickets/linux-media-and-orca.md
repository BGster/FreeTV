---
feature: linux-media-and-orca
状态: 完成（真实 Lima/Kodi 验收通过；host 70 测试通过；待协调人集成）
日期: 2026-12-25
---

# 工单：Linux VM 真实媒体源（本地库 + IPTV M3U）与 Orca MCP Planner

## 背景

Linux VM TV 首版（`linux-vm-tv`）只扫描固定目录中的演示文件，Planner 仅为离线 scripted。Owner 要求让系统可作为日常开源 TV 底座使用：接入用户本地媒体库与 IPTV M3U 播放列表，并把已在该仓库历史分支 `feature/orca-mcp-planner`（commit `6b345835`）验证过的 Orca/OpenCode Planner + 标准 MCP stdio 适配到 Linux 后端，同时保留离线确定路径与 Policy/确认/审计边界。

## 范围与验收

- [x] `media.search_play` 支持用户本地媒体库（`FREETV_MEDIA_DIRS`、`--media-dirs`，兼容 `FREETV_MEDIA_DIR`、`--media-dir`），递归子目录，支持常见视频/音频扩展名，拒绝符号链接与任意路径。
- [x] 支持 IPTV M3U/M3U8（`FREETV_IPTV_PLAYLIST`、`--iptv-playlist` 与 `/var/lib/freetv/iptv/*.m3u`），解析 `#EXTINF` 标题、`tvg-name`、`group-title` 与相对/绝对流地址；仓库提供离线 sample M3U（指向 VM 本地演示流），文档给出 iptv-org 配置方式。
- [x] 精确/高置信匹配直接 Kodi `Player.Open`，模糊匹配返回结构化候选，支持「第二个」「选择 2」多轮选择与「播放 CCTV-1」「打开科幻片」等中文查询；CLI 与 Web Remote 语义一致。
- [x] 适配 `freetv/orca_planner.py`、`freetv/errors.py` 与标准 MCP stdio（`initialize`、`tools/list`、`tools/call`，`--read-only` 仅暴露 schema）；`--backend linux --planner orca` 可用，`scripted` 保留为默认离线快路径与失败回退（`planner.fallback` 审计）。
- [x] `freetv/web.py` 支持可配置 planner（默认 `scripted`），`web.html` 展示媒体库与 IPTV 频道并支持一键播放与多候选输入，无重型前端框架。
- [x] 新增/更新单元与集成测试：M3U 解析、多目录媒体索引、候选多轮选择、fake Orca Planner、MCP stdio、Web `/api/library`、`/api/command`、`/api/status`、`/api/audit`。
- [x] 真实 Lima VM `freetv-linux` 验收：同步/重启服务，Kodi 真实播放本地媒体与 IPTV 频道，Web Remote 浏览媒体库、命令、审计通过；证据保存在 `/private/var/folders/0j/f3m673v518s6c7_sgrfwftd40000gn/T/opencode/freetv-linux-media-evidence/`。
- [x] 更新 `docs/runbooks/linux-vm-tv.md`、`README.md` 与工单索引；只提交 `feature/linux-media-and-orca`，不合并、不推送。

## 决策（决定 + 理由 + 否决方案）

1. **决定**：媒体源仍通过唯一 `media.search_play` 工具进入，内部由 `LinuxDeviceTransport` 聚合本地索引与 M3U 条目，provider 枚举为 `auto|local|iptv`；不新增并列工具。**理由**：保持五工具、Policy、R2 确认与审计单一边界，多轮候选只需复用现有 Session 的 pending selection。**否决方案**：为 IPTV/媒体库分别增加工具或绕开 Gateway 直接播 URL。
2. **决定**：M3U 仅解析播放所需的 `#EXTINF` 元数据与 URL，支持本地文件和相对路径，不引入 IPTV 客户端框架；离线 sample 指向 VM 本地演示文件。**理由**：文件格式小、纯 Python 可测，离线验收不依赖公网；公网列表可随时通过环境变量指向 iptv-org。**否决方案**：内置抓取器/节目单服务或依赖外部网络做验收。
3. **决定**：从历史 commit `6b345835` 移植平台无关的 Orca Planner、结构化错误和 MCP JSON-RPC 实现，并将 Planner 调用限制为只读 MCP schema 访问；Web 默认 `scripted`，显式配置才启用 `orca`。**理由**：复用已测实现与标准协议，VM 内无模型时仍默认可离线运行并自动回退。**否决方案**：重写平台专用 Planner、把 Orca 作为硬依赖，或让 Planner 直接执行工具。
4. **决定**：修复真实切换播放时 Kodi 返回旧 `Player.GetItem` 的竞态：等待选中文件成为当前 item 后再读取播放状态。**理由**：VM 实测发现切到 IPTV/另一媒体后瞬时读到旧标题；等待目标文件是端到端正确性的必要修复。**否决方案**：在展示层掩盖旧标题或增加固定 sleep。
5. **决定**：本任务由单个 worker 完成，不派 helper。**理由**：任务明确禁止 helper，且 transport/Planner/MCP/Web/验收脚本共享契约，串行修改更安全。**否决方案**：嵌套 worker 并行修改共享入口。

## 证据与 commit

- 实现 commit：`2ffe317719d31b27a165169ed717c50a1db59ed0`（branch `feature/linux-media-and-orca`，基于 `develop` `9eb8ed7`）。
- Host 测试：`python3 -m unittest discover -s tests` → `Ran 70 tests in 21.533s / OK`，覆盖既有 Android/Stage 0 回归、Linux 首版、M3U/多目录媒体、候选多轮选择、Orca Planner（`tests/fake_orca.py`）、MCP stdio 与 Web 媒体库 API。
- Host 静态检查：`python3 -m compileall -q freetv tests`、全部 Linux shell `bash -n` 通过（ruff 在宿主未安装，使用 py_compile 兜底）。
- 真实 VM 验收：`FREETV_EVIDENCE_DIR=/private/var/folders/0j/f3m673v518s6c7_sgrfwftd40000gn/T/opencode/freetv-linux-media-evidence ./scripts/linux-vm-acceptance.sh` → `acceptance_exit=0`。证据目录含 `guest-acceptance.json`、`host-acceptance.json`、`host-kodi-ping.json`、`host-web-library.json`、`host-web-iptv-play.json`、`host-web-command.json`、`host-web-status.json`、`host-web-audit.json`、`service-journal.log`、`vm-versions.txt`、`web-ready.json`。
- 播放证据：guest 本地媒体播放位置前进 `1.118s`；模糊「播放流浪」返回候选 `流浪地球` / `流浪地球-预告`，「第二个」选中并真实播放 `流浪地球-预告`；IPTV「播放 CCTV-1」真实播放 `CCTV-1 综合`，位置前进 `1.153s`；音量 37 回读一致，高音量 R2 无确认 fail-closed，暂停/继续 speed 0/1，新增 57 条审计事件。
- 宿主转发证据：Kodi Ping `pong`；`/api/library` 返回 3 个媒体与 3 个 IPTV 频道；`/api/tool` 的 `media.search_play` provider=iptv 真实播放 `CCTV-1 综合`；`/api/status` 为 playing，`/api/audit` 100 条。
- 环境：Lima VM `freetv-linux` 使用当前 worktree 挂载，provision 安装 `linux-vm/freetv-sample.m3u` 到 `/var/lib/freetv/iptv/sample.m3u`；Kodi 20.5 持续运行。
- 已知限制：未接 Jellyfin/Emby、在线影视搜索、语音 ASR/TTS、账号体系、GPU 硬解与真实硬件；公网 IPTV 依赖上游与 VM 网络；Web/MCP 仅 loopback 单用户。下一步建议先做 Jellyfin 薄适配，再接固定 WAV ASR/TTS 与硬件验证。
