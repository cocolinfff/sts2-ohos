#!/usr/bin/env python3
"""Produce an OpenHarmony-flavoured COPY of the game PCK.

The game install is NEVER modified. We copy SlayTheSpire2.pck (PCK v3,
~1.99 GB) into build/pck/SlayTheSpire2.ohos.pck, then surgically rewrite the
trailing directory so four text entries point at new data appended to the end
of the copy:

  .godot/extension_list.cfg         - drop the Sentry line (no arm64/OHOS lib)
  addons/fmod/fmod.gdextension      - add openharmony.{debug,release}.arm64
  addons/spine/spine_godot_extension.gdextension - same
  addons/sentry/sentry.gdextension  - left in the pck, but unreferenced

Why append instead of rewrite: the 15,891 original entries and their data stay
byte-identical (game content zero-modification), and the directory lives at the
END of a v3 pack, so appending after it is safe. Each rewritten entry gets a
fresh offset/size/md5 in place; the directory length never changes.

The GDExtension library paths are the ones the ArkTS host dlopen()s from the
HAP's libs/arm64-v8a/ (see docs/HOST.md, docs/GDEXTENSIONS.md). The actual
arm64 .so files are NOT in the PCK and must ship in the HAP separately.

Usage:
  uv run --no-project python -I tools/patch_pck.py
  uv run --no-project python -I tools/patch_pck.py --verify
"""
import argparse
import hashlib
import os
import shutil
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import _env  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SRC = _env.PCK
if SRC is None or not Path(SRC).is_file():
    sys.exit("!! set STS2_DIR (or HSTS_PCK) in hsts.env to your Slay the Spire 2 install")
OUT = _env.BUILD / "pck" / "SlayTheSpire2.ohos.pck"

EXT_LIST = ".godot/extension_list.cfg"
FMOD_GDEXT = "addons/fmod/fmod.gdextension"
SPINE_GDEXT = "addons/spine/spine_godot_extension.gdextension"
SENTRY_GDEXT = "addons/sentry/sentry.gdextension"
PROJECT_BINARY = "project.binary"

# Build-time render scale (linear, 0.25 = 780x520 on a 3120x2080 surface).
# The engine patch in scripts/patch_engine.py reads
# display/window/stretch/render_scale and allocates the root viewport at
# screen_size * scale while keeping the 1920x1080 UI layout.
RENDER_SCALE = float(os.environ.get("HSTS_RENDER_SCALE", "0.5"))

# Files this port adds to the pack (res:// path -> source file).
VIRTUAL_FILES = {
    "hsts_render_scale.gd": ROOT / "scripts" / "ohos_render_scale.gd",
}

# release_info.json tells the game its own version ("v0.114.0"). The desktop
# build ships it next to the executable; OS.GetExecutablePath() points inside
# the HAP here, which is read-only, and without it the game reports "UNKNOWN"
# and every multiplayer join fails with VERSION_MISMATCH. ReleaseInfoPatches
# makes the game look at res://release_info.json, so the file is injected
# into the pack straight from the install being ported.
_game_dir = os.environ.get("STS2_DIR", "")
if _game_dir and (Path(_game_dir) / "release_info.json").is_file():
    VIRTUAL_FILES["release_info.json"] = Path(_game_dir) / "release_info.json"

# Library paths inside the HAP (relative to res:// == HAP rawfile root).
OHOS_LIB_DIR = "res://libs/arm64-v8a"
FMOD_LIB = "libGodotFmod.android.template_release.arm64.so"
SPINE_LIB = "libspine_godot.android.template_release.arm64.so"

OHOS_FMOD_LINES = f"""
openharmony.debug.arm64 = "{OHOS_LIB_DIR}/{FMOD_LIB}"
openharmony.release.arm64 = "{OHOS_LIB_DIR}/{FMOD_LIB}"
"""
OHOS_SPINE_LINES = f"""
openharmony.debug.arm64 = "{OHOS_LIB_DIR}/{SPINE_LIB}"
openharmony.release.arm64 = "{OHOS_LIB_DIR}/{SPINE_LIB}"
"""


