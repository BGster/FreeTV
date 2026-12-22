---
feature: stage0-avd-verification
状态: 完成
日期: 2026-12-22
---

# 工单：阶段 0 Android TV AVD 实测补缺

关联：[`stage0-mvp`](stage0-mvp.md)、[`../../docs/runbooks/stage0-demo.md`](../../docs/runbooks/stage0-demo.md)。

## 背景

`stage0-mvp` 已交付 host fake 闭环，但当时本机没有 Android 工具链，APK、AVD 与真机验证是明确缺口。本工单只补工具链、APK 编译与离线 AVD 实测，不扩大阶段 0 范围。

## 执行清单

- [x] 检查磁盘、Java、Android SDK/Gradle 下载可行性；使用官方 Android cmdline-tools 与 Gradle 8.9。
- [x] 安装 platform-tools、Android 35 编译平台、build-tools、Emulator 与 Android TV arm64 镜像。
- [x] 编译并安装 `org.freetv.demo` Debug APK。
- [x] 创建并启动无网络 Android TV AVD，真实运行按键触发的主链路与 `screen.observe`。
- [x] 在 ADB 后端验证音量与 R2 确认边界，保存原始命令输出、审计和模拟器日志。
- [x] 更新运行手册、阶段 0 工单状态与真实缺口；重跑全部 host 测试。
- [x] 在 `feature/stage0-avd-verification` 提交并按原任务集成授权对齐、合并、推送 `origin/develop`。

## 实现决策

1. **决定**：默认 TV 镜像改为 `system-images;android-36;android-tv;arm64-v8a`。**理由**：本机官方 SDK 列表没有 API 35 TV 包，API 36 有 arm64 Android TV 镜像。**否决方案**：用手机镜像冒充 TV AVD，或继续保留不可安装的 API 35 TV 命令。
2. **决定**：AVD 脚本接受 `GRADLE` 路径与 `GRADLE_OFFLINE=0`，默认仍离线构建。**理由**：首次需取得公开构建依赖，之后可离线复跑；不伪造 Gradle wrapper。**否决方案**：把二进制 wrapper/依赖提交仓库，或要求全局安装 Gradle。
3. **决定**：保留 host-log TTS 回退和五工具边界，只修复实测暴露的问题。**理由**：本工单是验证补缺，不是阶段 2 功能开发。**否决方案**：借工具链安装引入真实媒体、常驻服务或外部账号。
4. **决定**：AVD 用 `-no-ethernet` 并在系统内关闭 Wi-Fi/数据、打开飞行模式，替代 `-netnone`。**理由**：本机 Emulator 37.3.10 在 `-netnone` 下 headless 启动失败；实测系统侧无默认路由、无线接口 DOWN。**否决方案**：保留无法启动的 `-netnone` 或依赖 2G/3G 模拟标记宣称离线。
5. **决定**：ADB foreground 启动用 `am start -S -W`，所有远端 intent 参数先 `shlex.quote`。**理由**：实测不带 `-S` 时复用 Activity 导致第二次动作超时；不转义时带空格的 `ui.notify` 文本被远端 shell 截断。**否决方案**：扩大 ADB 任意 shell 权限或为 Demo 增加测试专用分支。
6. **决定**：Android 代码只做最小必要修复：补 `java.util.Locale` 导入、消除 `ui.notify` 重复 Toast、显式 Java 17 编译选项。**理由**：保证 Debug APK 可编译且通知只呈现一次。**否决方案**：重构 Demo 或扩展 UI/媒体能力。

## 实际结果

### SDK / Gradle / APK

- 清理了卡死的 sdkmanager/Java 安装进程后，按组件逐个安装；Emulator 等下载曾因连接重置/超时重试，最终全部成功（未伪造安装）。
- SDK：`platform-tools` 37.0.3、`platforms;android-35` rev 2、`build-tools;35.0.0`、`emulator` 37.3.10、`system-images;android-36;android-tv;arm64-v8a` rev 4；`cmdline-tools;latest` 已存在。
- Gradle 8.9（JVM 17.0.20）位于临时工具目录；首次构建解析公开依赖成功，离线复跑 `BUILD SUCCESSFUL in 12s`。
- APK：`android-demo/app/build/outputs/apk/debug/app-debug.apk`，802K，SHA-256 `029d491749f0582553e20b26f1b1cbfd2b46a64ffb8dfeb3a0c3d130384271aa`。

