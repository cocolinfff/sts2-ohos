#!/usr/bin/env python3
"""Build-time IL weaving / AOT staging entry point. See config/mod_seam.md.

This round: the entry point and the --with-mods switch are defined but the
weaving itself is not implemented. Keeping the signature fixed means adding mod
support later never touches the engine or the host layer.

Planned stages (all offline, build-time only):
  1. Mono.Cecil scan sts2.dll / GodotSharp.dll for dynamic-codegen APIs
     (DynamicMethod, Reflection.Emit, Marshal.GetDelegateForFunctionPointer)
     and HarmonyLib patch sites; emit a report to build/weave/.
  2. Rewrite those sites to static [UnmanagedCallersOnly] function pointers,
     strip runtime Harmony init, redirect FMOD calls per the audio decision.
  3. Emit rd.xml retaining every ModelDb-registered type (CardModel,
     RelicModel, PotionModel, MonsterModel descendants).
  4. Hand off to dotnet publish -p:PublishAot=true for linux-musl-arm64.

--with-mods (future): additionally consume pack_mods.py's manifest and statically
link mod assemblies into libsts2_aot.so. Runtime LoadFrom is never used.
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lock", default=str(ROOT / "sts2.lock.json"))
    ap.add_argument("--with-mods", action="store_true",
                    help="FUTURE: statically merge mods; rejected this round")
    ap.add_argument("--out", default=str(ROOT / "build" / "weave"))
    ap.add_argument("--scan-only", action="store_true",
                    help="only emit the dynamic-codegen scan report (no rewrite)")
    args = ap.parse_args()

    if args.with_mods:
        ml = json.loads((ROOT / "mods.lock.json").read_text(encoding="utf-8"))
        if ml.get("mods"):
            print(" !! --with-mods NOT IMPLEMENTED this round.", file=sys.stderr)
            print("    见 config/mod_seam.md：未来以构建期静态合并实现。", file=sys.stderr)
            return 2
        print("  --with-mods: empty mod set, no-op (expected this round).")

    print("  weave: NOT IMPLEMENTED this round (entry point reserved).")
    print("    stage 1 would be a Mono.Cecil dynamic-codegen scan of sts2.dll;")
    print("    see docs/inspection/ for the static facts already gathered.")
    return 2 if not args.scan_only else 0


if __name__ == "__main__":
    sys.exit(main())