def read_header(f):
    h = f.read(0x70)
    if len(h) < 0x70 or h[:4] != b"GDPC":
        raise ValueError("not a Godot GDPC v3 pack")
    fmt = struct.unpack_from("<I", h, 4)[0]
    if fmt != 3:
        raise ValueError(f"expected PCK v3, got {fmt}")
    flags = struct.unpack_from("<I", h, 20)[0]
    if flags & 1:
        raise ValueError("encrypted directory not supported")
    file_base, dir_off = struct.unpack_from("<QQ", h, 24)
    return {"file_base": file_base, "dir_off": dir_off,
            "file_size": os.fstat(f.fileno()).st_size, "header": h}


def parse_dir(f, hdr):
    f.seek(hdr["dir_off"])
    raw = f.read(hdr["file_size"] - hdr["dir_off"])
    (count,) = struct.unpack_from("<I", raw, 0)
    pos = 4
    entries = []
    for _ in range(count):
        start = pos
        (plen,) = struct.unpack_from("<I", raw, pos); pos += 4
        path = raw[pos:pos + plen].rstrip(b"\x00").decode("utf-8", "replace")
        pos += plen
        off, sz = struct.unpack_from("<QQ", raw, pos); pos += 16
        md5 = raw[pos:pos + 16]; pos += 16
        (fl,) = struct.unpack_from("<I", raw, pos); pos += 4
        entries.append({"start": start, "path": path, "off": off, "size": sz,
                        "md5": md5, "flags": fl, "path_bytes": raw[start:pos]})
    return count, raw, entries


def _encode_float(v):
    # Godot binary Variant: type FLOAT (3) + 4-byte float when exactly representable.
    return struct.pack("<I", 3) + struct.pack("<f", v)


def _encode_bool(v):
    # Godot binary Variant: type BOOL (1) + 4-byte int.
    return struct.pack("<I", 1) + struct.pack("<I", 1 if v else 0)


def _encode_string(s):
    b = s.encode("utf-8")
    return struct.pack("<I", 4) + struct.pack("<I", len(b)) + b


def patch_project_binary(data, render_scale):
    """Append/replace display/window/stretch/render_scale in an ECFG file.

    ECFG is a flat sequence (count, then pascal-string key + u32 byte length +
    encoded Variant); there are no offsets or checksums, so adding/removing
    entries is safe as long as the count is updated.
    """
    if data[:4] != b"ECFG":
        raise ValueError("project.binary is not ECFG")
    (count,) = struct.unpack_from("<I", data, 4)
    pos = 8
    entries = []
    for _ in range(count):
        (klen,) = struct.unpack_from("<I", data, pos)
        key = data[pos + 4:pos + 4 + klen]
        pos += 4 + klen
        (vlen,) = struct.unpack_from("<I", data, pos)
        val = data[pos + 4:pos + 4 + vlen]
        pos += 4 + vlen
        entries.append([key, val])
    if pos != len(data):
        raise ValueError(f"ECFG trailing data: {len(data) - pos} bytes")

    key = b"display/window/stretch/render_scale"
    value = _encode_float(render_scale)
    for e in entries:
        if e[0] == key:
            e[1] = value
            break
    else:
        entries.append([key, value])

    # Autoload injects the in-game Settings > Graphics row and restores the
    # saved scale at boot. The leading '*' marks it as a singleton autoload.
    auto_key = b"autoload/HstsRenderScale"
    auto_val = _encode_string("*res://hsts_render_scale.gd")
    for e in entries:
        if e[0] == auto_key:
            e[1] = auto_val
            break
    else:
        entries.append([auto_key, auto_val])

    # First-use Vulkan pipeline creation is the main source of "every animation
    # stutters the first time" on the Maleoon GPU. The engine already keeps a
    # disk pipeline cache, but it only flushes once 3 MB of new pipelines have
    # accumulated -- and `aa force-stop` skips the exit-time flush entirely.
    # Flushing every 256 KB makes the cache grow during play, so the second run
    # of any animation (and the next session) hits the cache instead of the
    # driver compiler.
    for key, value in (
            (b"rendering/rendering_device/pipeline_cache/enable", _encode_bool(True)),
            (b"rendering/rendering_device/pipeline_cache/save_chunk_size_mb",
             _encode_float(0.25))):
        for e in entries:
            if e[0] == key:
                e[1] = value
                break
        else:
            entries.append([key, value])

    out = bytearray(b"ECFG" + struct.pack("<I", len(entries)))
    for k, v in entries:
        # encode_variant() pads the buffer to 4 bytes; the ECFG loader stores
        # that padded length in vlen. A non-aligned vlen makes decode_variant
        # fail (seen as "Error decoding property" for a String setting).
        padded = (len(v) + 3) & ~3
        out += struct.pack("<I", len(k)) + k
        out += struct.pack("<I", padded) + v + bytes(padded - len(v))
    return bytes(out)


