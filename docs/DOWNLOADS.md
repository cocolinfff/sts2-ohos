# 下载清单与链路核实（2026-12-01，已更新）

> **更正**：先前记录的"网络被封、9 个社区引用全部无法核实"是错的。
> 实测 `api.github.com` / `WebFetch` 返回 403，但 **`github.com`、`raw.githubusercontent.com`、
> `codeload.github.com`、`api.nuget.org` 全部可达**。已逐一核实并克隆，
> 报告里的 9 个引用 **全部真实存在**。本报告技术链路的可信度因此大幅上调。

## 一、你下载的（已解包）

| 文件 | 大小 | 落地 | 实测 |
|---|---|---|---|
| `godot-4.5.zip` | 74,603,258 B | `third_party/godot-4.5/` | **4.5.3-rc**（`version.py` patch=3 status=rc），非游戏版本 |
| `Spine-main.zip` | 78,084,709 B | `third_party/Spine-main/` | spine-runtimes **4.1** 全量 / Godot **3.5** 模块源码（`CHANGELOG.md` 头 `# 4.1`、`Version.h` `"4.1"`、`SCsub` 为 3.x `env.modules_sources` 风格）。**版本不符**：游戏要 4.2 GDExtension，此份不可用，见 `docs/GDEXTENSIONS.md` |

4.5.3-rc 不是白下：已用它核对 PCK v3 格式常量（`PACK_DIR_ENCRYPTED=1<<0`、
`PACK_REL_FILEBASE=1<<1`、V3 目录在文件尾），与真 PCK 解析结果一致。
但**不能作为编译基线**。

## 二、我自己补齐的（无需你操作）

| 内容 | 地址 | 落地 |
|---|---|---|
| **Godot 4.5.1-stable 源码** | `https://codeload.github.com/godotengine/godot/tar.gz/refs/tags/4.5.1-stable` | `third_party/godot-4.5.1-stable/`（14,523 条目，`patch=1, status=stable`） |
| ILCompiler 9.0.7 三件套 | `https://api.nuget.org/v3-flatcontainer/<id>/9.0.7/<id>.9.0.7.nupkg` | `downloads/*.nupkg`（`microsoft.dotnet.ilcompiler`、`runtime.linux-musl-arm64.microsoft.dotnet.ilcompiler`、`microsoft.netcore.app.runtime.linux-musl-arm64`，均 HTTP 200） |
| scons 4.11.1 | PyPI（`uv run --with scons`） | 已装，PyPI 可达 |

`aarch64-unknown-linux-ohos-clang` / sysroot 本来就在
`D:\py\Hunciv\sdk\ohos\23\native\llvm\`，**交叉工具链不缺**。

## 三、9 个社区引用核实结果（全部 HTTP 200）

| 引用 | 结果 | 用途 |
|---|---|---|
| `ChanseyIsTheBest/sts2_nx` | ✅ 已克隆 | Switch 静态移植：Cecil 织入 + NativeAOT 完整 Docker 链 |
| `jhaizhou-ops/sts2-ios` | ✅ 已克隆 | iOS：`Mono.Cecil` 织入器源码 + `AGENTS.md` runbook |
| `Ekyso/StS2-Launcher` | ✅ 已克隆 | 安卓 ARM64 引擎库来源、Vulkan 预热 |
| `ModinMobileSTS/Sts2MobileLauncher` | ✅ 200 | 桌面/移动适配补丁 |
| `kdada/godot` `openharmony` 分支 | ✅ 已克隆 | **`platform/openharmony` 70 个文件**（Vulkan / OHAudio / DisplayServer / NAPI bridge） |
| `CeSun/OpenHarmonyRuntime.Net` | ✅ 已克隆 | OHOS NativeAOT 运行时（`runtime.targets`） |
| `dotnet/runtime#132866/#132953/#132827` | ✅ 均 200 | NUMA/seccomp/TMPDIR 补丁 |
| `godot-proposals#12734` | ✅ 200 | 鸿蒙引擎层提案 |
| `OpenHarmony-NET/PublishAotCross` | ✅ 已克隆 | 跨平台 AOT（`linux-musl-arm64`） |
| `OpenHarmony-NET/runtime` | ✅ 已克隆 | OHOS 版 .NET 运行时源码（Windows 长路径报错，仅参考用） |

全部落在 `third_party/reference/`。

## 四、从真实仓库里读出的关键事实（推翻/修正了我之前的判断）

### 1. 报告的技术核心是**真的**，不是编造

