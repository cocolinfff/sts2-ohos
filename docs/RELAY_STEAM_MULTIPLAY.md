# RELAY_STEAM_MULTIPLAY.md — 好友留在 Steam，鸿蒙 PC 经中转接入

> 状态：**已实现**，实测可通过中转加入 Steam 好友的房间并能准备开局（2026-12-02）。
> 本文是当时的可行性评估与设计推导，保留作为决策记录；落地后的结构、构建步骤、
> 协议和排错请以 [`STEAM-BRIDGE.md`](STEAM-BRIDGE.md) 为准。
> 定位：本文只覆盖"和 Steam 正版好友联机"这一条路。单机/两人自娱的 ENet 直连路径
> （`--fastmp` + 地址可配置）已在 `docs/HOST.md` 之外另行评估，不属本文范围。

## 1. 目标与非目标

**目标**

1. 好友端**保持 Steam 传输**：照常 `CreateLobby(k_ELobbyTypeFriendsOnly, 4)`、照常发邀请、
   照常从好友列表点进来。**好友不改游戏、不加启动参数、不装任何东西。**
2. 鸿蒙 PC 上跑我们移植的客户端（NativeAOT `sts2.so` + patched PCK + `libgodot.so`），
   正常参与同一局对局（抽牌/出牌/遗物/存读档）。
3. 我们这侧只允许"构建期改动"（`scripts/weave-and-aot.sh` 里的 Mono.Cecil 织入），
   运行时不依赖 Steam。

**非目标（明确不做）**

- 不在鸿蒙侧实现 Steam 兼容层 / `steam_api`（判定见 §2.1，工程上不成立）。
- 不逆向 SDR（Steam Datagram Relay）协议。
- 不改动 `sts2.dll` / `GodotSharp.dll` / `SlayTheSpire2.pck` 的原始字节（三条硬约束之一）。
- 不做 Steam 大厅 UI 的镜像（好友端大厅照常，我们这边通过"房间号"进）。

## 2. 判定

### 2.1 为什么排除"鸿蒙侧 Steam 兼容层"

| 事实 | 后果 |
|---|---|
| `steam_api64.dll` / `libsteam_api.so` 内部只是**本机 Steam 客户端的 IPC 垫片**（Windows 命名管道、Linux unix socket），真正工作在 `steamclient64.dll` / `steamclient.so` 与 Valve 后端 | 没有 Steam 客户端在跑，`SteamAPI.InitEx()` 直接返回 `k_ESteamAPIInitResult_NoSteamClient` |
| Steamworks SDK **不含**该垫片源码，`redistributable_bin` 只有 win/linux x64 预编译 | "编译一个 arm64 `steam_api`"不存在可行路径 |
| 因此"兼容层"= 重写 Steam 客户端：CM(WebSocket+protobuf) 登录/2FA、所有权上报、好友、大厅、`SteamNetworkingSockets` | SteamKit2 只覆盖前几项（且无官方大厅 API） |
| `SteamNetworkingSockets` 的 P2P 依赖 Valve 下发的 **Steam Datagram 证书 + POP 列表 + 中继公钥**，以及 SDR 隧道加密 | `GameNetworkingSockets`（开源）明确进不了 SDR；SDR **无任何公开实现** |

⇒ 天花板不在工程量，在 Valve 的私有中继协议。**排除。**

### 2.2 为什么"Steam 层放 Windows 做桥"成立

关键洞察：**游戏的传输层是无状态字节管道**，游戏层的一切（握手、`PeerVersionInfo`、
`ChecksumTracker`、所有 `NetMessage`）都只是字节，可以逐包透传。

```
NetMessageBus → 序列化字节 → NetHost / NetClient → 传输实现
                                  ├─ SteamHost / SteamClient   (SteamNetworkingSockets)
                                  └─ ENetHost / ENetClient     (Godot 内建 ENet)
```

`NetHost` / `NetClient` 只暴露 `Send*` 与 `OnPacketReceived(senderId, bytes, mode, channel)`，
所以桥只需要实现这两个抽象类并把字节往对面送，**不需要 `NetHostGameService`、
不需要懂游戏逻辑、不需要渲染**。

## 3. 拓扑与数据路径

