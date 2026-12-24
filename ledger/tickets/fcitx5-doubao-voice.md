---
feature: fcitx5-doubao-voice
状态: 完成
日期: 2026-12-25
---

# Linux VM 接入 Fcitx5 豆包语音输入方案 + 实机可用体验打磨

## 背景

FreeTV Linux VM（Lima Ubuntu 24.04 arm64，Kodi + Web Remote + Jellyfin 薄适配 + WAV command ASR + espeak-ng TTS）已可用，但语音链路仍是验收占位命令。2026-12-25 用户决定不再自部署本地 ASR 模型，改用 `fcitx5-voice-input` + 火山引擎豆包流式 ASR，并补齐宿主机/VM 健康诊断与 Web 端“语音文本直输”体验。

## 范围与验收

- 文档：新增 `docs/research/fcitx5-doubao-voice.md`，更新 `ledger/decisions.md`、本工单与索引、`docs/runbooks/linux-vm-tv.md`、`README.md`。
- Web Remote：`freetv/web.html` 新增「语音文本直输（Fcitx5）」文本框、Enter 手动发送、`自动发送` 开关（默认关闭，`?autosend=1` 可开启，localStorage 记忆），提交到 `/api/command`。
- Fcitx5 脚本：`scripts/install-fcitx5-voice-input.sh` 支持 `--install` / `--config-only` / `--check`，`--home/--user/--deb/--force-config/--no-apt`；安装 `fcitx5`，按 Release 资产匹配平台/架构，无匹配时打印手动编译步骤并退出 3；写入配置骨架（`ActiveBackend=volcengine`、豆包默认 Endpoint/ResourceId；API Key 从环境变量注入，0600，不打印秘钥）。
- `freetv doctor [--json]`：只读检查 Kodi Ping、Web `/api/status`、Jellyfin 配置/可达性（不泄露 key）、TTS、ASR、Fcitx5 插件/配置、systemd 服务；关键项失败返回非零。
- VM：`linux-vm/provision.sh` 安装 `fcitx5` 基础包并调用安装脚本；`scripts/linux-vm-acceptance.sh` 增加 guest doctor、host 语音文本提交、Fcitx5 检测证据并更新断言。
- 回归：现有 WAV command ASR、`/api/voice`、Kodi/Jellyfin/Web 验收不回归。

## 决策（决定 + 理由 + 否决方案）

- **决定**：语音输入采用 Fcitx5 + 火山引擎豆包流式 ASR；保留 WAV command ASR 作为离线兜底；Web Remote 增加文本直输并默认关闭自动发送。
- **理由**：云端流式识别直接上屏，避免托管模型权重和 arm64 推理维护；WAV 链路保留无常驻监听与离线验收能力；默认手动发送避免误触发，自动发送作为显式可选。
- **否决方案**：自部署 sherpa-onnx / whisper.cpp 模型权重；自研 KWS/常驻唤醒；将火山 key 写入仓库/provision 明文。详见 `docs/research/fcitx5-doubao-voice.md`。

## 证据与 commit

- 分支：`BGster/fcitx5-doubao-voice`（Orca worktree 自动命名；本地 worktree `/Users/zeki-leon/orca/workspaces/freetv/fcitx5-doubao-voice`，不 push / 不建 PR / 不部署）。
- 已知限制：上游 Release（v0.8.0）暂无 Ubuntu/Debian arm64 `.deb`/rpm，VM provision 已安装 `fcitx5 5.1.7`、写入配置骨架并打印源码编译步骤后跳过插件安装；headless VM 无 PulseAudio/PipeWire 桌面会话，插件真实语音上屏需在带麦克风的桌面环境验证；火山 ASR 需要公网与账号额度。
- 宿主机验证（2026-12-25）：`python3 -m unittest discover -s tests` → 102 tests OK（新增 `tests/test_doctor.py`、`tests/test_voice_text.py`）；`python3 -m compileall -q freetv tests`、`bash -n scripts/install-fcitx5-voice-input.sh scripts/linux-vm-acceptance.sh linux-vm/provision.sh scripts/linux-vm-{start,stop,status}.sh`、`git diff --check` 均通过。
- Lima VM 验证（2026-12-25，`./scripts/linux-vm-start.sh --skip-acceptance` 后执行）：`FREETV_EVIDENCE_DIR=/Users/zeki-leon/orca/workspaces/freetv/fcitx5-doubao-voice-evidence ./scripts/linux-vm-acceptance.sh` → RC=0。
  - 证据目录：`/Users/zeki-leon/orca/workspaces/freetv/fcitx5-doubao-voice-evidence`（`guest-doctor.json`、`guest-doctor.txt`、`guest-fcitx5-check.txt`、`host-web-voice-text.json`、`host-acceptance.json`、`guest-acceptance.json`、`vm-versions.txt` 等）。
  - `freetv doctor --json`：exit 0，`ok=true`；kodi/web/jellyfin/tts/asr/systemd 均 `ok`；`fcitx5` 为 `warn`（`fcitx5 5.1.7` 已安装，`config_main=true`、`config_volcengine=true`，`plugin=missing`）。
  - Web Remote 语音文本提交：host `POST /api/command`（`小飞，播放流浪地球`）→ Kodi 实际播放 `流浪地球`；原有 Kodi/IPTV/Jellyfin/TTS/WAV ASR/MCP/Web 验收全部通过。
  - Fcitx5 安装检测：`fcitx5 5.1.7` 可用；`scripts/install-fcitx5-voice-input.sh --check` 输出 `plugin=missing`、`addon_conf=missing`、`config_main=present`、`config_volcengine=present`；provision 已打印手动源码编译步骤（含 ONNX Runtime 1.28.0 提示）。
  - 顺带修复既有验收竞态：Kodi 20.5 可能在 `Player.GetItem.file` 中把已打开流 URL 归一化为无 query 形式；`linux-vm/acceptance.py` 改为在存在 query 时断言 `static=true&api_key=`，无 query 时依赖 fake Jellyfin 无 `api_key` 即 401 且播放位置前进证明鉴权流 URL 生效（不再依赖未公开的 Kodi 归一化时序）。
