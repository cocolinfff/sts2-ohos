#!/usr/bin/env python3
"""Size report for a Godot PCK: what is actually taking the space.

The port ships the game's own pack, so package size is dominated by game assets.
This tool answers "where would a diet actually help?" before touching anything:

    uv run --no-project python -I tools/pck_stats.py --pck <file.pck>
    ... --top 30          # biggest files
    ... --dirs            # per top-level directory
    ... --ext .ctex       # only one extension, with individual sizes
    ... --json out.json   # machine-readable

Read-only: it walks the directory table (see pck_dump.py) and stats entries.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read_pck(pck: Path):
    """Return (entries, header) using the Godot 4 pack v3 layout."""
    with pck.open("rb") as f:
        hdr = f.read(0x70)
        if hdr[:4] != b"GDPC":
            raise SystemExit("not a Godot GDPC pack")
        (fmt,) = struct.unpack_from("<I", hdr, 4)
        flags = struct.unpack_from("<I", hdr, 20)[0]
        file_base, dir_off = struct.unpack_from("<QQ", hdr, 24)
        if flags & 1:
            raise SystemExit("encrypted directory is not supported")
        f.seek(dir_off)
        raw = f.read()
    (count,) = struct.unpack_from("<I", raw, 0)
    pos = 4
    entries = []
    for _ in range(count):
        (plen,) = struct.unpack_from("<I", raw, pos)
        pos += 4
        path = raw[pos:pos + plen].rstrip(b"\x00").decode("utf-8", "replace")
        pos += plen
        off, size = struct.unpack_from("<QQ", raw, pos)
        pos += 16 + 16
        (eflags,) = struct.unpack_from("<I", raw, pos)
        pos += 4
        entries.append({"path": path, "offset": off, "size": size, "flags": eflags})
    return entries, {"format": fmt, "file_base": file_base,
                     "dir_offset": dir_off, "file_size": pck.stat().st_size}


def human(n: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return f"{n:,.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:,.1f} GiB"


def top_dir(path: str) -> str:
    parts = path.split("/")
    return parts[0] if len(parts) > 1 else "(root)"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pck", type=Path, required=True)
    ap.add_argument("--top", type=int, default=20, help="show N biggest files")
    ap.add_argument("--dirs", action="store_true", help="per top-level directory")
    ap.add_argument("--ext", default=None, help="only files with this suffix")
    ap.add_argument("--json", type=Path, default=None)
    ap.add_argument("--min-size", type=int, default=0)
    args = ap.parse_args()

    entries, hdr = read_pck(args.pck)
    total = sum(e["size"] for e in entries)
    print(f"{args.pck}")
    print(f"  pack {human(hdr['file_size'])}, {len(entries):,} entries, "
          f"payload {human(total)}")
    print(f"  overhead {human(hdr['file_size'] - total)}")

    by_ext: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
    by_dir: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
    for e in entries:
        ext = os.path.splitext(e["path"])[1].lower() or "(none)"
        by_ext[ext][0] += e["size"]
        by_ext[ext][1] += 1
        d = top_dir(e["path"])
        by_dir[d][0] += e["size"]
        by_dir[d][1] += 1

    print("\n  by extension")
    for ext, (size, count) in sorted(by_ext.items(), key=lambda kv: -kv[1][0])[:16]:
        share = 100.0 * size / total if total else 0.0
        print(f"    {ext:12s} {human(size):>12s}  {share:5.1f}%  {count:>7,} files")

    if args.dirs:
        print("\n  by top-level directory")
        for d, (size, count) in sorted(by_dir.items(), key=lambda kv: -kv[1][0])[:20]:
            share = 100.0 * size / total if total else 0.0
            print(f"    {d:24s} {human(size):>12s}  {share:5.1f}%  {count:>7,} files")

    pool = entries
    if args.ext:
        suffix = args.ext if args.ext.startswith(".") else "." + args.ext
        pool = [e for e in entries if e["path"].lower().endswith(suffix.lower())]
        print(f"\n  {len(pool):,} entries with {suffix}")
    pool = [e for e in pool if e["size"] >= args.min_size]
    biggest = sorted(pool, key=lambda e: -e["size"])[:args.top]
    if biggest:
        print(f"\n  biggest files")
        for e in biggest:
            print(f"    {human(e['size']):>12s}  {e['path']}")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps({
            "pck": str(args.pck), "header": hdr, "payload": total,
            "by_extension": {k: {"bytes": v[0], "files": v[1]} for k, v in by_ext.items()},
            "by_directory": {k: {"bytes": v[0], "files": v[1]} for k, v in by_dir.items()},
            "biggest": [{"path": e["path"], "size": e["size"]} for e in biggest],
        }, indent=2), encoding="utf-8")
        print(f"\n  json -> {args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
