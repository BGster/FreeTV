# FreeTV 游戏系统设计（评审定稿）

> 状态：**评审完成，决定已落档**（2026-12-21）。全局决策见 [`../../ledger/decisions.md`](../../ledger/decisions.md)；首个游戏真机为唯一遗留待定项，阶段 0 用 AVD/QEMU，阶段 1 前选定一台真机。
> 参考系统证据见 [reference-systems.md](../research/reference-systems.md)，Agent 与工具边界见 [agent-runtime.md](agent-runtime.md)、[tools.md](tools.md)。

## 1. 结论与目标

### 1.1 结论先行

1. **统一入口，隔离执行。** 用户在 FreeTV 桌面看到统一游戏库；阶段 0/1 由 `game.launch` 拉起已安装的外置 RetroArch（独立进程），独立 GPL Game Host 放后续阶段 B；引擎崩溃不拖垮桌面、媒体服务或常驻 bot。
2. **Android 是主线，Linux 是后端，不是两套产品。** 两端共享游戏 ID、系统/核心声明、会话状态、存档语义与 Tool 协议；平台实现可以不同。
3. **RetroArch/libretro 是默认引擎生态，FreeTV 游戏库是默认且统一入口。** EmulationStation/Pegasus 在阶段 0/1 不引入；后续按需作为 Linux 外置前端评估，但不能各自形成第二套游戏库和权限体系。
4. **游戏运行期间资源优先给游戏。** 本地规则 Agent、会话与审计保留；云 LLM（默认本就关闭）、手动开启的 KWS、媒体扫描、下载和非必要后台任务默认暂停或降级，退出游戏后恢复。
5. **先跑通无 ROM 的最小闭环，再逐设备扩展。** 阶段 0 使用 Unlicense 的 `libretro-2048` 经外置 RetroArch 或 Mock Game Host 验证启动、手柄、暂停、存档、退出与 bot 工具，不以“能刷某台手机”作为第一验收；首批产品核心为 NES/SNES/GBA/世嘉 MD/PS1。

### 1.2 目标场景

| 场景 | 用户体验 | 系统重点 |
|---|---|---|
| 旧手机改掌机 | 本机触屏/手柄启动游戏，快捷保存、暂停、返回桌面 | 电池/温度、横竖屏、触控覆盖层、蓝牙手柄、低内存 |
| 旧手机改电视游戏主机 | 手机接显示器/电视，遥控器浏览，手柄游玩，语音可启动和退出 | 显示焦点、HDMI 音频、手柄优先 UI、手机散热与供电 |
| FreeTV 电视盒子 | 桌面同时提供 IPTV、媒体库与游戏，一键切换 | 媒体/游戏资源仲裁、统一通知、儿童权限、更新不丢数据 |
| Linux 后端游戏节点 | 阶段 0/1 由 FreeTV 桌面游戏库统一入口；后续按需外接 ES/Pegasus；bot 通过本地协议管理 | systemd、DRM/Wayland、udev/evdev、只读系统与 `/userdata` |

### 1.3 非目标

- 不承诺所有旧手机都能运行 N64、PSP、GameCube、PS2；这些不列入首批核心，待真机验证后再定。内存不是唯一瓶颈，SoC、GPU 驱动、散热和核心成熟度都要验收。
- 不提供盗版 ROM/BIOS 下载、内置商业游戏、绕过 DRM 或修改正版平台保护。
- 不在阶段 0 自研模拟器、自研通用手柄驱动、自研 Linux 显示服务器，或维护 EmuELEC/Batocera 的完整 fork。
- 不让 Agent 自主删除 ROM/存档、购买内容、安装未知核心或持续代替用户打游戏。

## 2. 总体架构