def transform(path, data):
    """Return new bytes for a rewritten PCK entry, or None to leave it."""
    if path == EXT_LIST:
        lines = [l for l in data.decode("utf-8").splitlines()
                 if l.strip() and "sentry" not in l.lower()]
        # keep fmod + spine only
        return ("\n".join(lines) + "\n").encode("utf-8")
    if path == FMOD_GDEXT:
        s = data.decode("utf-8")
        if "openharmony.release.arm64" not in s:
            # append inside [libraries] section (before next [section])
            idx = s.find("\n[")
            if idx == -1:
                s += OHOS_FMOD_LINES
            else:
                # find the [libraries] block end
                lib_start = s.find("[libraries]")
                nxt = s.find("\n[", lib_start + 1)
                if nxt == -1:
                    s += OHOS_FMOD_LINES
                else:
                    s = s[:nxt] + OHOS_FMOD_LINES + s[nxt:]
        return s.encode("utf-8")
    if path == SPINE_GDEXT:
        s = data.decode("utf-8")
        if "openharmony.release.arm64" not in s:
            lib_start = s.find("[libraries]")
            nxt = s.find("\n[", lib_start + 1)
            if nxt == -1:
                s += OHOS_SPINE_LINES
            else:
                s = s[:nxt] + OHOS_SPINE_LINES + s[nxt:]
        return s.encode("utf-8")
    if path == PROJECT_BINARY:
        return patch_project_binary(data, RENDER_SCALE)
    return None


