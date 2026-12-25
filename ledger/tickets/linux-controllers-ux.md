---
feature: linux-controllers-ux
状态: 完成
---

## 背景

FreeTV Linux VM 控制台（`http://127.0.0.1:8090`）需要从「按键堆砌」升级为具备辨识度与实体感的客厅主机交互：重构 Google TV Chromecast 遥控器（G9N9N）UX，并为 RetroArch 游戏模式提供 Xbox / Nintendo Switch / PlayStation 三套可切换虚拟手柄布局，同时把 `freetv/web.html` 膨胀的内联样式与脚本模块化。

## 范围与验收

- **G9N9N 遥控器 UX**：修长圆角白色鹅卵石机身、环形方向圆盘 + 中央 OK 键、返回 / 小飞语音（Assistant）、主页 / 静音、快捷媒体牌键（IPTV 直播 / Jellyfin 影库 / 游戏模式）、播放暂停/停止/信息/菜单、频道与快进退、电源 / 输入源，以及机身右侧凸起音量翘板（Vol + / Vol −，实时音量读数与键盘 `+/-` 映射）。按键真实调用 `/api/remote`、`/api/volume`、`/api/gaming/*` 与语音输入聚焦。
- **三套虚拟手柄布局**：Xbox（非对称双摇杆 + A/B/X/Y 颜色 + View/Home/Menu + LB/RB/LT/RT）、Nintendo Switch（非对称双摇杆 + B 下 / A 右 / Y 左 / X 上，物理位置与 Xbox 互换、逻辑动作仍为 `a/b/x/y`；`−`/Capture/Home/`+`；L/R/ZL/ZR）、PlayStation（对称下置双摇杆 + ✕/○/□/△ 几何符号 + Create/Touchpad/PS Home/Options + L1/R1/L2/R2）。支持鼠标、Pointer Events 触控拖拽虚拟摇杆（死区 0.35、视觉回中、按住连发）、按压保持态、键盘映射直通与键位对照浮层、`localStorage` 布局持久化（`freetv.gamepad.layout`）及 HTML5 Gamepad API 物理手柄自动检测转发。
- **后端键位扩展**：`freetv/gaming.py` 新增 `l2/r2/l3/r3` XTEST 键位、`home` 复用 UDP `MENU_TOGGLE`、`rewind` 读取 `input_rewind`、`normalize_action()` 支持 camelCase/snake_case 与布局无关别名（`lt/zl→l2`、`rt/zr→r2`、`lb/l1→l`、`rb/r1→r`、`fastForward→fast_forward`、`saveState/loadState` 等），`GamingManager.input()` 支持动作数组批量提交并返回 `method=batch` / `actions` / `results`；保持既有接口向后兼容。
- **前端模块化与静态路由**：`freetv/web.html` 仅保留语义化结构，样式与脚本拆到 `freetv/static/console.css`、`console.js`、`remote-g9n9n.js`、`gamepad-ux.js`；`freetv/web.py` 新增 `/static/<filename>` 只读路由（拒绝 `..`、编码穿越、子路径与隐藏文件，正确 Content-Type 与 `nosniff`）。
- **测试**：新增 `tests/test_controllers_ux.py`（静态资源路由/穿越拒绝、音量绝对/增量接口、遥控动作、手柄别名与批量输入、三套布局与物理键位映射一致性），并更新既有 Web 页面断言以兼容拆分后的静态资源。
- **真机实测与验收**：运行中 `freetv-linux` VM 重启 `freetv-web` 后 `/static/*` 全部 200；`./scripts/linux-vm-acceptance.sh` 全绿退出码 0；`agent-browser` 实测页面无 JS page error，真实点击遥控器（`/api/remote` 200）、音量翘板（`/api/volume` 200）、三套布局切换与手柄按键（`/api/gaming/input` 200），截图见 `.freetv-evidence/g9n9n-remote.png`、`gamepad-xbox.png`、`gamepad-switch.png`、`gamepad-playstation.png`。
- **文档**：更新 `docs/runbooks/linux-vm-tv.md` 的遥控器、三套手柄布局、键盘映射与物理手柄说明。

