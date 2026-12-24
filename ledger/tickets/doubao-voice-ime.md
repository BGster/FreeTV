---
feature: doubao-voice-ime
状态: 已完成（真机待验收）
日期: 2026-12-24
---

# 工单：FreeTV 豆包语音输入法自动安装

关联：[`../../docs/runbooks/doubao-ime.md`](../../docs/runbooks/doubao-ime.md)。

## 背景

用户指定在 FreeTV Android 电视盒子系统中使用体验较好的豆包语音输入法，而不是在宿主 Mac 上安装。2026-12-24 检索官网与公开资料，未找到官方开源版本；官网提供闭源 Android APK。因此交付最小安装脚本与运行手册，不修改系统框架。

## 范围与验收

- [x] 提供 `scripts/install-doubao-ime.sh`：检查 adb 与设备，支持 `--serial` / `ANDROID_SERIAL`。
- [x] 默认从官网动态接口取得当前官方 HTTPS APK；支持 `--apk` / `DOUBAO_IME_APK` 本地包，缓存复用与可选 SHA-256 固定校验。
- [x] 安装后从 `ime list -a -s` 发现真实组件，授予语音所需麦克风权限，再启用并设为默认；失败可读，切换失败恢复原默认输入法。
- [x] 使用 fake adb/curl 覆盖成功、幂等、无设备、未发现 IME、安装/切换失败与校验失败路径；执行 Shell 语法检查（本机无 shellcheck，未跑静态扫描）。
- [x] 记录官方来源实测证据、权限、卸载/切回方法与 Android TV/D-pad 未验证边界。
- [x] 在独立 `feature/doubao-voice-ime` 提交；worker 不 push、不合并 develop，由 coordinator 按仓库门禁集成。

## 决策（决定 + 理由 + 否决方案）

1. **决定**：使用官网 `https://shurufa.doubao.com/api/v1/app/download_url?platform=android` 动态解析下载地址，官网页面与本地 APK 作为明确兜底。**理由**：官网前端本身使用该接口，避免硬编码会过期的版本直链。**否决方案**：把第三方应用市场/下载站作为唯一来源，或沿用 2025 年旧直链。
2. **决定**：APK 只进入宿主缓存，不进入 Git；增加 `*.apk` 忽略规则。**理由**：豆包输入法是闭源软件，仓库不应再分发其二进制。**否决方案**：把 APK 提交仓库或制作为系统预置应用。
3. **决定**：只使用普通 adb 用户态安装、`pm grant`、`ime enable` 与 `ime set`。**理由**：满足用户选择输入法的最小权限，不 root、不改系统分区；从设备实际输出发现组件，避免猜测内部 Service 类名。**否决方案**：修改 Android 框架、默认 IME 系统属性或预置 privileged app。
4. **决定**：只显式授予 `RECORD_AUDIO`，不使用会授予全部运行时权限的 `adb install -g`。**理由**：实测 APK 还声明联系人、短信、相机等权限，语音输入的最小授权不应扩大到这些权限；网络权限由系统按 Manifest 自动授予。**否决方案**：为省去一条 `pm grant` 命令而授予全部运行时权限。
5. **决定**：切换前保存 `default_input_method`，`ime set` 或回读失败时恢复。**理由**：避免失败导致用户失去可用键盘；不禁用其他输入法。**否决方案**：无条件设置豆包并假定成功，或排他性禁用其他 IME。
6. **决定**：不做自研开源语音输入法、TV UI 改造或框架集成。**理由**：当前需求是接入指定闭源输入法的最小可用方案，手机版 TV 兼容性必须先真机验证。**否决方案**：未验证就承诺 D-pad/语音按钮体验，或提前扩大为自研输入法项目。

## 证据与 commit

- 工单登记：`43b3887`（`docs: register doubao voice ime ticket`）。
- 官方来源 2026-12-24 实测：接口 `GET https://shurufa.doubao.com/api/v1/app/download_url?platform=android` 返回 HTTP 200；版本 `V1.5.11`（versionCode `100511012`，release_date `2026.12.21`）；官方 APK URL `https://lf-wave.doubaocdn.com/obj/doubao-ime/app/android/doubaoime_v1.5.11_100511012_official_arm64_release.apk`，HEAD 返回 200、`content-length: 188711059`、`content-type: application/vnd.android.package-archive`。
- 实测 APK 下载完成，SHA-256 `5ee7d4d6d022cdcaa235acffb1d34bfd6d4575f7f7cf3d3e6dfd7f85e6c47b48`，前 4 字节 `50 4b 03 04`。`aapt dump badging`：package `com.bytedance.android.doubaoime`、versionName `1.5.11`、versionCode `100511012`、minSdk `26`、targetSdk `37`。`apksigner` 签名主体为北京春田知韵科技有限公司，证书 SHA-256 `d47cafb450b9c8191180402795f35ce50ce2d8b37f1300b42e7d8633bc86b7df`。APK 仅保存在宿主临时/缓存目录，不入库。
- `bash -n scripts/install-doubao-ime.sh` 通过。`python3 -m unittest tests.test_install_doubao_ime -v` 10 项通过（成功/幂等缓存复用、本地 APK 与环境变量、无设备、未发现 IME、安装/启用/设置失败与回滚、SHA 不匹配、官网接口兜底、非官方域名拒绝）。完整回归 `scripts/verify-stage0.sh` 通过。
- 真实官方 APK + fake adb 全流程实测（2026-12-24）：脚本命中下载缓存，校验真实 SHA-256 与 APK 文件头，输出 `Official release: V1.5.11 (100511012), 2026.12.21`，按真实 APK URL 对应缓存完成安装/授权/启用/切换与切回提示。该证据验证 APK 与脚本逻辑，不代表已装到实体设备。
- 修复记录：Bash 3.2 空数组在 `set -u` 下展开报 unbound，改为非空 `ADB_COMMAND`；Bash 3.2 不支持 `${var,,}`，改为 `tr` 归一化 SHA。两者均由无 serial/SHA 不匹配测试捕获。
- Android TV API 36 arm64 AVD 实测（2026-12-24）：`FreeTV_Stage0_API_36` 无窗口启动后执行脚本，首次安装成功并发现真实组件 `com.bytedance.android.doubaoime/.ImeService`，授予 `RECORD_AUDIO`、启用并设为默认；`dumpsys package` 确认 `versionName=1.5.11`、`RECORD_AUDIO: granted=true`。重复执行显示 `already enabled`，幂等通过；卸载并恢复原 `com.google.android.inputmethod.latin/com.android.inputmethod.latin.LatinIME` 成功，包已移除。该验证证明 Android TV API 流程，不等同于实体电视体验。
- 实体 Android TV/盒子上的界面、D-pad、语音按钮、麦克风采集与网络识别效果均未验证（无窗口 AVD 也不验证可见 UI/语音体验），不得以 fake adb、静态 APK 或 AVD API 检查代替真实验收。本 feature 提交在 `feature/doubao-voice-ime`，按硬约束由 coordinator 集成，不直接推 develop。
