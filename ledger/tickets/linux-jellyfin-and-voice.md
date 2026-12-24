---
feature: linux-jellyfin-and-voice
状态: 完成（真实 Lima/Kodi 验收通过；host 93 测试通过；待协调人集成）
日期: 2026-12-25
---

# 工单：Linux VM 接入 Jellyfin 薄适配器 + 离线中文语音（固定 WAV ASR / TTS）

## 背景

Linux VM 电视底座已具备本地媒体库、IPTV M3U 与可选 Orca MCP Planner，但仍缺少局域网媒体服务器接入与离线语音闭环。Owner 要求在不突破既有五工具 Gateway / Policy / 审计边界的前提下，加入两个可选、成熟、开源的集成：Jellyfin 薄适配器与固定 WAV 的按键说话离线语音（含本地 TTS 反馈），并保持按需触发、无常驻麦克风监听。

## 范围与验收

- [x] `freetv/jellyfin.py`：标准 Jellyfin REST 搜索（`GET /Items` 或 `/Users/{userId}/Items`，`SearchTerm`、`IncludeItemTypes=Movie,Episode,Video,Audio`、`Recursive=true`、`Limit=20`，`X-Emby-Token` 鉴权）与直链 stream URL（`/Videos/{id}/stream` / `/Audio/{id}/stream`，`static=true&api_key=...`）；配置支持 `FREETV_JELLYFIN_URL` / `FREETV_JELLYFIN_API_KEY` / 可选 `FREETV_JELLYFIN_USER_ID` 及同名 CLI 参数；错误、工具返回值、`/api/library` 与审计均不含 API key。
- [x] `manifest.linux.json` 的 `media.search_play.provider` 扩展为 `auto|local|iptv|jellyfin`；`auto` 在 Jellyfin 未配置/不可达时自动降级，`jellyfin` 显式请求返回结构化 `UNAVAILABLE`。
- [x] `LinuxDeviceTransport.library()` 与 Web `/api/library` 增加可选 `jellyfin` 列表（未配置/不可达为空数组），`web.html` 可浏览并一键播放 Jellyfin 媒体。
- [x] `freetv/voice.py`：PCM RIFF/WAVE 校验（非空、≤30s、≤5 MiB）；`FREETV_ASR_BACKEND=auto|command|none` 与 `FREETV_ASR_COMMAND` 可插拔命令式 ASR，转写文本以 `source="voice"` 进入 `Stage0Session.run`；CLI `freetv voice --wav` 与 Web `POST /api/voice`（原始 WAV 或 JSON base64，大小限制）；`web.html` 提供 WAV 上传与按住录音按钮。
- [x] 本地 TTS：`FREETV_TTS_BACKEND=auto|espeak|command|none`、`FREETV_TTS_COMMAND`（`{text}` / `{out}` 占位符或 stdin）；`ui.notify(speak=true)` 合成 WAV 到状态目录 `tts/`，有 `aplay` 时非阻塞播放，成功 `spoke=true` 并写入含 `backend/artifact/bytes/played` 的 `feedback.tts` 审计；不可用时降级 `spoke=false` 且 Kodi 通知仍送达。
- [x] `linux-vm/provision.sh` 轻量安装 `espeak-ng`，首次生成 `/etc/freetv/freetv.env`（0640 `root:freetv`，合成 Jellyfin key，仓库与文档不写凭据值），`freetv-web.service` 与 `/opt/freetv/bin/freetv` 加载该环境文件。
- [x] 自动化测试：`tests/test_jellyfin.py`（fake Jellyfin HTTP 服务器：搜索/直链播放/音频端点/多候选 + `第二个`/`/api/library`/不可达与未配置降级/API key 脱敏）、`tests/test_voice.py`（WAV 校验/命令 ASR/`source=voice`/Web 原始与 base64 上传与超限/命令与 espeak TTS/降级/CLI 子进程）、`tests/fake_jellyfin.py`、`tests/fake_asr.py`。
- [x] 真实 Lima VM 验收：轻量 fake Jellyfin 服务器验证真实 Kodi `Player.Open` 播放 Jellyfin stream URL（位置前进 0.552s）、`/api/library`、未启动时降级为空、API key 不入审计/响应；真实 `espeak-ng` 合成非空 WAV（`spoke=true`、`played=true`、`feedback.tts` 审计）；`freetv voice --wav` 端到端与 Web `/api/voice` 原始 WAV 上传；证据保存于 `/private/var/folders/0j/f3m673v518s6c7_sgrfwftd40000gn/T/opencode/freetv-linux-jellyfin-voice-evidence/`。
- [x] 更新 `docs/runbooks/linux-vm-tv.md`、`README.md` 与工单索引；提交在 `feature/linux-jellyfin-and-voice`，未合并、未推送。

