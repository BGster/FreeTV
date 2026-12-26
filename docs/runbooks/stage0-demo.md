# Stage 0 最小闭环运行手册

状态日期：2026-12-22。阶段 0 已在本机用 host fake transport 跑通离线闭环，并完成 Debug APK 编译与离线 Android TV API 36 AVD 实测；**实体 Android TV/盒子仍未实测**。

## 1. 前置条件

- Python 3.11+；运行与测试只使用标准库，不需要安装依赖。
- 默认演示不需要账号、密钥、网络、Android SDK 或真实媒体数据。
- 在仓库根目录执行命令。`--state-dir` 指向自造演示状态目录，不要使用任何业务数据目录。

## 2. 一键演示与测试

```bash
# 完整离线自动化测试
scripts/verify-stage0.sh

# 等价入口
python3 -m freetv verify

# 按键注入一次 -> 脚本 Planner -> launch -> mock 搜索播放
# -> ui.notify(host-log 回退) -> screen.observe；进程结束后退出
python3 -m freetv \
  --state-dir /tmp/freetv-stage0-demo \
  demo --wake-key enter
```

成功时 stdout 是一个 JSON 结果，`ok=true`、`state=idle`、`response=已在 B 站播放流浪地球`，最后一个工具是 `screen.observe`；stderr 包含：

```text
TTS/host-log: 已在 B 站播放流浪地球
```

状态目录包含：

- `audit.jsonl`：追加式审计，含输入、规划、策略、工具结果、TTS 与 idle 事件；
- `device.json`：仅含合成 mock 状态；
- `receipts.json`：按 `call_id` 去重的成功结果；
- `confirmations.json`：R2 人工确认记录（发生高音量操作时生成）。

2026-12-22 实测：`scripts/verify-stage0.sh` 返回码 0，`Ran 22 tests in 0.564s`，最终 `OK`。测试包含真实 stdio MCP 子进程，并对主链路禁用 socket；不是只测试静态函数。

## 3. 手动演示

```bash
# 单次文本触发；不启动常驻监听
python3 -m freetv --state-dir /tmp/freetv-stage0-demo \
  run --text '小飞，打开 B 站搜流浪地球'

# 参数化的 app / 搜索词仍只接受静态白名单与脚本语法
python3 -m freetv --state-dir /tmp/freetv-stage0-demo \
  run --text '小飞，打开 B 站搜科幻'

# 上一句产生候选后，在同一会话选择第二个
python3 -m freetv --state-dir /tmp/freetv-stage0-demo \
  run --session-id clarify-demo --text '小飞，打开 B 站搜科幻'
python3 -m freetv --state-dir /tmp/freetv-stage0-demo \
  run --session-id clarify-demo --text '第二个'

# 单独观察文本状态；不会生成截图
python3 -m freetv --state-dir /tmp/freetv-stage0-demo \
  call screen.observe --args '{"detail":"ui_text","max_nodes":40}'

# 查看严格注册的五个工具
python3 -m freetv list
```

## 4. R2 终端确认

低音量是 R1 自动执行；`volume > 80` 升为 R2。R2 第一次调用不触碰设备，返回 `CONFIRM_REQUIRED` 和 `confirm_id`：

```bash
python3 -m freetv --state-dir /tmp/freetv-stage0-demo \
  call device.set_volume --args '{"volume":95}' --call-id volume-demo
```

在 30 秒内人工批准，并用相同 `call_id` 重试：

```bash
python3 -m freetv --state-dir /tmp/freetv-stage0-demo confirm '<confirm_id>' --approve
python3 -m freetv --state-dir /tmp/freetv-stage0-demo \
  call device.set_volume --args '{"volume":95}' --call-id volume-demo
```

将 `--approve` 改为 `--deny` 即拒绝。超过 30 秒未确认、已拒绝或重放确认都会失败关闭，不能执行音量写入。阶段 0–1 的 R3 和永久禁止的 R4 工具不进入传输层。

## 5. 可选 stdio MCP

启动进程（EOF 后退出，不是常驻服务）：

