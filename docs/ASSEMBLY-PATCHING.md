# 程序集织入（Assembly weaving）

游戏的主体逻辑在 `data_sts2_windows_x86_64/sts2.dll`（.NET 9）。我们**不修改**
这个文件，而是：

```
sts2.dll ──Cecil 读入──▶ 按 patch 规则改写 IL ──▶ build/weave/woven/*.dll
                                                        │
                                      过滤出需要的 BCL ▼
                                        ILCompiler（NativeAOT）
                                                        ▼
                                        build/dist/sts2.stripped.so
```

驱动脚本是 `scripts/weave-and-aot.sh`，织入器是 `tools/StS2Patcher`
（Mono.Cecil），补丁在 `patches/STS2Ohos/*.cs`。

## 为什么需要织入

NativeAOT 把整个 BCL + 游戏程序集编译成**一个**原生库，所以：

- 只能在**编译期**改行为（没有运行时反射/`Assembly.Load`）。
- 平台适配（OHOS 没有 `OperatingSystem.IsWindows()` 的世界、没有 `AppData`、
  没有 Windows 字体路径）必须在 IL 层面改写。
- 少数需要“绕过”的初始化顺序问题（`ModelDb` 的静态构造）也只能在这里解决。

## 补丁清单

| 文件 | 处理的问题 |
|---|---|
| `PlatformPatches.cs` | 平台探测：让游戏把自己当成“其他/移动”平台，走已有的兼容分支；文件/存档根目录改到 `user://` |
| `ModelDbPatches.cs` | **两阶段构造**：`ModelDb` 的静态构造会先把占位对象塞进字典再构造真实对象，OHOS 上先移除自身占位再构造；失败不回填，避免半初始化状态 |
| `SavePatches.cs` | 存档路径、序列化在 musl/大小写敏感文件系统上的差异 |
| `PluralRulePatches.cs` | `InvariantGlobalization=true` 时 SmartFormat 拿不到真实区域信息，复数规则会崩；替换成简化规则 |
| `SwitchCulture.cs` / `SwitchLog.cs` | 文化信息与日志：日志前缀 `[sts2]`，避免 `CultureInfo` 在 Invariant 模式下的异常 |

## 织入器的能力

`tools/StS2Patcher` 是一个按“方法名 + 签名”定位的小型改写器：

```bash
# 织入（weave-and-aot.sh 内部调用）
dotnet tools/StS2Patcher/bin/Release/net9.0/StS2Patcher.dll \
    --game "<STEAM>/data_sts2_windows_x86_64" --out build/weave/woven

# 反汇编某个类型，排查“这行为什么不对”
dotnet tools/StS2Patcher/bin/Release/net9.0/StS2Patcher.dll \
    --dump-il "NDevConsole" --game "<STEAM>/data_sts2_windows_x86_64"
```

`--dump-il <类型名片段>` 是本项目最有用的调试入口：补丁写不下去、行为不符预期时，
先看 IL 再决定改哪儿。控制台的按键判定、`full_console` 的读取点都是这样找出来的：

```
# NDevConsole._Input 只接受这几个 Keycode
{ 39 ('), 42 (*), 94 (^), 96 (`) } 或 Shift+8(56)
# 控制台“完整模式”的开关条件
editor feature || TestMode.IsOn() || ModManager.IsRunningModded()
  || SaveManager.Instance.SettingsSave.FullConsole
```

## 写一个新补丁的流程

1. **先确认目标方法存在**：`--dump-il "<Type>"`，否则 AOT 会失败。
2. 在 `patches/STS2Ohos/` 新加一个类，实现 `IPatch`（参见已有文件：提供
   `TypeName` / `MethodName` / `Apply(MethodDefinition)`）。
3. `PatchDiscovery` 会自动加载同程序集内的所有 `IPatch`，无需注册。
4. 只改**必要指令**，尽量调用原有方法或字段；不要依赖其它平台的实现细节。
5. 重新跑 `weave-and-aot.sh`，然后 `tools/patch_pck.py` + `build_hap.py`。

## 常见坑

| 现象 | 原因 |
|---|---|
| `Method not found: X` | 游戏更新改签名；`--dump-il` 对一下新签名再改补丁 |
| 织入成功但行为没变 | 打补丁的是 `sts2.dll` 的副本，但 AOT 读的是原始目录——检查 `--out` 是否指向 `woven/` 且 ILC 的输入就是它 |
| 运行时 `TypeInitializationException` | 静态构造被改坏；先退回到“只加日志”的版本验证 |
| 日志里出现 `+ 0x18` 之类的偏移 | NativeAOT 的栈信息只给方法+偏移，配合 `--dump-il` 对照 |
| 存档路径相关崩溃 | `Path.Combine` 在 musl 上仍然用 `/`，但大小写敏感；统一小写并避免 Windows 保留名 |
