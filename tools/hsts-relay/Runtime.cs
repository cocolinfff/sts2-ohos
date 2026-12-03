// Runtime.cs -- get the Steam pieces in place before any Steamworks type is touched.
//
// HstsRelay needs two files that come from the game install, not from us:
// Steamworks.NET.dll (the managed wrapper) and steam_api64.dll (Valve's native
// client library). Shipping our own copies would rot with every game update, so
// the tool finds the install and copies them next to itself on first run.
//
// The CLR resolves referenced assemblies when a method is JIT-compiled, not when
// the process starts, so as long as nothing in Main's own body names a Steamworks
// type, the copy can happen before the runtime needs it. Program.RunRelay is
// marked NoInlining to keep that boundary intact.
//
// MIT license; see LICENSE.

using System.Diagnostics;
using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;

namespace HstsRelay;

internal static class Runtime
{
    private const string ManagedDll = "Steamworks.NET.dll";
    private const string NativeDll = "steam_api64.dll";
    private const string GameFolder = "Slay the Spire 2";
    private const string AsmFolder = "data_sts2_windows_x86_64";
    private const string AppIdFile = "steam_appid.txt";
    private const string HintFile = "game_dir.txt";
    private const uint AppId = 2868840;

    /// <summary>
    /// Make sure the two Steam files sit next to the exe, asking the user where
    /// the game is when they cannot be found. Returns false only if the caller
    /// should stop.
    /// </summary>
    public static bool Ensure(string[] args)
    {
        var home = AppDir();
        var game = FindGame(args);

        if (game is null)
        {
            game = AskForGame();
            if (game is null) return false;
        }

        // Remember where it was, so --game is not needed on every launch and a
        // second Steam library on another drive is not searched again.
        var hint = Path.Combine(home, HintFile);
        try
        {
            if (!File.Exists(hint) || File.ReadAllText(hint).Trim() != game)
                File.WriteAllText(hint, game);
        }
        catch { /* read-only folder; the user can pass --game next time */ }

        foreach (var (name, source) in new[] { (ManagedDll, Path.Combine(game, ManagedDll)),
                                               (NativeDll, Path.Combine(game, NativeDll)) })
        {
            var target = Path.Combine(home, name);
            if (File.Exists(target) && SameFile(source, target)) continue;
            try
            {
                File.Copy(source, target, overwrite: true);
                Console.WriteLine($"  copied   {name}");
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine($"  !! cannot copy {name}: {ex.Message}");
                Pause();
                return false;
            }
        }

        // A single-file publish only probes inside its own bundle, so a loose
        // Steamworks.NET.dll next to the exe is invisible to the default
        // assembly load context. This resolver is what makes the copied file
        // loadable; without it the first Steamworks type throws
        // FileNotFoundException even though the file is right there.
        System.Runtime.Loader.AssemblyLoadContext.Default.Resolving += (ctx, name) =>
        {
            if (!string.Equals(name.Name, "Steamworks.NET", StringComparison.Ordinal)) return null;
            var path = Path.Combine(home, ManagedDll);
            return File.Exists(path) ? ctx.LoadFromAssemblyPath(path) : null;
        };

        var appId = Path.Combine(home, AppIdFile);
        if (!File.Exists(appId) ||
            File.ReadAllText(appId).Trim() != AppId.ToString())
        {
            File.WriteAllText(appId, AppId.ToString());
        }

        Console.WriteLine($"  game     {game}");
        Console.WriteLine($"  steam    {SteamDescription()}");
        foreach (var ip in LocalAddresses())
            Console.WriteLine($"  address  {ip}:{Port(args)}   <- set this in the port's 联机 panel");
        Console.WriteLine();
        var mode = args.Length > 0 && !args[0].StartsWith("-") ? args[0] : "serve";
        if (mode == "serve") AllowThroughFirewall(Port(args));
        return true;
    }

    private static string AppDir()
        => Path.GetDirectoryName(Environment.ProcessPath!) ?? Directory.GetCurrentDirectory();

