# GDExtension / 原生库适配（OHOS arm64）

> 事实来源：正版 `SlayTheSpire2.pck` 目录（15,891 entries，`tools/pck_dump.py`）、
> `config/addons__*__*.gdextension`、Steam 安装目录、`third_party/reference/sts2_nx`
> 与 `third_party/reference/sts2_ios/docs/THIRD_PARTY_LIBS.md`。本轮不修改游戏产物，
> 所有适配在 `build/` 里产出 patched PCK。

## 1. PCK 里有什么、缺什么

`.godot/extension_list.cfg`（导出到 `config/.godot__extension_list.cfg`）：

```
res://addons/fmod/fmod.gdextension
res://addons/sentry/sentry.gdextension
res://addons/spine/spine_godot_extension.gdextension
```

- 三个 `.gdextension` 都在 PCK 内，但**只列了各平台的库路径**，没有内嵌任何
  `.so` / `.dll`。`pck_dump.py list --filter fmod/spine/sentry` 结果里没有 `libs/` 下的
  原生库条目。
- 原生库以**松散文件**随 Steam 安装分发，Windows 版只有 x86_64：

```
fmod.dll  fmodstudio.dll  libGodotFmod.windows.template_release.x86_64.dll
libsentry.windows.release.x86_64.dll  libspine_godot.windows.template_release.x86_64.dll
```

- `.gdextension` 里写了 `android.debug/release.arm64` 的库路径（FMOD/Spine 各一套 +
  `libfmod.so`/`libfmodstudio.so` 依赖），但**这些 arm64 ELF 不在 Windows 安装里**。

## 2. 三个扩展的处置

| 扩展 | 入口符号 | OHOS arm64 方案 |
|---|---|---|
| Sentry | `sentry_library_init`（无 arm64/OHOS 库） | **摘除**。静态织入 `SentryService` 的 `.cctor`/`Initialize`/`Shutdown`/`Capture*` 为 no-op（见 `patches/STS2Ohos/PlatformPatches.cs` 的 nx 版对应补丁，本轮仅保留空路径）；patched PCK 从 `extension_list.cfg` 移除该行、删 `.gdextension`。Sentry 只是崩溃上报，不影响玩。 |
| FMOD | `fmod_library_init` | **必须有**（用户："音频最终必须有"）。闭源。三条候选：① 复用游戏 Android arm64 构建的 `libGodotFmod.*.so` + `libfmod.so`/`libfmodstudio.so`（nx 移植验证过 aarch64 直接可加载）；② 从 `utopia-rise/fmod-gdextension` 源码 + FMOD Engine 2.03 SDK 自行编译 OHOS arm64；③ 自建 OHAudio 后端 shim。 |
| Spine | `spine_godot_library_init` | 角色动画必需。**更正**：本地 `third_party/Spine-main` 实测是 **spine-runtimes 4.1 / Godot 3.5 模块源码**（`CHANGELOG.md` 头 `# 4.1`，`spine-cpp/.../Version.h` = `"4.1"`，`spine_godot/SCsub` 是 Godot 3.x `env.modules_sources` 风格，全仓无 `spine_godot_library_init`），**与本游戏需要的 4.2 GDExtension 不兼容，不能用**。需 spine-runtimes `4.2` 分支的 `spine-godot` GDExtension 源码自行编译，或用户 APK 的 arm64 `.so`。 |

## 3. 外部依赖缺口（需要用户下载/提供，本轮不擅自假设地址）

nx 的 `README.md` 明确写：

> `libGodotFmod.android.template_release.arm64.so` / `libspine_godot...arm64.so`
> ← from your APK: `lib/arm64-v8a/`；**You have to do this yourself. It cannot be downloaded.**

`third_party/reference/StS2-Launcher`（Ekyso）仓库**只有源码**（Java/C#/gradle），
不含 APK 或任何 `.so`。因此 Android arm64 库只能来自用户持有的 APK。

自建路线的官方来源（`sts2_ios/docs/THIRD_PARTY_LIBS.md` 核实）：
- FMOD Engine 2.03：<https://www.fmod.com/download>（需注册免费账号），
  `utopia-rise/fmod-gdextension`：<https://github.com/utopia-rise/fmod-gdextension>。
- Spine-Godot `4.2` 分支：<https://github.com/EsotericSoftware/spine-runtimes>（源码已在本地）。
- 版本必须 FMOD 2.03 + Godot 4.5.1 + Spine 4.2 相互匹配，否则
  `FMOD_ERR_HEADER_MISMATCH` / 入口符号对不上。

**按用户约定**：需要下载/提供的外部产物，给出明确链接或说明「需用户提供」；
未给链接的按约定跳过，绝不凭空编造地址。

## 4. 落地顺序（依赖引擎编译）