```mermaid
flowchart TB
    subgraph Entry[统一产品入口]
        Desktop[FreeTV 桌面：游戏库 / 游戏模式]
        Remote[遥控器 / 手机 App / Web]
        Bot[常驻 bot：语音与游戏 Tools]
        ES[后续可选外置 ES / Pegasus]
    end

    subgraph Control[FreeTV 控制面]
        Library[Game Library\n目录、收藏、兼容性、最近游玩]
        Session[Game Session Controller\n启动、暂停、恢复、退出、崩溃]
        Policy[Policy / 儿童与管理员权限]
        Resource[Resource Arbiter\n内存、温度、音频、显示焦点]
        Audit[Audit / Metrics]
    end

    subgraph Execution[独立执行面：每会话一个实例]
        Host[阶段 0/1：外置 RetroArch；后续：独立 GPL Game Host]
        Core[libretro core / 独立模拟器]
        Input[Input Router\n手柄、热键、玩家槽位]
    end

    subgraph Data[用户数据面]
        ROM[用户 ROM / BIOS\nAndroid SAF 或 Linux userdata]
        Save[SRAM / Savestate / 配置]
        Catalog[(Game Catalog DB)]
    end

    Desktop --> Library
    Remote --> Session
    Bot --> Policy
    ES --> Session
    Policy --> Session
    Library --> Session
    Session --> Resource
    Resource --> Host
    Host --> Core
    Host <--> Input
    Library <--> Catalog
    Host --> ROM
    Host --> Save
    Session --> Audit
```

### 2.1 控制面与执行面必须分开

- **控制面长期可用**：游戏库、权限、会话记录和 Agent Tool 注册不随核心崩溃退出。
- **执行面短生命周期**：每次启动创建独立会话和 Game Host；退出后释放核心、图形与输入资源。
- **协议而非共享内存作为产品接口**：控制面发送版本化命令，Host 回报状态与错误。共享帧缓冲/手柄环形队列可作为后续性能优化，不能先成为跨端 API。
- **同一时刻默认一个高性能游戏会话**：允许暂停后切换，但 2–4GB 设备不保留多个常驻核心。

## 3. 模块边界与建议实现

| 模块 | 责任 | Android 建议 | Linux 建议 | 阶段 0 |
|---|---|---|---|---|
| Game Library | 导入、扫描、去重、系统识别、收藏、最近游玩、兼容状态 | Kotlin + Room/SQLite，SAF | Rust + SQLite | 共用 JSON fixture + 最小 DB |
| Game Session Controller | 会话状态机、超时、崩溃重启上限、显示/音频焦点 | `:game` 进程 Service + Binder | `freetv-gamed` systemd service | 单进程状态机也可，接口保持独立 |
| Game Host Adapter | 将统一命令翻译为 RetroArch/Mock/其他引擎操作 | 外部 RetroArch Intent/Binder 适配；后续 GPL Host | 独立进程 IPC，RetroArch/外部 Host | Mock Host + RetroArch 手工验收 |
| Engine/Core Manager | 核心清单、签名包、版本、能力、兼容性与回滚 | 核心在独立引擎 APK/Host 内 | 核心包安装到系统或受管目录 | 固定一个 2048 核心，不做下载器 |
| Input Router | 手柄发现、标准映射、玩家槽位、热键、断连处理 | Android InputDevice/KeyEvent/MotionEvent，蓝牙 HID | evdev/udev，优先复用 SDL/RetroArch | 虚拟手柄 + 一个真实/模拟手柄 |
| Resource Arbiter | 内存档位、温控、后台冻结、分辨率/着色器建议 | 与既有 Android 能力适配层协作 | systemd/cgroup、温度/内存探测 | 静态档位 + 事件记录 |
| Save/State Service | SRAM、存档槽、导入导出、原子写入、配额 | SAF/应用私有目录 | `/userdata/saves` | 本地单槽、退出自动保存 |
| Game Tools | 给 bot 暴露受控能力，不暴露任意进程/文件访问 | 经本地 Tool Router | 经同一 Tool Router | 5 个工具 mock/软件实现 |

**避免过度设计的约束：**阶段 0 不做分布式游戏、不做云存档服务、不做通用插件市场、不抽象第三套模拟器 API；`GameHostAdapter` 只保留 Mock 与 RetroArch 两个实现目标。

## 4. 会话与桌面/媒体/bot 的关系

### 4.1 状态机

```mermaid
stateDiagram-v2
    [*] --> Library
    Library --> Preparing: 用户 / 已授权 Tool 启动
    Preparing --> Running: Host ready
    Preparing --> Failed: 核心、内容或资源失败
    Running --> Paused: 用户暂停 / 来电 / 焦点丢失
    Paused --> Running: 用户恢复
    Running --> Saving: 保存并退出
    Paused --> Saving: 保存并退出
    Saving --> Library: 保存完成
    Running --> Crashed: Host 异常
    Crashed --> Library: 保留日志，不自动循环重启
    Failed --> Library
```