    private static bool SameFile(string a, string b)
    {
        try
        {
            return new FileInfo(a).Length == new FileInfo(b).Length
                   && File.ReadAllBytes(a).AsSpan().SequenceEqual(File.ReadAllBytes(b));
        }
        catch { return false; }
    }

    /// <summary>Folder holding the game's managed assemblies, or null.</summary>
    private static string? FindGame(string[] args)
    {
        // 1. explicit --game, 2. STS2_DIR, 3. every Steam library.
        for (int i = 0; i < args.Length - 1; i++)
            if (args[i] is "--game" or "-g" && Normalize(args[i + 1]) is { } explicitDir)
                return explicitDir;

        var env = Environment.GetEnvironmentVariable("STS2_DIR");
        if (!string.IsNullOrWhiteSpace(env) && Normalize(env) is { } envDir) return envDir;

        // Remembered from an earlier run, when auto-detection failed.
        var hint = Path.Combine(AppDir(), HintFile);
        if (File.Exists(hint) && Normalize(File.ReadAllText(hint)) is { } hintDir) return hintDir;

        // Escape hatch for testing the manual path on a machine that has Steam.
        if (Environment.GetEnvironmentVariable("HSTS_RELAY_NOAUTO") == "1") return null;

        foreach (var library in SteamLibraries())
            if (Normalize(Path.Combine(library, "steamapps", "common", GameFolder)) is { } dir)
                return dir;

        return null;
    }

    /// <summary>
    /// Double-click users have no arguments, so ask. A dragged folder arrives
    /// quoted, which Normalize already strips.
    /// </summary>
    private static string? AskForGame()
    {
        Console.Error.WriteLine("  could not find Slay the Spire 2 automatically.");
        if (Console.IsInputRedirected)
        {
            Console.Error.WriteLine(
                "  pass it explicitly: HstsRelay.exe --game \"D:\\...\\Slay the Spire 2\"");
            return null;
        }

        for (int attempt = 0; attempt < 3; attempt++)
        {
            Console.Error.WriteLine(
                "  drag the game folder here (or its Steam library folder), then Enter:");
            Console.Error.Write("  > ");
            var line = Console.ReadLine();
            if (string.IsNullOrWhiteSpace(line)) continue;
            if (Normalize(line) is { } dir)
            {
                Console.WriteLine($"  using    {dir}");
                return dir;
            }
            Console.Error.WriteLine("  no Steamworks.NET.dll in there, try again or press Ctrl+C");
        }

        Console.Error.WriteLine("  giving up; nothing was changed");
        Pause();
        return null;
    }

    /// <summary>Accept a library root, the game folder, or the asm folder.</summary>
    private static string? Normalize(string path)
    {
        try
        {
            var p = Path.GetFullPath(path.Trim().Trim('"'));
            foreach (var candidate in new[]
                     {
                         p,
                         Path.Combine(p, AsmFolder),
                         Path.Combine(p, GameFolder, AsmFolder),
                         Path.Combine(p, "steamapps", "common", GameFolder, AsmFolder),
                     })
            {
                if (File.Exists(Path.Combine(candidate, ManagedDll))
                    && File.Exists(Path.Combine(candidate, NativeDll)))
                    return candidate;
            }
        }
        catch { /* bad path from the user */ }
        return null;
    }

