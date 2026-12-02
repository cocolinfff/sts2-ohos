# ArkTS / NAPI 宿主设计（从 PoC 到完整游戏）

方法沿用 `D:\py\Hunciv` 的引导层 + host 分层；Godot 侧用
`third_party/reference/godot-openharmony` 的 `platform/openharmony` 模板（XComponent +
NAPI + hilog + 崩溃现场 + 退出握手）。当前可运行的 stage-0 PoC 在 `poc/host/`。

## 已验证的 PoC（`poc/host/`）

- hvigor `assembleHap` 成功 → `entry-default-unsigned.hap`（13 entries）。
- HAP 内 `libs/arm64-v8a/`：`libaot_hello.so`（NativeAOT 载荷）、`libhstspoc.so`
  （NAPI 桥）、`libc++_shared.so`。
- `poc/host/runtime/cpp/main.c` 的 `runPoc()`：`dlopen("libaot_hello.so", RTLD_NOW|GLOBAL)`
  → `dlsym("hsts_poc_entry")` → 调用返回 49。每一步同时写 hilog 和 app 沙箱
  stdout/stderr（静默死亡也留证据）。
- bundle `com.unciv.harmonyos`（复用 Hunciv 已知 ACL/设备信任上下文），
  `deviceTypes ["2in1","tablet"]`，`collectAllLibs=true`，`strip=false`。
- PoC 链路证明：**OHOS 应用沙箱内可以 dlopen 自行打进 HAP 的 ARM64 NativeAOT .so 并执行导出函数**。
  唯一的阻塞是签名（见 `docs/SIGNING.md`），不是加载机制。

## 完整宿主需要演进的三层

### 1. 引导层 `runtime/cpp/`（NAPI）

从 PoC 的单一 `runPoc()` 扩为：

- `dlopen` 引擎库 `libgodot_openharmony.so`（4.5.1-stable 编译产物），取得其
  Godot 主循环入口；或按 Godot OpenHarmony 模板由引擎的 NAPI/JNI 桥自己启动，
  ArkTS 侧只负责创建 `XComponent` 并 `export` 上下文。
- 把 `sts2.so`（NativeAOT 载荷，导出 `godotsharp_game_main_init`）放到引擎能探测到的
  路径/命名（见 `third_party/reference/sts2_nx/source/config.h` 的 `DOTNET_SO_NAME`；
  4.5.1 `modules/mono/godotsharp_dirs.cpp` 会按 assembly_name 拼 `lib<name>.so`，
  需在迁移时对齐，见引擎平台报告）。
- GDExtension 原生库（FMOD/Spine，见 `docs/GDEXTENSIONS.md`）在引擎加载前 `dlopen`
  并 `RTLD_GLOBAL`，保证 `fmod_library_init` / `spine_godot_library_init` 可解析；
  Sentry 不加载。
- 三条证据通道（Hunciv 方法）：hilog（`OH_LOG_Print`）、`stdout.log`/`stderr.log`
  （沙箱 `files/`）、crash 现场（signal handler 写栈/寄存器）；退出握手。
- 能力探测：照 `Hunciv/runtime/cpp/execmem.c` 探 RWX；但本路线是 NativeAOT，
  **不需要 JIT**，ACL 只影响 Hunciv 的 JVM，本 HAP 可不申请该权限（若引擎/运行时
  不申请 W^X 例外）。

### 2. 资源布局（HAP 内）

```
libs/arm64-v8a/
  libgodot_openharmony.so        Godot 4.5.1 OHOS arm64 引擎（module_mono_enabled=yes）
  sts2.so                       或 libsts2.so —— NativeAOT 游戏载荷（build/dist/sts2.so）
  libGodotFmod*.so / libfmod.so / libfmodstudio.so   音频（阶段 3）
  libspine_godot*.so            骨骼动画（阶段 3）
  libc++_shared.so
  libhstspoc.so                 NAPI 引导桥
rawfile/ 或 resources/rawfile/
  SlayTheSpire2.pck             patched 副本（Sentry 摘除、GDExtension 加 OHOS 条目）
  project.binary / .godot/*     引擎配置（从正版 PCK 导出，见 config/）
```

PCK v3（15,891 entries）保持只读；所有改动在 `build/` 产出 patched 副本，
游戏安装目录零改动（`scripts/verify_artifacts.py` 把关）。

### 3. ArkTS `host/`（UIAbility + XComponent）

- `GameAbility` / `Index.ets`：全屏 `XComponent`（`SURFACE`/`TEXTURE`），把
  `OH_NativeXComponent` 句柄交给引导层；提供失败面板显示 hilog 摘要。
- `module.json5`：`deviceTypes ["2in1","tablet"]`；权限按实际需要（网络可选）。
- `build-profile.json5`：`externalNativeOptions` 指向 `runtime/cpp/CMakeLists.txt`，
  `nativeLib.collectAllLibs=true`（否则 hvigor 只收 `**/*.so*`，漏 `.pck` 等资源，
  Hunciv `DEVICE_TEST.md` 踩过）。
- `oh-package.json5` + `cpp/types/lib*/Index.d.ts`：NAPI 导出声明。

## 启动参数与命名（从 `config/project.binary` 核实）

