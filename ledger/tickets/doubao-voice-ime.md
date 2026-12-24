---
feature: doubao-voice-ime
状态: 开发中
日期: 2026-12-24
---

# 工单：FreeTV 豆包语音输入法自动安装

关联：[`../../docs/runbooks/doubao-ime.md`](../../docs/runbooks/doubao-ime.md)。

## 背景

用户指定在 FreeTV Android 电视盒子系统中使用体验较好的豆包语音输入法，而不是在宿主 Mac 上安装。2026-12-24 检索官网与公开资料，未找到官方开源版本；官网提供闭源 Android APK。因此交付最小安装脚本与运行手册，不修改系统框架。

## 范围与验收

- [ ] 提供 `scripts/install-doubao-ime.sh`：检查 adb 与设备，支持 `--serial` / `ANDROID_SERIAL`。
- [ ] 默认从官网动态接口取得当前官方 HTTPS APK；支持 `--apk` / `DOUBAO_IME_APK` 本地包，缓存复用与可选 SHA-256 固定校验。
- [ ] 安装后从 `ime list -a -s` 发现真实组件，授予语音所需麦克风权限，再启用并设为默认；失败可读，切换失败恢复原默认输入法。
- [ ] 使用 fake adb/curl 覆盖成功、幂等、无设备、未发现 IME、安装/切换失败与校验失败路径；执行 Shell 语法和静态检查。
- [ ] 记录官方来源实测证据、权限、卸载/切回方法与 Android TV/D-pad 未验证边界。
- [ ] 在独立 `feature/doubao-voice-ime` 提交；worker 不 push、不合并 develop，由 coordinator 按仓库门禁集成。

## 决策（决定 + 理由 + 否决方案）

1. **决定**：使用官网 `https://shurufa.doubao.com/api/v1/app/download_url?platform=android` 动态解析下载地址，官网页面与本地 APK 作为明确兜底。**理由**：官网前端本身使用该接口，避免硬编码会过期的版本直链。**否决方案**：把第三方应用市场/下载站作为唯一来源，或沿用 2025 年旧直链。
2. **决定**：APK 只进入宿主缓存，不进入 Git；增加 `*.apk` 忽略规则。**理由**：豆包输入法是闭源软件，仓库不应再分发其二进制。**否决方案**：把 APK 提交仓库或制作为系统预置应用。
3. **决定**：只使用普通 adb 用户态安装、`pm grant`、`ime enable` 与 `ime set`。**理由**：满足用户选择输入法的最小权限，不 root、不改系统分区；从设备实际输出发现组件，避免猜测内部 Service 类名。**否决方案**：修改 Android 框架、默认 IME 系统属性或预置 privileged app。
4. **决定**：只显式授予 `RECORD_AUDIO`，不使用会授予全部运行时权限的 `adb install -g`。**理由**：实测 APK 还声明联系人、短信、相机等权限，语音输入的最小授权不应扩大到这些权限；网络权限由系统按 Manifest 自动授予。**否决方案**：为省去一条 `pm grant` 命令而授予全部运行时权限。
5. **决定**：切换前保存 `default_input_method`，`ime set` 或回读失败时恢复。**理由**：避免失败导致用户失去可用键盘；不禁用其他输入法。**否决方案**：无条件设置豆包并假定成功，或排他性禁用其他 IME。
6. **决定**：不做自研开源语音输入法、TV UI 改造或框架集成。**理由**：当前需求是接入指定闭源输入法的最小可用方案，手机版 TV 兼容性必须先真机验证。**否决方案**：未验证就承诺 D-pad/语音按钮体验，或提前扩大为自研输入法项目。

## 证据与 commit

待实现与验证后补充。实体 Android TV/盒子上的安装、授权、D-pad、语音按钮、麦克风与网络识别效果均不得以 fake adb 或静态 APK 检查代替。