```
[鸿蒙 PC]
  游戏 client (ENetClient)
    ├ 目标地址：127.0.0.1:33771  ← 游戏内硬编码，正好是"本地桥"挂载点
    └ netId    ：--clientId=<桥账号的 SteamID64>
        │ UDP
        ▼
[HAP 内 UDP 桥]（runtime/cpp 新增，~150 行 C）
    ├ 监听 127.0.0.1:33771
    └ 转发到 <你的 Windows PC>:33772
        │ 家庭局域网
        ▼
[Windows PC：relay 进程]
    ├ UDP 中继 33772 ──► ENetHost(33771)      ← 面向设备，纯字节
    └ SteamClient ──► JoinLobby(lobbyId) → ConnectP2P(lobbyOwner)
        │ Steam P2P（SDR / ICE，Valve 自己的网络）
        ▼
[好友 Windows：游戏 host]
    SteamHost，maxPlayers=4，FriendsOnly 大厅，邀请照常
```

数据路径上"多一跳"：设备 →（LAN）→ 桥 →（Steam SDR）→ 好友。回合制游戏无感。

**为什么 HAP 内还要一个 UDP 桥**：游戏客户端地址硬编码 `127.0.0.1:33771`
（`NJoinFriendScreen.FastMpJoin`），桥正好可以监听这个地址，从而**游戏本体零改动**。
若不愿写 C，也可退化为织入补丁把目标地址从 `_cl_` 读（见 §6.2）。

## 4. 为什么可行：已核实的代码事实

全部来自对 Steam 版 `sts2.dll`（9.7 MB IL）的反编译，复现命令见附录 B。

| # | 事实 | 出处（反编译路径） | 对桥的意义 |
|---|---|---|---|
| F1 | `SteamClient.ConnectToLobby(ulong lobbyId)` 是 **public**，内部 `JoinLobby → GetLobbyOwner → ConnectP2P` | `Multiplayer.Transport.Steam/SteamClient.cs:70-91` | 桥只需要一个 **lobby ID（64 位数字，可当文本发）**；无需好友列表、无需邀请回调 |
| F2 | `SteamHost` 在 `Connecting` 状态检查 `IsInLobby(remote)`，不在大厅就 `CloseConnectionAndRemove` | `SteamHost.cs:107-112` | 桥账号**必须**先 join 大厅，不能只 `ConnectP2P` |
| F3 | `SteamHost.NetId = SteamUser.GetSteamID().m_SteamID`；`ConnectedPeerIds` = `identityRemote.GetSteamID64()` | `SteamHost.cs:37,41` | **好友 host 的 netId = 好友的 SteamID64**；peerId = 桥账号 SteamID64 |
| F4 | `SteamClient.NetId = SteamUser.GetSteamID()`；`HostNetId = lobbyOwner` | `SteamClient.cs:38-40` | 桥面向 Steam 的身份就是它登录的账号 |
| F5 | `SteamClient.Update()` = `SteamUtil.ProcessMessages(conn, handler, logger)` | `SteamClient.cs:171-174` | 桥只需按帧调 `Update()` + 自己的 `SteamAPI.RunCallbacks()` 泵 |
| F6 | `SteamClient` / `NetClient` / `NetHost` **不引用 `Godot`**（usings 仅 System / Steamworks / Logging / Entities / Platform.Steam） | 三个文件头部 | 桥可以是**纯 .NET 控制台程序**，不需要 Godot 引擎 |
| F7 | `SteamClient` 不引用 `SteamInitializer`（后者签名是 `Initialize(Node)`，需要 Godot 节点） | grep 无命中 | 桥自己做 `SteamAPI.InitEx` + `RunCallbacks`，不复用游戏的初始化 |
| F8 | `ENetHost.NetId => 1uL`；`ENetClient.HostNetId => 1uL`；`ENetClient` 收包时 `OnPacketReceived(1uL, ...)` | `ENetHost.cs:46`、`ENetClient.cs:31,188` | **三处硬编码的 1，必须与好友 SteamID 对齐**（§5） |
| F9 | `NetClientGameService` 用 `HostNetId` 校验入站包来源、发起握手 | `NetClientGameService.cs:76,113,143` | netId 不是"可选美化"，错了直接断 |
| F10 | 传输模式映射：`Reliable ↔ ENet flags 1 / Steam flags 8`；`Unreliable ↔ 8 / 0` | `ENetUtil.cs:7-28`、`SteamUtil.cs:12-33` | 桥需按 `NetTransferMode` 双向翻译，不能一律 reliable（会改变语义/延迟特征） |
| F11 | 玩家 netId 出现在应用层消息里（`InitialGameInfoMessage`、`PeerInputMessage`、玩家列表） | `Multiplayer.Messages.*`、`Entities.Multiplayer.Player` | 全链路 netId 必须一致，桥才能是哑管道 |
| F12 | `SteamHost.StartHost` = `CreateLobby(k_ELobbyTypeFriendsOnly, maxPlayers)` | `SteamHost.cs:52-58` | 桥账号必须是好友的**好友** |

