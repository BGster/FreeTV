# Stage 0 最小闭环运行手册

状态日期：2026-12-21。阶段 0 已在本机用 host fake transport 跑通离线闭环；**Android APK、真机与 AVD 均未实测**。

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

2026-12-21 实测：`scripts/verify-stage0.sh` 返回码 0，`Ran 22 tests`，最终 `OK`。测试包含真实 stdio MCP 子进程，并对主链路禁用 socket；不是只测试静态函数。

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

## 6. Android TV AVD（命令已准备，未在本机执行）

本机 2026-12-21 检查结果：`adb`、`emulator`、`avdmanager`、`sdkmanager`、`qemu-system-aarch64` 均不在 PATH，`$HOME/Library/Android/sdk` 不存在。为避免大型 SDK/系统镜像下载失控，本次没有安装工具链。

具备 Android SDK 后，优先使用一键脚本；它默认不下载，只有显式传 `--install-image` 才允许下载系统镜像：

```bash
# 已有 SDK、TV 镜像、APK 或兼容 Gradle 缓存时；启动参数包含 -netnone
scripts/avd-stage0.sh --headless

# 明确需要下载默认 API 35 TV 镜像时
scripts/avd-stage0.sh --headless --install-image
```

也可手工创建离线 TV AVD（镜像 API/ABI 以本机已安装项为准）：

```bash
sdkmanager 'platform-tools' 'emulator' 'system-images;android-35;android-tv;arm64-v8a'
avdmanager create avd \
  --name freetv-stage0-tv \
  --package 'system-images;android-35;android-tv;arm64-v8a' \
  --device 'tv_1080p'
emulator -avd freetv-stage0-tv \
  -no-window -no-audio -no-snapshot -wipe-data -netnone
```

另一个终端构建并安装 Demo（需要本机已有兼容 Gradle/Android 插件缓存；仓库没有伪造 wrapper）：

```bash
cd android-demo
gradle --offline :app:assembleDebug
adb -s emulator-5554 install -r app/build/outputs/apk/debug/app-debug.apk
cd ..
python3 -m freetv --backend adb --serial emulator-5554 \
  --state-dir /tmp/freetv-stage0-avd demo --wake-key enter
```

ADB 实现只使用固定 `org.freetv.demo` Activity/Receiver、白名单 keyevent 和 `run-as` 读取/清理 App 私有结果文件；没有 root、任意 shell、任意 Intent URI 或真实媒体访问。

## 7. 已知限制与后续工作

- 仅本地 fixture 的 B 站 mock，不搜索或播放真实内容；媒体状态不是商业账号数据。
- 无唤醒词模型、常驻监听、前台服务、自启动或手机确认；每次按键/命令只触发一轮。
- host fake 与 Android Demo 都实现相同五工具契约，但 Android 源码尚未编译，AVD/真机验收仍是明确缺口。
- host fake 与 Android 通知都使用文档允许的 `host-log` 回退，`spoke=false`；终端打印回应，但未宣称系统 TTS 已发声。
- 工具超时后停止后续计划且不重试；标准库线程无法强杀已开始的传输动作，这是阶段 0 的边界。
- 后续只在单独工单与授权下补 AVD 实测；不要借此重新引入常驻进程、外部 MCP、多 Provider 或重框架。
