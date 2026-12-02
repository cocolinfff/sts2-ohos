// BranchPatches.cs -- report the host's Steam branch without Steam.
//
// `PeerVersionInfo.LocalDefault()` stamps the local player with
// `PlatformUtil.GetPlatformBranch()`. On Steam that reads
// `SteamApps.GetCurrentBetaName` and maps it ("public-beta" -> 2); on
// OpenHarmony there is no Steam client, so it falls back to `PlatformBranch.None`
// and every join dies with
//
//     VERSION_MISMATCH.description.branchMismatch
//     remoteBranch=public-beta  localBranch=none
//
// `PlatformBranch` is a game enum and this assembly deliberately has no
// reference to sts2.dll, so the value is written with
// `[SwitchConstant]` (the weaver emits `ldc.i4 2; ret`) rather than a typed
// replacement:
//
//     0 None | 1 Public | 2 PublicBeta | 3 PrivateBeta | 4 DevTest
//
// Keep 2 in sync with the branch the desktop host runs: the port tracks the
// Steam public-beta build because that is what its assemblies come from.
//
// MIT license; see LICENSE.

using STS2Switch;

namespace STS2Switch.Patches;

[SwitchPatches(Note = "No Steam: report public-beta so the host's version check passes")]
public static class BranchPatches
{
    [SwitchConstant("MegaCrit.Sts2.Core.Platform.PlatformUtil",
                    "GetPlatformBranch",
                    2 /* PlatformBranch.PublicBeta */)]
    public static void ReportPublicBeta() { }
}
