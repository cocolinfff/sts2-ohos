#!/usr/bin/env python3
"""Mark the NativeAOT `__modules` section SHF_GNU_RETAIN in an ELF64 object.

Why
---
ILC emits module initializers into an ELF section literally named `__modules`
and the native runtime finds them through the linker-synthesised
`__start___modules` / `__stop___modules` markers.  lld (the only linker in the
OHOS SDK) with `-Wl,--gc-sections` drops that input section when its only
references are those synthesised markers: the markers stay undefined, and the
resulting .so cannot be dlopen'd on device:

    Error relocating .../sts2.so: __start___modules: symbol not found

Setting SHF_GNU_RETAIN (0x200000) on the section makes lld keep it even under
--gc-sections.  Verified against OHOS SDK 23 lld 15.

Usage
-----
    python3 scripts/keep_modules_section.py aot/.../sts2_aot_root.o
    python3 scripts/keep_modules_section.py --check aot/.../sts2_aot_root.o

The shim `scripts/clang-shims/clang` calls this automatically before every
final link, so the normal `weave-and-aot.sh` run needs no extra step.
"""
from __future__ import annotations

import struct
import sys

RETAIN = 0x200000  # SHF_GNU_RETAIN
SHT_SYMTAB_STRTAB = 3


def section_headers(buf: bytearray):
    if buf[:4] != b"\x7fELF" or buf[4] != 2 or buf[5] != 1:
        raise SystemExit("not a 64-bit little-endian ELF object")
    e_shoff = struct.unpack_from("<Q", buf, 0x28)[0]
    e_shentsize = struct.unpack_from("<H", buf, 0x3A)[0]
    e_shnum = struct.unpack_from("<H", buf, 0x3C)[0]
    e_shstrndx = struct.unpack_from("<H", buf, 0x3E)[0]
    if not e_shoff or not e_shnum:
        raise SystemExit("object has no section headers")
    def at(i: int) -> int:
        return e_shoff + i * e_shentsize
    str_off = struct.unpack_from("<Q", buf, at(e_shstrndx) + 0x18)[0]
    for i in range(e_shnum):
        name_off = struct.unpack_from("<I", buf, at(i))[0]
        end = buf.index(b"\0", str_off + name_off)
        yield i, at(i), buf[str_off + name_off:end].decode("utf-8", "replace")


def main() -> int:
    args = [a for a in sys.argv[1:]]
    check = "--check" in args
    args = [a for a in args if a != "--check"]
    if len(args) != 1:
        print(__doc__.strip().splitlines()[-4:], file=sys.stderr)
        return 2
    path = args[0]
    with open(path, "rb") as fh:
        buf = bytearray(fh.read())
    for _idx, off, name in section_headers(buf):
        if name == "__modules":
            flags = struct.unpack_from("<Q", buf, off + 0x08)[0]
            if flags & RETAIN:
                print(f"  __modules already SHF_GNU_RETAIN ({path})")
                return 0
            if check:
                print(f" !! __modules lacks SHF_GNU_RETAIN ({path})", file=sys.stderr)
                return 1
            struct.pack_into("<Q", buf, off + 0x08, flags | RETAIN)
            with open(path, "r+b") as fh:
                fh.seek(0)
                fh.write(buf)
            print(f"  __modules: 0x{flags:x} -> 0x{flags | RETAIN:x} ({path})")
            return 0
    print(f" !! no __modules section in {path}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
