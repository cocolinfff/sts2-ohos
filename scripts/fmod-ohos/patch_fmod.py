#!/usr/bin/env python3
"""Make the free Android FMOD core library loadable on OpenHarmony.

We cannot obtain the official OpenHarmony FMOD build (sales-gated), so we reuse
the Android arm64 binaries from the Utopia-rise addons and patch the handful of
Android-isms that block them:

  1. ``__errno@LIBC`` / friends use the bionic symbol version.  musl does not
     publish a ``LIBC`` version, so the loader refuses to relocate.  The version
     tags are stripped with patchelf and the bionic shim is added as a NEEDED
     entry (see ``shim_bionic.c``).
  2. ``FMOD_System_Create`` calls ``FMOD_Android_JNI_Init``, which needs a JavaVM
     that OpenHarmony does not have.  The call site is replaced with
     ``mov w0, #0`` so creation proceeds with the global JVM slot pointing at a
     fake VM installed at runtime by the host (``main.c: install_fake_jvm``).
  3. The OpenSL ES output advertises Android-only interface ids.  OHOS ships
     ``SL_IID_BUFFERQUEUE`` instead of ``SL_IID_ANDROIDSIMPLEBUFFERQUEUE`` and has
     no ``SL_IID_ANDROIDCONFIGURATION``; both strings are rewritten in place
     (same length, so no offsets move).

Every patch is verified by byte comparison, so re-running is a no-op.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "downloads/fmod-android/arm64"
DST = ROOT / "downloads/fmod-android/patched"
SHIM = SRC / "libbionic_shim.so"
PATCHELF = "patchelf"  # run through WSL (~/bin/patchelf)

# .text is mapped at 0x911d0 while its file offset is 0x8d1d0 -> delta 0x4000.
TEXT_DELTA = 0x4000

PATCHES = [
    # (name, vaddr, original, patched)
    ("skip FMOD_Android_JNI_Init in System_Create", 0x1207DC,
     bytes.fromhex("a3e30094"), bytes.fromhex("00008052")),
]

# Optional: keep the Android interface ids intact and let the OpenSL shim
# (shim_opensl.c) map them onto OHOS equivalents instead.
STRINGS = [] if os.environ.get("FMOD_KEEP_OPENSL_STRINGS") else [
    ("SL_IID_ANDROIDSIMPLEBUFFERQUEUE", "SL_IID_BUFFERQUEUE"),
    ("SL_IID_ANDROIDCONFIGURATION", "SL_IID_ZZZZ"),
]


def run_patchelf(*args: str) -> None:
    """Invoke patchelf from WSL, translating Windows paths to /mnt/<drive>/..."""
    translated = []
    for a in args:
        p = Path(a)
        if p.exists() or a.startswith(("--", "+")):
            if p.exists():
                drive = p.drive.rstrip(":").lower()
                rest = str(p).replace("\\", "/").split(":", 1)[1]
                translated.append(f"/mnt/{drive}{rest}")
            else:
                translated.append(a)
        else:
            translated.append(a)
    subprocess.run(["wsl", "-e", "bash", "-lc",
                    " ".join(["~/bin/" + PATCHELF] + translated)], check=True)


def patch_binary(path: Path) -> None:
    data = bytearray(path.read_bytes())
    # The JNI call site only exists in the core library; studio forwards to it.
    patches = PATCHES if path.name == "libfmod.so" else []
    for name, vaddr, old, new in patches:
        off = vaddr - TEXT_DELTA
        cur = data[off:off + len(old)]
        if cur == new:
            print(f"  = {name} (already patched)")
            continue
        if cur != old:
            raise SystemExit(f"  ! {name}: unexpected bytes {cur.hex()} at {vaddr:#x}")
        data[off:off + len(old)] = new
        print(f"  + {name}")
    for old_s, new_s in STRINGS:
        old_b = old_s.encode() + b"\0"
        new_b = new_s.encode() + b"\0"
        if len(new_b) > len(old_b):
            raise SystemExit(f"  ! string {old_s} does not fit")
        n = data.count(old_b)
        if n == 0:
            print(f"  = string {old_s} (already patched)")
            continue
        data[:] = data.replace(old_b, new_b + b"\0" * (len(old_b) - len(new_b)))
        print(f"  + string {old_s} -> {new_s} ({n})")
    path.write_bytes(data)


def main() -> int:
    if not SRC.exists():
        raise SystemExit(f"missing {SRC}")
    DST.mkdir(parents=True, exist_ok=True)
    for name in ("libfmod.so", "libfmodstudio.so"):
        src = SRC / name
        if not src.exists():
            shutil.copy2(SRC / name, DST / name)
        dst = DST / name
        print(f"[fmod] {name}")
        shutil.copy2(src, dst)
        run_patchelf("--clear-symbol-version", "__errno", str(dst))
        run_patchelf("--add-needed", "libbionic_shim.so", str(dst))
        patch_binary(dst)
    print(f"[fmod] ok -> {DST}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