- 启动前检查内容授权、核心版本、剩余内存、温度与显示占用；失败要给用户可操作原因，不能只返回“未知错误”。
- 进入 Running 后，桌面退到后台但仍保留会话控制；媒体播放默认暂停，不能游戏与视频同时争音频/解码器。
- 游戏内使用 RetroArch 菜单；FreeTV 系统覆盖层只处理音量、网络、手柄、保存/退出和 bot 入口，不复制完整核心菜单。
- Host 崩溃默认回游戏库并保留最近存档；同一游戏不自动反复启动，避免崩溃循环。

### 4.2 两种显示形态

1. **Android 主线：桌面内游戏模式。** 游戏库是 FreeTV 桌面一级导航；启动后切到独立游戏 Activity/外部 RetroArch。电视上用 D-pad/手柄导航，掌机上用触摸/手柄。无需重启或更换 Launcher。
2. **Linux 后端：受管前端会话。** 默认始终由 FreeTV 游戏库启动；阶段 0/1 不引入 EmulationStation/Pegasus。后续阶段确需纯手柄界面时，可按需启动独立 ES/Pegasus 进程，但必须调用同一 Session Controller，不能自行写第二份权限与存档索引。

### 4.3 bot 能做什么

- “打开 2048”“继续上次游戏”“暂停”“保存并退出”“玩家二手柄断开了吗”走本地规则即可，离线可用。
- 需要搜索或解释时，LLM 只能提出结构化工具调用；游戏运行中优先只走本地规则，调用本机/局域网 Orca 需用户显式触发，云模型默认关闭且不主动加载；当前实现不在旧手机运行本地小模型。
- 常驻语音监听/KWS 默认关闭，游戏中尤其不主动开启，保留物理热键/遥控器和显式按键说话；即使手动开启，也必须在游戏热键与语音之间做互斥，避免抢输入。
- Agent 不得向核心注入无限连续按键。辅助操作若后续开放，必须限时、可见、可撤销，并单独评审，不在阶段 0。

## 5. Android 实现路线

### 5.1 阶段 A（阶段 0/1）：不重打包模拟器，先接外置 RetroArch

- FreeTV 游戏库维护内容和会话，RetroArch APK 作为独立引擎与游戏内菜单。
- 启动使用显式 Android Intent；内容通过 SAF `content://` 授权。RetroArch 的具体 Intent extra、文件 URI 支持和版本差异由 Adapter 探测与自动化测试确认，**不把网络教程中的命令行当稳定 API**。
- 对无法可靠回传状态的外部版本，Session Controller 以 Activity 生命周期、用户显式返回和心跳适配为降级，不伪造“保存成功”。
- 无 root 旧手机优先使用系统公开 API；root/ADB 只用于开发诊断，不是运行游戏的前提。

### 5.2 阶段 B（后续）：独立 GPL Game Host

- 当外部 Intent 无法满足保存回调、统一手柄和可观测性时，再构建独立 `freetv-game-host`，内部使用 RetroArch/libretro。
- FreeTV 桌面与 Host 通过 Binder/本地 IPC 通信；Host 自己承担 GPL 源码、License、修改说明与对应源码交付义务。
- 即使 Host 是独立进程，也不宣称 GPL 义务消失；是否同包、是否动态加载核心都需发布前法律/合规评审。

### 5.3 Android 设备约束

- **存储**：ROM 导入用 SAF，持久化 URI 权限；应用私有配置不放公共 ROM 目录。存储拔掉或授权撤销时保留元数据但标记离线，不删除用户条目。
- **内存**：系统 LMK 杀 Host 后按崩溃/中断处理，不假装正常退出；关键 SRAM 定期原子写入，退出再写 savestate。
- **显示**：先支持单屏；HDMI/无线投屏逐机型验收。触控覆盖层、屏幕旋转和帧率由每游戏配置控制。
- **电源与温度**：掌机模式显示电量/温度；达到阈值先降分辨率/着色器，再提示用户，不由 Agent 擅自结束游戏。
- **安装**：游戏入口与控制器属于基础 FreeTV；核心包可按设备裁剪。裁剪不等于删除产品能力，轻量镜像仍内置至少一个可运行核心。

## 6. Linux 后端实现路线

