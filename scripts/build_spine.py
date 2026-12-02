#!/usr/bin/env python3
"""Build the Spine 4.2 GDExtension for OpenHarmony arm64 (musl).

The game ships Spine as a GDExtension but only Windows x86_64 binaries; the PCK
contains no arm64 .so. Without the extension, scenes referencing SpineSprite /
SpineMesh2D fail to load and a run dies at the map screen (NBossMapPoint NRE).
This script builds the official Spine 4.2 runtime against godot-cpp 4.5 with the
OHOS SDK's clang, producing a musl/aarch64 .so that loads in the HAP.

Prerequisites (one-time, network):
    git clone --depth 1 --branch 4.2 \\
        https://github.com/EsotericSoftware/spine-runtimes.git third_party/spine-4.2
    git clone --depth 1 --branch 4.5 \\
        https://github.com/godotengine/godot-cpp.git third_party/godot-cpp-4.5
    # SCons in WSL (used because the OHOS clang is a Windows binary and SCons
    # passes POSIX paths):
    python3 -m venv ~/scons-venv && ~/scons-venv/bin/pip install scons==4.11.1

Usage:
    py -3 scripts/build_spine.py            # build + stage into build/hap-payload
    py -3 scripts/build_spine.py --check    # verify the staged .so only

The output basename must match what tools/patch_pck.py wrote into the PCK's
addons/spine/spine_godot_extension.gdextension: OS_Unix::open_dynamic_library
falls back to exe_dir/<basename>, i.e. the HAP's libs/arm64-v8a/.
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _env  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SPINE = ROOT / "third_party" / "spine-4.2" / "spine-godot"
GODOT_CPP = ROOT / "third_party" / "godot-cpp-4.5"
TOOLCHAIN = _env.BUILD / "ohos-toolchain"
WSL_SPINE = _env.wsl_path(SPINE)
WSL_TOOLCHAIN = _env.wsl_path(TOOLCHAIN)
LIB_BASENAME = "libspine_godot.android.template_release.arm64.so"
BUILT = SPINE / "bin" / "linux" / "libspine_godot.linux.template_release.arm64.so"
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
        p.write_text(CLANG_SHIM.format(exe=exe), encoding="utf-8", newline="\n")
        p.chmod(0o755)
        print(f"  toolchain {p}")


def stage_sources() -> None:
    if not SPINE.is_dir():
        fail(f"{SPINE} missing -- see the docstring for the clone command")
    if not GODOT_CPP.is_dir():
        fail(f"{GODOT_CPP} missing -- clone godot-cpp 4.5 there")
    gcpp = SPINE / "godot-cpp"
    if not (gcpp / "SConstruct").is_file():
        if gcpp.exists():
            shutil.rmtree(gcpp)
        shutil.copytree(GODOT_CPP, gcpp)
        shutil.rmtree(gcpp / ".git", ignore_errors=True)
        print("  staged godot-cpp")
    scpp = SPINE / "spine_godot" / "spine-cpp"
    if not (scpp / "include" / "spine" / "Version.h").is_file():
        src = ROOT / "third_party" / "spine-4.2" / "spine-cpp" / "spine-cpp"
        if not src.is_dir():
            fail(f"{src} missing (sparse checkout spine-cpp?)")
        if scpp.exists():
            shutil.rmtree(scpp)
        shutil.copytree(src, scpp)
        print("  staged spine-cpp")


def build() -> None:
    script = (
        f"export PATH={WSL_TOOLCHAIN}:${HOME}/scons-venv/bin:$PATH; "
        f"cd {WSL_SPINE}/godot-cpp && scons platform=linux arch=arm64 "
        f"target=template_release use_llvm=yes use_static_cpp=no -j6 && "
        f"cd {WSL_SPINE} && scons platform=linux arch=arm64 "
        f"target=template_release use_llvm=yes use_static_cpp=no -j6"
    )
    print("  scons (WSL, -j6)")
    r = subprocess.run(["wsl.exe", "-e", "bash", "-lc", script],
                       cwd=ROOT, text=True)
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
    print(f"  sha256 {hashlib.sha256(STAGED.read_bytes()).hexdigest()}")


def check() -> None:
    if not STAGED.is_file():
        fail(f"{STAGED} missing")
    print(f"  {STAGED.relative_to(ROOT)} {STAGED.stat().st_size:,} bytes")
    print(f"  sha256 {hashlib.sha256(STAGED.read_bytes()).hexdigest()}")
    print("  reload on device: rebuild the HAP (build_hap.py) then reinstall")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="only verify the staged .so")
    args = ap.parse_args()
    if args.check:
        check()
        return
    ensure_toolchain()
    stage_sources()
    build()
    stage()


if __name__ == "__main__":
    main()
