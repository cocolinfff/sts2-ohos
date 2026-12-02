// LanMultiplayerPatches.cs -- point the game's ENet client at a LAN host.
//
// The game's "join friend" fast path (NJoinFriendScreen.FastMpJoin) hardcodes
// `new ENetClientConnectionInitializer(clientId, "127.0.0.1", 33771)`, which is
// exactly right for the desktop relay trick (a local bridge listens there) but
// useless when the host is another machine on the LAN.
//
// Instead of rewriting IL inside the async state machine (brittle: it is a
// compiler-generated type whose layout changes with every game update), we
// prefix the initializer's constructor, where the address is still a parameter.
// The host layer (host/overrides ... crash_guard.cpp) reads
// <filesDir>/mp_host.txt and exports HSTS_MP_HOST=<ip>[:<port>] before Godot
// starts, so the address can be changed on the device without a rebuild.
//
// MIT license; see LICENSE.

using System;
using STS2Switch;

namespace STS2Switch.Patches;

[SwitchPatches(Note = "LAN multiplayer: ENet host address from HSTS_MP_HOST")]
public static class LanMultiplayerPatches
{
    /// <summary>
    /// Rewrites the target address before the initializer stores it.
    /// `HSTS_MP_HOST` is `ip` or `ip:port`; anything unparsable is ignored, so a
    /// typo leaves the game's default (127.0.0.1:33771) in place instead of
    /// breaking the join flow.
    /// </summary>
    [SwitchPrefix("MegaCrit.Sts2.Core.Multiplayer.Connection.ENetClientConnectionInitializer", ".ctor")]
    public static void OverrideHostAddress(ref string ip, ref ushort port)
    {
        string? value = Environment.GetEnvironmentVariable("HSTS_MP_HOST");
        if (string.IsNullOrWhiteSpace(value))
        {
            return;
        }

        value = value.Trim();
        int colon = value.LastIndexOf(':');
        if (colon > 0 && colon < value.Length - 1)
        {
            string hostPart = value.Substring(0, colon);
            string portPart = value.Substring(colon + 1);
            if (ushort.TryParse(portPart, out ushort parsedPort) && parsedPort != 0)
            {
                ip = hostPart;
                port = parsedPort;
                return;
            }
            // "ip:garbage" -- keep the address, leave the port alone.
            ip = hostPart;
            return;
        }

        ip = value;
    }
}