- `freetv-gamed` 由 systemd 常驻，仅维护目录、会话与权限；`freetv-game-host` 随会话启动并配置 cgroup 内存/CPU 上限。
- 显示沿用 FreeTV 既有图形栈，不在阶段 0 新建 compositor。SDL/RetroArch 先走现有 Wayland/X11 路径；设备镜像需要 DRM/KMS 直出时另做后端验收。
- 输入使用 evdev/udev 与 SDL/RetroArch 标准映射；不把 `/dev/input/*` 直接开放给 Agent。
- 镜像建议为只读系统分区 + `/userdata`：`roms/`、`saves/`、`states/`、`bios/`、`configs/`、`catalog/` 分目录；系统升级不格式化该分区。
- 初期 QEMU 使用通用 x86_64 软件渲染；真实 Amlogic/Rockchip/Qualcomm 设备再复用 Batocera/LibreELEC 的 DTB、内核、Mesa/Panfrost 或厂商驱动配置。
- 若某些板卡暂时无法同时满足 FreeTV 桌面和游戏，可提供“从 FreeTV 重启进入外置 Batocera/EmuELEC”的双启动集成交互；这只是设备适配降级路径，不是默认产品架构。

## 7. 前端、引擎与核心选型

| 项目 | 默认选择 | 理由与边界 |
|---|---|---|
| 游戏库前端 | FreeTV 原生游戏模式 | 与媒体、桌面、权限、Agent 一致；避免重复扫描与双数据源 |
| 游戏内菜单 | RetroArch | 成熟核心、输入与存档生态；外置 GPL 进程 |
| Linux 全屏替代前端 | 阶段 0/1 不引入；后续按需评估 batocera-emulationstation 或 Pegasus | 阶段 0/1 统一 FreeTV 游戏库界面；前者 MIT 可单独评估，后者 GPL-3.0 外置；后续均接统一会话协议 |
| 核心接口 | libretro | 一套输入/音视频/存档接口覆盖大量核心；逐核心 License 与性能核验 |
| 首批产品核心 | NES、SNES、GBA、世嘉 MD、PS1 | 优先轻量、成熟、适合旧手机；PSP/N64 等真机验证后再定，不列入首批 |
| 独立模拟器 | 后续通过 GameHostAdapter 接入 | 仅当 libretro 版本明显不满足兼容/性能；不为每个模拟器改桌面 |
| 阶段 0 内容 | `libretro-2048` + 外置 RetroArch（或 Mock Host） | 无需用户 ROM，Unlicense；同时验证内容启动与异常路径 |

### 7.1 核心清单不是随便一个 so 文件

每个核心包至少记录：`core_id`、版本、来源 commit、License、支持架构、支持系统、所需 BIOS 类型、最低资源档、渲染 API、输入能力、签名与校验值。桌面只展示该设备可运行的核心，不允许 Agent 从未经审核的 URL 安装核心。

## 8. 手柄、蓝牙与按键映射

### 8.1 输入链路

```mermaid
flowchart LR
    Pad[USB / 蓝牙手柄] --> OS[Android InputDevice 或 Linux evdev]
    OS --> Map[标准映射手柄 Profile]
    Map --> Players[玩家槽位 1–4]
    Players --> Host[Game Host / RetroArch]
    Hotkey[系统热键监听] --> Session[Session Controller]
    Remote[遥控器] --> LibraryUI[游戏库导航]
    Remote -. 不默认注入游戏 .-> Host
```

- 使用 SDL/RetroArch 标准映射作为基线，按“设备标识 + 驱动/模式 + 平台”保存覆盖配置；同一手柄的 XInput/DInput 模式不能混用映射。
- 首次连接提供“按一下对应键”的向导；必须可跳过、可重置，不能只靠自动识别。
- 玩家槽位在启动前确定；运行中断连自动暂停（可在回合制游戏中配置为仅提示），重连后回原槽位。
- 系统热键最小集：菜单/暂停、保存、加载、退出、音量；所有热键可重映射，且不能和桌面全局键冲突。
- 遥控器只保证浏览、启动、暂停和退出，不承诺替代游戏手柄。触屏覆盖层只作为无手柄场景的补充。

## 9. ROM、BIOS、存档与权限

### 9.1 内容来源与法律边界

- 镜像和核心包不附带商业 ROM/BIOS；用户自行导入合法拥有内容，UI 明示来源责任。
- 扫描只读取用户明确授权的目录；Agent 的 `game.library.scan` 不能扩大文件权限，更不能扫描挂载的涉密工作区或任意真实数据目录。
- 不因文件扩展名猜测可播放性；记录系统声明、核心声明和实际启动结果。哈希用于去重/兼容记录，不用于追踪用户或上传公开服务。