## 决策（决定 + 理由 + 否决方案）

- 决定：遥控器采用 G9N9N 白色鹅卵石实体造型 + 右侧外凸音量翘板，而非通用暗色按钮网格。
  - 理由：Google TV Chromecast 遥控器最具辨识度的特征就是环形 D-Pad、语音高亮键与侧边音量翘板；暗色控制台背景上白色机身对比清晰。
  - 否决：沿用暗色扁平按钮列表（与客厅主机美学割裂、缺乏实体按压感与可发现性）。
- 决定：三套手柄共享同一逻辑动作协议（`a/b/x/y/l/r/l2/r2/...`），布局只改变物理位置、标签、配色与 Gamepad API 面键映射表（`PHYSICAL_FACE_MAP`）。
  - 理由：RetroArch 只关心逻辑按键；Switch 面键物理位置与 Xbox 互换，集中映射表可避免错发，测试也直接校验该表。
  - 否决：为每套布局分别硬编码到 RetroArch 键位（重复逻辑且难以保证一致）。
- 决定：虚拟摇杆用 Pointer Events 做连续方向映射（死区 0.35，主导轴输入并定时连发），而非仅做视觉摇杆。
  - 理由：无实体手柄时也能完成方向移动；松手/取消时视觉与输入一起回中。
- 决定：`/static/*` 只接受单层白名单文件名，拒绝任何含 `/`、`\`、`..` 或隐藏文件名的请求。
  - 理由：满足静态资源拆分同时避免路径穿越；无需引入框架或构建步骤。
- 决定：继续使用原生 JS/CSS 模块与同一 HTTP 服务提供静态文件，不引入前端构建链。
  - 理由：VM 离线可复现、零新增依赖、测试可直接读取静态文件断言关键控制器标识。
  - 否决：引入打包器/前端框架（增加依赖与部署复杂度，收益不足）。

## 证据与 commit

- 分支：`BGster/linux-controllers-ux`（基线 `develop` `c6d275f`）
- 实现 commit：`b129164`（`feat(web): redesign G9N9N remote and add Xbox/Switch/PS gamepad UX`）
- 宿主机单测：`python3 -m unittest discover -s tests` → **174 tests OK**（含新增 `tests/test_controllers_ux.py` 9 tests）。
- 静态检查：`python3 -m py_compile freetv/web.py freetv/gaming.py tests/test_controllers_ux.py` 通过；`node --check` 三个 JS 模块通过；`git diff --check` 通过。
- Lima VM（`freetv-linux`）实测：
  - `./scripts/linux-vm-start.sh` 启动后 `freetv-kodi/freetv-vnc/freetv-web` 全部 active，`http://127.0.0.1:8090/static/console.css` 返回 200，页面包含 G9N9N 结构；
  - `./scripts/linux-vm-acceptance.sh` 退出码 0（`guest_doctor_ok=true`、`agent_active_backend=rules`、Kodi 与宿主机 Web 播放验收通过）；
  - 浏览器实测（`agent-browser`，1440×1100）：遥控方向/确认触发 `/api/remote` 200，音量翘板触发 `/api/volume` 200（读数同步更新），启动 `freetv-homebrew` 后三套布局切换与面键/肩键/Home 触发 `/api/gaming/input` 200，`window.__errs=[]` 且 `agent-browser errors` 为空；截图保存于 `.freetv-evidence/`。
- 视觉自检：G9N9N 白色鹅卵石、环形 D-Pad、蓝色小飞语音键、右侧凸起音量翘板与读数完整可见；Xbox 非对称摇杆与彩色 A/B/X/Y、Switch 交换后的面键位置与 L/R/ZL/ZR、PlayStation 对称下置摇杆与几何符号均无遮挡错位，左侧 16:9 实时画面始终为主体。

## 遗留

- 实体 Xbox/Switch/PS 手柄需在 VM 内做 udev/SDL joystick 直通验证；当前仅验证了浏览器 Gamepad API 检测逻辑与无实体手柄静默分支。
- 音量翘板默认初值来自前端 30%，未与 Kodi 实际启动音量做首次同步（首次调节后与后端一致）。
