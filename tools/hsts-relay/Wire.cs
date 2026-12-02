// Wire.cs -- the framing between the port and this relay.
//
// One TCP connection carries everything, because the port has exactly one thing
// to be: a client. Frames are [u8 type][u32 length][payload], little-endian,
// and types are split by who owns the state:
//
//   Request   port -> relay, one of Ops
//   Reply     relay -> port, matched by id
//   Data      bytes for one SteamNetConnection, both directions
//   Event     relay -> port, a Steam callback the shim must synthesize
//
// Requests are processed on the Steam thread (see RelayServer), so the ordering
// the game sees -- join lobby, connect, send -- is the ordering Steam sees.
//
// MIT license; see LICENSE.

using System.Buffers.Binary;
using System.Text;

namespace HstsRelay;

internal enum FrameType : byte
{
    Request = 1,
    Reply = 2,
    Data = 3,
    Event = 4,
}

internal enum Op : byte
{
    Hello = 1,
    Friends = 2,
    JoinLobby = 3,
    LeaveLobby = 4,
    Connect = 5,
    Send = 6,
    Close = 7,
    HostLobby = 8,
}

internal enum EventKind : byte
{
    ConnectionState = 1,
    LobbyJoinRequested = 2,
}

internal static class Wire
{
    public static byte[] Frame(FrameType type, ReadOnlySpan<byte> payload)
    {
        var frame = new byte[5 + payload.Length];
        frame[0] = (byte)type;
        BinaryPrimitives.WriteUInt32LittleEndian(frame.AsSpan(1), (uint)payload.Length);
        payload.CopyTo(frame.AsSpan(5));
        return frame;
    }

    public static byte[] Frame(FrameType type, Action<BinaryWriter> body)
    {
        using var ms = new MemoryStream();
        using (var w = new BinaryWriter(ms, Encoding.UTF8, leaveOpen: true))
            body(w);
        return Frame(type, ms.GetBuffer().AsSpan(0, (int)ms.Length));
    }

    public static void WriteString(this BinaryWriter w, string? s)
    {
        var bytes = Encoding.UTF8.GetBytes(s ?? string.Empty);
        w.Write((ushort)Math.Min(bytes.Length, ushort.MaxValue));
        w.Write(bytes, 0, Math.Min(bytes.Length, ushort.MaxValue));
    }

    public static string ReadString(this BinaryReader r)
    {
        int n = r.ReadUInt16();
        var bytes = r.ReadBytes(n);
        return Encoding.UTF8.GetString(bytes);
    }
}