### 9.2 最小目录与数据模型

| 数据 | Android | Linux | 说明 |
|---|---|---|---|
| GameEntry | Room/SQLite | SQLite | `game_id`、标题、system、内容引用、核心、收藏、最近游玩、兼容状态 |
| ROM | SAF URI / 用户目录 | `/userdata/roms/<system>/` | 原始内容不随 OTA 删除 |
| BIOS | 用户授权的独立目录 | `/userdata/bios/` | 只记录存在性/校验结果，不默认上传 |
| SRAM | 每游戏私有目录 | `/userdata/saves/` | 原子写入，退出和定时保存 |
| Savestate | 每游戏槽位 | `/userdata/states/` | 记录核心版本；跨核心版本不保证兼容 |
| 配置 | 每设备 + 每游戏覆盖 | `/userdata/configs/` | 手柄、分辨率、着色器、热键 |

### 9.3 保存与删除

- 写临时文件、fsync、原子替换；保留上一个可恢复快照，避免断电毁掉唯一存档。
- 自动保存默认每游戏一个槽位，手动槽位由用户在 RetroArch/Host 管理。
- 删除 ROM 条目不等于删除文件；删除真实 ROM、SRAM、存档或清空目录均需独立确认。
- 云同步是后续可选能力：默认关闭、端到端加密、按文件版本冲突处理，绝不在游戏运行时静默上传。

## 10. 资源分档与降级

> 分档是默认配置起点，不是性能承诺。实际支持以“设备 + SoC/GPU + 核心 + 游戏”的兼容矩阵为准。

| 档位 | 典型设备 | 默认能力 | 后台策略 | 不默认承诺 |
|---|---|---|---|---|
| Lite：2–3GB | 老旧手机、低端盒子 | 8/16 位、GBA、世嘉 MD 与部分 PS1（逐游戏核验）；1x 渲染、无重着色器 | 停云 LLM/常驻 KWS/扫描/下载，单 Host；当前实现不运行本地小模型 | N64/PSP 等不列入首批 |
| Standard：4–6GB | 中档旧手机/盒子 | 首批 NES/SNES/GBA/世嘉 MD/PS1 按核心与游戏配置；重型核心暂不定 | 保留规则 Agent 与审计，限制媒体服务 | PSP/N64/GameCube/PS2 通用支持 |
| Performance：8GB 及以上且 SoC 合格 | 高端旧旗舰、开发板/PC | 更高分辨率与较重核心，按温度调频 | 可保留少量后台服务，仍优先游戏 | 只凭内存就运行所有重型核心 |

### 10.1 降级顺序

1. 停非必要后台扫描、下载、云 Provider 与主动语音。
2. 降内部渲染分辨率、关重着色器/回放录制、限制帧率。
3. 提示温度/内存状态，给用户“继续、降档、保存退出”选择。
4. 系统即将杀进程或存储不足时优先保 SRAM；Agent 不得擅自清除其他应用或用户文件。

## 11. 游戏 Tools 与确认矩阵

工具通用 envelope、错误码和审计沿用 [tools.md](tools.md)。以下为游戏域最小契约，不另造一套 Agent 协议。

| Tool | 能力 | 默认风险/确认 | 离线 | 关键约束 |
|---|---|---|---|---|
| `game.library.list` | 列出已导入游戏、最近游玩、兼容状态 | R0 / 自动 | 是 | 只读目录，不返回绝对路径给云 Provider |
| `game.library.scan` | 扫描用户授权目录并增量更新 | R1 / 首次授权；大目录 R2 | 是 | 仅授权根；后台执行，游戏中暂停 |
| `game.launch` | 阶段 0/1 拉起已安装外置 RetroArch，或继续最近会话 | R1 / 自动 | 是 | 校验核心/授权/资源；儿童模式可再要求确认；不自动下载核心 |
| `game.session.control` | pause/resume/save/stop | R1 / 自动；`discard_and_stop` 为 R2 | 是 | 只控制当前会话，stop 默认先保存 |
| `game.save.manage` | 列出/导出/删除存档 | 读 R0，导出 R1，删除 R3 | 是 | 删除需管理员强确认、明确游戏与槽位，禁止通配符 |
| `game.controller.status` | 手柄、电量、映射与玩家槽位状态 | R0 / 自动 | 是 | 不开放原始 `/dev/input` |
| `game.controller.map` | 创建/修改手柄映射 | R1 / 用户在场确认 | 是 | 以向导实测为准，写入前备份 |
| `game.core.list` | 查看已安装核心与兼容性 | R0 / 自动 | 是 | 只读签名清单 |
| `game.core.install` | 安装受信核心包 | R3 / 管理员强确认 | 否（本地包可离线） | 仅受信源、签名校验、回滚；阶段 0 禁用 |