- `dotnet/project/assembly_name = sts2` → Godot mono 的 `gd_mono.cpp`
  `try_load_native_aot_library()` 在 `UNIX_ENABLED` 分支解析
  `<api_assemblies_dir>/<assembly>.so` = **`sts2.so`**。我们 OHOS 补丁把
  `api_assemblies_dir` 强制为 `exe_dir`（引擎 .so 同目录），所以打进 HAP 的
  payload 必须命名为 `sts2.so`（用 `build/dist/sts2.stripped.so` 改名，不是
  `sts2_aot_root.so` 也不是 `libsts2.so`）。
- `application/run/main_scene` 指向游戏主场景；`rendering` 默认 Vulkan。
  引擎编译 `vulkan=yes use_volk=yes opengl3=no`（OHOS 只有 Vulkan），与游戏一致。
- **`_cl_` 命令行文件（关键）**：`platform/openharmony/bridge_openharmony.cpp`
  的 `godot_init()` 从 rawfile 读名为 `_cl_` 的文件，**每行一个 argv**，传给
  `Main::setup(EXEC_PATH, argc, argv)`。不加 `_cl_` 时引擎按 `EXEC_PATH` 的
  basename（`template`）自动找 `template.pck`，找不到我们的
  `SlayTheSpire2.ohos.pck`。所以 `scripts/stage_payload.py` 生成 `_cl_`：
  ```
  --main-pack
  /data/storage/el1/bundle/resources/rawfile/SlayTheSpire2.ohos.pck
  ```
  `--main-pack` 在 `ProjectSettings::setup` 里优先于自动搜索；
  `FileAccessOpenHarmony` 把以 `BUNDLE_RESOURCE_DIR` 开头的路径映射到
  `OH_ResourceManager_OpenRawFile64`（64 位，支持大 PCK）。`_cl_` 与 `.pck`
  都必须进 HAP 的 `resources/rawfile/`（`build_hap.py` 已处理）。

## 加载/启动顺序（判读链，照 Hunciv）

1. HAP 安装成功（签名信任根正确）
2. ArkTS Ability 起、XComponent 创建
3. 引导层 NAPI `Init`：dlopen 引擎 + GDExtension + `sts2.so`，全部写 hilog
4. 引擎 `--main-pack` 指向 patched PCK，进入 `godotsharp_game_main_init`
5. 首帧 → 菜单 → 完整一局（用户真机测试）
每步失败都能从 hilog / stdout/stderr / crash 三通道定位，而不是 CoreCLR 静默死。

## 宿主工程的正确来源（不要从 PoC 手搓）

`build/engine-src/platform/openharmony/template/` 就是 Godot 官方 OpenHarmony
导出的完整 hvigor 工程：`AppScope/app.json5`、`entry/src/main/ets/pages/Index.ets`
（XComponentController + `plugin` from libentry.so）、`entry/src/main/cpp/napi_init.cpp`
（`OH_NativeXComponent` / `OH_ResourceManager` / `OH_LOG`）、`CMakeLists.txt`
（链接 libgodot.so + OHOS NDK CAPI 库）。

`SCsub:generate_bundle()` 在 `generate_bundle=yes` 时把 `libgodot.so` 拷进
`template/entry/libs/arm64-v8a/` 并打包成 `bin/openharmony_release_arm64.zip`。
所以**正确做法**是：引擎编译带 `generate_bundle=yes` 重跑 → 解压得到可直接
hvigor 构建的工程 → 再塞 `sts2.stripped.so`、patched PCK、FMOD/Spine 库，
并补 Hunciv 三通道证据。`poc/host` 只作为"dlopen NativeAOT .so 能跑"的能力
证明，不作为宿主模板。

## 真机首要核对项（fork 遗留的可疑路径）

`platform/openharmony/os_openharmory.cpp:55`：
```
EXEC_PATH = "/data/storage/el1/bundle/libs/arm64/template"
```
`get_executable_path()` 返回它，`get_base_dir()` =
`/data/storage/el1/bundle/libs/arm64/template` = 我们 OHOS patch 的
`api_assemblies_dir`，引擎会去那里找 `sts2.so`。但 HAP 的 native libs 通常在
`/data/storage/el1/bundle/libs/arm64/`（模板 CMakeLists 是
`../../../libs/${OHOS_ARCH}/libgodot.so`，`OHOS_ARCH=arm64-v8a`），
**`/template` 子目录很可能不存在**。

→ 首条 hilog 必须打印 `get_executable_path()` / `api_assemblies_dir` /
`try_load_native_aot_library` 的 `native_aot_so_path`；若报
"open_dynamic_library failed"，改 `EXEC_PATH` 去掉 `/template`（或按设备实际
映射调整），再重编引擎。这是 fork(4.4.1) 未针对本 HAP 布局验证过的点。

## 阻塞依赖

- 引擎二进制（迁移 4.4.1 → 4.5.1 后编译，进行中）—— 见 `docs/ENGINE_PORT.md`
- **ABI 已确认无需重建 GodotSharp.dll**（NativeAOT 静态编译，见 ENGINE_PORT.md）
- FMOD/Spine arm64 库（见 `docs/GDEXTENSIONS.md`，需用户提供 APK 或自行编译；
  可先 stub 静音启动验证引擎+PCK 链路）
- 华为根签名（见 `docs/SIGNING.md`，需用户 HoKit UI 操作或提供材料）