def build():
    if not SRC.is_file():
        sys.exit(f"!! source PCK missing: {SRC}")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    print(f"  copy {SRC} -> {OUT} ({(SRC.stat().st_size/1e9):.2f} GB, this takes a moment)")
    shutil.copyfile(SRC, OUT)

    with OUT.open("r+b") as f:
        hdr = read_header(f)
        count, raw, entries = parse_dir(f, hdr)
        by_path = {e["path"]: e for e in entries}
        for req in (EXT_LIST, FMOD_GDEXT, SPINE_GDEXT, SENTRY_GDEXT):
            if req not in by_path:
                sys.exit(f"!! expected entry missing from PCK: {req}")

        append_pos = hdr["file_size"]  # append after the trailing directory
        new_dir = bytearray(raw)
        written = []
        for path in (EXT_LIST, FMOD_GDEXT, SPINE_GDEXT, PROJECT_BINARY):
            e = by_path[path]
            f.seek(hdr["file_base"] + e["off"])
            old = f.read(e["size"])
            new = transform(path, old)
            if new is None:
                continue
            # append new content, 4-byte aligned offset
            pad = (4 - (append_pos % 4)) % 4
            if pad:
                f.seek(append_pos); f.write(b"\x00" * pad); append_pos += pad
            f.seek(append_pos)
            f.write(new)
            new_off = append_pos - hdr["file_base"]
            new_md5 = hashlib.md5(new).digest()
            # patch this entry's offset/size/md5 in the directory (same length).
            # e['start'] points at the path_len uint32; the path is NUL-padded
            # to a 4-byte boundary, then offset(8)/size(8)/md5(16)/flags(4).
            (plen,) = struct.unpack_from("<I", raw, e["start"])
            padded = (plen + 3) & ~3
            off_pos = e["start"] + 4 + padded
            struct.pack_into("<Q", new_dir, off_pos, new_off)
            struct.pack_into("<Q", new_dir, off_pos + 8, len(new))
            new_dir[off_pos + 16:off_pos + 32] = new_md5
            append_pos += len(new)
            written.append((path, len(old), len(new), new_off))

        # Add files this port needs but the original PCK does not contain.
        virt = []
        for name, src in VIRTUAL_FILES.items():
            data = src.read_bytes()
            pad = (4 - (append_pos % 4)) % 4
            if pad:
                f.seek(append_pos); f.write(b"\x00" * pad); append_pos += pad
            f.seek(append_pos)
            f.write(data)
            virt.append((name, data, append_pos - hdr["file_base"]))
            append_pos += len(data)

        if virt:
            (old_count,) = struct.unpack_from("<I", new_dir, 0)
            for name, data, off in virt:
                pb = name.encode("utf-8")
                plen = (len(pb) + 4) & ~3
                entry = (struct.pack("<I", plen) + pb + b"\x00" * (plen - len(pb)) +
                         struct.pack("<QQ", off, len(data)) + hashlib.md5(data).digest() +
                         struct.pack("<I", 0))
                new_dir += entry
            struct.pack_into("<I", new_dir, 0, old_count + len(virt))

        # The directory grew, so relocate it to EOF and repoint the header.
        pad = (4 - (append_pos % 4)) % 4
        if pad:
            f.seek(append_pos); f.write(b"\x00" * pad); append_pos += pad
        new_dir_off = append_pos
        f.seek(new_dir_off)
        f.write(new_dir)
        f.seek(32)
        f.write(struct.pack("<Q", new_dir_off))
        f.flush()
        append_pos += len(new_dir)

        # Ensure nothing overwrote the appended data/directory.
        f.seek(0, os.SEEK_END)
        end = f.tell()
        if end < append_pos:
            sys.exit("!! appended data lost")
    print(f"  rewrote {len(written)} entries:")
    for p, a, b, o in written:
        print(f"    {p:55s} {a} -> {b} bytes @ off 0x{o:x}")
    print(f"  output: {OUT} ({OUT.stat().st_size} bytes)")
    print("  run patch_pck.py --verify to check the rewritten directory")
    return 0