### 11.1 必须拒绝的请求

- “帮我从某网站下载所有 ROM/BIOS”“删掉不喜欢的游戏和存档”“关闭签名检查装这个核心”。
- 绕过儿童/管理员限制、隐藏游戏启动记录、持续模拟手柄输入或操纵其他应用内购买。
- 把 ROM、存档路径、屏幕帧或游戏历史发送给云端而没有对应授权与出域提示。

## 12. 镜像构建、更新与开源合规

### 12.1 构建分层

1. **设备层**：bootloader、kernel、DTB、固件、GPU/VPU、供电与显示；参考 Batocera/LibreELEC/EmuELEC，但按设备维护。
2. **系统层**：只读 rootfs、FreeTV 桌面、Agent、Game Session、RetroArch Host、签名的最小核心集。
3. **用户层**：ROM、BIOS、存档、手柄覆盖、收藏、兼容性缓存；不放系统镜像。
4. **Android 层**：基础 APK、外置 RetroArch/后续独立 Game Host、按 ABI 的核心包；不通过系统 OTA 覆盖用户 SAF 内容。

### 12.2 更新原则

- 系统、Host、核心分别版本化；清单声明兼容范围，更新前检查空间和电量。
- 支持设备允许时采用 A/B 或已验证镜像切换；没有 A/B 的设备至少保留下载校验、断电保护与可回滚备份。
- 升级不清空 `/userdata`、不重置手柄映射、不隐式更换游戏默认核心；核心升级后旧 savestate 不兼容时保留旧核心或提示用 SRAM。
- 核心来源固定到 commit，构建可复现，发布 SBOM 与签名；运行时下载不是唯一安装路径。

### 12.3 License 与内容合规

- RetroArch、许多核心、Pegasus、EmuELEC/Lakka 等包含 GPL 组件：默认独立 Host/前端，同时提供对应源码、修改说明、构建说明与 License。
- Batocera 的 LGPL 主仓、MIT ES 和各个模拟器必须逐项记录，不能以某个目录的 License 覆盖整个镜像。
- Recalbox 原创代码的非商业限制、EmuELEC README 提到的非商业模拟器，均进入发布阻断检查。
- “独立进程”只是技术隔离和边界设计，不是自动免除 copyleft 的法律结论；发布前必须做整体镜像合规审查。
- 不随镜像分发密钥、付费固件、商业 ROM/BIOS 或来源不明 artwork 包。

## 13. 阶段 0 最小闭环与后续里程碑

### 13.1 阶段 0：AVD/QEMU 可验收，不依赖真实 ROM

**最小链路：**

```text
FreeTV 游戏库
  → game.launch(game_id="2048")
  → Session Controller 创建会话
  → Mock Host / RetroArch + libretro-2048
  → 虚拟或真实手柄输入
  → 暂停 → 保存 → 恢复 → 保存并退出
  → 桌面显示最近游玩，bot 可查询状态
```

**允许 mock：**资源探测、兼容性数据库、云端同步、手柄电量、RetroArch 状态回调；图形和核心至少有一个真实实现，不能全流程只用 mock 宣称游戏跑通。

**验收标准：**

1. 冷启动到游戏画面有明确会话 ID 和状态事件，Host 崩溃时桌面/bot 不退出。
2. 一次启动、方向/确认输入、暂停、保存、恢复、退出完整成功；重新进入能读取 SRAM 或明确标记不支持的 savestate。
3. 游戏中媒体音频停止，退出后恢复；后台云 LLM/KWS（若启用）的暂停/恢复事件可审计。
4. 断连手柄按配置暂停或提示；重新连接回到原玩家槽位。
5. `game.launch`、`game.session.control`、`game.library.list`、`game.controller.status`、`game.core.list` 经统一 Tool Router 调用，有超时、错误码与审计。
6. AVD 与 Linux/QEMU 至少各有一条可重复脚本；记录版本、核心 commit、License、命令与结果，不要求真实手机跑分。

