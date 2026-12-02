// RelayServer.cs -- the process the port talks to instead of Steam.
//
// Threading is deliberately boring:
//
//   steam   pumps RunCallbacks, drains P2P messages, executes queued requests.
//           Every Steamworks call happens here and nowhere else.
//   reader  parses frames off the socket and either answers inline (Data) or
//           queues a request for the steam thread.
//   writer  sole writer to the socket, fed by a queue.
//
// Requests must run on the steam thread because the shim mirrors what the game
// does: JoinLobby then ConnectP2P then send. Interleaving those with a
// concurrent player would be a class of bug nobody wants to debug from a phone.
//
// MIT license; see LICENSE.

using System.Collections.Concurrent;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using Steamworks;

namespace HstsRelay;

internal sealed class RelayServer
{
    private const uint AppId = 2868840;

    private readonly TcpClient _client;
    private readonly NetworkStream _stream;
    private readonly BlockingCollection<byte[]> _outbox = new();
    private readonly ConcurrentQueue<(uint Id, Op Op, byte[] Payload)> _requests = new();
    private readonly Dictionary<uint, HSteamNetConnection> _conns = new();
    private bool _running = true;

    private RelayServer(TcpClient client)
    {
        _client = client;
        _stream = client.GetStream();
        client.NoDelay = true;
    }

    public static void Serve(int port)
    {
        var listener = new TcpListener(IPAddress.Any, port);
        listener.Start();
        Console.WriteLine($"relay listening 0.0.0.0:{port}");

        while (true)
        {
            var client = listener.AcceptTcpClient();
            Console.WriteLine($"port connected from {client.Client.RemoteEndPoint}");
            var server = new RelayServer(client);
            try
            {
                server.Run();
            }
            catch (Exception ex)
            {
                Console.WriteLine($"session ended: {ex.GetType().Name}: {ex.Message}");
            }
            finally
            {
                server.Shutdown();
            }
            Console.WriteLine("port disconnected, waiting for the next one");
        }
    }

    private void Run()
    {
        var writer = new Thread(WriterLoop) { IsBackground = true, Name = "relay-writer" };
        writer.Start();

        var reader = new Thread(ReaderLoop) { IsBackground = true, Name = "relay-reader" };
        reader.Start();

        while (_running)
        {
            SteamAPI.RunCallbacks();
            DrainRequests();
            PumpConnections();
            Thread.Sleep(4);
        }

        _outbox.Add(Array.Empty<byte>());   // wake the writer so it can exit
    }

    private void Shutdown()
    {
        _running = false;
        foreach (var conn in _conns.Values)
            SteamNetworkingSockets.CloseConnection(conn, 0, "relay shutting down", false);
        _conns.Clear();
        _outbox.TryAdd(Array.Empty<byte>());
        _stream.Dispose();
        _client.Dispose();
    }

    private void WriterLoop()
    {
        try
        {
            foreach (var frame in _outbox.GetConsumingEnumerable())
            {
                if (frame.Length == 0) break;
                _stream.Write(frame, 0, frame.Length);
            }
            _stream.Flush();
        }
        catch (Exception)
        {
            _running = false;
        }
    }

    private void ReaderLoop()
    {
        var header = new byte[5];
        try
        {
            while (_running)
            {
                if (!ReadExact(header, 5)) break;
                var type = (FrameType)header[0];
                int len = (int)BitConverter.ToUInt32(header, 1);
                var payload = new byte[len];
                if (!ReadExact(payload, len)) break;

                switch (type)
                {
                    case FrameType.Request when len >= 5:
                        var id = BitConverter.ToUInt32(payload, 0);
                        _requests.Enqueue((id, (Op)payload[4], payload[5..]));
                        break;
                    case FrameType.Data when len >= 9:
                        SendToSteam(payload);
                        break;
                    default:
                        Console.WriteLine($"ignoring frame type {type} len {len}");
                        break;
                }
            }
        }
        catch (IOException)
        {
        }
        finally
        {
            _running = false;
        }
    }