    /// <summary>Steam library roots, read from Steam's own config.</summary>
    private static IEnumerable<string> SteamLibraries()
    {
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var roots = new List<string>();

        if (SteamExePath() is { } exe) roots.Add(Path.GetDirectoryName(exe)!);
        foreach (var guess in new[]
                 {
                     Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), "Steam"),
                     Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Steam"),
                 })
            roots.Add(guess);

        foreach (var root in roots)
        {
            if (!seen.Add(root)) continue;
            yield return root;

            var vdf = Path.Combine(root, "steamapps", "libraryfolders.vdf");
            if (!File.Exists(vdf)) continue;
            foreach (Match m in Regex.Matches(File.ReadAllText(vdf), "\"path\"\\s+\"([^\"]+)\""))
            {
                var library = m.Groups[1].Value.Replace(@"\\", @"\");
                if (seen.Add(library)) yield return library;
            }
        }
    }

    private static string? SteamExePath()
    {
        foreach (var exe in Processes("steam"))
            return exe;
        return null;
    }

    private static IEnumerable<string> Processes(string name)
    {
        Process[] all;
        try { all = Process.GetProcessesByName(name); }
        catch { yield break; }
        foreach (var p in all)
        {
            string? path = null;
            try { path = p.MainModule?.FileName; } catch { }
            if (path is not null) yield return path;
        }
    }

    private static string SteamDescription()
    {
        var exe = SteamExePath();
        return exe is null ? "not running (start Steam and sign in first)" : $"running ({exe})";
    }

    // Adapters that carry a default route are the ones the device can actually
    // reach; the rest are VPN/WSL/Hyper-V leftovers that only confuse the answer.
    private static readonly string[] VirtualHints =
        { "vethernet", "wsl", "hyper-v", "virtualbox", "vmware", "tailscale", "zerotier", "tap" };

    private static IEnumerable<string> LocalAddresses()
    {
        var found = new List<(int Rank, string Text)>();
        try
        {
            foreach (var nic in NetworkInterface.GetAllNetworkInterfaces())
            {
                if (nic.OperationalStatus != OperationalStatus.Up) continue;
                if (nic.NetworkInterfaceType is NetworkInterfaceType.Loopback) continue;

                var name = nic.Name.ToLowerInvariant();
                var description = (nic.Description ?? string.Empty).ToLowerInvariant();
                if (VirtualHints.Any(h => name.Contains(h) || description.Contains(h))) continue;

                var props = nic.GetIPProperties();
                if (!props.GatewayAddresses.Any(g => g.Address is not null
                                                     && !g.Address.Equals(IPAddress.Any))) continue;

                foreach (var addr in props.UnicastAddresses)
                {
                    if (addr.Address.AddressFamily != AddressFamily.InterNetwork) continue;
                    if (IPAddress.IsLoopback(addr.Address)) continue;

                    // Home routers hand out 192.168.x; rank those first so the
                    // first line is usually the one to type.
                    var text = addr.Address.ToString();
                    var rank = text.StartsWith("192.168.") ? 0 : 1;
                    if (found.All(f => f.Text != text)) found.Add((rank, text));
                }
            }
        }
        catch { /* no NIC information; the user can look it up with ipconfig */ }
        return found.OrderBy(f => f.Rank).Select(f => f.Text);
    }

    private static int Port(string[] args)
    {
        // Must agree with Program.PortArg: --game may sit in front of the mode,
        // and a firewall rule for the wrong port is worse than none.
        for (int i = 0; i < args.Length; i++)
        {
            if (args[i] is "--port" or "-p" && i + 1 < args.Length
                && int.TryParse(args[i + 1], out var named)) return named;
            if (args[i] == "serve" && i + 1 < args.Length
                && int.TryParse(args[i + 1], out var bare)) return bare;
        }
        return 33772;
    }

    /// <summary>
    /// Best effort: the device connects over TCP, and a blocked port looks
    /// exactly like a wrong address. Needs elevation, so failure is only a hint.
    /// </summary>
    private static void AllowThroughFirewall(int port)
    {
        if (!OperatingSystem.IsWindows()) return;
        var rule = $"HstsRelay {port}";
        var psi = new ProcessStartInfo("netsh",
            $"advfirewall firewall add rule name=\"{rule}\" dir=in action=allow protocol=TCP localport={port}")
        {
            CreateNoWindow = true,
            UseShellExecute = false,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
        };
        try
        {
            using var p = Process.Start(psi);
            if (p is null) return;
            p.WaitForExit(4000);
            if (p.ExitCode == 0) Console.WriteLine($"  firewall allow TCP {port}");
            else Console.WriteLine($"  firewall: not added (run as administrator to allow TCP {port})");
        }
        catch { Console.WriteLine($"  firewall: not added (allow TCP {port} manually if the port is blocked)"); }
    }

    private static void Pause()
    {
        if (Console.IsInputRedirected) return;
        Console.Error.WriteLine("  press Enter to close");
        Console.ReadLine();
    }
}
