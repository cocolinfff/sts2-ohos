// CryptoPatches.cs -- keep NativeAOT away from OpenSSL on OpenHarmony.
//
// The 0.115 beta changed `Rng.CreateChaoticSeed()` to
//
//     BitConverter.ToUInt64(RandomNumberGenerator.GetBytes(8))
//
// `System.Security.Cryptography.RandomNumberGenerator` lazily initialises the
// OpenSSL shim, and the NativeAOT image only carries the *managed* half of it:
// initialisation ends in `abort()` inside
// `CryptoNative_EnsureOpenSslInitialized`, which the port has no libcrypto to
// satisfy. The failure shows up two frames into `SaveManager.ConstructDefault`
// (a fresh profile seeds its RNG), so the game dies during startup with
// SIGABRT on the vsync thread.
//
// The seed only has to be "chaotic", not cryptographically secure: a fresh
// run's seed is not an authentication token. `Random.Shared` is a managed,
// thread-safe xoshiro generator, so this keeps the same signature and removes
// the native crypto dependency entirely.
//
// MIT license; see LICENSE.

using System;
using STS2Switch;

namespace STS2Switch.Patches;

[SwitchPatches(Note = "Managed RNG seed; no OpenSSL for NativeAOT on OHOS")]
public static class CryptoPatches
{
    [SwitchReplace("MegaCrit.Sts2.Core.Random.Rng", "CreateChaoticSeed")]
    public static ulong ManagedChaoticSeed()
    {
        // Mix the tick counter so two launches in the same millisecond still
        // differ, and keep the whole thing non-negative (Random.Shared returns
        // a non-negative long already).
        return (ulong)Random.Shared.NextInt64() ^ (ulong)Environment.TickCount64;
    }
}
