# Fcitx5 + 火山引擎豆包流式 ASR 调研（2026-12-25）

## 结论

FreeTV 当前主线 **不再自部署本地 ASR 模型**，也不引入 sherpa-onnx / whisper.cpp 模型权重。面向桌面与 Web 场景的语音输入采用 [`fcitx5-voice-input`](https://github.com/devcxl/fcitx5-voice-input) 输入法插件，接入**火山引擎豆包流式 ASR**：用户按住/触发输入法说话，识别结果直接上屏到当前输入框；Web Remote 新增「语音文本直输」区，可将上屏文本按 Enter 或自动发送开关提交到 `/api/command`。

## 与现有 WAV command ASR 的关系

两条链路互不替代，共用同一个 Planner/Gateway/Policy/Audit：

| 链路 | 入口 | 用途 | 依赖 |
| --- | --- | --- | --- |
| Fcitx5 语音输入 | Linux 桌面 / Web Remote 文本框上屏 | 带输入法的桌面与远程页面“说一句话直接上屏并发送” | 本机 fcitx5 + `fcitx5-voice-input` + 火山引擎云端 ASR + 麦克风/PulseAudio/PipeWire |
| WAV command ASR | `freetv voice --wav`、Web `POST /api/voice`、按住说话 | 按键说话的离线兜底/验收；无桌面会话或不想依赖云端时使用 | 可插拔命令（`FREETV_ASR_COMMAND`，VM 默认 `tests/fake_asr.py` 占位） |

`freetv doctor` 同时检查这两条链路：`asr` 项报告 WAV command/auto/none 配置，`fcitx5` 项报告 fcitx5、插件与配置骨架状态。

## 上游事实（本地只读核对）

- 仓库：`devcxl/fcitx5-voice-input`；最新 Release v0.8.0（2026-12-22）；许可证字段为自定义/NOASSERTION，集成方式为独立安装的输入法插件与原样调用 CLI，不复制代码进本仓库。
- 支持 `ActiveBackend=volcengine`，通过 PulseAudio/PipeWire 采集麦克风，Silero VAD 断句，最终把识别文本 commit 到当前焦点输入框。
- 配置为扁平 `Key=Value`：
  - `~/.config/fcitx5/conf/voiceinput.conf`：`ActiveBackend`、`VADThreshold`、`SilenceThresholdMs`、`StartFrames`、`PreRollMs`、`MinSpeechMs`、`MaxSpeechMs`。
  - `~/.config/fcitx5/conf/voiceinput-volcengine.conf`：`Endpoint`、`AuthMode`（`api_key` / `app_access_key`）、`ApiKey`、`AppKey`、`AccessKey`、`ResourceId`、`ChunkMs`、`EnableITN`、`EnablePunc`、`EnableDDC`、`EnableNonstream`、`EndWindowMs`。
- **架构现实**：GitHub Release 仅提供 Ubuntu 24.04/26.04、Debian 12/13 的 **amd64** `.deb`（及部分 rpm），**没有 arm64 预编译包**。FreeTV 的 Lima VM 是 Ubuntu 24.04 **arm64**，因此 `scripts/install-fcitx5-voice-input.sh` 会安装 `fcitx5` 基础包、查询 Release 资产、未匹配时打印源码编译/ONNX Runtime 指引并以退出码 3 跳过插件安装，同时写入配置骨架；`freetv doctor` 报 `fcitx5` 为 `warn`（非关键项）。
- 本脚本的配置键名与默认值来自上游 `configuration.md` / `providers/volcengine.md`；上游后续若调整配置格式，需要同步更新脚本内的配置骨架。

## 云端依赖与秘钥边界

- 依赖：火山引擎账号、开通流式 ASR 服务、公网可达 `wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_async`、`ResourceId` 对应额度（默认 `volc.seedasr.sauc.duration`）。断网或额度用尽时该输入法不可用，不影响 TV 的文本/WAV 链路。
- 秘钥只通过环境变量注入：`FREETV_VOLC_AUTH_MODE`、`FREETV_VOLC_API_KEY`（或 `FREETV_VOLC_APP_KEY` / `FREETV_VOLC_ACCESS_KEY`）；文档、工单、日志只写变量名。
- 安装脚本将配置写到目标用户 `~/.config/fcitx5/conf/voiceinput-volcengine.conf`，权限 `0600`；仓库只保存配置骨架脚本，不保存任何真实 key。VM 启用时在 `/etc/freetv/freetv.env` 或 shell 环境中导出变量后再运行安装脚本即可，日志不会回显 key。

## 否决方案

1. **自部署 sherpa-onnx / whisper.cpp 模型权重**：需要下载/分发大模型文件、占磁盘与内存，并引入 arm64 推理性能与模型更新维护；当前目标是先有可用且好用的语音输入体验，云端豆包流式识别可直接上屏，体验与维护成本更优。
2. **自研 KWS / 常驻唤醒**：误唤醒、功耗与端侧模型维护成本高，违背阶段 0「按需说话、无驻留监听」边界。
3. **把火山 key 写入仓库或 provision 明文**：违反凭据红线；安装脚本只接受环境变量注入，写出的配置文件权限收紧且不打印值。

## 相关实现

- `scripts/install-fcitx5-voice-input.sh`：幂等安装/检测/写配置骨架；arm64 无可验证预编译包时清晰打印手动编译步骤。
- `freetv/web.html`：新增「语音文本直输（Fcitx5）」文本框与自动发送开关（默认关闭，支持 `?autosend=1` 与 localStorage 记忆）。
- `freetv doctor`（`freetv/doctor.py`）：只读健康检查，覆盖 Kodi、Web Remote、Jellyfin、TTS、ASR、Fcitx5、systemd。
- `linux-vm/provision.sh` 与 `scripts/linux-vm-acceptance.sh`：安装 fcitx5 基础包、调用安装脚本、采集 doctor/语音文本提交/Fcitx5 检测证据。
