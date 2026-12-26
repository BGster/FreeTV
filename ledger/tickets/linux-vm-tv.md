---
feature: linux-vm-tv
状态: 完成（真实 VM 已验收，待协调人集成）
日期: 2026-12-24
---

# 工单：Linux VM 开源 AI TV 系统首版

## 背景

Owner 于 2026-12-24 决定把主技术路线从 Android TV 切换为 Linux TV。开发与验收先在 macOS 宿主机的 Linux VM 中完成，后续再评估真实硬件。Android 阶段 0 代码保留为归档的第二后端，不删除、不改变其行为。

## 范围与验收

- [x] 提供 Ubuntu 24.04 arm64 Lima 定义及一键启动、停止、状态脚本，转发 Kodi 8080 与 Web Remote 8090。
- [x] 安装并真实运行 Kodi，启用 HTTP JSON-RPC；以 Xvfb 和软件 GL 支持 headless VM，生成真实本地演示媒体。
- [x] 复用五工具 Gateway、Policy、R2 终端确认和 JSONL 审计，新增 Linux `DeviceTransport` 与静态 manifest。
- [x] 提供离线中文 `scripted` Planner、MCP stdio、CLI 和 8090 Web Remote。
- [x] 自动化覆盖 transport、Planner、Policy/R2/超时、审计、MCP 和 Web API；在真实 VM 中完成播放、音量、通知、状态与宿主机 Web API 验收。
- [x] 原始证据保存到 `/private/var/folders/0j/f3m673v518s6c7_sgrfwftd40000gn/T/opencode/freetv-linux-vm-evidence/`。
- [x] 更新路线决策、目标、README、运行手册与工单索引；只提交 `feature/linux-vm-tv`，不合并、不推送。

## 数据形状与实现决策

1. **决定**：保留现有 canonical 五工具调用信封，以独立 `manifest.linux.json` 限定 Linux 参数和返回枚举。`LinuxDeviceTransport` 把本地媒体文件和 Kodi JSON-RPC 作为设备事实源；Web/CLI/MCP 共用同一 Gateway。**理由**：复用已验证的 Schema、R0–R4、确认、去重和审计，避免第二套运行时。**否决方案**：另写 Linux 专用 Agent 框架或复制 Policy。
2. **决定**：Kodi 是默认 TV UI 和唯一播放路径；mpv 是 `app.launch` 白名单中的可选启动项及人工诊断兜底，不承担首版媒体播放。本地媒体搜索只扫描 provision 生成的固定媒体根目录。**理由**：复用成熟开源 UI/播放器并禁止任意路径和任意 shell，同时不增加第二播放适配层。**否决方案**：自研完整 Launcher、播放器、首版并行维护 Kodi/mpv 双播放路径，或开放任意文件路径。
3. **决定**：VM 使用 Lima `vz`、Ubuntu 24.04 arm64、4 CPU/4GiB/20GiB，镜像使用带日期的 `release-20261213` 并固定 SHA-256，Kodi 以独立系统服务在 Xvfb 中运行。**理由**：匹配 Apple Silicon 并能实际验证 Kodi，而不是 mock；固定版本与摘要保证可重复，国内镜像避免官方源长时间下载。**否决方案**：只在宿主机模拟 HTTP 响应、依赖持续漂移的 `release/` 别名，或首版即适配多种真实硬件。
4. **决定**：Web Remote 使用 Python 标准库 `ThreadingHTTPServer`，命令处理串行化，页面无外部资源。**理由**：手机浏览器可直接使用、离线、无框架依赖；串行化保护同一 Kodi 与文件态会话。**否决方案**：引入 Flask/React、多端账号或常驻云端服务。
5. **决定**：本任务由一个 worker 拥有完整 diff。**理由**：任务明确禁止 helper，且 manifest、CLI、Session、MCP 与 Web 共享入口；阻塞步骤是 VM 启动和测试 RED，独立工作流仅限 VM 下载与本地只读检查。**否决方案**：嵌套 worker 或跨泳道修改。

## 证据与 commit

- Host：`python3 -m unittest discover -s tests` 最终共 46 项，`Ran 46 tests in 12.638s / OK`，原始输出为 `host-tests-final.log`；包含既有 Android/Stage 0 回归，以及 Linux transport、Planner、真实 MCP stdio、Web API 和 R2/超时测试。
- Host 静态检查：`git diff --check`、`python3 -m compileall -q freetv tests`、全部 Linux shell 的 `bash -n` 通过，见 `host-tests-final.log` 同次执行记录；宿主未安装 shellcheck/ruff。
- 环境：macOS arm64，Lima 2.1.1；版本记录见 `host-environment.log`，镜像官方 `SHA256SUMS` 见 `ubuntu-SHA256SUMS`，配置 `limactl validate` 为 `OK`。VM 名 `freetv-linux`，`vz`，Ubuntu 24.04 arm64，4 CPU/4 GiB/20 GiB，保持 Running。
- Provision：`scripts/linux-vm-start.sh --skip-acceptance` 重复执行成功，见 `vm-start.log`、`vm-start-idempotent.log`。实测 Kodi `2:20.5+dfsg-1ubuntu1`、mpv `0.37.0-1ubuntu4`、FFmpeg `7:6.1.1-3ubuntu5`，见 `vm-versions.txt`。Kodi 在 Xvfb/软件 GL 中以 `KODI_AE_SINK=ALSA` 和 null ALSA 配置运行。
- Guest+host 端到端：`FREETV_EVIDENCE_DIR=/private/var/folders/0j/f3m673v518s6c7_sgrfwftd40000gn/T/opencode/freetv-linux-vm-evidence scripts/linux-vm-acceptance.sh` 最终 `acceptance_exit=0`，见 `acceptance-console.log`。中文命令经 Policy/Gateway 真实播放 `流浪地球.mp4`，播放位置越过 1 秒并持续增长；音量 37 回读一致，高音量 90 未确认时 R2 fail-closed；暂停/继续 speed 0/1、Kodi 通知、播放状态、MCP stdio 五工具与 JSONL 审计均通过。
- 宿主转发证据：8080 `JSONRPC.Ping` 返回 `pong`；8090 `/api/command` 返回「当前 Kodi 正在播放流浪地球.mp4」，`/api/status` 为 playing，`/api/audit` 返回 100 条。见 `host-acceptance.json`、`host-kodi-ping.json`、`host-web-command.json`、`host-web-status.json`、`host-web-audit.json`。
- 媒体与进程：`media-ffprobe.json` 证明演示文件为真实 H264 640×360 + AAC 44.1 kHz、120 秒；`kodi-playback-state.json`、`kodi-playback-position.json` 记录真实 player 状态/位置；`service-status-final.log` 与 `service-journal.log` 保存服务证据。CLI 通过 `sudo -u freetv /opt/freetv/bin/freetv run --text '现在播放状态'` 实测成功，见 `cli-wrapper.log`。
- 已知限制：首版只含本地生成媒体，未接 IPTV/Jellyfin/真实媒体库；无语音输入、云端 planner 或 Orca 连接，TTS 使用通知/log 兜底；Kodi 运行于 VM 内 Xvfb，未做宿主显示与真实音频/硬件适配，未提供额外 8081 Kodi Web UI。下一步优先接真实媒体库，再接 Orca planner、语音与硬件显示/音频。