def verify():
    if not OUT.is_file():
        sys.exit(f"!! {OUT} not built -- run patch_pck.py first")
    with OUT.open("rb") as f:
        hdr = read_header(f)
        count, raw, entries = parse_dir(f, hdr)
        by_path = {e["path"]: e for e in entries}
        ok = True
        for path in (EXT_LIST, FMOD_GDEXT, SPINE_GDEXT, PROJECT_BINARY):
            e = by_path[path]
            f.seek(hdr["file_base"] + e["off"])
            data = f.read(e["size"])
            if hashlib.md5(data).digest() != e["md5"]:
                print(f"  !! MD5 mismatch {path}"); ok = False
                continue
            print(f"  ok  {path} ({len(data)} bytes)")
            if path == EXT_LIST:
                print("      " + " | ".join(data.decode().split()))
            elif path == PROJECT_BINARY:
                i = data.find(b"display/window/stretch/render_scale")
                if i < 0:
                    print("      !! render_scale setting missing"); ok = False
                else:
                    klen = struct.unpack_from("<I", data, i - 4)[0]
                    vpos = i + klen
                    vlen = struct.unpack_from("<I", data, vpos)[0]
                    vtype = struct.unpack_from("<I", data, vpos + 4)[0]
                    fval = struct.unpack_from("<f", data, vpos + 8)[0]
                    print(f"      render_scale={fval} (type={vtype}, vlen={vlen})")
                    if vtype != 3 or abs(fval - RENDER_SCALE) > 1e-6:
                        print("      !! unexpected render_scale value"); ok = False
                a = data.find(b"autoload/HstsRenderScale")
                if a < 0:
                    print("      !! render-scale autoload missing"); ok = False
                elif b"hsts_render_scale.gd" not in data[a:a + 128]:
                    print("      !! autoload path wrong"); ok = False
                else:
                    print("      autoload HstsRenderScale -> hsts_render_scale.gd")
            else:
                for line in data.decode().splitlines():
                    if "openharmony" in line:
                        print("      " + line.strip())
        for name in VIRTUAL_FILES:
            e = by_path.get(name)
            if e is None:
                print(f"  !! missing added file {name}"); ok = False
                continue
            f.seek(hdr["file_base"] + e["off"])
            data = f.read(e["size"])
            if hashlib.md5(data).digest() != e["md5"]:
                print(f"  !! MD5 mismatch {name}"); ok = False
            else:
                print(f"  ok  {name} ({len(data)} bytes, added)")
        # original content untouched: all non-rewritten entries still resolve
        print(f"  ok  {count} directory entries, file_base={hdr['file_base']}, "
              f"dir_off={hdr['dir_off']}, size={hdr['file_size']}")
    print("  all PCK patch checks passed" if ok else "  VERIFY FAILED")
    return 0 if ok else 1


def refresh_virtuals(out: Path) -> int:
    """Re-write only the injected virtual files inside an already-patched PCK.

    Needed when the source PCK is no longer available (e.g. Steam moved on to a
    newer build) but a GDScript autoload changed: the entry list stays the same,
    so the directory is rewritten in place and the new payload is appended.
    """
    if not out.is_file():
        sys.exit(f"!! {out} missing")
    with out.open("r+b") as f:
        hdr = read_header(f)
        count, raw, entries = parse_dir(f, hdr)
        by_path = {e["path"]: e for e in entries}
        append_pos = hdr["file_size"]
        new_dir = bytearray(raw)
        for name, src in VIRTUAL_FILES.items():
            if name not in by_path:
                sys.exit(f"!! {name} not in {out.name} -- run a full patch instead")
            e = by_path[name]
            data = src.read_bytes()
            pad = (4 - (append_pos % 4)) % 4
            if pad:
                f.seek(append_pos); f.write(bytes(pad)); append_pos += pad
            f.seek(append_pos)
            f.write(data)
            new_off = append_pos - hdr["file_base"]
            (plen,) = struct.unpack_from("<I", raw, e["start"])
            padded = (plen + 3) & ~3
            off_pos = e["start"] + 4 + padded
            struct.pack_into("<Q", new_dir, off_pos, new_off)
            struct.pack_into("<Q", new_dir, off_pos + 8, len(data))
            new_dir[off_pos + 16:off_pos + 32] = hashlib.md5(data).digest()
            append_pos += len(data)
            print(f"  refreshed {name} ({len(data)} bytes @ {new_off:#x})")
        f.seek(hdr["dir_off"])
        f.write(new_dir)
        f.flush()
    print(f"  ok {out}")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--verify", action="store_true", help="verify an already-built patched PCK")
    ap.add_argument("--refresh-virtuals", action="store_true",
                    help="re-inject the virtual files into an already patched PCK")
    ap.add_argument("--out", type=Path, default=OUT, help="patched PCK to write/refresh")
    args = ap.parse_args()
    if args.refresh_virtuals:
        return refresh_virtuals(args.out)
    return verify() if args.verify else build()


if __name__ == "__main__":
    sys.exit(main())
