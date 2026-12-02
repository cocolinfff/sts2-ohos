# 真机上机链路（hdc）

方法完全沿用 `D:\py\Hunciv`（`runtime/DEVICE_TEST.md` 是判读手册，
`scripts/{build_hap,sign_hap,run_device}.py` 是五步链路），落到 Hsts1。

## 连接模型

- **本机 Windows 专用**：`hdc.exe` 路径**只在一处**定义：
  `scripts/device.py` 的 `HDC = D:\py\Hunciv\sdk\ohos\23\toolchains\hdc.exe`
  （Hunciv 原来在 `run_device.py:HDC` 和 `sign_hap.py:HDC` 各持一份，已合并）。
- 上机全部走 hdc over USB；"远程"当前等价于"插着线的真机自动化"。
- **无线唯一缺口 = `hdc tconn <ip>:<port>`**：`device.ensure_device()` 先查
  `hdc list targets -v`，已有 `Connected` 目标就直接用（USB 或已建立的 TCP），
  否则对配置的端点执行 `hdc tconn` 并轮询到 Connected。其余所有命令逻辑不变。
  端点来源优先级：`--connect IP:PORT` > 环境变量 `HSTS1_HDC_ENDPOINT` >
  `sts2.lock.json` 的 `device.hdc_key`（当前 `10.126.126.2:40483`）。
- 每条命令都带 `-t <target>`，避免误选 `COM1 / UART` 之类的杂项。
- 当前设备实测：`hdc list targets -v` →
  `10.126.126.2:40483  TCP  Connected`（**本来就是 TCP**，无需再 tconn）；
  `2in1 / API 26 / arm64-v8a / OpenHarmony-7.0.0.130`，
  UDID `41C2129C7437587774E02BB166BC2365AE3DB3D010DE49AA0076CDB2F69040CA`。
- **无网络传输支持**：脚本不含任何上传/远程服务；换无线调试只需补 tconn。

## 五条命令链（按执行顺序）

| 步骤 | 命令 | 关键动作 |
|---|---|---|
| 出包 | `python -I scripts/build_hap.py --clean`（框架就位，等 `--bundle` 模板） | 组装 payload → hvigor `assembleHap` → `entry-default-unsigned.hap`；`--sign` 可并到下一步 |
| 签名 | `python -I scripts/sign_hap.py [--connect IP:PORT]` | 现造 profile + 签名 + `verify-app`/`verify-profile` 双验；`--profile/--keystore/--app-cert` 切华为根 |
| 安装 | `python -I scripts/run_device.py install [--hap ...] [--connect ...]` | `hdc -t <key> install -r <signed.hap>`，输出须含 `success` |
| 启动 | `python -I scripts/run_device.py launch [--ps KEY VALUE]...` | `aa start -a EntryAbility -b com.unciv.harmonyos`（模板默认 ability） |
| 日志 | `python -I scripts/run_device.py logs [--seconds N] [--all]` | 流式 `hdc hilog`，原始流全量落 `build/device/hilog-*.txt`，控制台按 `OUR_TAGS` 过滤 |
| 回捞 | `python -I scripts/run_device.py pull` | `hdc file recv` 取 `crash.txt` / `stdout.log` / `stderr.log` 及 `.prev` 轮转副本 |
| 停止 | `python -I scripts/run_device.py stop` | `aa force-stop` |

典型用法：

```bash
python -I scripts/run_device.py info                 # 先确认 2in1 + arm64
python -I scripts/run_device.py logs                # 另开终端挂着
python -I scripts/run_device.py launch
python -I scripts/run_device.py pull
```

## 与 Hunciv 的差异（我们项目特有）

- **tag 白名单不同**：`OUR_TAGS = LIB_GODOT / HstsPoc / HstsHost /
  GameAbility / Exit / FileBridge / godot / mono / Godot`（Hunciv 是
  `ArkLauncherPro / SDL/STARTUP / ...`）；`--all` 可绕过过滤。
- **启动参数不是 JVM 的**：Hunciv `launch` 用 `--pb mobile/devNogame/...` +
  `--ps jvmOptN`（JVM `-Xint` 等）。我们是 Godot + NativeAOT，无 JVM，改通用
  `--ps KEY VALUE` 透传 want.parameters（如 `--ps mainPack <pck路径>`，
  `aa` 会吃掉前导 `-`，ArkTS 侧补回）。最终宿主侧拼 Godot 命令行。
- **bundle/ability**：沿用 `com.unciv.harmonyos`（PoC 已用，ACL 上下文一致）；
  `generate_bundle` 模板默认 `EntryAbility`（不是 GameAbility），`run_device.py`
  已按此设默认值，可用 `--ability` 覆盖。模板 `AppScope/app.json5` 原是
  `org.godotengine.template`，`build_hap.py` 已改。
- **沙箱路径不一致**（沿用 Hunciv）：应用看到 `/data/storage/el2/base/files`，
  hdc 看到 `/data/app/el2/100/base/com.unciv.harmonyos/files`（`DATA_DIR`，
  `pull --data-dir` 可覆盖）。

## 签名：每台设备一次

- `sign_hap.py` 的 `device_udid()` 经 `device.device_udid(key)` 走
  `hdc shell bm get --udid` 抓 64 位 UDID，写进 profile 的
  `debug-info.device-ids`（debug profile 是 UDID 白名单，换机器必须重签）。
  `--udid` 可跳过查询（离线签名）。
- `acls.allowed-acls` 强制写
  `ohos.permission.kernel.ALLOW_WRITABLE_CODE_MEMORY`，签完回读校验。
  （注：本路线是 NativeAOT，不依赖 JIT/RWX；ACL 主要沿用 Hunciv 上下文与
  设备信任链，未来若引擎侧要 W^X 例外仍需要。）
- **商用 HarmonyOS 只认华为根**：SDK 社区证书签的 HAP 安装失败
  `9568257 fail to verify pkcs7 file`。需 `--profile <AGC .p7b>
  --keystore ... --app-cert ... --app-alias ...`，或 HoKit UI 重签。
  详见 `docs/SIGNING.md`。

## 三条证据通道（为什么这么重）

`runtime/DEVICE_TEST.md` 是判读手册。引擎/托管初始化里静默死掉不留 UI、
不留返回码、不留栈（Hunciv 的 `JNI_CreateJavaVM` 内部
`vm_exit_during_initialization` 就是这类），只能靠：

1. **hilog**：ArkTS 阶段 + 引擎 `LIB_GODOT` native 镜像；stage 变化由
   GameAbility 每 250 ms 轮询 `getLaunchResult()` 打出。
2. **沙箱 stdout/stderr**：引导层 NAPI `redirect_io()` 重定向。
3. **crash.txt**：信号处理器在 re-raise 前写现场；上一轮轮转成 `.prev`，
   `pull` 一并取回。

退出码 1–12 对照表见 Hunciv `DEVICE_TEST.md` §4。

## CI 约束

`.github/workflows` 只产**未签名 HAP**，签名材料不进仓库；安装前必须在本地
（有在线设备取 UDID）跑 `sign_hap.py`。无线化只需在 CI 之外本地 `tconn`。