## 5. 关键设计：netId 全链路对齐

这是让桥保持"哑管道"（300 行而不是 3000 行）的唯一前提。

设好友 SteamID64 = `F`，桥账号 SteamID64 = `B`（建议就用你自己的账号）。

| 位置 | 好友 host 眼中的值 | 设备（鸿蒙端）必须认为的值 |
|---|---|---|
| host netId | `F`（F3） | `HostNetId = F`（改 F8 的三处） |
| 我方玩家 netId | `B`（F3 的 peerId） | `NetId = B`（`--clientId=B`） |

对齐后：

- 好友 host 发往 `B` 的定向消息 → 桥的 `SteamClient` 收到 → 原样转给设备；
- 设备发出的包，payload 里自称 `B` → 好友 host 正常路由；
- 应用层握手（`HandshakeManager` magic `"STS2"`）、`PeerVersionInfo`、`ChecksumTracker`
  **全部透传**，不起第二个实例。

替代方案（**不采用**）：在桥里翻译 netId。netId 埋在序列化结构内部（F11），
无法通用重写，只能终止游戏服务层（`NetHostGameService`/`NetClientGameService`），
复杂度翻倍且与游戏版本强耦合。

## 6. 组件规格

### 6.1 Windows 桥（`tools/steamrelay`，新建）

**形态**：.NET 9 控制台程序（可用现成 `dotnet` 工具链），引用 Steam 版安装目录里的
`sts2.dll` + `Steamworks.NET.dll` + `steam_api64.dll`（**不引用 `GodotSharp.dll`**，F6）。

**依赖**：ENet 侧用独立库（`ENet-CSharp` / `ENet.Managed`，NuGet）。Godot 的
`ENetConnection` 就是同源 libenet，协议一致。

**类骨架**

```csharp
// 1) Steam 侧：直接用游戏的 SteamClient（F1/F5）
sealed class BridgeClientHandler : INetClientHandler
{
    public Action<ulong, byte[], NetTransferMode, int> OnPacket;
    public void Initialize(NetClient client, PlatformType platformType) { }
    public void OnConnectedToHost() { /* 触发设备侧就绪 */ }
    public void OnDisconnectedFromHost(ulong hostNetId, NetErrorInfo info) { /* 断开设备 */ }
    public void OnPacketReceived(ulong senderId, byte[] b, NetTransferMode m, int ch)
        => OnPacket(senderId, b, m, ch);
}

sealed class BridgeHostHandler : INetHostHandler
{
    public Action<ulong> PeerConnected;
    public Action<ulong, NetErrorInfo> PeerDisconnected;
    public Action<NetErrorInfo> Disconnected;
    public Action<ulong, byte[], NetTransferMode, int> OnPacket;
    public void OnPeerConnected(ulong peerId) => PeerConnected?.Invoke(peerId);
    public void OnPeerDisconnected(ulong peerId, NetErrorInfo i) => PeerDisconnected?.Invoke(peerId, i);
    public void OnDisconnected(NetErrorInfo i) => Disconnected?.Invoke(i);
    public void OnPacketReceived(ulong senderId, byte[] b, NetTransferMode m, int ch)
        => OnPacket(senderId, b, m, ch);
}
```

**主循环（伪代码）**

```csharp
SteamAPI.InitEx(out var msg);                       // 需要 steam_appid.txt = 2868840
var steam = new SteamClient(new BridgeClientHandler());   // F4: NetId = 本账号
await steam.ConnectToLobby(BridgeConfig.LobbyId);         // F1: 绕开 initializer
var host  = new GameENetHost(new BridgeHostHandler());    // 独立 ENet: Listen(33771, 4)
host.NetId = FriendSteamId;   // 仅用于日志一致性；ENet 线协议不带 host id

// 设备 → 好友
host.OnPacket += (peerId, bytes, mode, ch) => steam.SendMessageToHost(bytes, bytes.Length, mode, ch);
// 好友 → 设备
steam.OnPacket += (sender, bytes, mode, ch) => host.SendMessageToClient(DeviceNetId, bytes, bytes.Length, mode, ch);

while (running)
{
    SteamAPI.RunCallbacks();   // 100 ms 一次（F7：自建泵）
    steam.Update();            // F5
    host.Service();            // 20–30 ms；ENet host service
    Thread.Sleep(5);
}
```

