# Slay the Spire 2 → HarmonyOS PC 移植工具链

把 Godot 4.5.1 + C#/NativeAOT 的**《杀戮尖塔 2》(Slay the Spire 2)** 跑在
**HarmonyOS PC（OpenHarmony arm64，如 HUAWEI MateBook Pro S）** 上。

> **本仓库只有移植层**：引擎补丁、宿主 ArkTS/C++ 层、AOT 织入补丁、打包/签名/装机脚本、文档与踩坑记录。
> **不含任何游戏本体文件**（`SlayTheSpire2.pck`、程序集、贴图、音频、字体、图标资源）。
> 构建时请使用你**自己购买并安装**的游戏作为输入；产物也仅供个人在自有设备上运行。

功能已经过真机验证（MateBook Pro S / Maleoon 935 / HarmonyOS 5）：

| 功能 | 状态 | 说明 |
|---|---|---|
| 启动进入主菜单 | ✅ | 引擎 + `sts2.so` + PCK 链路 |
| 完整一局（地图→战斗→奖励→商店） | ✅ | 含存档读写 |
| 音频（音乐/音效/参数） | ✅ | FMOD **官方 OpenHarmony 构建** + 自建 Godot 绑定 |
| Spine 骨骼动画 | ✅ | 用 spine-runtimes 4.2 源码为 OHOS 重建 GDExtension |
| 触屏输入 | ✅ | 引擎把 touch 当鼠标 |
| 触控板 / 鼠标输入 | ✅ | 宿主层去重 + 掩码修正（见下文） |
| 渲染倍率 / 特效密度 | ✅ | 游戏内「设置 → 图形」新增两项滑条 |
| 开发者控制台 | ✅ | 默认开启，游戏内按 `` ` `` 呼出（见下） |
| 包体积 | 2.0 GiB | 分析见 docs/PACKAGE-SIZE.md（narrow: 字体 -233 MiB） |
| 性能 | 可玩 | 60 fps 稳态；首次出现的界面/动画有 GPU 管线编译卡顿，已启用管线缓存持久化 |

---

## 1. 为什么需要这一层

官方的 Windows 包由四块组成，每一块在 OpenHarmony 上都不成立：

```
SlayTheSpire2.exe           Godot 4.5.1 引擎（Windows x86_64）
data_sts2_windows_x86_64/   游戏程序集（.NET 9，导出为 NativeAOT 单文件）
SlayTheSpire2.pck           全部游戏资源（约 2.0–2.2 GB）
*.dll                       GDExtension：FMOD / Spine / Sentry
```

于是移植层做了这些事（每一件都在 `docs/` 里留了原因和失败记录）：

1. **移植引擎**（`scripts/patch_engine.py`，A–F 补丁）：`platform/openharmony`
   用 OHOS clang 编译，`libgodot.so` 用 `dlopen` 装载 NativeAOT 产物。
2. **加载 NativeAOT 产物**（`scripts/keep_modules_section.py`,
   `scripts/native/syscall_shim.cpp`）：保留 `SHF_GNU_RETAIN` 的 `__modules`
   段；GC 的 256 GB 地址预留被沙箱拒绝，改用 `DOTNET_GCHeapHardLimit`；
   `get_mempolicy`/`mbind` 被 seccomp trap，shim 成 `ENOSYS`。
3. **织入程序集补丁**（`patches/STS2Ohos/` + `tools/StS2Patcher`）：
   `ModelDb` 两阶段构造、平台检测、SmartFormat 复数规则、存档路径等。
4. **重建 GDExtension**：
   - Spine 4.2（`scripts/build_spine.py`，源码 + godot-cpp 4.5）
   - FMOD 2.03.06 绑定（`scripts/build_fmod.py` + 官方 OHOS 库）
   - Sentry 从 `.godot/extension_list.cfg` 移除
5. **宿主层**（`host/overrides/` + `scripts/patch_host.py`）：崩溃取证
   （`crash.txt` + stdout/stderr 重定向到沙箱）、`libohaudio` 预加载、
   ArkTS 输入去重/掩码修正。
6. **资源与配置注入**（`tools/patch_pck.py`）：改写 `project.binary`（ECFG）
   注入 `display/window/stretch/render_scale` 与管线缓存设置，追加 autoload，
   给三个 `.gdextension` 补 `openharmony.*.arm64` 条目。

## 2. 目录

```
scripts/
  _env.py                 hsts.env / 环境变量解析（SDK、JDK、游戏目录）
  build_engine.py         编译 Godot 4.5.1 的 OpenHarmony 引擎
  patch_engine.py         引擎源码补丁（平台、render_scale、鼠标事件）
  build_spine.py          Spine 4.2 GDExtension（OHOS arm64）
  build_fmod.py           godot-fmod 6.1.0 绑定（OHOS arm64）
  fmod-ohos/fetch_fmod.py 用 FMOD 账号拉官方 OpenHarmony 包
  weave-and-aot.sh        程序集织入 + 换入 Steam 替代程序集 + NativeAOT → sts2.so
  build_shim.py           生成并编译 Steamworks.NET 替代程序集
  net_panel/              应用内「联机」面板的 ArkTS 片段 + 注入器
  keep_modules_section.py 保留 NativeAOT 的 registry 段
  native/syscall_shim.cpp seccomp 下 get_mempolicy 等 syscall 兼容
  patch_host.py           宿主层补丁（崩溃取证、输入、CMAKE）
  apply_identity.py       Bundle 名 / 版本 / 标签 / 图标
  stage_payload.py        组装 HAP 载荷（sts2.so、PCK、GDExtension 库）
  build_hap.py            hvigor assembleHap
  sign_hap.py             标准 hap-sign-tool 签名
  sign_hap_hokit.py       华为 HoKit 根签名（真机必需，见 docs/SIGNING.md）
  run_device.py           hdc 安装 / 启动 / 拉日志
  ohos_render_scale.gd    游戏内设置项 + VFX 预热 + 性能探针（注入 PCK）
