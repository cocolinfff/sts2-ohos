# HAP 签名（真机安装的唯一阻塞点）

方法完全沿用 `D:\py\Hunciv`（见 Hunciv `runtime/DEVICE_TEST.md` 第 0 节、
`scripts/sign_hap.py`、`docs/VERSIONS.md` 的「签名」段）。我们的
`scripts/sign_hap.py` 是它的副本，只改了工程路径常量，CLI 一致。

## 已验证的事实

- 目标设备：`10.126.126.2:40483`，HUAWEI MateBook Pro S / MOR-M1，商用 HarmonyOS
  PC（`2in1` / API 26 / `arm64-v8a`）。
- Hunciv 的 `com.unciv.harmonyos`（`build/device/unciv-hokit-signed.hap`）能在这台设备
  安装运行，且其 `ALLOW_WRITABLE_CODE_MEMORY` ACL 已授予（state 0）。
- **SDK 自带 OpenHarmony 社区证书**（`toolchains/lib/OpenHarmony.p12`，八社区 alias）
  签出的 HAP 在本机安装失败：`9568257 fail to verify pkcs7 file`。
  原因：商用 HarmonyOS 设备信任**华为开发者/AppGallery 根**，不信任 OpenHarmony 社区根。
  `sign_hap.py` 的 docstring 与 Hunciv `DEVICE_TEST.md` 都写明这一点。
- 试过：`com.hsts1.poc` / `com.unciv.harmonyos` 两个 bundle、社区根签名、
  `--no-code-sign`、设备导出的 profile/证书链 —— 均因信任根不同失败。
- PoC HAP（`poc/host`，bundle `com.unciv.harmonyos`）已用 hvigor 成功构建
  `entry-default-unsigned.hap`，只差有效签名即可安装。

## 需要用户提供的东西（二选一）

### 路径 A：用户直接在 HoKit / DevEco 用华为开发者账号重签（推荐，最少来回）

我们把最终 `entry-default-unsigned.hap` 放到固定路径，用户用 HoKit 的「重签名」
功能（Hunciv 的 `unciv-hokit-signed.hap` 就是这么来的）签成可安装 HAP。
无需把任何私钥/证书交给本项目。

### 路径 B：用户提供华为开发者签名材料，由 `scripts/sign_hap.py` 本地签

按 Hunciv `DEVICE_TEST.md` 第 0 节，从 AppGallery Connect 申请调试 profile，确保：

1. `bundle-name` 与 `AppScope/app.json5` 的 `bundleName` 一致（当前 `com.unciv.harmonyos`）。
2. profile 的 `acls.allowed-acls` 必须含
   `ohos.permission.kernel.ALLOW_WRITABLE_CODE_MEMORY`（否则降级 `-Xint`）。
3. debug profile 的 `debug-info.device-ids` 含本机 UDID
   （`hdc shell bm get --udid`，已知 `41C2129C7437587774E02BB166BC2365AE3DB3D010DE49AA0076CDB2F69040CA`）。

然后：

```
uv run python scripts/sign_hap.py \
    --profile <华为签发的.p7b> \
    --keystore <你的.p12> --keystore-pwd <口令> \
    --app-alias <别名> --app-cert <证书链.pem> \
    --hap <unsigned.hap> --out <signed.hap>
```

脚本已支持 `--profile/--keystore/--app-cert/--app-alias`，无需改动。

> 边界：本项目不检索、不猜测、不拼凑 HoKit 或华为账号里的凭证材料；
> 签名材料由用户直接提供或在 HoKit UI 中操作。

## 安装与验收（签名就绪后）

上机五步链路见 `docs/DEVICE.md`（`scripts/device.py` 统一 hdc 路径 + 无线 tconn）：

```
python -I scripts/build_hap.py --clean --sign   # 或分开跑 sign_hap.py
python -I scripts/run_device.py info            # 先确认 2in1 + arm64
python -I scripts/run_device.py logs            # 另开终端挂着
python -I scripts/run_device.py install         # hdc install -r
python -I scripts/run_device.py launch          # aa start -a EntryAbility
python -I scripts/run_device.py pull            # 回捞 crash/stdout/stderr
```

若设备是无线且 `list targets` 为空，任一命令加 `--connect <ip>:<port>`（脚本内部
先 `hdc tconn`，其余逻辑不变；默认值来自 `sts2.lock.json` 的 `device.hdc_key`）。

判读顺序照 Hunciv：引导层日志 → 引擎加载 → `godotsharp_game_main_init` →
`--main-pack` 装载 patched PCK → 首帧 → 进菜单 → 完整一局（用户真机测试）。
三条证据通道（hilog / stdout+stderr / crash.txt）见 `docs/DEVICE.md`。