    private bool ReadExact(byte[] buffer, int count)
    {
        int read = 0;
        while (read < count)
        {
            int n = _stream.Read(buffer, read, count - read);
            if (n <= 0) return false;
            read += n;
        }
        return true;
    }

    // ---- steam thread work -------------------------------------------------

    private void DrainRequests()
    {
        while (_requests.TryDequeue(out var req))
        {
            try
            {
                Handle(req.Id, req.Op, req.Payload);
            }
            catch (Exception ex)
            {
                Console.WriteLine($"op {req.Op} failed: {ex.GetType().Name}: {ex.Message}");
                Reply(req.Id, error: true, w => w.WriteString(ex.Message));
            }
        }
    }

    private void Handle(uint id, Op op, byte[] payload)
    {
        using var r = new BinaryReader(new MemoryStream(payload));

        switch (op)
        {
            case Op.Hello:
            {
                Console.WriteLine($"hello from port, app {AppId}");
                Reply(id, false, w =>
                {
                    w.Write(SteamUser.GetSteamID().m_SteamID);
                    w.WriteString(SteamFriends.GetPersonaName());
                    w.Write(AppId);
                });
                break;
            }

            case Op.Friends:
            {
                int count = SteamFriends.GetFriendCount(EFriendFlags.k_EFriendFlagImmediate);
                var rows = new List<(CSteamID Id, string Name, EPersonaState State, bool InApp, CSteamID Lobby, CSteamID Owner, int Members)>();

                for (int i = 0; i < count; i++)
                {
                    var friend = SteamFriends.GetFriendByIndex(i, EFriendFlags.k_EFriendFlagImmediate);
                    bool inApp = SteamFriends.GetFriendGamePlayed(friend, out var info)
                                 && info.m_gameID.AppID().m_AppId == AppId;
                    var lobby = inApp ? info.m_steamIDLobby : CSteamID.Nil;
                    // Reading lobby metadata is a local lookup, so asking for the
                    // owner of every lobby costs nothing and saves the shim a
                    // round trip when the player actually clicks.
                    var owner = lobby.IsValid() ? SteamMatchmaking.GetLobbyOwner(lobby) : CSteamID.Nil;
                    int members = lobby.IsValid() ? SteamMatchmaking.GetNumLobbyMembers(lobby) : 0;

                    rows.Add((friend, SteamFriends.GetFriendPersonaName(friend),
                              SteamFriends.GetFriendPersonaState(friend), inApp, lobby, owner, members));
                }

                int joinable = rows.Count(x => x.Lobby.IsValid() && x.Owner == x.Id);
                Console.WriteLine($"friends {count}, in app {rows.Count(x => x.InApp)}, hosting {joinable}");

                Reply(id, false, w =>
                {
                    w.Write(rows.Count);
                    foreach (var (fid, name, state, inApp, lobby, owner, members) in rows)
                    {
                        w.Write(fid.m_SteamID);
                        w.WriteString(name);
                        w.Write((int)state);
                        w.Write(inApp);
                        w.Write(lobby.m_SteamID);
                        w.Write(owner.m_SteamID);
                        w.Write(members);
                    }
                });
                break;
            }

            case Op.JoinLobby:
            {
                var lobby = new CSteamID(r.ReadUInt64());
                var result = JoinLobby(lobby, out var owner, out var members);
                Console.WriteLine($"join lobby {lobby.m_SteamID} -> {result}, owner {owner.m_SteamID}, {members.Count} members");
                Reply(id, false, w =>
                {
                    w.Write((byte)result);
                    w.Write(owner.m_SteamID);
                    w.Write(members.Count);
                    foreach (var m in members) w.Write(m.m_SteamID);
                });
                break;
            }

            case Op.LeaveLobby:
            {
                var lobby = new CSteamID(r.ReadUInt64());
                SteamMatchmaking.LeaveLobby(lobby);
                Console.WriteLine($"left lobby {lobby.m_SteamID}");
                Reply(id, false, _ => { });
                break;
            }

            case Op.Connect:
            {
                // The port picks the connection id, so events that Steam emits
                // before this reply lands still have a name to arrive under.
                uint clientId = r.ReadUInt32();
                var peer = new CSteamID(r.ReadUInt64());
                var conn = ConnectToPeer(clientId, peer);
                Reply(id, false, _ => { });
                break;
            }

            case Op.Send:
            {
                uint connId = r.ReadUInt32();
                int flags = r.ReadInt32();
                int len = r.ReadInt32();
                var data = r.ReadBytes(len);

                if (!_conns.TryGetValue(connId, out var conn))
                {
                    Console.WriteLine($"send on unknown connection {connId}");
                    break;
                }

                // Pinned for the duration of the call: SteamNetworkingSockets
                // copies the payload before returning (no nSteamNetworkingSend
                    // _NoNagle caveat here), but pinning keeps that assumption
                // explicit rather than accidental.
                var handle = GCHandle.Alloc(data, GCHandleType.Pinned);
                try
                {
                    var sent = SteamNetworkingSockets.SendMessageToConnection(
                        conn, handle.AddrOfPinnedObject(), (uint)data.Length, flags, out _);
                    if (sent != EResult.k_EResultOK)
                        Console.WriteLine($"send failed {sent} ({data.Length} bytes)");
                }
                finally
                {
                    handle.Free();
                }
                break;
            }

            case Op.Close:
            {
                uint connId = r.ReadUInt32();
                if (_conns.Remove(connId, out var conn))
                    SteamNetworkingSockets.CloseConnection(conn, 0, "closed by port", false);
                break;
            }

            case Op.HostLobby:
            {
                int maxPlayers = r.ReadInt32();
                var call = SteamMatchmaking.CreateLobby(ELobbyType.k_ELobbyTypeFriendsOnly, maxPlayers);
                var created = new CallResult<LobbyCreated_t>();
                ulong lobbyId = 0;
                created.Set(call, (res, io) =>
                {
                    if (io || res.m_eResult != EResult.k_EResultOK) return;
                    lobbyId = res.m_ulSteamIDLobby;
                    Console.WriteLine($"created lobby {lobbyId}");
                });
                Reply(id, false, w => w.Write(lobbyId));
                created.Cancel();
                break;
            }

            default:
                Reply(id, true, w => w.WriteString($"unknown op {op}"));
                break;
        }
    }