host/overrides/           注入进 Godot OHOS 模板的 C++ 宿主层
patches/STS2Ohos/         织入游戏程序集的 C# 补丁
tools/StS2Patcher/        方法织入器（Cecil）
tools/patch_pck.py        PCK 重写（PCF/ECFG/目录搬迁）
tools/pck_dump.py         PCK 只读工具
docs/                     移植细节、签名、设备取证、性能、GDExtension
```

## 3. 快速开始

### 3.1 前置

- **OpenHarmony SDK**（含 `native/`、`toolchains/`、`ets/`）与 **JDK 17/21**
- **Node.js 18+**（hvigor）
- **WSL2 + Ubuntu**（OHOS clang 是 Windows 程序，SCons/NativeAOT 走 Linux 路径）
- `.NET 9` SDK（Linux 侧，用于 NativeAOT 交叉编译）
- **你自己购买的游戏**（Steam 安装目录）
- 真机开启调试、`hdc` 可连

### 3.2 配置

```bash
cp hsts.env.example hsts.env      # 填 OHOS_SDK / HOST_JDK / STS2_DIR
python scripts/fetch_deps.py      # 拉取 godot / godot-cpp / spine / fmod 绑定源码
```

### 3.3 构建（按依赖顺序）

```bash
# 1. 引擎（首次约 30–60 分钟，之后增量）
python scripts/build_engine.py --bundle

# 2. GDExtension
python scripts/build_spine.py
python scripts/build_fmod.py            # 需要 FMOD 账号，见 docs/GDEXTENSIONS.md

# 3. 程序集织入 + NativeAOT（WSL 内执行）
wsl -e bash scripts/weave-and-aot.sh

# 4. 资源/配置注入
python tools/patch_pck.py

# 5. 组装 HAP
python scripts/stage_payload.py
python scripts/build_hap.py

# 6. 签名 + 装机
python scripts/sign_hap.py --hap <unsigned.hap>        # 或 sign_hap_hokit.py
python scripts/run_device.py install
python scripts/run_device.py launch
```

详细的分步说明、每一步的输入输出与常见错误见 `docs/BUILD.md`。

### 3.4 稳定版与测试版共存

每个变体有自己的构建目录和 Bundle 名：

```bash
# 稳定版（默认）
python scripts/build_hap.py