```bash
python3 -m freetv --state-dir /tmp/freetv-stage0-demo mcp
```

它实现 `initialize`、`notifications/initialized`、`tools/list`、`tools/call`。五个 MCP 名称为 `app_launch`、`media_search_play`、`device_set_volume`、`ui_notify`、`screen_observe`；canonical 名与风险等级在 `_meta` 中。

在 Orca 的 MCP stdio 配置中可将 command 设为 `python3`，args 设为：

```json
["-m", "freetv", "--state-dir", "/tmp/freetv-stage0-demo", "mcp"]
```

工作目录必须是本仓库根目录。Orca 配置文件位置随版本变化，本手册不修改用户全局配置。脚本 Planner 默认不走 MCP，因此 Orca 断开不影响离线演示；外部 MCP 服务在阶段 0–2 不接入。

## 6. Android TV AVD（2026-12-22 API 36 离线实测通过）

本机为 arm64 macOS，SDK 位于 `$HOME/Library/Android/sdk`。2026-12-22 已安装：

- `cmdline-tools;latest`、`platform-tools` 37.0.3、`platforms;android-35` rev 2、`build-tools;35.0.0`、`emulator` 37.3.10；
- `system-images;android-36;android-tv;arm64-v8a` rev 4（官方列表没有 API 35 TV 镜像）；
- Gradle 8.9 位于临时工具目录（`gradle-8.9/bin/gradle`，JVM 17.0.20），编译依赖已进入本机公开缓存；仓库不提交 Gradle wrapper 或二进制。

首次安装可拆分组件重试，避免单个大包卡住整个流程：

```bash
SDK="$HOME/Library/Android/sdk"
sdkmanager --sdk_root="$SDK" 'platform-tools' 'platforms;android-35' 'build-tools;35.0.0'
sdkmanager --sdk_root="$SDK" 'emulator'
sdkmanager --sdk_root="$SDK" 'system-images;android-36;android-tv;arm64-v8a'
avdmanager create avd --force \
  --name FreeTV_Stage0_API_36 \
  --package 'system-images;android-36;android-tv;arm64-v8a' \
  --device 'tv_1080p'
```

编译 APK（首次联网解析公开依赖，之后离线可复跑）：

```bash
cd android-demo
"$GRADLE" :app:assembleDebug
# 后续离线复跑
"$GRADLE" --offline :app:assembleDebug
```

一键脚本默认不下载系统镜像，只有显式传 `--install-image` 才允许下载。已有 APK 时用 `--skip-build`，需要检查现场可加 `--keep-running`：

```bash
# 完整一键构建（首次可设 GRADLE_OFFLINE=0）并启动离线 TV AVD
GRADLE=/path/to/gradle-8.9/bin/gradle GRADLE_OFFLINE=0 \
  scripts/avd-stage0.sh --headless

# 已编译 APK 后复跑主链路并保留模拟器
GRADLE=/path/to/gradle-8.9/bin/gradle \
  scripts/avd-stage0.sh --headless --skip-build --keep-running
```

脚本以 `-no-snapshot -no-boot-anim -no-metrics -no-ethernet -port 5554` 启动，headless 再追加 `-no-window -no-audio`；启动后执行 `svc wifi disable`、`svc data disable`、`settings put global airplane_mode_on 1`，等待 `sys.boot_completed=1`，安装 Debug APK，清理 Demo 私有状态后执行 `bin/freetv-tool --state-dir ... --backend adb --serial emulator-5554 demo --wake-key enter`。本机 Emulator 37.3.10 在 `-netnone` 下启动失败，因此改用 `-no-ethernet` 加系统内断网；实测 `airplane_mode_on=1`、`wifi_on=0`、`ip route` 为空、`wlan0/hwsim0` 为 DOWN，仅 `lo` 有地址。

2026-12-22 实测结果：