### AVD 与主链路

- 创建 `FreeTV_Stage0_API_36`（`tv_1080p`，Android TV API 36，`arm64-v8a`），headless 启动约 14.3 秒完成 boot。
- 离线确认：`airplane_mode_on=1`、`wifi_on=0`、`ip route` 为空、`wlan0/hwsim0` DOWN、仅 `lo` 有地址。
- 一键 `scripts/avd-stage0.sh --headless --skip-build --keep-running` 退出码 0；`adb install -r` 为 `Success`；按键触发 `demo --wake-key enter` 返回 `ok=true`、`state=idle`、`response=已在 B 站播放流浪地球`。
- 五工具真实执行：`app.launch` → `media.search_play`（mock 媒体）→ `device.set_volume`（R1 自动）→ `ui.notify`（`delivery=host-log`、`spoke=false`，logcat 可见通知正文）→ `screen.observe`（`ui_text` 含 `page=playing`、`流浪地球` 与播放状态）。
- logcat 显示 Demo Activity 正常启动（result code 0）且无 `FATAL EXCEPTION`。

### R2 / R3 / R4 与审计

- ADB 验收器 21 项全部通过（`21 PASS / 0 FAIL`），覆盖 R2 低音量直通、高音量批准后写入、拒绝、超过 30 秒过期（实测 31 秒）、重放失败关闭；R3 `app.install` 拒绝；R4 `debug.shell`/`system.root` 永久拒绝。
- Android 系统音量量化为 15 级：请求 35 实际读回 33，批准后请求 90 读回 93；验收按真实读回值断言。
- `audit.jsonl` 共 29 条：`policy.allow` 10、`tool.result` 10、`feedback.tts` 1、`policy.confirm` 5、`policy.block` 3。独立 CLI `confirm --approve/--deny` 终端动作只保存在原始命令输出中，不追加单独审计事件；其效果反映在后续 `policy.allow`/`policy.block` 与 retry 结果中。

### Host 回归

- `scripts/verify-stage0.sh`：2026-12-22 返回码 0，`Ran 22 tests in 0.564s`，`OK`。

## 证据

仓库外证据目录（临时目录，可能被系统清理）：

`/private/var/folders/0j/f3m673v518s6c7_sgrfwftd40000gn/T/opencode/freetv-stage0-avd-evidence/`

- 主链路：`final-main-avd-demo-v3.log`、`final-main-logcat.txt`、`final-main-audit.jsonl`、`final-main-summary-v3.txt`、`final-main-offline-device.txt`、`final-main-state-v3/`。
- ADB 验收：`adb-acceptance-run.log`、`adb-acceptance-raw.txt`、`adb-acceptance-summary.json`、`adb-acceptance-audit.jsonl`、`adb-acceptance-audit-summary.txt`。
- 工具链/构建/回归：`sdk-installed-final.txt`、`avd-list-after-create.txt`、`gradle-version.txt`、`gradle-build-offline.log`、`apk-sha256.txt`、`verify-stage0.log`。

## 已知限制与真实缺口

- 未在实体 Android TV/盒子或其他 API/ABI 上验收；当前证据仅覆盖 arm64 macOS 上的 API 36 TV ARM64 AVD。
- host-log 回退 `spoke=false`，未验证系统真实 TTS 发声；媒体为 mock fixture。
- 仓库不提交 Gradle wrapper 或构建缓存，复跑需本机 Gradle 8.9；SDK/镜像不进入仓库。
- 独立终端 `confirm` 动作不产生单独审计事件（见上）；如需强审计需后续单独设计。
- 本工单范围内阶段 0 工具链、APK、离线 AVD 与主链路无未完成阻塞；阶段 1+ 的常驻、真实媒体、实体设备不在范围。
- 本工单提交位于 `feature/stage0-avd-verification`；非 fast-forward 合并提交见 `origin/develop` 历史。