# 测试版：独立构建目录 + 独立包名，可与稳定版并存
HSTS_BUILD=build-beta HSTS_BUNDLE=com.example.sts2ohos.beta \
HSTS_APP_LABEL="StS2 Port Beta" HSTS_VERSION_NAME=1.0.0-beta \
python scripts/build_hap.py
```

> 注意：Steam 的测试版分支会**覆盖同一个安装目录**。要同时保留两个版本，
> 请在切换分支前把 `SlayTheSpire2.pck` 与 `data_sts2_windows_x86_64/`
> 复制到独立目录，并用 `STS2_DIR` 指向对应副本。

## 4. 应用身份（包名 / 图标 / 版本）

`scripts/apply_identity.py` 在每次构建时重写 `AppScope/app.json5`：

| 项 | 默认值 | 覆盖方式 |
|---|---|---|
| Bundle | `com.example.sts2ohos` | `HSTS_BUNDLE` |
| 名称 | `StS2 OHOS Port` | `HSTS_APP_LABEL` |
| 版本 | `1.0.0 (1000000)` | `HSTS_VERSION_NAME` / `HSTS_VERSION_CODE` |

**图标**默认取自你游戏包内的 `images/icon_1024.png`（原版图标，构建时提取并缓存到
`host/assets/game_icon.png`，已被 `.gitignore` 忽略，不入库）。没有游戏文件时回落到
仓库自带的占位图，方便贡献者编译。

## 5. 开发者控制台

游戏自带一个调试控制台（`res://scenes/debug/dev_console.tscn`），由
`settings.save` 里的 `full_console` 决定是否为“完整模式”。桌面上的做法是关闭
游戏后手动编辑 `%APPDATA%/SlayTheSpire2/steam/settings.save`；OHOS 上这个文件在
应用沙箱里，所以移植层在 **引擎启动之前** 直接把它补上：

- `host/overrides/.../crash_guard.cpp`：`hsts_host_boot()` 里文本级插入
  `"full_console": true`（递归扫所有存档根：`default/`、`modded/`，以及开启
  Steam 后的 `steam/<steamid>/`——固定列表会在存档根变化时静默失效）。
  必须是文本插入：整体重新序列化会让游戏判定存档损坏并改名为
  `settings.*.UNR.corrupt`。
- `scripts/ohos_render_scale.gd`：同一逻辑的兜底——新装应用还没有
  `settings.save` 时，启动后每 10 秒重试一次（最多 3 分钟）。

游戏内按 `` ` ``（或 `'`、`*`、`^`、`Shift+8`）呼出，这是从 IL 里确认的按键集合
（`NDevConsole._Input`）。想关掉就删除 settings 里的 `full_console`，
并在 `user://hsts_render_scale.cfg` 设 `full_console=false`。

## 6. 联机

游戏内置两种传输：Steam（`SteamClient`/`SteamHost`）和 Godot 自带的 ENet
（`ENetClient`/`ENetHost`）。OHOS 上没有 Steam 客户端，移植层用一条**中转**补上，
细节见 [`docs/STEAM-BRIDGE.md`](docs/STEAM-BRIDGE.md)。

### 6.1 Steam 中转（推荐）

MateBook 上的 `Steamworks.NET` 被换成一个同名的替代程序集，所有 Steam 调用经
TCP 送到 PC 上的 `HstsRelay.exe`；PC 用真实 Steam 客户端进大厅、连好友、转发
字节。好友那边**不需要任何改动**，照常开多人大厅等人即可。

- 替代程序集：`tools/hsts-shim/`（声明由 `StS2Patcher --emit-shim` 从原版
  `Steamworks.NET.dll` 生成，只有 24 个方法手写）。
- PC 侧：`tools/hsts-relay/`，`HstsRelay.exe serve 33772`。
- 地址：`HSTS_MP_HOST`（编译期）→ `<filesDir>/mp_host.txt` → 应用内 **联机**
  面板（含连通性测试）。面板在 `scripts/net_panel/`，由 `patch_host.py` 注入
  `Index.ets`。

