// HstsRelay -- the PC half of the port's Steam bridge.
//
// The port has no Steam client, so `Steamworks.*` is served by a shim inside the
// game that talks to this process over the LAN. This process owns the real
// Steam connection (same account as the PC, launched out of Steam so no login
// prompt appears) and does the things the port cannot:
//
//   friends     read the friend list and their lobby ids
//   watch       poll it, so a phone-side join has somewhere to go
//   lobby <id>  join a lobby, print owner and members (discovery, then leave)
//   probe <id>  join, then ConnectP2P to the owner and report what arrives
//
// Everything here runs *before* the shim exists, because it answers the only
// question that decides whether the whole design works: can a second process on
// this PC see a friend's lobby and open a P2P connection to it?
//
// MIT license; see LICENSE.

using Steamworks;

namespace HstsRelay;

internal static class Program
{
    // Slay the Spire 2. Written to steam_appid.txt next to the exe as well, so
    // SteamAPI_Init works when launched directly instead of through Steam.
    private const uint AppId = 2868840;

    private static int Main(string[] args)
    {
        // Steam names are usually not ASCII; without this they arrive as
        // question marks in the console and cannot be matched to a person.
        Console.OutputEncoding = System.Text.Encoding.UTF8;

        // Locate the game and copy its Steam DLLs next to us first: this body
        // must not name a Steamworks type, or the JIT would need the assembly
        // before it exists here.
        if (!Runtime.Ensure(args)) return 1;

        return RunRelay(args);
    }

