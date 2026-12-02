# Godot 4.5.1-stable ← OpenHarmony 平台层迁移施工清单

> 事实来源：`third_party/reference/godot-openharmony`（4.4.1-stable，已克隆）
> 与 `third_party/godot-4.5.1-stable`（4.5.1-stable，pristine）逐文件比对。
> 施工副本：`build/engine-src/`（4.5.1 源码 + fork 的 `platform/openharmony` 全量拷入）。
> **不要**直接改 `third_party/` 里的 pristine 源码。

## 为什么必须是 4.5.1

游戏 PCK 是 `pck_format_version=3`。4.5.1 `core/io/file_access_pack.h` 为
`PACK_FORMAT_VERSION=PACK_FORMAT_VERSION_V3`（接受 V2/V3）；fork(4.4.1) 是
`PACK_FORMAT_VERSION 2` 且 `file_access_pack.cpp` 只接受 `version==2`。
**fork 读不了游戏 PCK**，所以必须把它的平台层迁到 4.5.1 源码上。

## 已完成

- [x] 复制 4.5.1-stable → `build/engine-src/`（318 MB / 13,372 文件，排除 .git）
- [x] 复制 fork `platform/openharmony/` → `build/engine-src/platform/openharmony/`（70 文件）

## 施工清单（COPY 已完成，下面全是 PATCH）

### A. 平台层自身

1. `platform/openharmony/SCsub`：`add_shared_library(...)` 加
   `redirect_build_objects=False`（4.5.1 SConstruct 默认 True，android/SCsub 用 False）。
2. `platform/openharmony/export/export.cpp`：include
   `editor/editor_paths.h` → `editor/file_system/editor_paths.h`；
   `editor/editor_settings.h` → `editor/settings/editor_settings.h`。
3. `platform/openharmony/export/export_plugin.cpp`：同上两个 include；
   `#include "modules/regex/regex.h"` 用 `#ifdef MODULE_REGEX_ENABLED` 包住。
4. `platform/openharmony/export/export_plugin.h`：`editor/editor_settings.h`
   → `editor/settings/editor_settings.h`。
5. `platform/openharmony/detect.py`：核对硬编码
   `native/llvm/lib/clang/15.0.4/include` 与本机 SDK 版本一致。

### B. Vulkan OHOS surface（4.5.1 无任何 OHOS hook，全部新增）

6. 新增 `thirdparty/vulkan/include/vulkan/vulkan_ohos.h`（从 fork 拷，7.6K，
   定义 `VK_OHOS_surface` / `VkSurfaceCreateInfoOHOS` / `PFN_vkCreateSurfaceOHOS`）。
7. `thirdparty/vulkan/include/vulkan/vulkan.h`：末尾 `#endif` 前加
   `#ifdef VK_USE_PLATFORM_OHOS / #include "vulkan_ohos.h" / #endif`。
8. `thirdparty/vulkan/include/vulkan/vulkan_core.h`：加 9 个 `VkStructureType` OHOS
   枚举 + `VK_EXTERNAL_MEMORY_HANDLE_TYPE_OHOS_NATIVE_BUFFER_BIT_OHOS`（fork 有现成块）。
9. `thirdparty/volk/volk.c`：加 `vkCreateSurfaceOHOS` loader 赋值 + 定义（3 hunk）；
   `volk.h` 加 `extern` 声明。**可整体拷 fork 版**（体积 252622 vs 252357、
   127332 vs 127213，仅 OHOS delta）。
10. `drivers/vulkan/SCsub`：windows 分支后加
    `elif env["platform"] == "openharmony": env.AppendUnique(CPPDEFINES=["VK_USE_PLATFORM_OHOS"])`。

### C. Core

11. `core/config/project_settings.cpp`：**两处** `#ifdef MACOS_ENABLED` 改为
    `|| defined(OPENHARMONY_ENABLED)` —— (a) bundle PCK 发现（~674），
    (b) 从 bundle resources 读 project.godot（~723，fork 漏了这处）。

### D. Mono / C# glue

12. `modules/mono/godotsharp_dirs.cpp`：
    - `platform_name_map[]` 加 `{ "OpenHarmony", "openharmony" },`
    - `_GodotSharpDirs()` 的 `!TOOLS_ENABLED / else` 分支：
      `#ifdef OPENHARMONY_ENABLED / String data_dir_root = exe_dir; #else / <原 data_... 路径> / #endif`
      → `api_assemblies_dir` = 可执行文件目录，能找到旁边的 `sts2.so`。
      **用 4.5.1 的 `Path::` 命名空间，不是 fork 的 `path::`。**
    - 注意 4.5.1 新增了 `ANDROID_ENABLED` 分支与 `res://.godot/mono/publish/<arch>`
      三步抽取逻辑，OHOS 改动要落进 4.5.1 结构，不能整文件覆盖。
13. `modules/mono/editor/GodotTools/GodotTools/Utils/OS.cs`：加
    `Names.OpenHarmony` / `Platforms.OpenHarmony` / `DotNetOS.OpenHarmony`，
    3 个字典条目、`UnixLikePlatforms`、`_isOpenHarmony` +
    `[SupportedOSPlatformGuard("openharmony")] IsOpenHarmony`。