1. 编译 4.5.1-stable OpenHarmony 引擎（`module_mono_enabled=yes`）→ 得到
   `libgodot_openharmony.so` 与可运行的 `--generate-mono-glue`。
2. 生成并编译 `GodotSharp.dll`（`build_assemblies.py`）→ 放入 `build/godotsharp/`，
   重跑 `scripts/weave-and-aot.sh` 得到 ABI 匹配的 `sts2.so`（脚本已优先 `SRC_GLUE`）。
3. 补 `.gdextension` 的 `openharmony` 平台条目，指向打进 HAP 的 arm64 库；
   Sentry 从 `extension_list.cfg` 移除。用 `tools/pck_dump.py` 产出 patched PCK 副本。
4. 打进 HAP 的 `libs/arm64-v8a/`，由 ArkTS/NAPI 宿主 `dlopen` 前把路径映射好。

## 5. 未决 / 风险

- 没有 OHOS arm64 的 FMOD/Spine 二进制时，可先用 `config.enable_fmod=0` /
  `enable_spine=0`（nx 的做法）让游戏**静音、无骨骼动画但能启动**，用于先验证
  引擎 + `sts2.so` + PCK 装载链路；音频/动画在库到位后补齐。这与用户"最终需要音频"
  不冲突，是分阶段验收。
- Android arm64 `.so` 若依赖 `libc++_shared.so` / `libOpenSLES.so` / AAudio，OHOS
  sysroot 未必有，需要 shim（nx 的 `aaudio_shim.c` / `libc_shim.c` 是现成参考）。

## 6. 落地结果（2026-12-02，真机验证）

### FMOD：官方 OpenHarmony 包（不需要 shim）

FMOD 的 OpenHarmony 构建没有上架下载页，但下载 API 只按 (path, filename)
签名，路径在授权账号下可直接取：

```
files/fmodstudio/api/OpenHarmony/fmodstudioapi20306openharmony.zip   (23.7 MB)
```

- 拉取脚本：`scripts/fmod-ohos/fetch_fmod.py`（`FMOD_USER` / `FMOD_PWD` 环境变量）。
- 解包到 `third_party/fmod-ohos/`：`api/core/inc`、`api/core/lib/arm64-v8a/libfmod.so`、
  `api/studio/inc`、`api/studio/lib/arm64-v8a/libfmodstudio.so`（另有带调试符号的 `*L`）。
- 这两个库 NEEDED `libhilog_ndk.z.so`、`libace_napi.z.so`、`librawfile.z.so`、
  **`libohaudio.so`**、`libc++_shared.so`。`libohaudio.so` 只在
  `/system/lib64/ndk/`，应用 namespace 不继承 ndk，所以宿主
  `hsts_host_boot()` 里先 `dlopen("/system/lib64/ndk/libohaudio.so", RTLD_GLOBAL)`，
  否则 GDExtension 加载时重定位失败。
- 游戏 PCK 里的 `addons/fmod/fmod.gdextension` 本来就带
  `openharmony.{debug,release}.arm64 = "res://libs/arm64-v8a/libGodotFmod.android.template_release.arm64.so"`
  两条（原样不动），库名必须一致。

### 绑定层：godot-fmod 6.1.0-4.5.0 自建

`scripts/build_fmod.py`：把 `third_party/godot-cpp-4.5` 拷进
`third_party/fmod-gdextension/godot-cpp`，用 `platform=linux arch=arm64` +
`build/ohos-toolchain/clang{,++}`（`--target=aarch64-linux-ohos`，`-fuse-ld=lld`）
编译，产 `demo/addons/fmod/libs/linux/libGodotFmod.linux.template_release.arm64.so`，
再改名 stage 成 `build/hap-payload/libGodotFmod.android.template_release.arm64.so`。

```
uv run --with scons==4.11.1 python -I scripts/build_fmod.py
```

（SConstruct 里 linux 分支的 `-fuse-ld=gold` 由脚本改成 `lld`。）

### 结果

- `hilog`：`FMOD Sound System: Successfully initialized`，无 `FmodServer`/`Cannot get class`
  解析错误；`/proc/<pid>/task` 里有 `OS_AudioWriteCB` 线程 → OHAudio 流在实际出帧。
- 设备端 `GetNumDrivers=2`、`GetDriverInfo` 报 `Default audio output`，48000 Hz / 2ch。

### 存档：Android 版 FMOD 的尝试（已放弃，仅留证据）

`scripts/fmod-ohos/shim_bionic.c`、`shim_log.c`、`shim_opensl.c` 与
`patch_fmod.py` 是走 Android arm64 库 + bionic/OpenSL shim 的路线。它能把
`System_Create/Init` 跑到成功，但 Android 版唯一的实时输出后端依赖
AAudio（OHOS 无 `libaaudio.so`）与 Android 专属 OpenSL IID，**无法出声**；
拿到官方 OHOS 包后整条路线作废，无需再维护。

