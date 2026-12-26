---
feature: voice-loop-closure
状态: 已实现（待 VM 实测）
日期: 2026-12-26
---

# 工单：P0-B 语音链路闭环（arm64 安装路径 + 豆包配置校验 + 全链路单测）

## 背景

`scripts/install-fcitx5-voice-input.sh` 在 Ubuntu 24.04 arm64 上遇到双重限制：Ubuntu 官方 apt 源没有第三方插件 `fcitx5-voice-input`，上游 `devcxl/fcitx5-voice-input` v0.8.0 Release 也只发布 amd64 `.deb`。旧实现只能打印手动编译步骤并退出 3，`fcitx5` 长期停在 `warn`。同时语音另一条 WAV/Web 链路（`freetv/voice.py`、`POST /api/voice`、`/api/command` 的 `source=voice`）缺少系统化的边界与端到端单测，豆包配置也缺少不泄密的统一校验。

## 范围与验收

- 安装器透明架构探测：amd64、显式 `--deb <path-or-url>`、未来/自建 Release 提供 arm64 `.deb` 时直接零编译下载并 `apt-get install -y ./xxx.deb`。
- arm64 且上游无 `.deb`：默认安装明确说明 apt 官方源无此包、上游 v0.8.0 仅发布 amd64 `.deb`；支持一键 `--build-from-source`（构建依赖 + 匹配 arm64 ONNX Runtime 1.28.0 + cmake + `dpkg-deb` 产出可复用 `.deb` 或直接安装 `/usr`）与 `--dry-run` 完整计划输出；`--deb` 支持本地与远端 `.deb`。
- 新增 `--validate-config`：不泄露密钥值，校验 `ActiveBackend`、`Endpoint`、`AuthMode`、凭据（环境变量/配置完整性）、`voiceinput-volcengine.conf` 权限 `0600`，返回结构化状态与退出码（0 有效 / 4 无效）。
- 新增 `freetv/voice_config.py`：`validate_fcitx5_config` 与 `probe_voice_pipeline`，只返回非密钥元数据；`freetv/voice.py` 补齐 WAV 截断/异常头/采样率边界校验、ASR/TTS 超时标签与边界处理；`freetv/web.py` 的 `/api/command` 支持 `source=voice`。
- 单测覆盖安装器 `--check`、`--config-only`、`--validate-config`、`--dry-run`、mock Release amd64/arm64/无 arm64 回退、`--build-from-source --dry-run` 计划；配置文件 `0600`、环境变量注入且 stdout/stderr 不回显密钥；WAV 校验边界、自定义 ASR 成功/空文本/超时/非零退出、TTS 成功/缺失降级、Web `/api/voice` 与 `/api/command`（`source=voice`）端到端 mock。
- 验收命令：`python3 -m unittest discover -s tests`、`python3 -m compileall -q freetv tests`、`bash -n scripts/install-fcitx5-voice-input.sh`、`git diff --check`。

## 决策（决定 + 理由 + 否决方案）

1. **决定**：默认 `--install` 不再只打印短提示并退出 3，而是输出明确原因与可复制的 `--build-from-source` / `--deb` / `--dry-run` 命令。
   **理由**：用户无需手工逐步编译或翻文档即可接管，同时保持默认安装不静默触发耗时构建与系统级写入。
   **否决方案**：默认安装自动开始编译（不可控、耗时、需要 sudo 与网络，且缺少显式确认）；继续只给手动步骤（体验差）。
2. **决定**：`--deb` 同时支持本地路径与 URL；`--build-from-source` 先用 apt 安装构建依赖，拉取匹配架构 ONNX Runtime 1.28.0，cmake 构建并优先 `dpkg-deb` 产出 `~/.cache/freetv/fcitx5-voice-input_<ver>_<arch>.deb` 后安装，`dpkg-deb` 不可用才直接装入 `/usr`。
   **理由**：既满足「尽量不手动折腾」，也让本地产物可复用/可分发；未来上游或自建 Release 提供 arm64 `.deb` 时同一安装路径零编译。
   **否决方案**：只固定在 `/usr` 直接安装（不可复用、难卸载/分发）；只接受本地 `.deb`（远端仍需手工下载）。
3. **决定**：配置校验与探针放入独立 `freetv/voice_config.py`，`freetv/doctor.py` 只做 3 行增量调用并保留原有状态判定，不触碰 `agent_runtime*.py`、`web.html`、`static/console.js`。
   **理由**：与并行 P0-A worker 的 doctor/agent 改动隔离，便于干净 rebase；只返回布尔/状态/可执行文件名，绝不返回或打印密钥值。
   **否决方案**：把校验逻辑直接堆进 `doctor.py`（冲突面大）；在探针结果里返回配置原值（泄露风险）。
4. **决定**：`POST /api/command` 增加可选 `source` 并仅允许 `web` / `voice`，`/api/voice` 与前端语音文本直输统一在审计中保留语音来源；`validate_wav` 增加压缩格式、截断数据、采样率上下限校验。
   **理由**：来源可追踪，且损坏/超长发音频在进入 ASR 前就被结构化拒绝。
   **否决方案**：继续把所有 `/api/command` 记为 `source=web`（丢失语音来源）；放任损坏 WAV 进入命令插件（错误更晚、更难诊断）。

## 证据与 commit

- 新增/修改：`scripts/install-fcitx5-voice-input.sh`、`freetv/voice_config.py`、`freetv/voice.py`、`freetv/web.py`、`freetv/doctor.py`（增量 3 行）、`tests/test_fcitx5_installer.py`、`tests/test_voice_pipeline.py`、`docs/research/fcitx5-doubao-voice.md`、本工单与索引。
- 本地验证（host，离线 mock）：
  - `python3 -m unittest discover -s tests`：219 tests OK（含新增 45 个安装器/语音链路测试）。
  - `python3 -m compileall -q freetv tests`、`bash -n scripts/install-fcitx5-voice-input.sh`、`git diff --check`：全部通过。
- 待办：在 Ubuntu 24.04 arm64 Lima VM 上以 `--build-from-source --dry-run` 预演后实跑安装、填写豆包环境变量并执行 `--validate-config`，确认 `freetv doctor` 的 `fcitx5` 转 `ok` 及语音文本直输端到端。
