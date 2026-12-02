#!/usr/bin/env python3
"""Rewrite a Godot PCK keeping only the entries you want (compaction).

Use this *after* tools/patch_pck.py: the patched pack is the input, and this
writes a fresh pack containing only the surviving entries, so dropped content
actually disappears from the file (removing a directory entry alone would leave
the bytes behind).

    python tools/pck_compact.py --pck build/pck/SlayTheSpire2.ohos.pck \\
        --out build/pck/SlayTheSpire2.slim.pck \\
        --drop '*CJKtc*' --drop '*CJKjp*' --drop '*SourceHanSerifTC*' \\
        --drop '*Gyeonggi*'          # Korean serif face

    ... --report        # only print what the patterns would remove

Every dropped byte is content the port does not need: the goal is a smaller HAP
without touching the game's own data on disk. Patterns are fnmatch globs matched
against the full in-pack path, so `*CJKtc*` catches both the .fontdata and its
.import.

The header is copied verbatim (pack format, engine version, flags), entry order
is preserved, and the directory is written at the end as the format expects.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import shutil
import struct
import sys
from pathlib import Path

HEADER_SIZE = 0x70
DEFAULT_FILE_BASE = 112


def read_header(f) -> dict:
    h = f.read(HEADER_SIZE)
    if len(h) < HEADER_SIZE or h[:4] != b"GDPC":
        raise SystemExit("not a Godot GDPC pack")
    (fmt, major, minor, patch, flags) = struct.unpack_from("<5I", h, 4)
    file_base, dir_off = struct.unpack_from("<QQ", h, 24)
    return {"header": h, "format": fmt, "godot": (major, minor, patch),
            "flags": flags, "file_base": file_base, "dir_offset": dir_off,
            "size": None}


def read_entries(f, hdr) -> list[dict]:
    f.seek(hdr["dir_offset"])
    raw = f.read()
    (count,) = struct.unpack_from("<I", raw, 0)
    pos = 4
    out = []
    for _ in range(count):
        (plen,) = struct.unpack_from("<I", raw, pos)
        pos += 4
        path = raw[pos:pos + plen].rstrip(b"\x00").decode("utf-8", "replace")
        pos += plen
        off, size = struct.unpack_from("<QQ", raw, pos)
        pos += 16
        md5 = raw[pos:pos + 16]
        pos += 16
        (flags,) = struct.unpack_from("<I", raw, pos)
        pos += 4
        out.append({"path": path, "offset": off, "size": size,
                    "md5": md5, "flags": flags})
    return out


def human(n: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return f"{n:,.1f} {unit}"
        n /= 1024
    return f"{n:,.1f} GiB"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pck", type=Path, required=True, help="patched PCK to read")
    ap.add_argument("--out", type=Path, help="where to write the compacted pack")
    ap.add_argument("--drop", action="append", default=[],
                    help="fnmatch glob of entries to remove (repeatable)")
    ap.add_argument("--report", action="store_true", help="print the plan, write nothing")
    args = ap.parse_args()

    if not args.drop:
        raise SystemExit("nothing to do: pass at least one --drop pattern")
    if not args.report and args.out is None:
        raise SystemExit("--out is required unless --report")

    src = args.pck
    with src.open("rb") as f:
        hdr = read_header(f)
        hdr["size"] = src.stat().st_size
        entries = read_entries(f, hdr)

        keep, drop = [], []
        for e in entries:
            if any(fnmatch.fnmatch(e["path"], pat) for pat in args.drop):
                drop.append(e)
            else:
                keep.append(e)

        kept_bytes = sum(e["size"] for e in keep)
        dropped_bytes = sum(e["size"] for e in drop)
        print(f"{src.name}: {len(entries):,} entries, {human(hdr['size'])}")
        print(f"  keep {len(keep):,}  ({human(kept_bytes)})")
        print(f"  drop {len(drop):,}  ({human(dropped_bytes)})")
        for e in sorted(drop, key=lambda x: -x["size"])[:12]:
            print(f"    - {human(e['size']):>12s}  {e['path']}")
        if len(drop) > 12:
            print(f"    ... and {len(drop) - 12} more")

        if args.report:
            est = HEADER_SIZE + kept_bytes + 4 + sum(
                4 + ((len(e["path"].encode()) + 4) & ~3) + 16 + 16 + 4 for e in keep)
            print(f"\n  estimated output ~{human(est)} "
                  f"(saves ~{human(hdr['size'] - est)})")
            return 0

        out = args.out
        out.parent.mkdir(parents=True, exist_ok=True)
        file_base = DEFAULT_FILE_BASE
        tmp = out.with_suffix(out.suffix + ".tmp")

        new_entries = []
        with tmp.open("wb") as w:
            header = bytearray(hdr["header"])
            struct.pack_into("<Q", header, 24, file_base)
            w.write(header)                       # 0x70 bytes == file_base
            w.write(bytes(file_base - HEADER_SIZE))
            pos = file_base
            for e in keep:
                f.seek(hdr["file_base"] + e["offset"])
                md5 = hashlib.md5()
                remaining = e["size"]
                chunk = 1 << 22
                while remaining:
                    data = f.read(min(chunk, remaining))
                    if not data:
                        raise SystemExit(f"truncated payload at {e['path']}")
                    md5.update(data)
                    w.write(data)
                    remaining -= len(data)
                new_entries.append({"path": e["path"], "offset": pos - file_base,
                                    "size": e["size"], "md5": md5.digest(),
                                    "flags": e["flags"]})
                pos += e["size"]

            # directory at EOF
            pad = (4 - (pos % 4)) % 4
            if pad:
                w.write(bytes(pad))
                pos += pad
            dir_off = pos
            d = bytearray(struct.pack("<I", len(new_entries)))
            for e in new_entries:
                pb = e["path"].encode("utf-8")
                plen = (len(pb) + 4) & ~3
                d += struct.pack("<I", plen) + pb + bytes(plen - len(pb))
                d += struct.pack("<QQ", e["offset"], e["size"])
                d += e["md5"] + struct.pack("<I", e["flags"])
            w.write(d)
            struct.pack_into("<Q", header, 32, dir_off)
            w.seek(0)
            w.write(header)

        tmp.replace(out)
        print(f"\n  wrote {out} ({human(out.stat().st_size)})")
        # cheap re-read to prove the directory is parseable
        with out.open("rb") as f2:
            h2 = read_header(f2)
            ents2 = read_entries(f2, h2)
        print(f"  verified: {len(ents2):,} entries, dir_off={h2['dir_offset']}")
        if len(ents2) != len(keep):
            raise SystemExit("!! entry count mismatch after compaction")
    return 0


if __name__ == "__main__":
    sys.exit(main())
