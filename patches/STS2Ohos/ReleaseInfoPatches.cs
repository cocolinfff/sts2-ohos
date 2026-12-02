// ReleaseInfoPatches.cs -- let the game find release_info.json inside the pack.
//
// `ReleaseInfoManager.GetPossibleReleaseInfoPaths()` only looks next to the
// executable. On the desktop build that is the install directory, which holds
// `release_info.json` ("v0.114.0", branch, assembly hash). On the port the
// executable lives inside the HAP, so the file is unreachable and
// `NGame.GetGameVersion()` degrades to "UNKNOWN" -- and a multiplayer join then
// fails with
//
//     主机的版本是 "v0.114.0"，而你的版本是 "UNKNOWN"
//
// `tools/patch_pck.py` injects the real file from the install being ported as
// `res://release_info.json`, and this patch points the lookup at it. The method
// returns `string[]`, so a plain SwitchReplace matches the signature exactly --
// no shadow types, no new weaver feature.
//
// MIT license; see LICENSE.

using STS2Switch;

namespace STS2Switch.Patches;

[SwitchPatches(Note = "Read release_info.json from res:// (HAP install has no writable exe dir)")]
public static class ReleaseInfoPatches
{
    [SwitchReplace("MegaCrit.Sts2.Core.Debug.ReleaseInfoManager",
                   "GetPossibleReleaseInfoPaths")]
    public static string[] PackReleaseInfoPath()
    {
        return new[] { "res://release_info.json" };
    }
}