**要点**

- `DeviceNetId` 固定为 `BridgeConfig.DeviceNetId`（= 桥账号 SteamID64，§5）。
- 单向性：设备是唯一客户端，`SteamHost` 的 `SendMessageToAll` 只有一个 peer（桥），
  所以**不需要**实现多客户端扇出；若将来 4 人全走桥，按 peer 表扇出即可。
- `GetRawLobbyIdentifier()` 在 `SteamClient` 上返回 lobby ID 字符串，可用于把
  "房间号"回传给设备侧 UI。
- 不要复用 `SteamInitializer`（F7，它是 Godot `Node` 驱动）；也不要复用
  `NetClientGameService`（那是游戏层，会把桥变成第二个游戏实例）。

### 6.2 鸿蒙侧（构建期改动）

**A. ENetClient 的 host 身份（必须，三处）**

`patches/STS2Ohos/` 增加一个 patch 类，把：

1. `ENetClient.HostNetId` getter 的 `1uL` → `SwitchRuntime.HostNetId`（构建期常量或 `_cl_` 读取）；
2. `ENetClient.Update` 内 `OnPacketReceived(1uL, ...)` 的字面量 → `HostNetId`；
3. （可选）`ENetHost.NetId` 的 `1uL` → 可配置，仅自测用。

**B. 启动参数（`_cl_`，见 `docs/HOST.md`）**

```
--main-pack
/data/storage/el1/bundle/resources/rawfile/SlayTheSpire2.ohos.pck
--fastmp=join
--clientId=7656119xxxxxxxxxx     ← 桥账号 SteamID64（B）
--mp-ip=127.0.0.1                ← 若不做 HAP 内 UDP 桥，这里填中转地址
--mp-port=33771
```

> 注意：`FastMpJoin` 只读 `clientId`，**不读** `--mp-ip`；地址要么由 HAP 内桥在
> `127.0.0.1:33771` 上兜住（推荐，零补丁），要么加一条读 `mp-ip/mp-port` 的织入。
> `--fastmp=join` 会让游戏跳过菜单直接进 join 流程（`NMainMenu.CheckCommandLineArgs`）。

**C. HAP 内 UDP 桥（推荐，`runtime/cpp/`）**

- 监听 `127.0.0.1:33771`，把每个数据报原样转发到 `<WindowsPC>:33772`，反向亦然；
- 单会话即可（一个设备 = 一个客户端 = 一个源端口），无需 peer 表；
- 复用现有证据通道：hilog + `stdout.log`/`stderr.log` + `crash_guard`；
- 需要 `ohos.permission.INTERNET`。

### 6.3 好友侧（零改动）

- Steam 里照常开房、照常邀请；大厅类型 `FriendsOnly`（F12）。
- 好友**必须**把桥账号加为好友（F12 + F2）。
- 好友若愿意，可在 Steam 好友列表里看到桥账号（就是你的账号）"正在玩 Slay the Spire 2"。

## 7. 时序（一把完整的加入）

```
设备                     桥                        好友 host
 |  _cl_ 启动              |  SteamAPI.InitEx        |  CreateLobby(FriendsOnly,4)
 |  FastMpJoin             |  JoinLobby(lobbyId)     |
 |  ENet Connect (LAN)     |  ---------------------> |  (大厅成员校验, F2)
 |                        |  ConnectP2P(owner=F)    |
 |                        |  <====================> |  AcceptConnection
 |  ENetHandshakeRequest  |                         |
 |  (netId=B)             |  HandshakeResponse(B)   |
 |  <---------------------|                         |
 |  HandshakeManager      |  magic"STS2" +          |
 |  (HostNetId=B/F)       |  PeerVersionInfo(F)     |  version / idDatabaseHash / mods 校验
 |  <---------------------|<----------------------- |
 |  InitialGameInfoMessage(lobby)                   |
 |  <---------------------|<----------------------- |
 |  ... 正常对局，全部字节透传 ...                   |
```

