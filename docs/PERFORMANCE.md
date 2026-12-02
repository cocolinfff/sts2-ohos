# 性能笔记（真机实测）

设备：HUAWEI MateBook Pro S / Maleoon 935 / HarmonyOS 5，渲染后端 Vulkan
Forward Mobile，分辨率 3120×2080，渲染倍率 0.5。

## 1. 探针

注入 PCK 的 autoload `scripts/ohos_render_scale.gd` 每 2 秒输出一行：

```
[hsts] perf fps=60.0 frame=16.7ms p95=16.7ms worst=16.7ms cpu=8.9ms draw=96 obj=102 prim=868 vmem=1132MB Game
[hsts] spike 135.4ms cpu=18.1ms draw=352 obj=431 Game/ActiveScreenProxy
```

| 字段 | 含义 |
|---|---|
| `frame` / `p95` | 最近 120 帧的帧时间中位数 / 95 分位 |
| `cpu` | `Performance.TIME_PROCESS`（脚本 + C# 侧） |
| `draw` / `obj` / `prim` | 每帧绘制调用 / 对象 / 图元 |
| `vmem` | 视频内存 |
| `spike` | 单帧 ≥ 45 ms，附当时所在界面（2 秒内合并） |

**判读方法**：`frame` 远大于 `cpu` → GPU/驱动侧；两者接近 → CPU/模拟侧。

## 2. 实测结论

| 场景 | 稳态 | 说明 |
|---|---|---|
| 主菜单 | 60 fps，cpu 8–13 ms，draw 96，prim 868 | 余量充足 |
| 战斗 | 30–60 fps，cpu 16–24 ms，draw ~700，prim ~14k | borderline：`p95=33.3 ms` 表示大量帧没赶上 16.6 ms |
| 界面切换首帧 | **spike 100–150 ms，其中 cpu 仅 12–29 ms** | GPU 侧：Vulkan 管线（shader 变体）首次创建 |

即：**“所有动画第一次都卡”不是 C# 或 Spine 的问题，而是 Maleoon 驱动在
首次遇到某个管线组合时的编译开销**（100–150 ms 一帧）。第二次起就正常。

## 3. 已经做的优化

1. **管线缓存持久化**（`tools/patch_pck.py` 注入 `project.binary`）
   ```
   rendering/rendering_device/pipeline_cache/enable = true
   rendering/rendering_device/pipeline_cache/save_chunk_size_mb = 0.25
   ```
   引擎默认 3 MB 才刷盘，而 `aa force-stop` 杀掉进程时退出刷盘永远不会执行，
   导致缓存一周都没有增长。改成 0.25 MB 后实测：
   ```
   files/vulkan/pipelines.mobile.maleoon_935.cache
       3,183,352 B (改动前，20 小时未更新)
       3,479,708 B (改动后，一场游戏内增长)
   ```
2. **渲染倍率引擎级实现**（`Window.render_scale`，G 补丁）：根 viewport 按
   `screen_size * scale` 分配，再由合成器放大，UI 布局与鼠标映射不变；
   默认 0.5（约 1560×1040），可在游戏内「设置 → 图形」调 25/50/75/100%。
3. **VFX 预热**：启动 3 秒后用隐藏 `SubViewport` 把常用战斗特效各渲染一帧
   （8 个场景，约 0.56 秒），把首帧管线编译挪到加载阶段。
4. **特效密度**：`GPUParticles2D.amount_ratio` 全局可调（同一设置面板）。
5. **游戏自带开关**（`localization/zhs/settings_ui.json`）：
   「加速模式」（战斗动画/转场更快）、「恐惧症模式」（减少/替换特效）、
   「屏幕抖动 → 无」、「跳过开场Logo动画」。

## 4. 还没做 / 可选方向

- **界面级预热**：主菜单空闲时后台把奖励/地图/商店/篝火/牌堆各渲染一帧，
  让管线缓存一次性吃满（首启多几十秒后台活动，换取全程无 spike）。
- **降低管线变体数量**：需要改游戏材质/着色器，等于改产品，不建议。
- **OpenGL 后端 A/B**：引擎目前 `opengl3=no`，要对比得重编引擎
  （`opengl3=yes`），OHOS 的 GLES3 路径未验证。
- **纹理格式**：游戏 PCK 内主要纹理已是设备可用的格式；`BPTC_RGBA` 只在
  10 处出现（引擎会转成 RGBA8 并告警），不是热点。

## 5. 复现测量

```bash
python scripts/run_device.py logs | grep -E '\[hsts\] (perf|spike)'
```

`--print-fps` 已写在 `_cl_` 里，因此 `Project FPS:` 行也会出现，可与上面的
探针交叉验证。
