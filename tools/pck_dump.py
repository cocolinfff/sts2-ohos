#!/usr/bin/env python3
"""Dump the StS2 PCK directory and extract named entries.

Godot 4.5 PCK (format v3) layout, verified against the shipped SlayTheSpire2.pck
and against third_party/godot-4.5/core/io/file_access_pack.h:

  header (0x70 bytes):
    0x00  magic "GDPC"
    0x04  uint32 pack format version (3)
    0x08  uint32 godot major / 0x0C minor / 0x10 patch
    0x14  uint32 pack_flags  (1<<0 PACK_DIR_ENCRYPTED, 1<<1 PACK_REL_FILEBASE,
                              1<<2 PACK_SPARSE_BUNDLE)
    0x18  uint64 file_base
    0x20  uint64 directory_offset   <-- V3 keeps the directory at the END
    0x28..0x6F  reserved (16 uint32)

  directory at directory_offset:
    uint32 file_count, then per entry:
      uint32 path_len; char path[path_len] (NUL-padded to 4)
      uint64 offset; uint64 size; uint8 md5[16]; uint32 flags
    offset is relative to file_base unless PACK_SPARSE_BUNDLE.

This tool is read-only and does not modify the game install.
"""

import argparse
import hashlib
import json
import os
import struct
import sys

DEFAULT_PCK = r"D:\SteamLibrary\steamapps\common\Slay the Spire 2\SlayTheSpire2.pck"


def read_header(f):
    h = f.read(0x70)
    if len(h) < 0x70 or h[:4] != b"GDPC":
        raise ValueError("not a Godot GDPC pack (or truncated header)")
    fmt = struct.unpack_from("<I", h, 4)[0]
    major, minor, patch = struct.unpack_from("<3I", h, 8)
    flags = struct.unpack_from("<I", h, 20)[0]
    file_base, dir_off = struct.unpack_from("<QQ", h, 24)
    return {
        "magic": "GDPC",
        "pck_format_version": fmt,
        "godot_version": f"{major}.{minor}.{patch}",
        "pack_flags": flags,
        "encrypted_directory": bool(flags & 1),
        "rel_filebase": bool(flags & 2),
        "sparse_bundle": bool(flags & 4),
        "file_base": file_base,
        "directory_offset": dir_off,
        "file_size": os.fstat(f.fileno()).st_size,
    }


def read_entries(f, hdr):
    f.seek(hdr["directory_offset"])
    size = hdr["file_size"] - hdr["directory_offset"]
    raw = f.read(size)
    if len(raw) < 4:
        raise ValueError("directory truncated")
    count = struct.unpack_from("<I", raw, 0)[0]
    pos = 4
    out = []
    for i in range(count):
        (plen,) = struct.unpack_from("<I", raw, pos); pos += 4
        path = raw[pos:pos + plen].rstrip(b"\x00").decode("utf-8", "replace")
        pos += plen
        off, sz = struct.unpack_from("<QQ", raw, pos); pos += 16
        md5 = raw[pos:pos + 16]; pos += 16
        (fl,) = struct.unpack_from("<I", raw, pos); pos += 4
        out.append({"path": path, "offset": off, "size": sz,
                    "md5": md5.hex(), "flags": fl})
    return count, out


def cmd_info(args):
    with open(args.pck, "rb") as f:
        hdr = read_header(f)
        count, entries = read_entries(f, hdr)
    hdr["entry_count_declared"] = count
    hdr["entry_count_parsed"] = len(entries)
    if args.json:
        print(json.dumps(hdr, indent=2, ensure_ascii=False))
    else:
        for k, v in hdr.items():
            print(f"  {k:24s}: {v}")
    return 0


def cmd_list(args):
    with open(args.pck, "rb") as f:
        hdr = read_header(f)
        count, entries = read_entries(f, hdr)
    for e in entries:
        if args.filter and args.filter.lower() not in e["path"].lower():
            continue
        if args.long:
            print(f"{e['offset']:>12x}  {e['size']:>10d}  f={e['flags']}  {e['path']}")
        else:
            print(e["path"])
    return 0


def cmd_extract(args):
    with open(args.pck, "rb") as f:
        hdr = read_header(f)
        count, entries = read_entries(f, hdr)
        by_path = {e["path"]: e for e in entries}
        for name in args.names:
            e = by_path.get(name)
            if e is None:
                print(f" !! not in pck: {name}", file=sys.stderr)
                return 1
            f.seek(hdr["file_base"] + e["offset"])
            data = f.read(e["size"])
            dest = os.path.join(args.out, name.replace("/", "__"))
            os.makedirs(args.out, exist_ok=True)
            with open(dest, "wb") as o:
                o.write(data)
            print(f"  {name:60s} -> {dest} ({len(data)} bytes, md5={hashlib.md5(data).hexdigest()})")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pck", default=DEFAULT_PCK, help="path to SlayTheSpire2.pck")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("info", help="show PCK header")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_info)

    p = sub.add_parser("list", help="list PCK entries")
    p.add_argument("--filter", help="substring filter on path")
    p.add_argument("--long", action="store_true", help="show offset/size/flags")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("extract", help="extract named entries")
    p.add_argument("names", nargs="+")
    p.add_argument("--out", default="config")
    p.set_defaults(func=cmd_extract)

    args = ap.parse_args()
    try:
        return args.func(args)
    except (OSError, ValueError, struct.error) as e:
        print(f" !! {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
