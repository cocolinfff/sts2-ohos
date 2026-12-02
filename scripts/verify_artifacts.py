#!/usr/bin/env python3
"""Verify the shipped StS2 artifacts against sts2.lock.json.

Hard constraint: the game's own binaries and PCK are NEVER modified. This script
is the guard. It either fills in missing hashes (--init) or checks them (default).

Also asserts the mod seam is empty this round (see config/mod_seam.md).
"""

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCK = ROOT / "sts2.lock.json"
MODS_LOCK = ROOT / "mods.lock.json"
MODS_DIR = ROOT / "mods"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha1_first4_le(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return int.from_bytes(h.digest()[:4], "little")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--init", action="store_true",
                    help="compute and write missing SHA-256 values into sts2.lock.json")
    args = ap.parse_args()

    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    install = Path(lock["game"]["install_dir"])
    arts = lock["artifacts"]
    changed = False
    failures = []

    for rel, expected in arts.items():
        if rel.startswith("_"):
            continue
        p = install / rel
        if not p.is_file():
            failures.append(f"MISSING {rel}")
            continue
        actual = sha256(p)
        if args.init and (expected is None):
            arts[rel] = actual
            changed = True
            print(f"  init  {rel:52s} {actual[:16]}…")
        elif expected is None:
            failures.append(f"NO HASH YET for {rel} (run --init once)")
        elif actual != expected:
            failures.append(f"MISMATCH {rel}: expected {expected[:16]}… got {actual[:16]}…")
        else:
            print(f"  ok    {rel:52s} {actual[:16]}…")

    # main_assembly_hash cross-check (SHA1 first 4 bytes, LE)
    dll = install / "data_sts2_windows_x86_64" / "sts2.dll"
    if dll.is_file():
        got = sha1_first4_le(dll)
        want = lock["game"]["main_assembly_hash"]
        if got != want:
            failures.append(f"main_assembly_hash mismatch: lock={want} computed={got}")
        else:
            print(f"  ok    main_assembly_hash = {got} (= release_info.json)")

    # Build payloads (optional): any entry in "build" with path+sha256 is a
    # build OUTPUT, not a game artifact. If present its hash must match; a
    # missing payload is not a failure (a fresh checkout has none yet).
    for key, payload in lock.get("build", {}).items():
        if not isinstance(payload, dict) or "path" not in payload or "sha256" not in payload:
            continue
        pp = ROOT / payload["path"]
        want = payload["sha256"]
        if pp.is_file():
            got = sha256(pp)
            if got == want:
                print(f"  ok    {payload['path']:52s} {got[:16]}… (build payload)")
            else:
                failures.append(f"BUILD PAYLOAD MISMATCH {payload['path']}: "
                                f"expected {want[:16]}… got {got[:16]}… -- rerun scripts/weave-and-aot.sh")
        else:
            print(f"  --    {payload['path']} not built yet (skipped)")

    # mod seam assertion: this round MUST be empty
    if MODS_LOCK.is_file():
        ml = json.loads(MODS_LOCK.read_text(encoding="utf-8"))
        if ml.get("mods"):
            failures.append(f"mod seam not empty: {len(ml['mods'])} mod(s) in mods.lock.json "
                            "-- this round does NOT build with mods")
        else:
            print("  ok    mods.lock.json is an empty list (mod seam preserved, not implemented)")
    extra = [p.name for p in MODS_DIR.iterdir() if p.name != ".gitkeep"] if MODS_DIR.is_dir() else []
    if extra:
        failures.append(f"mods/ is not empty: {extra} -- this round does NOT build with mods")
    else:
        print("  ok    mods/ contains only .gitkeep")

    if args.init and changed:
        LOCK.write_text(json.dumps(lock, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"\n  wrote {LOCK}")

    if failures:
        print("\n !! VERIFY FAILED", file=sys.stderr)
        for f in failures:
            print("   -", f, file=sys.stderr)
        return 1
    print("\n  all artifacts verified unchanged")
    return 0


if __name__ == "__main__":
    sys.exit(main())
