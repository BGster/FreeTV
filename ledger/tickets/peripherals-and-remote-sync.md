---
feature: peripherals-and-remote-sync
状态: 完成（离线单测全绿；真机硬件体检待用户实跑）
---

## 背景

P0-A/P0-B 已合入 `develop`。本任务为 P1-A：补齐 G9N9N 遥控器首次加载时的真实音量/静音同步，增加 Linux 实体手柄检测与 RetroArch autoconfig / udev 生成能力，提供真机硬件移植前置体检，并将前端 Gamepad API 映射抽成可离线单测的纯函数。

## 范围与验收

- `/api/status` 顶层透出 Kodi 真实 `volume` / `muted`，不改变既有 `observation` schema。
- `console.js` 首次 `refresh()` 同步 `state.volume` / `state.muted` 与静音按钮高亮；旧版无字段响应降级并保留默认值。
- `remote-g9n9n.js` 侧键读数与静音状态跟随共享 state，缺失时回落 30% / 未静音。
- 新增 `freetv/peripherals.py`：sysfs/dev 可注入的实体手柄检测（xbox/switch/playstation/generic）、五大控制器 RetroArch `.cfg` autoconfig、udev 规则模板、`detect_gamepads()`、`hardware_readiness_probe()`（DRM/GPU/ALSA/input/power）与 CLI。
- 新增 `scripts/hardware-preflight.sh` 薄封装脚本。
- 新增只读 `GET /api/peripherals`。
- `gamepad-ux.js` 抽出 `applyDeadzone` / `mapStandardGamepad` / `detectLayoutFromId` 并通过 `module.exports` 供 Node 测试。
- 新增 `tests/test_peripherals.py` 覆盖上述全部行为。

### 验收命令

```sh
python3 -m unittest discover -s tests
python3 -m compileall -q freetv tests
node --check freetv/static/console.js freetv/static/remote-g9n9n.js freetv/static/gamepad-ux.js
bash -n scripts/hardware-preflight.sh
git diff --check
```

## 决策（决定 + 理由 + 否决方案）

- 决定：将 `volume` / `muted` 放在 `/api/status` 顶层，而不是写入 `observation.device`。
  理由：`manifest.linux.json` 的 `screen.observe` schema 为 `additionalProperties: false`，改 observation 会破坏契约与既有测试；顶层字段向后兼容。
  否决方案：修改 observation schema 并透传 volume/muted。
- 决定：`hardware_readiness_probe` 分级规则为任一 `missing` → 整体 `missing`，否则任一 `warn` → `warn`，全部 ready 才 `ready`。
  理由：缺失子系统是移植阻塞项，必须优先暴露；warn 为可降级项（如虚拟机无电源设备）。
  否决方案：把缺失和警告都归为 warn，会掩盖真实阻塞。
- 决定：Switch 布局在 W3C Standard Gamepad 索引（0=south、1=east、2=west、3=north）下使用 `["b","a","y","x"]` 映射，使物理 A/B、X/Y 位置与 Xbox 对调。
  理由：匹配 Switch 实机物理布局与既有前端标记。
  否决方案：沿用 Xbox 顺序，仅改标签，会导致按键行为与标签不一致。
- 决定：检测/体检全部接受 `sysfs_root` / `dev_root` / `proc_root` 注入，不在测试中读取真实 `/sys`、`/dev`。
  理由：保证 100% 离线可测且不触碰宿主机/Lima VM 硬件状态。
  否决方案：硬编码绝对路径 + mock 全局函数，易碎且不可移植。

## 证据与 commit

- 见本工单提交 commit；全量离线单测 `Ran 262 tests ... OK`，其中 `tests/test_peripherals.py` 25 项全部通过；`compileall`、`node --check`、`bash -n`、`git diff --check` 均通过。
- 未改动 P1-B 范围文件：`freetv/iptv_sync.py`、`freetv/jellyfin.py`、`freetv/gaming.py`、`README.md`、`docs/goals.md`。
