#!/usr/bin/env python3
"""FUTURE SEAM — not implemented this round. See config/mod_seam.md.

Future contract:
  reads mods.lock.json + mods/<Name>/{<Name>.dll,<Name>.pck,<Name>.json}
  -> emits a merged resource .pck and a static-weave manifest for weave.py

This round the mod set is EMPTY by design. The tool exists so the entry point is
fixed; calling it with a non-empty list is a hard error rather than a silent no-op.
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lock", default=str(ROOT / "mods.lock.json"))
    ap.add_argument("--mods-dir", default=str(ROOT / "mods"))
    ap.add_argument("--out", default=str(ROOT / "build" / "mods"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    lock = json.loads(Path(args.lock).read_text(encoding="utf-8"))
    mods = lock.get("mods", [])
    if not mods:
        print("  mods.lock.json is empty — nothing to pack (expected this round).")
        print("  Future: add mods, then `weave.py --with-mods` to statically merge them.")
        return 0

    print(" !! NOT IMPLEMENTED this round.", file=sys.stderr)
    print("    mod 兼容层本轮不做；未来以构建期静态合并实现，见 config/mod_seam.md",
          file=sys.stderr)
    print(f"    got {len(mods)} mod(s) in {args.lock}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
