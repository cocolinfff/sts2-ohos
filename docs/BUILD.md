# 构建手册（端到端）

按顺序执行即可。每一步只依赖上一步的产物，全部输出都在 `build/`（或
`HSTS_BUILD=build-beta` 时在 `build-beta/`），不会改动你的游戏安装目录。

```
0. 配置           hsts.env
1. 第三方源码     scripts/fetch_deps.py
2. 引擎           scripts/build_engine.py --bundle      -> build/engine-src/bin/*.zip
3. GDExtension    scripts/build_spine.py / build_fmod.py
4. 程序集         scripts/weave-and-aot.sh              -> build/dist/sts2.stripped.so
5. 资源           tools/patch_pck.py                    -> build/pck/*.pck
6. 载荷           scripts/stage_payload.py              -> build/hap-payload/
7. HAP            scripts/build_hap.py                  -> build/host/.../entry-default-unsigned.hap
8. 签名/装机      scripts/sign_hap_hokit.py + run_device.py
```

## 0. 配置

```bash
cp hsts.env.example hsts.env
# 填：OHOS_SDK、HOST_JDK、STS2_DIR
python -c "import sys; sys.path.insert(0,'scripts'); import _env; print(_env.summary())"
```

`scripts/_env.py` 是所有脚本取路径的唯一入口；环境变量优先于 `hsts.env`。

## 1. 第三方源码

```bash
python scripts/fetch_deps.py
```

| 目录 | 用途 |
|---|---|
| `third_party/godot-4.5.1-stable` | 要打补丁并编译的引擎源码 |
| `third_party/godot-cpp-4.5` | GDExtension C++ 绑定 |
| `third_party/spine-4.2` | Spine 运行时（`spine-godot`, `spine-cpp`） |
| `third_party/fmod-gdextension` | Godot-FMOD 绑定 6.1.0 |
| `third_party/fmod-ohos` | FMOD 官方 OpenHarmony 包（见下） |

FMOD 官方 OpenHarmony 包不在 GitHub 上，用你自己的 FMOD 账号取：

```bash
FMOD_USER=you@example.com FMOD_PWD=*** python scripts/fmod-ohos/fetch_fmod.py
python scripts/fetch_deps.py --layout-fmod
```

`fetch_fmod.py` 会依次尝试 `api/OpenHarmony/fmodstudioapi20306openharmony.{tar.gz,zip}`。
注意：官方下载页不列 OpenHarmony，但下载 API 只按 (path, filename) 授权，
带账号即可取到 `*.zip`。

## 2. 引擎

```bash
python scripts/build_engine.py --bundle
```

- 在 `build/engine-src` 里复制一份 godot-4.5.1-stable，跑
  `scripts/patch_engine.py`（幂等）打上 A–F（平台）+ G（`Window.render_scale`）
  + H（鼠标掩码/悬停合成）补丁。
- 用 OHOS clang 编译 `platform=openharmony target=template_release
  module_mono_enabled=yes vulkan=yes use_volk=yes`，产物
  `build/engine-src/bin/openharmony_release_arm64-v8a.zip`（含 ArkTS 模板 +
  `libgodot.openharmony.template_release.arm64.so`）。
- WSL 里跑 SCons：`python3 -m venv ~/scons-venv && ~/scons-venv/bin/pip install scons==4.11.1`。

改了 `scripts/patch_engine.py` 之后必须 `--bundle` 重编（增量约 3–10 分钟）。

## 3. GDExtension

```bash
python scripts/build_spine.py     # -> build/hap-payload/libspine_godot....
python scripts/build_fmod.py      # -> build/hap-payload/libGodotFmod....
```

两者都用 `platform=linux arch=arm64` + `build/ohos-toolchain/clang{,++}`
（WSL shim，把 `--target=aarch64-linux-ohos --sysroot=<OHOS_SDK>/native/sysroot`
塞进去，`-fuse-ld=lld`）。产物改名为游戏 `.gdextension` 里
`openharmony.*.arm64` 指定的名字。

`scripts/build_fmod.py` 会自动把 SConstruct 里 linux 分支的 `-fuse-ld=gold`
改成 `lld`（gold 不能链接 aarch64）。

## 4. 程序集（WSL）

```bash
python scripts/build_shim.py           # Steam 替代程序集 + 烘入中转地址
wsl -e bash scripts/weave-and-aot.sh
```

流程：Steam 程序集 → `tools/StS2Patcher`（Cecil 织入
`patches/STS2Ohos/*.cs`）→ 过滤 BCL → ILCompiler（NativeAOT, `linux-musl-arm64`）
→ `build/dist/sts2.stripped.so`（约 118 MB，必须命名为 `sts2.so`）。