PC 端只发一个 exe：`python scripts\pack_relay.py` 产出的
`build/relay/HstsRelay-win-x64.zip`，解压后**双击** `HstsRelay.exe` 即可。

它会自己找游戏目录（Steam 库配置 / `STS2_DIR` / `--game`），把游戏自带的
`Steamworks.NET.dll`、`steam_api64.dll` 拷到 exe 旁边（不随包分发，避免版本过期），
打印本机可用的局域网地址，以管理员身份运行时顺便添加 TCP 33772 的防火墙规则，
然后开始监听。窗口别关：它必须留在大厅里，整局都在转发。

限制：

- **必须好友开房**：桌面端的加入路径把 `127.0.0.1:33771` 写死了
  （`NJoinFriendScreen.FastMpJoin`），Windows 玩家无法被指向别的地址，只有本移植
  版能"加入"。所以联机方向固定为「好友当主机，MateBook 加入」。
- 中转必须**留在大厅里**：StS2 会以 1205 "Player is not in the lobby!" 关掉非成员
  的连接。好友侧看到的加入者是你的 PC 账号，但房间里仍只有一个玩家。
- 开启 Steam 后存档根变为 `user://steam/<steamid>/`，与不启用中转时的
  `user://default/` 不互通。
- 一台上转只服务一个设备。

### 6.2 ENet 直连（兜底，无需 PC）

没有中转时也可以走游戏自带的 ENet 局域网路径：

- 设备侧：`_cl_` 传 `--fastmp=join`，游戏会调用
  `new ENetClientConnectionInitializer(clientId, "127.0.0.1", 33771)`。
- 该地址原本硬编码为回环；`patches/STS2Ohos/LanMultiplayerPatches.cs` 在
  构造函数上挂 prefix，改从环境变量 `HSTS_MP_HOST=<ip>[:<port>]` 读取。
- 宿主层在 `godot_init()` 之前读 `<filesDir>/mp_host.txt` 并导出该变量，
  所以换地址不需要重编。
- 对端（Windows，同一版本）用游戏自带参数开房：`--fastmp=host_standard`。

两端 `sts2.dll` 版本必须一致（`PeerVersionInfo` 严格比较）；主机若装了 mod，
客户端也要一致，否则握手被拒。

## 7. 已知限制

- **首次出现的界面/动画会卡顿**：Vulkan 管线在 Maleoon GPU 上首帧编译需要
  100–150 ms。仓库已开启管线缓存持久化（`save_chunk_size_mb=0.25`，否则
  `aa force-stop` 永远不会刷盘），并把常用战斗特效在启动后预热；
  游戏内自带「加速模式 / 恐惧症模式 / 屏幕抖动」可以进一步减少动画时间。
- **不支持 OpenGL 后端**：引擎按 `vulkan=yes opengl3=no` 编译。
- **签名**：真机只信任华为根证书，需要开发者账号（`docs/SIGNING.md`）。
- 触摸与触控板会同时上报同一次点击，宿主层按 80 ms / 24 px 去重；两者都只是
  “鼠标”的替身，游戏内的手柄提示不会出现。
- Sentry 被移除（无 OHOS 构建），崩溃取证由宿主层 `crash.txt` 承担。

## 8. 许可

本仓库代码以 **MIT** 发布，见 `LICENSE`。**不包含**任何游戏本体或第三方二进制，
第三方组件与商标声明见 `NOTICE.md`。

本项目与 Mega Crit、Firelight Technologies、Esoteric Software、华为均无隶属关系。
《Slay the Spire 2》及其素材版权归 Mega Crit 所有；你需要自备合法副本才能构建。

## 9. 发行版

二进制不随仓库分发（单个 HAP 约 2.2 GB），发布页只放说明。安装与已知问题见
[`docs/RELEASE-NOTES.md`](docs/RELEASE-NOTES.md)。当前测试版：

| 版本 | 包名 | 内容 |
|---|---|---|
| 1.0.0-beta.2 | `com.example.<id>.port.beta` | Steam 好友联机（PC 中转）、联机地址面板、控制台修复 |

覆盖安装同包名同签名的旧版不需要卸载，存档保留。
