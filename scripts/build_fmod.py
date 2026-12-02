#!/usr/bin/env python3
"""Build the FMOD GDExtension for OpenHarmony arm64 (musl).

The official FMOD OpenHarmony package (`downloads/fmod-official/
fmodstudioapi20306openharmony.zip`, fetched by scripts/fmod-ohos/fetch_fmod.py)
ships arm64-v8a libraries plus the C/C++ headers, but not the Godot binding.
This script builds utopia-rise's godot-fmod (6.1.0-4.5.0) against godot-cpp 4.5
with the OHOS SDK clang, reusing the same platform=linux + shim trick as
scripts/build_spine.py.

Layout expected / produced:
    third_party/fmod-ohos/linux/{core,studio}/inc            (headers)
    third_party/fmod-ohos/linux/{core,studio}/lib/arm64     (libfmod*.so)
    third_party/fmod-gdextension/godot-cpp                  (staged godot-cpp 4.5)

Output is staged as libGodotFmod.android.template_release.arm64.so because that
is the name baked into the game's addons/fmod/fmod.gdextension openharmony
entries (see tools/patch_pck.py).

Usage:
    uv run --with scons==4.11.1 python -I scripts/build_fmod.py [--check]
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _env  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "third_party" / "fmod-gdextension"
GODOT_CPP = ROOT / "third_party" / "godot-cpp-4.5"
TOOLCHAIN = _env.BUILD / "ohos-toolchain"
WSL_EXT = _env.wsl_path(EXT)
WSL_TOOLCHAIN = _env.wsl_path(TOOLCHAIN)
LIB_BASENAME = "libGodotFmod.android.template_release.arm64.so"
BUILT = EXT / "demo" / "addons" / "fmod" / "libs" / "linux" / \
    "libGodotFmod.linux.template_release.arm64.so"
STAGED = _env.BUILD / "hap-payload" / LIB_BASENAME

CLANG_SHIM = """#!/bin/bash
# SCons toolchain shim: WSL paths -> Windows paths, OHOS arm64 musl target.
args=()
for a in "$@"; do
  a="${a//\/mnt\/d\//D:/}"
  a="${a//\/mnt\/c\//C:/}"
  args+=("$a")
done
exec %CLANGDIR%/%EXE% "${args[@]}" \
  --target=aarch64-linux-ohos \
  --sysroot=%SYSROOT% \
  -D__MUSL__ -fuse-ld=lld
"""


def fail(msg: str) -> None:
    print(f" !! {msg}", file=sys.stderr)
    sys.exit(1)


def ensure_toolchain() -> None:
    TOOLCHAIN.mkdir(parents=True, exist_ok=True)
    for name, exe in (("clang", "clang.exe"), ("clang++", "clang++.exe")):
        p = TOOLCHAIN / name
        p.write_text(CLANG_SHIM.replace("%EXE%", exe), encoding="utf-8", newline="\n")
        p.chmod(0o755)


def stage_sources() -> None:
    if not EXT.is_dir():
        fail(f"{EXT} missing -- clone https://github.com/utopia-rise/fmod-gdextension")
    if not GODOT_CPP.is_dir():
        fail(f"{GODOT_CPP} missing -- clone godot-cpp 4.5 there")
    gcpp = EXT / "godot-cpp"
    if not (gcpp / "SConstruct").is_file():
        if gcpp.exists():
            shutil.rmtree(gcpp)
        shutil.copytree(GODOT_CPP, gcpp)
        shutil.rmtree(gcpp / ".git", ignore_errors=True)
        print("  staged godot-cpp")

    fmod_linux = ROOT / "third_party" / "fmod-ohos" / "linux"
    if not (fmod_linux / "core" / "inc" / "fmod.h").is_file():
        fail("third_party/fmod-ohos/linux missing -- "
             "run scripts/fmod-ohos/fetch_fmod.py then unpack the zip")

    # The stock SConstruct hardcodes '-fuse-ld=gold' for linux, which cannot
    # link aarch64; our clang shim appends -fuse-ld=lld afterwards, which wins.
    sconstruct = EXT / "SConstruct"
    text = sconstruct.read_text(encoding="utf-8")
    if "-fuse-ld=gold" in text:
        sconstruct.write_text(text.replace("-fuse-ld=gold", "-fuse-ld=lld"),
                              encoding="utf-8")
        print("  patched SConstruct: gold -> lld")


def build() -> None:
    fmod_dir = _env.wsl_path(ROOT / "third_party" / "fmod-ohos") + "/"
    script = (
        f"export PATH={WSL_TOOLCHAIN}:${HOME}/scons-venv/bin:$PATH; "
        f"cd {WSL_EXT}/godot-cpp && scons platform=linux arch=arm64 "
        f"target=template_release use_llvm=yes use_static_cpp=no -j6 && "
        f"cd {WSL_EXT} && scons platform=linux arch=arm64 "
        f"target=template_release use_llvm=yes use_static_cpp=no "
        f"fmod_lib_dir={fmod_dir} -j6"
    )
    print("  scons (WSL, -j6)")
    r = subprocess.run(["wsl.exe", "-e", "bash", "-lc", script], cwd=ROOT)
    if r.returncode != 0:
        fail(f"scons exited {r.returncode}")
    if not BUILT.is_file():
        fail(f"build succeeded but {BUILT} is missing")


def stage() -> None:
    if not BUILT.is_file():
        fail(f"{BUILT} missing")
    STAGED.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(BUILT, STAGED)
    print(f"  {STAGED.relative_to(ROOT)} ({STAGED.stat().st_size / 1e6:.1f} MB)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="only verify the staged .so")
    args = ap.parse_args()
    if args.check:
        print(f"  {'ok' if STAGED.is_file() else 'missing'}: {STAGED}")
        return 0 if STAGED.is_file() else 1
    ensure_toolchain()
    stage_sources()
    build()
    stage()
    return 0


if __name__ == "__main__":
    sys.exit(main())