    private void Reply(uint id, bool error, Action<BinaryWriter> body)
    {
        var frame = Wire.Frame(FrameType.Reply, w =>
        {
            w.Write(id);
            w.Write(error);
            body(w);
        });
        _outbox.Add(frame);
    }

    private EResult JoinLobby(CSteamID lobby, out CSteamID owner, out List<CSteamID> members)
    {
        owner = CSteamID.Nil;
        members = new List<CSteamID>();

        var waiter = new CallResult<LobbyEnter_t>();
        uint response = 0;
        waiter.Set(SteamMatchmaking.JoinLobby(lobby), (res, io) =>
        {
            if (io) return;
            response = res.m_EChatRoomEnterResponse;
        });

        // The reply has to be produced synchronously for the shim, so spin the
        // callback pump here rather than returning a pending call the game would
        // have to poll.
        for (int i = 0; i < 500 && response == 0; i++)
        {
            SteamAPI.RunCallbacks();
            Thread.Sleep(10);
        }
        waiter.Cancel();

        if (response != 1) return EResult.k_EResultFail;

        owner = SteamMatchmaking.GetLobbyOwner(lobby);
        int count = SteamMatchmaking.GetNumLobbyMembers(lobby);
        for (int i = 0; i < count; i++)
            members.Add(SteamMatchmaking.GetLobbyMemberByIndex(lobby, i));

        return EResult.k_EResultOK;
    }

