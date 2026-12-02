# 包体积分析（真机实测数据）

> 结论先行：可下载体积几乎全部是游戏资源，**移植层不贡献体积**。
> 能安全拿掉的只有「用不到的语言字体」；能同时换来性能的是「BC7 纹理重编码」。

工具：

```bash
python tools/pck_stats.py --pck build/pck/SlayTheSpire2.ohos.pck --dirs --top 20
python tools/pck_compact.py --pck build/pck/SlayTheSpire2.ohos.pck --report \
    --drop '*CJKtc*' --drop '*CJKjp*' --drop '*SourceHanSerifTC*' --drop '*Gyeonggi*'
python tools/pck_compact.py --pck ... --out build/pck/slim.pck --drop ...
```

## 1. 构成（beta PCK，2.0 GiB / 17,393 条目）

| 类别 | 大小 | 占比 | 备注 |
|---|---|---|---|
| `.ctex` | 1.2 GiB | 61.7% | 4,028 个纹理 |
| ├ `bptc`（BC7） | 807.8 MiB | 63.8%（占 ctex） | **设备不支持**，运行时转 RGBA8 |
| ├ plain（内含 WebP） | 280.6 MiB | 22.1% | 加载时解压 |
| └ `s3tc`（DXT） | 178.7 MiB | 14.1% | 同上，桌面格式 |
| `.fontdata` | 379.5 MiB | 18.5% | 22 个字体 |
| `.bank`（FMOD） | 351.4 MiB | 17.1% | 13 个 bank |
| `.spskel` | 20.8 MiB | 1.0% | Spine 骨架 |
| 其余（json/tscn/tres/import…） | ~25 MiB | 1.2% | |

重复内容（同 md5）只有 46 组、可回收 1.4 MiB —— 去重没有意义。

## 2. 可安全删：多语言 CJK 字体

| 字体 | 大小 |
|---|---|
| NotoSansMonoCJKtc-Regular | 55.6 MiB |
| NotoSansCJKjp-Regular | 44.5 MiB |
| SourceHanSerifTC-Bold | 42.9 MiB |
| NotoSansCJKjp-Bold | 29.2 MiB |
| SourceHanSerifTC-Medium | 23.5 MiB |
| GyeonggiCheonnyeonBatangBold（韩） | 21.1 MiB |
| NotoSansCJKjp-Medium | 16.2 MiB |
| **合计** | **233.0 MiB** |

删掉 `*CJKtc*` / `*CJKjp*` / `*SourceHanSerifTC*` / `*Gyeonggi*` 后：

```
PCK  2.0 GiB -> 1.8 GiB
HAP  2376 MB -> 2130 MB   (-235 MB, -10%)
```

代价：繁中/日/韩界面没有字形（简体中文与拉丁不受影响）。要保留某种语言就少删一组。

> 注意：这个瘦身包曾经启动即崩，但**根因不是字体**——是 beta 的
> `Rng.CreateChaoticSeed` 走 `RandomNumberGenerator` → OpenSSL 垫片 → `abort()`
> （见 `patches/STS2Ohos/CryptoPatches.cs`）。该问题修好后瘦身包需要重新验证一次。

## 3. 能顺带换性能：BC7 → ASTC

Maleoon 935 不支持 BC7，引擎在加载时把每个 BC7 纹理解码成 RGBA8：

- 日志：`Image format BPTC_RGBA not supported by hardware, converting to RGBA8`
- 代价：CPU 解码（首次出现的界面卡顿来源之一）+ **4 倍显存**（8bpp → 32bpp）

重编码方案（需要新工具，尚未实现）：

| 目标格式 | bpp | 807.8 MiB 变成 | 质量 |
|---|---|---|---|
| ASTC 4x4 | 8 | ~808 MiB（不变） | 接近无损 |
| **ASTC 6x6** | 4.36 | ~440 MiB（**-370 MiB**） | UI 小字略糊 |
| ETC2 RGBA8 | 8 | ~808 MiB（不变） | 无损但显存减半 |

也就是说：**换成 ASTC/ETC2 的体积收益主要来自“不再需要运行时无损格式”，而显存和首次加载卡顿的收益是确定的**。实施路径：

1. 解码：`texture2ddecoder`（BC7/S3TC → RGBA8）
2. 编码：`astcenc`（ARM 官方 Windows 构建）
3. 重写 `.ctex`：头部 `GST2` + `mipmap_limit` + image block（`data_format=IMAGE`、
   `format=ASTC_6x6`、逐 mip 长度+数据）
4. 用 `tools/pck_compact.py` 的“逐条目 transform”位置挂上去（当前只支持删除，加一个
   `--recode-textures` 即可复用其重写/目录重建逻辑）

## 4. 不可取/没收益的方向

| 方向 | 结论 |
|---|---|
| HAP 内再压缩 PCK | `ctex`/`bank` 已是压缩数据，deflate 收益 < 3% |
| 删 `banks/` 或 `.spskel` | 直接删内容，不可接受 |
| 用 PNG/WebP 取代 ctex | 显存 4 倍、加载更慢，反向优化 |
| 去重 | 只有 1.4 MiB |