14. `modules/mono/editor/GodotTools/GodotTools/Export/ExportPlugin.cs`：
    - `_ExportBeginImpl` 支持平台白名单加 `OS.Platforms.OpenHarmony`
    - `string runtimeIdentifier = $"{ridOS}-{ridArch}";` 后加
      `if (platform == OS.Platforms.OpenHarmony) { runtimeIdentifier = $"linux-musl-{ridArch}"; }`
    - **适配 4.5.1 两参数** `DetermineRuntimeIdentifierOS(platform, useAndroidLinuxBionic)`，
      不要整文件覆盖（fork 是一参数）。
    - 保留 4.5.1 的 `AddAppleEmbeddedPlatform*`、`Archs = []`。
15. `modules/mono/mono_gd/gd_mono.cpp`：**跳过**。4.5.1 的
    `try_load_native_aot_library()` 在 `UNIX_ENABLED` 下已解析
    `<api_assemblies_dir>/<assembly>.so` + `godotsharp_game_main_init`，而 fork
    `detect.py` 定义了 `UNIX_ENABLED`，行为一致。

### E. DROP / 禁止拷贝

- `platform/SCsub`、`editor/SCsub`（4.4.1 inline builders；4.5.1 拆成
  `platform/platform_builders.py` / `editor/editor_builders.py`）
- `core/io/file_access_pack.*`、`pck_packer.cpp`（V2/V3 破坏）
- `editor/register_exporters.h`（4.5.1 移到 `editor/export/register_exporters.h`）
- Android Java 假阳性（`Godot.kt` / `GodotFragment.java`）
- `third_party/godot-4.5`（4.5.3-rc）

### 4.4.1 → 4.5.1 断点（不能整文件覆盖的原因）

- `namespace path` → `Path`（`modules/mono/utils/path_utils.h`）
- `methods.generated_wrapper(prefix=...)` → `generated_wrapper(path, guard)`
- editor 头文件移位（见 A2/A3）
- `DetermineRuntimeIdentifierOS` 一参数 → 两参数
- PCK V2 → V3（`VERSION_MAJOR` → `GODOT_VERSION_MAJOR` 等）
- `add_shared_library` 的 `redirect_build_objects` 默认值变化
- `gd_mono.cpp` 新增 `ANDROID_ENABLED` 分支（OHOS 走 `UNIX_ENABLED`）
- `OS_Unix`/`OS`/`RenderingContextDriverVulkan` 相关虚方法签名：已核对未变
- `DisplayServer` 核心纯虚：已核对未变（新增的 76 个纯虚属于独立的
  `AccessibilityDriver` 类，不是 `DisplayServer`）

## 构建命令（报告重建，未经 fork CI 验证）

```
cd build/engine-src
uv run --with scons==4.11.1 scons \
  platform=openharmony arch=arm64 target=template_release \
  module_mono_enabled=yes vulkan=yes opengl3=no use_volk=yes \
  OPENHARMONY_SDK_PATH=<OHOS_SDK> \
  generate_bundle=yes
```

前置：scons≥4.0、Python3、.NET SDK≥8（引擎 glue）、OHOS native SDK 23
（clang 15.0.4 include 路径需核对）。`opengl3=no` 强制（detect.py 会硬报错）。
`generate_bundle=yes` 产出 `bin/openharmony_release_arm64.zip`（hvigor 工程）。

## ABI 对齐结论（重要，消除了一大串行依赖）

nx 移植必须换 GodotSharp.dll，是因为它**运行时**加载商店 APK 的
GodotSharp.dll 配 Android 引擎（JIT/解释路径），ABI 必须匹配。我们是
**NativeAOT 全静态编译**：GodotSharp 的 IL 已经编译进 `sts2.so`，运行时不再
加载任何 GodotSharp.dll，只通过 `godotsharp_game_main_init` 建立绑定，并拿到
引擎 `runtime_interop.cpp` 导出的 `godotsharp_*` 函数指针表。

已静态核对：
- Steam `GodotSharp.dll` = `4.5.1.0`（MegaDot 定制 commit `f62fdbde`，API 基于 4.5.1）。
- 4.5.1-stable 引擎 `modules/mono/glue/runtime_interop.cpp` 导出 225 个
  `godotsharp_*` 函数指针；`gd_mono.cpp:514` 探测 `godotsharp_game_main_init`。
- `sts2.so` 里出现的 `godotsharp_*` 名字集合是引擎 225 个入口的子集
  （`strings` 粘连产生的拼接名是假阳性，逐一核对后两边一致）。

→ **不需要重建 GodotSharp.dll，`build/dist/sts2.stripped.so` 可直接与自编
4.5.1 引擎配合**。`scripts/weave-and-aot.sh` 里的 `SRC_GLUE` 分支保留作未来
保险，但不是当前必须步骤。若真机出现 "missing interop method"，再按
`--generate-mono-glue` + `build_assemblies.py` 重建并 `weave` 重编。

## 后续（真正的串行依赖）

引擎二进制（编译中）→ 打进 HAP 的 `libs/arm64-v8a/` → ArkTS/NAPI 宿主 →
签名 → 真机。patched PCK 已就绪（`build/pck/SlayTheSpire2.ohos.pck`）。

## 报告标注的未验证项

- `DisplayServer` / `FileAccessOpenHarmony` / `DirAccessOpenHarmony` 全量虚方法签名
  未逐一对齐（只核对了纯虚名集合）——编译后迭代修。
- `detect.py:get_tools(env)` 是否被 4.5.1 SConstruct 消费（try/except，多半无害）。
- SDK clang 版本与硬编码 `15.0.4` 是否一致。
- VMA(`vk_mem_alloc.cpp`) 与 OHOS `vulkan_core.h` 新增枚举的兼容性。
- `platform/openharmony/doc_classes/` 缺失（detect.py 却声明了 doc class），
  可能触发文档生成警告。