## 决策（决定 + 理由 + 否决方案）

1. **决定**：Jellyfin 仍作为 `media.search_play` 的一个 provider 进入，不新增并列工具；transport 内部聚合本地/IPTV/Jellyfin 条目。**理由**：维持五工具与 Policy/R2/审计单一边界，多轮候选复用现有 Session pending selection，Web 与 MCP 语义不变。**否决方案**：新增 `jellyfin.play` 等工具，或在 Web 层绕过 Gateway 直接播放 URL。
2. **决定**：Jellyfin API key 只出现在 `X-Emby-Token` 请求头与交给 Kodi 的直链 stream URL 中；错误消息经 `redact_secret` 脱敏，工具输出与 `/api/library` 只暴露标题/副标题/provider。**理由**：审计、Web 响应与 MCP 输出不可泄露凭据；Kodi 需要直链才能真实播放。**否决方案**：把 key 放进 URL 查询用于搜索、或在审计里记录 stream URL。
3. **决定**：Jellyfin 未配置/不可达时 `auto` 静默降级为本地/IPTV 索引，显式 `provider=jellyfin` 返回 `UNAVAILABLE`；`/api/library` 的 `jellyfin` 字段恒存在但可为空。**理由**：媒体服务器是可选依赖，不能破坏离线本地/IPTV 主链路，同时显式请求需要可诊断错误。**否决方案**：启动时强校验 Jellyfin 可达，或让整个 `/api/library` 因 Jellyfin 失败而报错。
4. **决定**：语音保持按需 WAV（无驻留麦克风/KWS）；ASR/TTS 都通过命令契约注入（`FREETV_ASR_COMMAND` / `FREETV_TTS_COMMAND`，占位符替换、无 shell 展开、超时与大小/时长限制），provision 只安装轻量 `espeak-ng`，VM 默认 ASR 用仓库内 `tests/fake_asr.py` 验收占位。**理由**：离线模型体积与硬件差异大，命令边界可替换 whisper.cpp/sherpa-onnx/Piper，且保持纯标准库与可重复验收；`espeak-ng` 体积小、可验证真实 WAV 与 `aplay`。**否决方案**：内置多 GB 模型下载、常驻唤醒词服务，或引入第三方语音框架依赖。
5. **决定**：TTS 在 `LinuxDeviceTransport.notify` 内同步合成（超时 3s）后以独立进程非阻塞 `aplay` 播放；失败只降级 `spoke=false`，不阻断 Kodi 通知与 `ui.notify` 成功返回。**理由**：通知是主反馈通道，语音是增强；阻塞等待播放会拖慢会话并可能触发工具超时。**否决方案**：TTS 失败即让 `ui.notify` 报错，或同步等待 `aplay` 结束。
6. **决定**：Web `/api/voice` 复用同一 `VoicePipeline`，原始 WAV 与 JSON base64 均支持且有独立大小上限；`web.html` 录音在前端用 Web Audio 编码 16-bit PCM WAV 后上传。**理由**：与 CLI 语义一致，避免浏览器 MediaRecorder 输出非 WAV 格式导致校验失败；不引入前端依赖。**否决方案**：接受任意容器格式再服务端转码，或新增独立语音服务。
7. **决定**：本任务由单个 worker 完成，未派 helper。**理由**：任务明确要求不派子代理，且 transport/Web/CLI/验收脚本共享契约，串行修改更稳妥。**否决方案**：并行修改共享文件。

## 证据与 commit

