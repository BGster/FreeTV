# 豆包语音输入法（Android）安装手册

状态日期：2026-12-24。适用范围：FreeTV Android 电视盒子系统（通过宿主机 `adb` 操作设备），不是宿主 Mac。**脚本、APK 静态检查、fake adb 回归，以及 Android TV API 36 AVD 上的实际安装/授权/启用/切换/卸载已通过；实体 Android TV/旧手机上的界面、遥控器、麦克风与语音识别尚未验证。**

## 1. 结论与边界

- 豆包输入法由字节跳动旗下北京春田知韵科技有限公司提供，截至 2026-12-24 **未发现官方开源版本**；Android 版是闭源 APK，包名 `com.bytedance.android.doubaoime`。
- 采用最小方案：仓库只放自动安装脚本、测试和文档，不提交或再分发 APK，不修改 Android 框架、系统分区或预置应用。
- 脚本只做普通用户态操作：`adb install -r`、`pm grant` 麦克风、`ime enable`、`ime set`。不 root，不禁用其他输入法。
- 手机版界面能否在电视上用遥控器完整操作、是否有独立语音按钮、麦克风权限和网络识别是否可用，仍需实体设备验收；AVD 无界面验证只能证明系统 API 流程，本仓库不承诺真实电视体验。

## 2. 前置条件

- Android 8.0+（APK `minSdk 26`）。2026-12-24 官网接口返回的是 `arm64` 构建；设备 CPU 架构需匹配，其他架构未验证。
- 电视盒子已开启开发者选项/USB 或网络调试，宿主机 `adb devices` 状态为 `device`。
- 宿主机有 `bash`、`curl`、`python3` 和 `sha256sum` 或 `shasum`（macOS 默认有 `shasum`）。
- 脚本会从 `PATH` 或 `$HOME/Library/Android/sdk/platform-tools/adb`、`$ANDROID_HOME`、`$ANDROID_SDK_ROOT` 查找 `adb`，也可用 `ADB` 覆盖。

先确认目标设备，避免连到错误的手机或模拟器：

```bash
adb devices -l
```

## 3. 一键安装与启用

在仓库根目录执行：

```bash
# 单台设备
scripts/install-doubao-ime.sh

# 多台设备时指定序列号（二选一）
scripts/install-doubao-ime.sh --serial 192.168.1.20:5555
ANDROID_SERIAL=192.168.1.20:5555 scripts/install-doubao-ime.sh
```

脚本流程：

1. 检查 `adb` 与目标设备状态，未连接或 `unauthorized` 时直接报错退出。
2. 请求官网动态接口取得当前官方 HTTPS 下载地址；仅接受 `doubao.com`、`doubaocdn.com`、`bytednsdoc.com` 官方域名。接口或校验失败时给出官网下载页兜底提示。
3. 下载官方 APK 到 `~/.cache/freetv/doubao-ime/`（按 URL 哈希命名）；复用缓存，校验 ZIP/APK 文件头；若设置 `DOUBAO_IME_SHA256` 则同时校验 SHA-256。
4. 执行 `adb install -r` 覆盖安装（不使用会授予全部运行时权限的 `-g`），再显式 `pm grant com.bytedance.android.doubaoime android.permission.RECORD_AUDIO`。
5. 从 `adb shell ime list -a -s` 的真实输出中识别包名下的输入法组件，启用并设为默认；若切换或回读失败，恢复原默认输入法。

成功后终端会打印实际组件、当前输入法及切回命令。重复执行是幂等的：已安装时重新覆盖安装，已启用时保持启用，不会新增或禁用其他输入法。

### 本地 APK 与固定校验

官方接口不可用或需要安装已人工从官网下载的 APK 时：

```bash
# 只使用本地 APK，不访问网络接口/下载
scripts/install-doubao-ime.sh \
  --apk /path/to/doubaoime_official.apk \
  --serial 192.168.1.20:5555

# 或环境变量
DOUBAO_IME_APK=/path/to/doubaoime_official.apk \
ANDROID_SERIAL=192.168.1.20:5555 \
scripts/install-doubao-ime.sh

# 可选：固定 SHA-256，不匹配会在安装前失败
DOUBAO_IME_SHA256=<64位小写或大写十六进制> \
scripts/install-doubao-ime.sh --apk /path/to/doubaoime_official.apk
```

其他可覆盖变量：`DOUBAO_IME_APK_URL`（必须是官方 HTTPS 链接）、`DOUBAO_IME_CACHE_DIR`、`CURL`、`PYTHON`。`scripts/install-doubao-ime.sh --help` 可查看完整说明。

官方下载入口（人工兜底）：

- 官网：<https://shurufa.doubao.com/>，页面提供 Android 下载入口。
- 脚本读取的官网接口：`https://shurufa.doubao.com/api/v1/app/download_url?platform=android`。

不要从第三方应用市场/下载站抓取 APK 作为固定来源；脚本也不会把第三方镜像硬编码。

## 4. 权限与隐私提示

