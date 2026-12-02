// SwitchLog.cs -- logging from patched game code.
//
// OHOS port: the Switch NRO's "__Internal" exports (sts2_managed_log) and the
// Tegra-specific AstcOverlay do NOT exist here. All logging goes through
// Godot.GD (reliable once GodotSharp is up) and Console.Error (hilog mirror).
// Both are pure managed calls, so NativeAOT needs no native shim.
//
// MIT license; see LICENSE.

namespace STS2Switch;

public static class SwitchLog
{
    private const int LEVEL_INFO = 0;
    private const int LEVEL_ERROR = 1;

    public static void Info(string message) => Write(LEVEL_INFO, message);
    public static void Error(string message) => Write(LEVEL_ERROR, message);

    public const string PatchSetId = "ohos-1";

    private static bool _announced;

    private static void Write(int level, string message)
    {
        if (!_announced)
        {
            _announced = true;
            Write(LEVEL_INFO, "patch set " + PatchSetId);
            SwitchCulture.Ensure();
        }

        string tagged = (level == LEVEL_ERROR ? "[sts2 ERROR] " : "[sts2] ") + message;

#if HAVE_GODOTSHARP
        try
        {
            if (level == LEVEL_ERROR) Godot.GD.PushError(tagged);
            else                      Godot.GD.Print(tagged);
            return;
        }
        catch { /* GodotSharp not initialised yet; fall through */ }
#endif

        try { System.Console.Error.WriteLine(tagged); }
        catch { }
    }
}
