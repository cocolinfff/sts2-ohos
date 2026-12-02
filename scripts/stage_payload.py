#!/usr/bin/env python3
"""Stage the OHOS HAP payload with the exact names Godot's mono loader expects.

Godot 4.5.1 gd_mono.cpp (UNIX_ENABLED branch) resolves the NativeAOT library as:
    api_assemblies_dir/<assembly_name>.so
Our OHOS patch forces api_assemblies_dir = exe_dir, and project.binary has
dotnet/project/assembly_name = "sts2", so the payload MUST be named sts2.so.

This script stages into build/hap-payload/ (never touches the game install):
    sts2.so                     <- build/dist/sts2.stripped.so (118 MB, stripped)
    SlayTheSpire2.ohos.pck      <- build/pck/SlayTheSpire2.ohos.pck (patched copy)
    libgodot.so                 <- engine bin/libgodot.openharmony...so (if present)

GDExtension arm64 libs (FMOD/Spine) are NOT here yet: see docs/GDEXTENSIONS.md.
When they are supplied, drop them into build/hap-payload/ too and this script
will list them. The ArkTS host dlopen()s them from the HAP lib dir.

Usage:
    uv run --no-project python -I scripts/stage_payload.py
"""
import hashlib
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import _env  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DIST = _env.BUILD / "dist"
PCK = _env.BUILD / "pck" / "SlayTheSpire2.ohos.pck"
ENGINE_BIN = _env.BUILD / "engine-src" / "bin"
OUT = _env.BUILD / "hap-payload"


def copy_if_changed(src: Path, dst: Path, label: str = "") -> bool:
    """Copy only when size/mtime differ.

    The payload is ~2.2 GB and every rebuild used to re-copy it three times
    (pck -> payload -> rawfile). That dominated iteration time for changes that
    only touch ArkTS or a GDScript autoload, so skip byte-identical files.
    """
    if dst.is_file():
        s, d = src.stat(), dst.stat()
        if s.st_size == d.st_size and int(s.st_mtime) == int(d.st_mtime):
            return False
    shutil.copyfile(src, dst)
    shutil.copystat(src, dst)
    return True


def sha256(p):
    h = hashlib.sha256()
    with p.open("rb") as f:
        for c in iter(lambda: f.read(1 << 22), b""):
            h.update(c)
    return h.hexdigest()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    staged = []

    # NativeAOT payload -> sts2.so (name is load-bearing, see docstring).
    src = DIST / "sts2.stripped.so"
    if not src.is_file():
        sys.exit(f"!! {src} missing -- run scripts/weave-and-aot.sh first")
    dst = OUT / "sts2.so"
    copy_if_changed(src, dst)
    staged.append((dst, src.stat().st_size))

    # Patched PCK (Sentry removed, OHOS GDExtension entries added).
    if not PCK.is_file():
        sys.exit(f"!! {PCK} missing -- run tools/patch_pck.py first")
    dst = OUT / "SlayTheSpire2.ohos.pck"
    shutil.copyfile(PCK, dst)
    staged.append((dst, PCK.stat().st_size))

    # Godot OpenHarmony's godot_init() reads a rawfile named "_cl_": each line
    # becomes one argv element for Main::setup(). Without this, the engine auto-
    # searches for a PCK named after EXEC_PATH's basename ("template.pck") and
    # never finds our SlayTheSpire2.ohos.pck. --main-pack takes priority.
    # FileAccessOpenHarmony maps paths starting with BUNDLE_RESOURCE_DIR to
    # OH_ResourceManager rawfile entries.
    rawfile_dir = "/data/storage/el1/bundle/resources/rawfile/"
    cl = OUT / "_cl_"
    args = ["--main-pack", rawfile_dir + "SlayTheSpire2.ohos.pck", "--print-fps"]
    # Optional A/B knob: mobile skips forward+ 3D features. 2D canvas is the same.
    method = os.environ.get("HSTS_RENDERING_METHOD", "").strip()
    if method:
        args += ["--rendering-method", method]
    mp_arg = os.environ.get("HSTS_MP_HOST", "").strip()
    if mp_arg:
        args.append("--mp-host=" + mp_arg)
    cl.write_text("\n".join(args) + "\n", encoding="utf-8")
    staged.append((cl, cl.stat().st_size))
    # LAN multiplayer: the ENet join path needs an address and the app
    # sandbox cannot be written from hdc, so stage it as a rawfile. ArkTS
    # copies it into <filesDir> at startup (patch_host.py: patch_index_mp_host).
    mp_host = os.environ.get("HSTS_MP_HOST", "").strip()
    mp = OUT / "mp_host.txt"
    if mp_host:
        mp.write_text(mp_host, encoding="utf-8")
        staged.append((mp, mp.stat().st_size))
        print(f"  mp_host.txt -> {mp_host}")
    elif mp.exists():
        mp.unlink()
    print("  _cl_  -> " + " ".join(args))

    # Engine .so: SCsub names it libgodot.openharmony.template_release.arm64.so.
    # The hvigor template links libgodot.so, so stage under that name.
    engine_candidates = sorted(ENGINE_BIN.glob("libgodot.openharmony.*.so"))
    if engine_candidates:
        e = engine_candidates[-1]
        shutil.copyfile(e, OUT / "libgodot.so")
        staged.append((OUT / "libgodot.so", e.stat().st_size))
        print(f"  engine: {e.name}")
    else:
        print("  --  engine .so not built yet (skipped; rerun after build_engine.py --bundle)")

    # Official FMOD for OpenHarmony (2.03.06): libfmod.so/libfmodstudio.so are
    # NEEDED by libGodotFmod...so, so they must live in the same lib dir.
    fmod_api = ROOT / "third_party" / "fmod-ohos" / "api"
    for part in ("core", "studio"):
        src = fmod_api / part / "lib" / "arm64-v8a" / f"libfmod{'studio' if part == 'studio' else ''}.so"
        if not src.is_file():
            print(f"  --  {src.name} missing (run scripts/fmod-ohos/fetch_fmod.py)")
            continue
        dst = OUT / src.name
        copy_if_changed(src, dst)
        staged.append((dst, src.stat().st_size))

    # List any GDExtension arm64 libs the user may have dropped in.
    for lib in sorted(OUT.glob("lib*Fmod*.so")) + sorted(OUT.glob("lib*spine*.so")) + \
               sorted(OUT.glob("libfmod*.so")):
        if lib.name not in {s[0].name for s in staged}:
            print(f"  GDExtension lib present: {lib.name}")

    print(f"\n  staged {len(staged)} payload files into {OUT}:")
    for p, sz in staged:
        print(f"    {p.name:40s} {sz:>12,d} bytes  sha256={sha256(p)[:16]}...")
    print("\n  NOTE: 'sts2.so' must land next to libgodot.so (exe_dir).")
    print("  See docs/HOST.md for the EXEC_PATH '/template' caveat to verify on device.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