    /// <summary>Everything that talks to Steam. NoInlining keeps the boundary.</summary>
    [System.Runtime.CompilerServices.MethodImpl(
        System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
    private static int RunRelay(string[] args)
    {
        // Double-clicking the exe is the supported way to start the relay, so
        // that has to be the default rather than a mode you have to know.
        var mode = args.Length > 0 && !args[0].StartsWith("-") ? args[0] : "serve";

        if (!SteamAPI.Init())
        {
            Console.Error.WriteLine(
                "SteamAPI_Init failed. Is Steam running and logged in, and is " +
                "steam_appid.txt (" + AppId + ") next to HstsRelay.exe?");
            return 1;
        }

        Console.WriteLine($"relay steam id   {SteamUser.GetSteamID().m_SteamID}");
        Console.WriteLine($"relay persona    {SteamFriends.GetPersonaName()}");
        Console.WriteLine($"app id           {SteamUtils.GetAppID().m_AppId}");

        try
        {
            switch (mode)
            {
                case "friends":
                    DumpFriends(verbose: true);
                    break;
                case "watch":
                    Watch(args.Length > 1 ? int.Parse(args[1]) : 3);
                    break;
                case "lobby":
                    DumpLobby(new CSteamID(ulong.Parse(Require(args, 1))), connect: false);
                    break;
                case "diag":
                    Diag(new CSteamID(ulong.Parse(Require(args, 1))));
                    break;
                case "serve":
                    // The only mode the port ever talks to. Runs until killed.
                    RelayServer.Serve(PortArg(args));
                    break;
                case "help":
                case "--help":
                case "-h":
                    Usage();
                    break;
                case "probe":
                    DumpLobby(new CSteamID(ulong.Parse(Require(args, 1))), connect: true);
                    break;
                default:
                    Console.Error.WriteLine($"unknown mode '{mode}'");
                    return 2;
            }
        }
        finally
        {
            SteamAPI.Shutdown();
        }

        return 0;
    }

    /// <summary>Port for serve: "serve 34000", "--port 34000", or 33772.</summary>
    private static int PortArg(string[] args)
    {
        for (int i = 0; i < args.Length; i++)
        {
            if (args[i] is "--port" or "-p" && i + 1 < args.Length)
                return int.TryParse(args[i + 1], out var named) ? named : 33772;
            if (i > 0 && int.TryParse(args[i], out var bare)) return bare;
        }
        return 33772;
    }

    private static void Usage()
    {
        var lines = new[]
        {
            "HstsRelay -- Steam half of the port's multiplayer bridge.",
            "  HstsRelay.exe                       serve on 33772 (double-click default)",
            "  HstsRelay.exe serve [port]          same, explicit",
            "  HstsRelay.exe --game <dir> serve    use a game install found by hand",
            "  HstsRelay.exe friends               list friends and their lobbies",
            "  HstsRelay.exe watch [seconds]       poll the list",
            "  HstsRelay.exe lobby <id>            inspect a lobby",
            "  HstsRelay.exe probe <id>            join + connect, report traffic",
        };
        foreach (var line in lines) Console.WriteLine(line);
    }

    private static string Require(string[] args, int i)
        => i < args.Length ? args[i] : throw new ArgumentException($"missing argument {i}");

    private static void Pump(int frames = 8)
    {
        for (int i = 0; i < frames; i++)
        {
            SteamAPI.RunCallbacks();
            Thread.Sleep(10);
        }
    }

    /// <summary>
    /// Friends in a joinable state, plus a line per friend that matters. The
    /// port only ever needs the same three things: who, are they playing StS2,
    /// and which lobby.
    /// </summary>
    private static void DumpFriends(bool verbose)
    {
        int count = SteamFriends.GetFriendCount(EFriendFlags.k_EFriendFlagImmediate);
        Console.WriteLine($"friends          {count} immediate");

        int playing = 0;
        for (int i = 0; i < count; i++)
        {
            var friend = SteamFriends.GetFriendByIndex(i, EFriendFlags.k_EFriendFlagImmediate);
            if (!SteamFriends.GetFriendGamePlayed(friend, out var info)) continue;
            if (info.m_gameID.AppID().m_AppId != AppId) continue;

            playing++;
            var lobby = info.m_steamIDLobby;
            var state = SteamFriends.GetFriendPersonaState(friend);
            Console.WriteLine(
                $"  {SteamFriends.GetFriendPersonaName(friend),-24} " +
                $"state={state,-10} lobby={(lobby.IsValid() ? lobby.m_SteamID.ToString() : "-")}");

            if (verbose && lobby.IsValid())
            {
                // Lobby metadata decides whether the friend is hosting or just a
                // client: only the owner is a connect target.
                var owner = SteamMatchmaking.GetLobbyOwner(lobby);
                int members = SteamMatchmaking.GetNumLobbyMembers(lobby);
                Console.WriteLine(
                    $"      owner={owner.m_SteamID} members={members} " +
                    $"hosting={(owner == friend)}");
            }
        }

        if (playing == 0)
            Console.WriteLine("  (no friend is currently in Slay the Spire 2)");
    }

    private static void Watch(int seconds)
    {
        Console.WriteLine($"polling every {seconds}s, Ctrl+C to stop");
        while (true)
        {
            Console.WriteLine($"--- {DateTime.Now:HH:mm:ss}");
            DumpFriends(verbose: true);
            SteamAPI.RunCallbacks();
            Thread.Sleep(seconds * 1000);
        }
    }

    /// <summary>
    /// Join, read what the port would need (owner + member list), then either
    /// leave immediately or open the P2P connection the game would open.
    /// </summary>
    private static void DumpLobby(CSteamID lobby, bool connect)
    {
        var entered = new CallResult<LobbyEnter_t>();
        var call = SteamMatchmaking.JoinLobby(lobby);
        bool ok = false;

        entered.Set(call, (result, ioFailure) =>
        {
            ok = !ioFailure && result.m_EChatRoomEnterResponse == 1;
            Console.WriteLine($"LobbyEnter       response={result.m_EChatRoomEnterResponse} ok={ok}");

            var owner = SteamMatchmaking.GetLobbyOwner(lobby);
            Console.WriteLine($"owner            {owner.m_SteamID} ({SteamFriends.GetFriendPersonaName(owner)})");
            int members = SteamMatchmaking.GetNumLobbyMembers(lobby);
            Console.WriteLine($"members          {members}");
            for (int i = 0; i < members; i++)
            {
                var m = SteamMatchmaking.GetLobbyMemberByIndex(lobby, i);
                Console.WriteLine($"  {m.m_SteamID}  {SteamFriends.GetFriendPersonaName(m)}");
            }

            if (connect)
            {
                var status = new Callback<SteamNetConnectionStatusChangedCallback_t>(
                    OnConnectionStatus);
                var peer = new SteamNetworkingIdentity();
                peer.SetSteamID(owner);
                var conn = SteamNetworkingSockets.ConnectP2P(
                    ref peer, 0, 0, Array.Empty<SteamNetworkingConfigValue_t>());
                Console.WriteLine($"ConnectP2P       {conn.m_HSteamNetConnection}");

                for (int i = 0; i < 300; i++)
                {
                    SteamAPI.RunCallbacks();
                    Thread.Sleep(20);
                }

                status.Unregister();
            }

            SteamMatchmaking.LeaveLobby(lobby);
            Console.WriteLine("left lobby");
        });

        for (int i = 0; i < 300 && !ok; i++)
        {
            SteamAPI.RunCallbacks();
            Thread.Sleep(20);
        }
    }

    /// <summary>
    /// Join the lobby, then connect to its owner while still a member.
    ///
    /// Staying a member matters: the host closes non-members with
    /// "Player is not in the lobby!" (reason 1205), which is the game's own
    /// check, not Steam's. Discovery and transport are coupled here after all.
    /// </summary>
    private static void Diag(CSteamID lobby)
    {
        var enter = new CallResult<LobbyEnter_t>();
        uint response = 0;
        enter.Set(SteamMatchmaking.JoinLobby(lobby), (r, io) => { if (!io) response = r.m_EChatRoomEnterResponse; });
        for (int i = 0; i < 300 && response == 0; i++) { SteamAPI.RunCallbacks(); Thread.Sleep(20); }
        Console.WriteLine($"lobby enter     response={response}");

        var owner = SteamMatchmaking.GetLobbyOwner(lobby);
        Console.WriteLine($"owner           {owner.m_SteamID} ({SteamFriends.GetFriendPersonaName(owner)})");

        var identity = new SteamNetworkingIdentity();
        identity.SetSteamID(owner);
        var conn = SteamNetworkingSockets.ConnectP2P(
            ref identity, 0, 0, Array.Empty<SteamNetworkingConfigValue_t>());
        Console.WriteLine($"connect         {conn.m_HSteamNetConnection} (vport 0, still in lobby)");

        var messages = new IntPtr[32];
        for (int i = 0; i < 120; i++)
        {
            SteamAPI.RunCallbacks();
            Thread.Sleep(100);

            int n = SteamNetworkingSockets.ReceiveMessagesOnConnection(conn, messages, messages.Length);
            for (int m = 0; m < n; m++)
            {
                var msg = SteamNetworkingMessage_t.FromIntPtr(messages[m]);
                var head = new byte[Math.Min(48, msg.m_cbSize)];
                System.Runtime.InteropServices.Marshal.Copy(msg.m_pData, head, 0, head.Length);
                Console.WriteLine(
                    $"  <- {msg.m_cbSize} bytes ch{msg.m_nChannel} flags{msg.m_nFlags} " +
                    BitConverter.ToString(head).Replace("-", " "));
                SteamNetworkingMessage_t.Release(messages[m]);
            }

            if (i % 10 == 9)
            {
                SteamNetworkingSockets.GetDetailedConnectionStatus(conn, out var status, 2048);
                Console.WriteLine($"  [{i / 10 + 1}s] {status?.Split('\n')[0]}");
                if (status is not null && status.Contains("closed by remote")) break;
            }
        }

        SteamNetworkingSockets.CloseConnection(conn, 0, "diag done", false);
    }

    private static void OnConnectionStatus(SteamNetConnectionStatusChangedCallback_t ev)
    {
        Console.WriteLine(
            $"conn status      {ev.m_hConn.m_HSteamNetConnection} " +
            $"{ev.m_eOldState} -> {ev.m_info.m_eState}");

        if (ev.m_info.m_eState == ESteamNetworkingConnectionState.k_ESteamNetworkingConnectionState_Connecting)
            SteamNetworkingSockets.AcceptConnection(ev.m_hConn);

        if (ev.m_info.m_eState != ESteamNetworkingConnectionState.k_ESteamNetworkingConnectionState_Connected)
            return;

        // Whatever the game sends first is a framed protocol message; printing
        // the size proves the pipe carries game bytes and not just pings.
        var buffer = new IntPtr[16];
        int n = SteamNetworkingSockets.ReceiveMessagesOnConnection(ev.m_hConn, buffer, buffer.Length);
        Console.WriteLine($"received         {n} message(s)");
        for (int i = 0; i < n; i++)
        {
            var msg = SteamNetworkingMessage_t.FromIntPtr(buffer[i]);
            Console.WriteLine($"  {msg.m_cbSize} bytes on channel {msg.m_nChannel}");
            SteamNetworkingMessage_t.Release(buffer[i]);
        }
    }
}