## 8. 前置条件与配置

| 项 | 值 / 说明 |
|---|---|
| 桥账号 | 拥有游戏（或家庭共享）+ **与好友互为好友**；建议用你自己的账号，好友看到的就是你 |
| `steam_appid.txt` | 桥工作目录下写 `2868840`（`SteamAPI.InitEx` 需要） |
| Steam 客户端 | 桥所在 Windows 必须运行并登录（`steam_api` 是 IPC 垫片） |
| lobby ID | 好友开房后从 `GetRawLobbyIdentifier()` 或好友分享的 64 位数字得到 |
| 大厅类型 | `FriendsOnly`；桥账号非好友会 `k_EChatRoomEnterResponseNotAllowed` |
| 版本 | 桥、设备、好友三者 `sts2.dll` 版本必须一致（`PeerVersionInfo.version` 严格比较） |
| 端口 | 设备侧 33771（游戏硬编码）；中转侧 33772 可自选（UDP） |

## 9. 容量、延迟、带宽

- 好友 host 上限 4（`CreateLobby(..., maxPlayers)` / `StartENetHost(..., 4)`）；
  桥占 1 个 lobby 位 ⇒ 实际可用「好友 + 你 + 2 人」。
- 数据量：回合制同步消息，峰值是开局 `InitialGameInfoMessage`（含种子/牌组）与
  combat 同步包，量级百 KB 以内；平时 < 10 KB/s。
- 延迟：设备→LAN（<2 ms）→桥→SDR（同城 10–40 ms）→好友；对回合制无影响。

## 10. 风险

| 风险 | 影响 | 缓解 |
|---|---|---|
| 桥与游戏版本强耦合（`"STS2"` 握手、消息格式） | 游戏一更新桥即失效 | 桥随 `sts2.lock.json` 一起钉版本；CI 里跑一次 §11 阶段 1 |
| 桥是单点 | 桥崩 = 断线 | 桥常驻 + 自动重启 + 设备侧依赖游戏自带 rejoin 流程 |
| `sts2.dll` 需要 `steam_api64.dll` | 桥必须跑在 Windows（不能 Linux/容器） | 接受；或用 Proton 但 IPC 垫片对 Steam 客户端的位置敏感 |
| Steam 条款 | 桥是"用你的账号当端点做字节转发"，不是伪造 | 只用自有账号 + 好友之间；不公开传播 |
| netId 对齐一旦失手 | 表现为"能连上但立刻断" | §11 阶段 1 的日志判读（`NetClientGameService` 会打 sender 不匹配） |
| ENet 侧库差异（MTU/分片/超时） | 偶发丢线 | 用同源 libenet；对 `SetTimeout` 与 `PeerDisconnect` 行为做对拍 |
| 明文 | 桥可见全部游戏流量 | 内网 + 自用，不做加固 |

## 11. 验收计划（每阶段独立可判读）

**阶段 0（0 代码）：证明游戏本身能跨传输**
- 两台 Windows，`A: --fastmp=host_standard`，`B: --fastmp=join`（`B` 起一个
  `socat`/自写 UDP 转发把 `127.0.0.1:33771` 指到 `A`）。
- 判读：能进大厅、能开局。**这一步不涉及 Steam、不涉及桥**，只验证 ENet 路径可用。

**阶段 1（纯 Windows，不含设备）：桥的管道**
- 好友原样 Steam 开房 → 桥 join lobby → 阶段 0 里那个 ENet client 连桥。
- 判读三件：桥日志里 `JoinLobby` 成功、`ConnectP2P` 成功、设备侧进大厅；
  对局中 `ChecksumTracker` 无 divergence。
- **这是整个方案的 Go / No-Go 里程碑。**

**阶段 2：换设备**
- 鸿蒙 HAP（`--clientId=B` + §6.2 的 patch + HAP 内 UDP 桥）替换阶段 1 的 client。
- 判读：hilog 里能看到 ENet connect / handshake / `InitialGameInfoMessage`。

**阶段 3（可选）：体验**
- 房间号输入框（读 `GetRawLobbyIdentifier`）、一键拉起桥、断线重连、桥账号头像/名字。

## 12. 待决问题