- 脚本只显式授予 `android.permission.RECORD_AUDIO`（语音输入所需麦克风权限）；如果设备厂商还有额外的麦克风权限或系统弹窗，需要在电视界面中人工确认。
- 网络权限由 Android 按 Manifest 自动授予，语音识别需要联网；不可用时可检查网络、麦克风权限和应用内设置。
- 实测官方 APK 的 Manifest 还声明了联系人、短信、相机、网络状态等权限；脚本不会通过 `adb install -g` 或主动 `pm grant` 授予这些运行时权限。是否需要这些权限由应用自身行为决定，建议只在使用中观察并按需在系统设置中收紧。
- 输入内容会发送到豆包服务进行识别，隐私与账号登录要求以官方应用为准；FreeTV 仓库不收集或代理这些数据。

## 5. 切回原输入法与卸载

脚本不删除或禁用原输入法。查看当前输入法列表和默认值：

```bash
adb shell settings get secure default_input_method
adb shell ime list -a -s
```

在脚本成功输出中会给出原默认组件。切回原输入法（把 `组件` 替换为实际 ID）：

```bash
adb shell ime set <原输入法组件>
```

例如希望临时切回系统自带英文键盘，可先从 `ime list -a -s` 找到其组件再设置；不同 ROM 的组件名不同，脚本不猜测。卸载豆包输入法：

```bash
adb uninstall com.bytedance.android.doubaoime
```

卸载前应确保有另一可用输入法，避免设备输入法不可用；本脚本不会主动禁用或卸载其他 IME。

## 6. 可核验的官方来源与 APK 证据（2026-12-24）

本机实查结果：

- 官方接口 `GET https://shurufa.doubao.com/api/v1/app/download_url?platform=android` 返回 HTTP/2 `200`，JSON 包含 `code: 0`、`version_name: "V1.5.11"`、`version_code: 100511012`、`release_date: "2026.12.21"`，下载地址为  
  `https://lf-wave.doubaocdn.com/obj/doubao-ime/app/android/doubaoime_v1.5.11_100511012_official_arm64_release.apk`。
- 对上述 URL 执行 `HEAD` 返回 HTTP/2 `200`，`content-type: application/vnd.android.package-archive`，`content-length: 188711059`，`last-modified: Mon, 21 Dec 2026 07:17:06 GMT`。
- 下载后的完整 APK 实测 SHA-256：`5ee7d4d6d022cdcaa235acffb1d34bfd6d4575f7f7cf3d3e6dfd7f85e6c47b48`；前 4 字节为 `50 4b 03 04`（ZIP/APK 文件头）。
- `aapt dump badging`：package `com.bytedance.android.doubaoime`，versionCode `100511012`，versionName `1.5.11`，minSdk `26`，targetSdk `37`。
- `apksigner verify --print-certs`：签名证书主体为北京春田知韵科技有限公司，证书 SHA-256 `d47cafb450b9c8191180402795f35ce50ce2d8b37f1300b42e7d8633bc86b7df`。
- 以上是 2026-12-24 的官方接口/APK 实测记录，不是官方公布的历史校验和；版本和校验和会变化，脚本默认每次查询官网当前版本。需要可复现固定版本时请自行保存官方 APK 并设置 `DOUBAO_IME_SHA256`。

## 7. 自动化验证与未验证项

已验证：

- `bash -n scripts/install-doubao-ime.sh` 语法检查通过；`shellcheck` 本机未安装，未执行。
- `python3 -m unittest tests.test_install_doubao_ime -v` 的 10 项 fake adb/curl 测试通过：成功与幂等复用、本地 APK/环境变量/序列号、未连接设备、未发现 IME、安装失败、启用失败、设置失败恢复原输入法、SHA-256 不匹配、官网接口失败兜底、非官方下载域名拒绝。
- 用已下载的官方 APK（SHA-256 固定）配合 fake adb 运行了真实缓存校验与完整脚本流程，输出官方版本 `V1.5.11 (100511012)`、授权、启用、设默认及切回提示。
- **Android TV API 36 arm64 AVD 实测（2026-12-24）**：无窗口模拟器上首次执行脚本成功完成 `adb install -r`、授予 `RECORD_AUDIO`、发现并按真实输出启用组件 `com.bytedance.android.doubaoime/.ImeService`、设为默认；`dumpsys package` 确认 `versionName=1.5.11` 且 `RECORD_AUDIO: granted=true`。第二次执行显示 `already enabled`，幂等通过。随后实际执行 `adb uninstall` 并切回原 Google 键盘成功，AVD 未残留该包。该结果属于 Android TV 模拟器 API 流程验证，不等同于实体电视或真实语音识别体验。
- 完整 `scripts/verify-stage0.sh` 回归通过（32 项，含本功能 10 项）。

未验证/不在本次范围：

- 实体 Android TV/旧手机或盒子上的实际安装、麦克风权限弹窗、遥控器操作与系统厂商差异。
- 无窗口 AVD 未验证可见界面布局、D-pad 焦点/输入、语音按钮是否存在及可触发、麦克风采集和网络语音识别实际效果、不同厂商 ROM/架构兼容性。
- root/系统预置/框架改造、自动登录和隐私设置变更均未做，也不在本方案中承诺。