- AVD `FreeTV_Stage0_API_36`（`tv_1080p`，Android TV API 36，`arm64-v8a`）headless 启动约 14.3 秒完成 boot；ADB 设备为 `emulator-5554`。
- Debug APK 802K，SHA-256 `029d491749f0582553e20b26f1b1cbfd2b46a64ffb8dfeb3a0c3d130384271aa`；`adb install -r` 返回 `Success`。
- 按键触发 `demo --wake-key enter` 退出码 0，返回 `ok=true`、`state=idle`、`response=已在 B 站播放流浪地球`；五工具按序真实执行：`app.launch` → `media.search_play` → `device.set_volume`（低音量 R1 自动）→ `ui.notify`（`delivery=host-log`、`spoke=false`，logcat 可见正文）→ `screen.observe`（`ui_text` 含 `page=playing`、`流浪地球` 与播放状态）。
- ADB 验收器 21 项全部通过（`21 PASS / 0 FAIL`）：覆盖 `screen.observe`、host-log/TTS、R2 批准/拒绝/30 秒超时（实测等待 31 秒）、R3 `app.install` 拒绝、R4 `debug.shell`/`system.root` 永久拒绝与 JSONL 审计。Android 音量硬件量化为 15 级，例如请求 35 实际读回 33、批准后请求 90 读回 93；验收按真实读回值断言。
- 审计 `audit.jsonl` 共 29 条：`policy.allow` 10、`tool.result` 10、`feedback.tts` 1、`policy.confirm` 5、`policy.block` 3；主链路与 R2/R3/R4 的输入、确认要求/结果和工具输出均可追溯。独立 CLI `confirm --approve/--deny` 的终端动作本身不追加单独事件，其效果体现在后续 `policy.allow`/`policy.block` 与原始命令输出中。
- `scripts/verify-stage0.sh` 返回码 0，`Ran 22 tests in 0.564s`，`OK`。

原始证据保存在仓库外（临时目录，可能被系统清理）：

`/private/var/folders/0j/f3m673v518s6c7_sgrfwftd40000gn/T/opencode/freetv-stage0-avd-evidence/`

关键文件：`final-main-avd-demo-v3.log`（boot + 一键主链路）、`final-main-logcat.txt`、`final-main-audit.jsonl`、`final-main-summary-v3.txt`、`final-main-offline-device.txt`、`adb-acceptance-run.log`、`adb-acceptance-raw.txt`、`adb-acceptance-summary.json`、`adb-acceptance-audit.jsonl`、`verify-stage0.log`、`gradle-build-offline.log`、`gradle-version.txt`、`apk-sha256.txt`、`sdk-installed-final.txt`、`avd-list-after-create.txt`。

ADB 实现只使用固定 `org.freetv.demo` Activity/Receiver、白名单 keyevent 和 `run-as` 读取/清理 App 私有结果文件；没有 root、任意 shell、任意 Intent URI 或真实媒体访问。ADB intent 参数在远端 shell 前统一做 `shlex.quote`，避免通知等多词文本被截断；foreground `am start` 使用 `-S` 确保每次动作得到独立结果。

## 7. 已知限制与后续工作

- 仅本地 fixture 的 B 站 mock，不搜索或播放真实内容；媒体状态不是商业账号数据。
- 无唤醒词模型、常驻监听、前台服务、自启动或手机确认；每次按键/命令只触发一轮。
- Debug APK 与离线 Android TV API 36 ARM64 AVD 主链路已实测；实体 Android TV/盒子、其他 API/ABI 组合仍未实测。
- host fake 与 Android 通知都使用文档允许的 `host-log` 回退，`spoke=false`；终端打印回应，但未宣称系统 TTS 已发声。
- 工具超时后停止后续计划且不重试；标准库线程无法强杀已开始的传输动作，这是阶段 0 的边界。
- Android 音量按系统 15 级量化，CLI 请求值与设备读回值可能相差数个百分比；R2 判定以请求值为准，重试/验收以设备读回值为准。
- 构建依赖外部 Gradle 8.9 与公开依赖缓存，仓库不保存 wrapper；SDK/镜像安装依赖本机 Android SDK 网络与授权。
- 后续真实媒体、实体设备与语音输出只在单独工单与授权下推进；不要借此重新引入常驻进程、外部 MCP、多 Provider 或重框架。
