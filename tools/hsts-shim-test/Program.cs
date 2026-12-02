// Program.cs -- drives the shim exactly the way the game does, on the PC.
//
// A HAP build costs twenty minutes of AOT and a 2.4 GB install; a mistake in the
// relay protocol shows up there as "Steam is not initialized" with no further
// information. This harness links the same Steamworks.NET replacement the port
// ships and walks the same call sequence -- init, friends, join lobby, connect,
// receive -- so protocol and shim bugs surface in seconds.
//
// Only device-specific things (sandbox paths, environment, native interop) need
// the device.
//
//   HstsRelay.exe serve 33772            (in one shell)
//   dotnet run --project tools/hsts-shim-test            (in another)
//   dotnet run --project tools/hsts-shim-test -- <lobbyId>
//
// MIT license; see LICENSE.

using Steamworks;

Console.OutputEncoding = System.Text.Encoding.UTF8;

// The shim reads the same variable the port gets from the host.
Environment.SetEnvironmentVariable("HSTS_MP_HOST",
    args.Length > 1 ? args[0] : "127.0.0.1");

Console.WriteLine("== init");
if (SteamAPI.IsSteamRunning()) Console.WriteLine("   IsSteamRunning  true");
var result = SteamAPI.InitEx(out var initError);
Console.WriteLine($"   InitEx          {result} {initError}");
if (result != ESteamAPIInitResult.k_ESteamAPIInitResult_OK) return 1;

Console.WriteLine($"   steam id        {SteamUser.GetSteamID().m_SteamID}");
Console.WriteLine($"   persona         {SteamFriends.GetPersonaName()}");

Console.WriteLine("== friends");
Pump(30);
int friends = SteamFriends.GetFriendCount(EFriendFlags.k_EFriendFlagImmediate);
Console.WriteLine($"   count           {friends}");

ulong lobbyId = 0, ownerId = 0;
for (int i = 0; i < friends; i++)
{
    var friend = SteamFriends.GetFriendByIndex(i, EFriendFlags.k_EFriendFlagImmediate);
    if (!SteamFriends.GetFriendGamePlayed(friend, out var info)) continue;
    if (info.m_gameID.m_GameID != 2868840) continue;

    var lobby = info.m_steamIDLobby;
    Console.WriteLine($"   {SteamFriends.GetFriendPersonaName(friend),-20} " +
                      $"lobby={(lobby.IsValid() ? lobby.m_SteamID.ToString() : "-")}");
    if (lobby.IsValid() && lobbyId == 0)
    {
        lobbyId = lobby.m_SteamID;
        ownerId = friend.m_SteamID;
    }
}

if (args.Length > 0 && ulong.TryParse(args[0], out var explicitLobby)) lobbyId = explicitLobby;
if (lobbyId == 0)
{
    Console.WriteLine("   no joinable lobby found; pass a lobby id to continue");
    SteamAPI.Shutdown();
    return 0;
}

Console.WriteLine($"== join lobby {lobbyId}");
// The game issues the call on a task and registers the CallResult a few
// instructions later, so registration always loses a race with the reply on the
// next frame. Reproduce that gap deliberately: a shim that only works when the
// handler is already registered will hang here instead of on the device.
var lobbyCall = SteamMatchmaking.JoinLobby(new CSteamID(lobbyId));
Pump(12);
// Exactly what the game does, null delegate included.
var entered = CallResult<LobbyEnter_t>.Create(
    (ev, io) => Console.WriteLine($"   LobbyEnter      response={ev.m_EChatRoomEnterResponse} io={io}"));
entered.Set(lobbyCall, null);

Pump(40);

var owner = SteamMatchmaking.GetLobbyOwner(new CSteamID(lobbyId));
int members = SteamMatchmaking.GetNumLobbyMembers(new CSteamID(lobbyId));
Console.WriteLine($"   owner           {owner.m_SteamID}");
Console.WriteLine($"   members         {members}");
for (int i = 0; i < members; i++)
    Console.WriteLine($"     {SteamMatchmaking.GetLobbyMemberByIndex(new CSteamID(lobbyId), i).m_SteamID}");

if (!owner.m_SteamID.Equals(0UL)) ownerId = owner.m_SteamID;

Console.WriteLine($"== connect to {ownerId}");
bool connected = false;
var status = new Callback<SteamNetConnectionStatusChangedCallback_t>(ev =>
{
    Console.WriteLine($"   conn state      {ev.m_eOldState} -> {ev.m_info.m_eState} " +
                      $"{ev.m_info.m_szEndDebug}");
    if (ev.m_info.m_eState == ESteamNetworkingConnectionState.k_ESteamNetworkingConnectionState_Connected)
        connected = true;
});

var identity = new SteamNetworkingIdentity();
identity.SetSteamID(new CSteamID(ownerId));
var conn = SteamNetworkingSockets.ConnectP2P(ref identity, 0, 0, Array.Empty<SteamNetworkingConfigValue_t>());
Console.WriteLine($"   handle          {conn.m_HSteamNetConnection}");

for (int i = 0; i < 300 && !connected; i++) Pump(1);

if (connected)
{
    Console.WriteLine("== receive");
    for (int i = 0; i < 100; i++)
    {
        Pump(1);
        if (Drain(conn) > 0) break;
    }

    Console.WriteLine("== send a probe");
    var probe = System.Text.Encoding.ASCII.GetBytes("HSTS-PROBE");
    var handle = System.Runtime.InteropServices.Marshal.AllocHGlobal(probe.Length);
    System.Runtime.InteropServices.Marshal.Copy(probe, 0, handle, probe.Length);
    var sent = SteamNetworkingSockets.SendMessageToConnection(conn, handle, (uint)probe.Length, 8, out _);
    System.Runtime.InteropServices.Marshal.FreeHGlobal(handle);
    Console.WriteLine($"   sent            {sent}");

    for (int i = 0; i < 100; i++) { Pump(1); Drain(conn); }
}

SteamNetworkingSockets.CloseConnection(conn, 0, "test done", false);
status.Dispose();
SteamAPI.Shutdown();
Console.WriteLine("== done");
return 0;

void Pump(int frames)
{
    for (int i = 0; i < frames; i++)
    {
        SteamAPI.RunCallbacks();
        Thread.Sleep(12);
    }
}

int Drain(HSteamNetConnection connection)
{
    var messages = new IntPtr[16];
    int n = SteamNetworkingSockets.ReceiveMessagesOnConnection(connection, messages, messages.Length);
    for (int i = 0; i < n; i++)
    {
        // Exactly what SteamUtil.ProcessMessages does: the pointer is an
        // unmanaged SteamNetworkingMessage_t, not the payload. If the shim hands
        // back anything else, this line reproduces the device's access violation.
        var msg = System.Runtime.InteropServices.Marshal.PtrToStructure<SteamNetworkingMessage_t>(messages[i]);
        var data = new byte[msg.m_cbSize];
        System.Runtime.InteropServices.Marshal.Copy(msg.m_pData, data, 0, data.Length);

        Console.WriteLine($"   <- {msg.m_cbSize} bytes ch{msg.m_nChannel} flags{msg.m_nFlags} " +
                          BitConverter.ToString(data, 0, Math.Min(48, data.Length)).Replace("-", " "));
        SteamNetworkingMessage_t.Release(messages[i]);
    }
    return n;
}