    private uint ConnectToPeer(uint clientId, CSteamID peer)
    {
        _connStateCallback ??= new Callback<SteamNetConnectionStatusChangedCallback_t>(OnConnState);

        var identity = new SteamNetworkingIdentity();
        identity.SetSteamID(peer);
        var conn = SteamNetworkingSockets.ConnectP2P(
            ref identity, 0, 0, Array.Empty<SteamNetworkingConfigValue_t>());

        _conns[clientId] = conn;
        Console.WriteLine($"connect {conn.m_HSteamNetConnection} -> {peer.m_SteamID} as tunnel conn {clientId}");

        // Membership is kept until the port hangs up: the host closes peers that
        // are not lobby members ("Player is not in the lobby!"), so leaving early
        // looks exactly like a failed handshake.
        return clientId;
    }

    private Callback<SteamNetConnectionStatusChangedCallback_t>? _connStateCallback;

    private void OnConnState(SteamNetConnectionStatusChangedCallback_t ev)
    {
        var state = ev.m_info.m_eState;
        Console.WriteLine($"steam conn {ev.m_hConn.m_HSteamNetConnection} {ev.m_eOldState} -> {state}");

        if (state == ESteamNetworkingConnectionState.k_ESteamNetworkingConnectionState_Connecting)
            SteamNetworkingSockets.AcceptConnection(ev.m_hConn);

        foreach (var (id, conn) in _conns.ToList())
        {
            if (conn.m_HSteamNetConnection != ev.m_hConn.m_HSteamNetConnection) continue;
            _outbox.Add(Wire.Frame(FrameType.Event, w =>
            {
                w.Write((byte)EventKind.ConnectionState);
                w.Write(id);
                w.Write((int)ev.m_eOldState);
                w.Write((int)state);
                w.Write(ev.m_info.m_identityRemote.GetSteamID().m_SteamID);
                w.Write((int)ev.m_info.m_eEndReason);
            }));

            if (state == ESteamNetworkingConnectionState.k_ESteamNetworkingConnectionState_ClosedByPeer
                || state == ESteamNetworkingConnectionState.k_ESteamNetworkingConnectionState_ProblemDetectedLocally)
                _conns.Remove(id);
        }
    }

    private readonly IntPtr[] _messages = new IntPtr[64];

    private void PumpConnections()
    {
        foreach (var (id, conn) in _conns.ToList())
        {
            int n = SteamNetworkingSockets.ReceiveMessagesOnConnection(conn, _messages, _messages.Length);
            for (int i = 0; i < n; i++)
            {
                var msg = SteamNetworkingMessage_t.FromIntPtr(_messages[i]);
                var data = new byte[msg.m_cbSize];
                Marshal.Copy(msg.m_pData, data, 0, msg.m_cbSize);
                int channel = msg.m_nChannel, flags = msg.m_nFlags;
                SteamNetworkingMessage_t.Release(_messages[i]);

                _outbox.Add(Wire.Frame(FrameType.Data, w =>
                {
                    w.Write(id);
                    w.Write(channel);
                    w.Write(flags);
                    w.Write(data.Length);
                    w.Write(data);
                }));
            }
        }
    }

    private void SendToSteam(byte[] payload)
    {
        using var r = new BinaryReader(new MemoryStream(payload));
        uint connId = r.ReadUInt32();
        int channel = r.ReadInt32();
        int flags = r.ReadInt32();
        int len = r.ReadInt32();
        var data = r.ReadBytes(len);

        if (!_conns.TryGetValue(connId, out var conn)) return;

        var handle = GCHandle.Alloc(data, GCHandleType.Pinned);
        try
        {
            var result = SteamNetworkingSockets.SendMessageToConnection(
                conn, handle.AddrOfPinnedObject(), (uint)data.Length, flags, out _);
            if (result != EResult.k_EResultOK)
                Console.WriteLine($"forward failed {result} ch{channel} {len} bytes");
        }
        finally
        {
            handle.Free();
        }
    }
}