1. **桥账号是否必须拥有游戏**：`SteamAPI.InitEx` 不校验所有权，但 `CreateLobby`/`JoinLobby`
   是 appid 域内的服务端调用，是否校验所有权需实测（大概率不校验，大厅层只校验 appid + 好友关系）。
2. **`FriendsOnly` 大厅能否被非好友 join**：目前按"不能"设计，故桥账号必须是好友。
   若实测可 join，则可放宽（用第二个小号做桥）。
3. **设备侧能否直接 join 好友的 `FriendsOnly` 大厅**（不经过桥的 `SteamClient`）：
   不需要，绕开 Steam 之后大厅只用于好友端的匹配，桥是唯一 Steam 端点。
4. **`ENetClient` 三处 `1uL` 的最小改法**：直接改常量（Cecil 重写 `ldc.i4.1`）还是改 getter
   读静态字段，取决于 `patches/STS2Ohos` 现有的 `SwitchPrefix/SwitchReplace` 能覆盖到什么粒度；
   建议先做常量重写，最省事。
5. **桥是否需要处理 `SetHostIsClosed`**：好友 host 可能在大厅满员时切
   `k_ELobbyTypePrivate`，对桥无影响（已在厅内）。

## 附录 A：已核实的代码位置（反编译产物）

| 文件 | 关键行 |
|---|---|
| `MegaCrit.Sts2.Core.Multiplayer.Transport.Steam/SteamHost.cs` | 37 `NetId`、41 `ConnectedPeerIds`、52-58 `CreateLobby`、107-112 大厅成员校验 |
| `.../SteamClient.cs` | 38 `NetId`、40 `HostNetId`、70-91 `ConnectToLobby`、171-174 `Update` |
| `.../SteamUtil.cs` | 12-33 传输模式映射、35-40 `ToNetId` |
| `MegaCrit.Sts2.Core.Multiplayer.Transport/NetHost.cs` | 16-87 抽象面（10 个成员） |
| `MegaCrit.Sts2.Core.Multiplayer.Transport/NetClient.cs` | 15-60 抽象面（6 个成员） |
| `MegaCrit.Sts2.Core.Multiplayer.Transport/INetHandler.cs` | `OnPacketReceived(ulong, byte[], NetTransferMode, int)` |
| `.../Transport.ENet/ENetHost.cs` | 46 `NetId => 1uL`、`StartHost(ushort,int)` |
| `.../Transport.ENet/ENetClient.cs` | 31 `HostNetId => 1uL`、188 `OnPacketReceived(1uL, ...)`、`ConnectToHost(netId, ip, port)` |
| `MegaCrit.Sts2.Core.Multiplayer/NetClientGameService.cs` | 76、113、143 `HostNetId` 校验/握手 |
| `MegaCrit.Sts2.Core.Nodes.Screens.MainMenu/NJoinFriendScreen.cs` | `FastMpJoin` 硬编码 `127.0.0.1:33771`、`clientId` 参数 |
| `MegaCrit.Sts2.Core.Nodes.Screens.MainMenu/NMultiplayerSubmenu.cs` | `platformType = Steam?…:None` → `StartENetHost(33771, 4)` |
| `MegaCrit.Sts2.Core.Multiplayer.Connection/SteamClientConnectionInitializer.cs` | 17-31 `FromPlayer` / `FromLobby`（桥**不用**，直接调 `SteamClient.ConnectToLobby`） |

## 附录 B：反编译复现（只读，不改游戏目录）

```bash
ilspycmd -p -o /tmp/sts2dec \
  "D:/SteamLibrary/steamapps/common/Slay the Spire 2/data_sts2_windows_x86_64/sts2.dll"
```
（`ilspycmd` 在 `~/.dotnet/tools`；上次反编译版本 9.1.0，产物约 28 MB / 6643 类型。）

## 附录 C：参数表（设备侧 `_cl_`）

| 参数 | 现状 | 本文需要 |
|---|---|---|
| `--main-pack` | 已用（`scripts/stage_payload.py`） | 不变 |
| `--fastmp` | 游戏自带（`host*` / `load` / `join`） | 用 `join` 直进 join 流程；`host_standard` 用于阶段 0 自测 |
| `--clientId` | 游戏自带（`FastMpJoin` 读，默认 1000） | **必填 = 桥账号 SteamID64** |
| `--mp-ip` / `--mp-port` | **不存在** | 仅在"不做 HAP 内 UDP 桥"时才需新增织入 |