`scripts/verify_artifacts.py` 会先校验输入；游戏文件全程只读。

## 5. 资源与配置

```bash
python tools/patch_pck.py            # 复制 + 重写，原 PCK 不动
python tools/patch_pck.py --verify   # 校验目录、注入项、偏移
```

改写内容：

| 条目 | 改动 |
|---|---|
| `.godot/extension_list.cfg` | 去掉 sentry |
| `addons/{fmod,spine}/*.gdextension` | 追加 `openharmony.debug/release.arm64` |
| `project.binary`（ECFG） | 注入 `display/window/stretch/render_scale`、`rendering/rendering_device/pipeline_cache/{enable,save_chunk_size_mb}`、`autoload/HstsRenderScale` |
| 新文件 `hsts_render_scale.gd` | 游戏内设置项 + VFX 预热 + 性能探针 |

PCF 目录若因新增文件而增长，工具会把目录搬到文件末尾并改写 header 的
`dir_off`（offset 32）。ECFG 的 `vlen` 必须 4 字节对齐，否则加载器报
`Error decoding property`（已处理）。

## 6. 载荷

```bash
python scripts/stage_payload.py
```

`build/hap-payload/` 里应有：

```
sts2.so                                         NativeAOT 产物（名字是硬约束）
SlayTheSpire2.ohos.pck                          打过补丁的 PCK
libgodot.so                                     引擎
libGodotFmod.android.template_release.arm64.so  FMOD 绑定
libspine_godot.android.template_release.arm64.so
libfmod.so / libfmodstudio.so                   FMOD 官方 OHOS 库
_cl_                                            引擎命令行（--main-pack ...）
```

## 7. HAP

```bash
python scripts/build_hap.py            # 首次会解包模板到 build/host
python scripts/build_hap.py --skip-unpack   # 之后增量
```

`build_hap.py` 会：解包引擎模板 → `patch_host.py`（宿主层补丁，幂等）→
`apply_identity.py`（包名/版本/图标）→ 把载荷拷进 `entry/libs/arm64-v8a`
与 `resources/rawfile` → `hvigor assembleHap`。

产物：`build/host/entry/build/default/outputs/default/entry-default-unsigned.hap`

## 8. 签名与装机

真机只信华为根证书，见 `docs/SIGNING.md`：

```bash
HOKIT_P12_PWD=*** python scripts/sign_hap_hokit.py --hap <unsigned.hap>
python scripts/run_device.py install   # 默认取 build/device/entry-default-hokit-signed.hap
python scripts/run_device.py launch
python scripts/run_device.py logs      # hilog 过滤后的关键行
```

## 变体（稳定版 / 测试版共存）

| 变量 | 作用 |
|---|---|
| `HSTS_BUILD` | 构建目录（`build` / `build-beta`） |
| `HSTS_BUNDLE` | 包名，决定能否与另一版本共存 |
| `HSTS_APP_LABEL` | 桌面名称 |
| `HSTS_VERSION_NAME` / `HSTS_VERSION_CODE` | 版本 |

```bash
HSTS_BUILD=build-beta HSTS_BUNDLE=com.example.sts2ohos.beta \
HSTS_APP_LABEL="StS2 Port Beta" HSTS_VERSION_NAME=1.0.0-beta HSTS_VERSION_CODE=1000001 \
python scripts/build_hap.py
```

两个变体共用同一份引擎（`build/engine-src`）与 GDExtension 产物；如果新版本的
Godot 版本或程序集变了，必须重跑第 2–4 步。

## 常见问题

| 现象 | 原因 / 处理 |
|---|---|
| `Error relocating ...: symbol not found` | `.so` 依赖了系统里没有的库；`libohaudio.so` 在 `/system/lib64/ndk/`，宿主层启动时会按绝对路径预加载 |
| 起局后立即退出，`crash.txt` 里 `pc in libfmod.so` | FMOD 是 Android 版或架构不符；用官方 OpenHarmony 包重建 |
| 启动黑屏、日志停在 `dlopen libgodot.so` | 引擎补丁缺失或 `--main-pack` 路径不对，检查 `_cl_` |
| `Failed to instantiate autoload FmodManager.gd` | FMOD GDExtension 没被加载：库名与 `.gdextension` 的 `openharmony.*.arm64` 不一致，或 `libohaudio` 预加载失败 |
| 触控板点击无效/双触发 | 宿主 `Index.ets` 的 dedupe 补丁未生效（`patch_host.py`） |
