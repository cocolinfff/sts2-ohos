# 发布说明：1.0.0-beta.2

- 包名 `com.example.sts2ohos.port.beta`（与稳定包并存，不会互相覆盖）
- 版本 `1.0.0-beta.2`（versionCode `1000002`）
- 文件 `StS2-Ohos-1.0.0-beta.2-arm64.hap`，2,378,585,801 字节
- SHA-256 `f9eb25a509028492a721f26979c8760b702cb52bef9b42e94f6751cea59f662b`

## 这一版新增

### 和 Steam 好友联机

以前只有 ENet 直连：对端要加启动参数，且无法用游戏自带的"加入好友"界面。
这一版把 `Steamworks.NET` 换成一个同名替代程序集，把 Steam 调用转发到 PC 上的
`HstsRelay`，由 PC 上的真 Steam 客户端替你进大厅、连 P2P、转发字节。

好友那边**什么都不用改**：正常开多人大厅等人，你在"多人模式 → 加入好友"里就能
看到他的房间。

细节与 PC 端搭建步骤：[`docs/STEAM-BRIDGE.md`](STEAM-BRIDGE.md)。PC 端只要一个 exe：
解压后双击 `HstsRelay.exe`，它会自己找游戏目录、取用游戏自带的 Steam 库文件、
打印局域网地址，窗口保持开着即可。

- 中转地址有三种来源：编译期 `HSTS_MP_HOST` → `<filesDir>/mp_host.txt` →
  应用内面板。这个发行包**不内置任何地址**，请用面板填。
- 面板入口：主界面左上角「联机」，可填地址、测连通、保存（重启游戏生效）。
- 没有中转时游戏照常启动，Steam 相关功能显示为不可用，不影响单机。

### 修复

- **开发者控制台又失效**：开启 Steam 后存档根从 `user://default/` 变成
  `user://steam/<steamid>/`，而注入 `"full_console": true` 只覆盖了旧的目录。
  现在递归扫所有 `settings.save`。
- **版本号显示 UNKNOWN**：`release_info.json` 现在打进包内（`res://`），
  版本随安装的游戏自动变化。
- **加入房间被拒（branch 不匹配）**：移植版如实上报 `public-beta` 分支。

## 装

```bash
hdc install StS2-Ohos-1.0.0-beta.2-arm64.hap
```

覆盖安装同包名同签名的旧版不需要卸载，存档保留。存档位置：
`…/files/steam/<steamid>/`（启用过 Steam）或 `…/files/default/`。

## 已知限制

- **必须好友开房**：桌面端的"加入"路径把 `127.0.0.1:33771` 写死，Windows 玩家
  无法被指向别的地址，所以只有这个移植版能加入。方向固定为「好友当主机」。
- 启用 Steam 后存档根变为 `user://steam/<steamid>/`，与不启用时的
  `user://default/` 不互通。
- 一局之内不要开关中转（Steam 初始化只在启动时判断一次）。
- 首次出现的界面/动画仍可能卡顿（Vulkan 管线首帧编译），管线缓存会随游玩改善。
- 触摸板/触屏都只是鼠标的替身，游戏内的手柄提示不会出现。