- 实现 commit：`30bb9d08734c079de4bc308ff78e7b38215f28df`（branch `feature/linux-jellyfin-and-voice`，基于 `develop` `4e3ad66`）。本工单与索引随后单独提交。
- 精确文件清单：新增 `freetv/jellyfin.py`、`freetv/voice.py`、`tests/test_jellyfin.py`、`tests/test_voice.py`、`tests/fake_jellyfin.py`、`tests/fake_asr.py`；修改 `freetv/linux.py`、`freetv/cli.py`、`freetv/web.py`、`freetv/web.html`、`freetv/gateway.py`、`freetv/errors.py`、`freetv/manifest.linux.json`、`linux-vm/acceptance.py`、`linux-vm/provision.sh`、`linux-vm/freetv-web.service`、`scripts/linux-vm-acceptance.sh`、`tests/test_linux.py`、`docs/runbooks/linux-vm-tv.md`、`README.md`。
- Host 测试：`python3 -m unittest discover -s tests` → `Ran 93 tests in 34.000s / OK`（新增 23 个 Jellyfin/Voice 测试，既有 70 个全部保持通过）。
- Host 静态检查：`python3 -m compileall -q freetv tests linux-vm/acceptance.py`、`bash -n scripts/linux-vm-start.sh scripts/linux-vm-stop.sh scripts/linux-vm-status.sh scripts/linux-vm-acceptance.sh linux-vm/provision.sh`、`limactl validate linux-vm/freetv.yaml` 均通过。
- 真实 VM 验收：`FREETV_EVIDENCE_DIR=/private/var/folders/0j/f3m673v518s6c7_sgrfwftd40000gn/T/opencode/freetv-linux-jellyfin-voice-evidence ./scripts/linux-vm-acceptance.sh` 退出码 0。证据目录含 `guest-acceptance.json`、`host-acceptance.json`、`host-web-library-degraded.json`、`host-web-library.json`、`host-web-iptv-play.json`、`host-web-jellyfin-play.json`、`host-web-voice.json`、`host-web-command.json`、`host-web-status.json`、`host-web-audit.json`、`voice-input.wav`、`service-journal.log`、`vm-versions.txt`、`web-ready.json`。
- Jellyfin 证据：guest 真实 Kodi `Player.Open` Jellyfin stream URL（`/Videos/jf-movie-1/stream?static=true&api_key=<redacted>`），播放位置前进 `0.552s`；`/api/library` 返回 3 个 Jellyfin 条目；fake 服务器未启动时 `/api/library` 的 `jellyfin=[]` 且 `ok=true`；宿主机 `/api/tool` Jellyfin 一键播放成功；新增 84 条审计与宿主机响应均不含真实 API key；宿主响应不含 `api_key` 字段，guest 证据仅保留脱敏的 `api_key=<redacted>` 形式。
- 离线语音/TTS 证据：`espeak-ng 1.51` 合成 `tts/live-tts-proof.wav`（157418 字节，RIFF/WAVE，`spoke=true`、`played=true`），会话自动通知 `spoke=true`；`freetv voice --wav` 以命令 ASR 转写「小飞，播放 星际穿越」并真实播放「星际穿越」，非法 WAV 返回 `INVALID_ARGUMENT`；Web `/api/voice` 原始 WAV 上传转写「小飞，打开 Kodi」并 `spoke=true`；审计包含 `source=voice` 的 `input.received` 与 `spoke=true` 的 `feedback.tts`。
- 环境：Lima VM `freetv-linux`；因既有 VM 的 `mounts[0].location` 指向上一个 worktree，先用 `limactl stop` + `limactl edit --set '.mounts[0].location = ".../linux-jellyfin-and-voice"'` 更新挂载，再执行 `./scripts/linux-vm-start.sh --skip-acceptance`（幂等 provision + 重启服务）。`/etc/freetv/freetv.env` 首次 provision 生成合成 key（0640 `root:freetv`），文档与仓库未写入 key 值。
- 已知限制：VM 默认 ASR 是 `tests/fake_asr.py` 验收占位（未内置 whisper.cpp/sherpa-onnx 模型权重）；Jellyfin 只覆盖搜索/列表/直链播放，不含账号登录、收藏、转码控制与远端字幕；TTS 依赖 `espeak-ng` 或外部配置命令，中文音质一般；语音仍为按需 WAV，无常驻唤醒词；Web/MCP 仅 loopback 单用户。下一步建议接入真实离线 ASR 模型包装命令（whisper.cpp / sherpa-onnx）或 Piper 中文 TTS，并在选定硬件上验证显示、硬解、音频和遥控。