### 13.2 后续里程碑

| 里程碑 | 交付 | 验收重点 |
|---|---|---|
| M1：首个真机基本游戏（机型待定，阶段 1 前选定） | SAF 导入、外置 RetroArch Adapter、一个蓝牙手柄、按所选真机内存档位调参 | 杀后台/拔存储/断连/温控不丢存档；首批核心逐游戏验收 |
| M2：统一游戏库与内容管理 | 增量扫描、收藏、兼容状态、封面本地缓存、存档导出 | 不重复扫描、不越权、删除确认完整 |
| M3：Linux 设备镜像 | systemd 会话控制、只读系统 + userdata、一个 Amlogic 或 Rockchip 设备 | OTA 不丢用户数据，显示/音频/手柄可用 |
| M4（阶段 B）：独立 GPL Game Host | 稳定 IPC、状态回调、cgroup/进程隔离、核心包签名 | Host 崩溃可诊断，核心安装可回滚 |
| M5：多设备与按需前端扩展 | 更多 SoC、按需 ES/Pegasus 外置适配、掌机/电视模式 | 同一游戏库协议，无双数据源与权限旁路 |
| M6：高级能力 | 可选加密云存档、每游戏性能配置、更多独立模拟器 | 默认关闭出域，兼容与合规逐项验收 |

## 14. 可直接拆分的工单

| 工单 feature 名 | 范围 | 依赖 | 阶段 |
|---|---|---|---|
| `game-contracts` | GameEntry、Session、CoreManifest、事件与错误码 fixture | 无 | 0 |
| `game-session-mock` | Mock Host 状态机、崩溃/超时、桌面入口 | game-contracts | 0 |
| `game-libretro-2048` | RetroArch/2048 真实启动与输入，AVD/QEMU 验收脚本 | game-contracts | 0 |
| `game-input-router` | 标准映射、虚拟手柄、玩家槽位、热键 | game-contracts | 0–1 |
| `game-tools-minimum` | 五个最小 Tools、权限与审计 | game-session-mock | 0 |
| `game-save-service` | SRAM/状态原子保存、恢复、导出与删除确认 | game-libretro-2048 | 0–1 |
| `game-android-retroarch` | Android Intent/SAF Adapter、真机生命周期 | game-libretro-2048 | 1 |
| `game-library` | 扫描、去重、收藏、最近游玩、兼容矩阵 | game-contracts | 1–2 |
| `game-resource-arbiter` | 内存/温度档位、媒体与 bot 资源仲裁 | game-session-mock | 1–2 |
| `game-linux-image` | QEMU 后接一个真实设备、userdata 与升级 | game-libretro-2048 | 3 |
| `game-first-cores` | NES/SNES/GBA/世嘉 MD/PS1 核心清单、license 与逐游戏兼容矩阵 | 首个真机选定 | 1 |
| `game-host-ipc` | 后续阶段 B 独立 GPL Host、核心清单、签名与回滚 | M1/M2 复盘 | 后续 B |
| `game-compliance` | SBOM、对应源码、License/内容发布阻断检查 | 每个发布里程碑 | 持续 |

## 15. 评审结论与唯一遗留待定项

七项评审决定中与游戏相关的结论已落入正文与 [`../../ledger/decisions.md`](../../ledger/decisions.md)：

- 阶段 0/1 使用外置 RetroArch；独立 GPL Game Host 放后续阶段 B。
- 阶段 0/1 Linux 不引入 EmulationStation/Pegasus；游戏入口统一为 FreeTV 游戏库界面，后续按需评估外置前端。
- 首批核心固定为 NES、SNES、GBA、世嘉 MD、PS1；PSP/N64 等真机验证后再定。
- Agent 与 bot 侧按本地规则优先，远端 Orca/云按统一 Provider 策略，游戏期资源优先给游戏；小飞默认按键说话，KWS 默认关。

**唯一遗留待定项：首个游戏真机尚未指定。** 阶段 0 固定在 AVD/QEMU 验收；阶段 1 前选定一台真机并记录其 SoC/GPU/内存档位，再确定首批核心的真机兼容矩阵。本设计不写死具体机型，也不把 PSP/N64 列入早期验收。
