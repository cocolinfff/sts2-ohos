# Steam multiplayer bridge

Slay the Spire 2's co-op runs over Steam: lobbies, friend lists and peer-to-peer
connections all come from the Steam client, which does not exist on HarmonyOS.
This bridge supplies one by proxy — a small program on a PC answers every
`Steamworks` call the handheld makes, and carries the game traffic to whichever
Steam friend is hosting.

The friend changes nothing. They host a normal lobby, exactly as they would for
another PC player.

```
MateBook (the port)                    Windows PC (relay)              Steam friend
  game → Steamworks.NET ?? → TCP  ──►  HstsRelay.exe  ── Steam ──►     hosts a lobby
          (a replacement assembly)      (real Steam client)            and plays
```

## Why it can work at all

`sts2.dll` touches 178 members of `Steamworks.NET` across 55 types. Of those, the
multiplayer path needs about two dozen:

| Purpose | Calls |
|---|---|
| Init | `SteamAPI.InitEx` / `IsSteamRunning` / `RunCallbacks` |
| Friends | `GetFriendCount` / `GetFriendByIndex` / `GetFriendPersonaName` / `GetFriendGamePlayed` |
| Lobby | `CreateLobby` / `JoinLobby` / `LeaveLobby` / `GetLobbyOwner` / `GetNumLobbyMembers` / `GetLobbyMemberByIndex` |
| Transport | `ConnectP2P` / `SendMessageToConnection` / `ReceiveMessagesOnConnection` / `CloseConnection` |

Everything else (cloud saves, achievements, UGC, input) is stubbed. That is small
enough to replace the library outright instead of patching call sites.

## Pieces

| Path | Role |
|---|---|
| `tools/hsts-shim/` | Drop-in `Steamworks.NET.dll`: same assembly name, version 1.0.0.0, no strong name. Declarations are generated from the real DLL; the ~24 members that do something are hand-written. |
| `tools/hsts-relay/` | The PC side. Owns the real Steam client and the lobby/P2P session. |
| `tools/hsts-shim-test/` | Drives the shim exactly like the game does, on the PC, in seconds. |
| `scripts/build_shim.py` | Emits the declarations (`StS2Patcher --emit-shim`), builds the shim, bakes the relay address. |
| `scripts/weave-and-aot.sh` | Swaps the shim in before NativeAOT, so `sts2.so` ships with it. |

The shim is compiled into `sts2.so`, so changing it means rebuilding that native
image. Change the relay freely — it costs nothing.

## Protocol

One TCP connection, port 33772, little-endian frames of
`[u8 type][u32 length][payload]`:

| Type | Direction | Payload |
|---|---|---|
| 1 Request | port → relay | `u32 id, u8 op, args` |
| 2 Reply | relay → port | `u32 id, bool error, body` |
| 3 Data | both | `u32 conn, i32 channel, i32 flags, bytes` |
| 4 Event | relay → port | `u8 kind` (connection state changes) |

Requests are executed on the relay's *Steam thread* — the thread that calls
`SteamAPI.RunCallbacks` — so the order Steam sees matches the order the game
issued: join lobby, connect, send.

## Getting it running

```bash
# once, and again whenever the game version changes
python scripts/build_shim.py --regenerate

# each build
python scripts/build_shim.py          # bakes HSTS_MP_HOST into the shim
wsl -e bash scripts/weave-and-aot.sh  # swaps the shim in, then NativeAOT
```

On the PC, the user-facing form is a single exe:

```powershell
python scripts\pack_relay.py      # -> build/relay/HstsRelay-win-x64.zip
```

Unzip, double-click `HstsRelay.exe` (36 MB, self-contained, no .NET needed). It:

1. finds the game install (Steam's `libraryfolders.vdf`, `STS2_DIR`, or `--game`),
2. copies `Steamworks.NET.dll` and `steam_api64.dll` from that install next to
   itself (they are never redistributed: a stale copy would talk the wrong
   protocol after a game update),
3. prints every LAN address it can be reached on,
4. adds a firewall rule for TCP 33772 when run as administrator,
5. serves until closed.

Detection walks `--game`, `STS2_DIR`, a remembered `game_dir.txt`, then Steam's
own `libraryfolders.vdf` and the two default install paths. When all of that
fails it asks for a folder — drag-and-drop works — and remembers the answer.

| Command | Purpose |
|---|---|
| `HstsRelay.exe` | serve on 33772 (the double-click default) |
| `HstsRelay.exe --game <dir> serve [port]` | point it at an install by hand |
| `HstsRelay.exe --port 34000` | listen elsewhere (shim side must match) |
| `HstsRelay.exe friends` | list friends, whether they are in StS2, their lobby |
| `HstsRelay.exe watch [s]` | poll that list |
| `HstsRelay.exe lobby <id>` / `probe <id>` | inspect a lobby / join and connect |
| `HstsRelay.exe --help` | the same list |

From source, the same thing:

```powershell
cd tools\hsts-relay
$env:STS2_DIR = "D:\SteamLibrary\steamapps\common\Slay the Spire 2"
dotnet run -c Release            # serve 33772
dotnet run -c Release -- friends # or any dev mode
```

Steam must be running and logged in, on an account that owns the game; the game
itself must be closed, because two Steam clients on one account fight each other.

On the handheld, the address comes from `HSTS_MP_HOST` (baked at build time),
`<filesDir>/mp_host.txt`, or the in-app panel behind the **联机** button, which
also tests reachability. A release build bakes no address on purpose — the panel
is the only way to set one, so a stranger's install never points at the author's
LAN.

## Verifying without a device

```powershell
.\HstsRelay.exe serve 33772                  # one shell
dotnet run --project tools/hsts-shim-test    # another
```

The harness walks init → friends → join lobby → connect → receive, using the
same `CallResult<T>.Create(handler)` + `Set(call, null)` sequence the game uses,
and prints the host's handshake bytes. Every shim bug so far was reproducible
here in under a minute.

## Limits worth knowing

- **The friend must host.** The desktop join path hardcodes `127.0.0.1:33771`
  (`NJoinFriendScreen.FastMpJoin`), so a Windows player cannot be pointed at an
  address; only this port can join. Co-op therefore always means "friend hosts".
- **The relay looks like a lobby member.** StS2 closes connections from peers that
  are not in the lobby ("Player is not in the lobby!", reason 1205), so the relay
  joins and stays. The friend's client shows the PC's Steam account as the joiner,
  but only one player is in the room.
- **Saves move.** With Steam available the game writes to
  `user://steam/<steamid>/`, so progress made without the relay is not visible
  with it (and vice versa).
- **Same build, no mods.** The host compares version, branch, model database hash
  and mod list; the port reports the branch `public-beta` (see
  `patches/STS2Ohos/BranchPatches.cs`) and reads its version from the pack's
  `release_info.json`.
- **One client per relay.** The relay serves a single device at a time.

## When it does not work

| Symptom | Where to look |
|---|---|
| Join screen empty | relay: `friends N, in app M, hosting K`; the game only lists friends whose `FriendGameInfo_t` has a valid lobby |
| Stuck on "connecting" | `<filesDir>/steam_shim.log` — relay request timeouts and callback exceptions land there |
| Crash on join | `crash.txt` + `stderr.log`; an access violation in `SteamUtil.ProcessMessages` means the shim returned a payload pointer where a `SteamNetworkingMessage_t` was expected |
| Version mismatch | host and port must be the same build; check `release_info.json` made it into the pack |