- `sts2_nx/aot/README.md`：`Steam depot → raw assemblies → StS2Patcher (Cecil weave) → ILC → libsts2.so`。
- `sts2_nx/tools/StS2Patcher/` 有 `MethodWeaver.cs` / `PatchDiscovery.cs` / `Program.cs`（真 Cecil 织入器）。
- `docker-entry.sh` 里 `applied 36, skipped 0, failed 0` 是织入成功标志。
- `sts2_ios` README 明写「iOS 禁止 JIT，Harmony 运行时打补丁不可用，改用 Mono.Cecil 静态织入 +
  NativeAOT」，并给出 `src/STS2Weaver/` 与 `AGENTS.md` 确定性 runbook。

### 2. AOT 的两个致命细节（照抄即可省几天）

- `aot/sts2.aot.csproj`：`NativeLib=Shared`、`AssemblyName=sts2_aot_root`（不能叫 `sts2`，
  否则空 shim 会遮蔽游戏程序集）、必须显式
  `<UnmanagedEntryPointsAssembly Include="sts2" />` 才能导出
  `godotsharp_game_main_init`；否则 .so 里只有 ILC 自己的段标记，引擎 dlopen 后找不到入口且无日志。
- `aot/rd.xml`：ILC 的 rd.xml **不支持 `<Namespace>`**（硬失败），也**不能命名不在编译里的程序集**；
  正确做法是 `docker-entry.sh` 按实际输入生成 `rd.generated.xml`，对 `sts2` 整体
  `Dynamic="Required All"`。原因：`ModelDb.Init` 反射 `AllAbstractModelSubtypes` 构建内容库，
  被裁掉的类型**不抛异常，只是静默从数据库消失**。
- `Dockerfile.aot` **必须钉 SDK 9.0.317**：同为 9.0 的两个 SDK 产出的 `libsts2.so`
  一个 106,606,952 B 可用、一个 108,716,432 B 加载正常但跑不起来。

### 3. 「FMOD 无鸿蒙库」这个障碍被绕开了

`sts2_nx` 用的是**游戏的安卓 ARM64 构建**（`libgodot_android.so` +
`libGodotFmod.android.template_release.arm64.so` +
`libspine_godot.android.template_release.arm64.so` + `libc++_shared.so`），
而不是 Windows 版 DLL。这些是 **arm64 ELF**，配合 `platform/openharmony` 的
JNI/XComponent 桥接，比"FMOD 转码 / stub OHAudio"现实得多。
`sts2_ios/docs/THIRD_PARTY_LIBS.md` 另给了 FMOD 2.03 / Spine 4.2 官方下载地址。

### 4. **唯一的真缺口：`platform/openharmony` 基于 Godot 4.4.1**

`third_party/reference/godot-openharmony/version.py` = `4.4.1.stable`。
70 个文件的平台层是现成的，但要**从 4.4.1 迁移对齐到 4.5.1-stable**（游戏 PCK 是 4.5.1）。
这是阶段 1 的主体工作，报告里"合入 kdada/godot 分支"这句低估了版本跨度。

### 5. 与我们的关系（重要边界）

`sts2_nx` / `sts2_ios` 面向的是**无 JIT 的主机**，所以必须 AOT。
而我们的设备（MOR-M1 / 2in1 / API 26）**已实证 `ALLOW_WRITABLE_CODE_MEMORY` 授予、
JIT 可用**。所以：
- AOT 路线**依然可行且现成 recipe 最多**（推荐照抄 `sts2_nx` 的织入+AOT 链）；
- 但不必把"禁 JIT"当理由，且 **乙路线（原样 DLL + 重编 CoreCLR）仍是有效兜底**；
- 不做 mod 兼容让织入只需处理游戏自身的 HarmonyLib/反射点，正好与 `StS2Patcher` 对齐。

## 五、仍需注意

- `godot-openharmony` 是 4.4.1，与 4.5.1 的 `modules/mono/` glue、GDExtension ABI、
  资源序列化可能有差异；`MegaDot 4.5.1.m.14.mono.custom_build` 的定制改动仍无源码，
  需按 `config/project.binary` + 3 个 `.gdextension` reconcile。
- `ohos-dotnet-runtime` 因 Windows 长路径（>260 字符）checkout 不完整，仅作参考；
  真正要用的是 `OpenHarmonyRuntime.Net` 里预编译的 `9.0.0/sdk` 与 `9.0.0/native`。
- `sts2_nx` 用 `linux-bionic-arm64` RID（安卓），我们是 `linux-musl-arm64`（OHOS），
  链接器/sysroot 要换，但 ILC 前端与织入产物可复用。
- 游戏本体与 APK 的 `GodotSharp.dll` **不能混用**：Steam 那份是桌面引擎 ABI，
  必须取与目标引擎一致的那一版（`sts2_nx/aot/README.md` 有详述）。
  我们的锁文件已钉 Steam 版哈希，若改走安卓引擎路线需另钉一份。
