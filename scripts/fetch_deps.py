#!/usr/bin/env python3
"""Clone the pinned third-party sources this port builds against.

Everything lands in `third_party/` (git-ignored). Re-running is a no-op for trees
that already exist; pass `--refresh` to fetch again.

    python scripts/fetch_deps.py            # clone what is missing
    python scripts/fetch_deps.py --check    # report only

Pinned revisions:
    godot           4.5.1-stable   engine source that we patch for OpenHarmony
    godot-cpp       4.5            GDExtension C++ bindings
    spine-runtimes  4.2            Spine runtime (sparse: spine-godot, spine-cpp)
    fmod-gdextension 6.1.0-4.5.0   Godot FMOD binding (tag)

FMOD's own OpenHarmony package is *not* on GitHub: fetch it with
`python scripts/fmod-ohos/fetch_fmod.py` (needs FMOD_USER / FMOD_PWD), then run
`python scripts/fetch_deps.py --layout-fmod` to arrange it the way the build
expects.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
THIRD = ROOT / "third_party"

REPOS = [
    ("godot-4.5.1-stable", "https://github.com/godotengine/godot.git", "4.5.1-stable", None),
    ("godot-cpp-4.5", "https://github.com/godotengine/godot-cpp.git", "4.5", None),
    ("spine-4.2", "https://github.com/EsotericSoftware/spine-runtimes.git", "4.2",
     ["spine-godot", "spine-cpp"]),
    ("fmod-gdextension", "https://github.com/utopia-rise/fmod-gdextension.git",
     "6.1.0-4.5.0", None),
]


def fail(msg: str) -> None:
    print(f" !! {msg}", file=sys.stderr)
    sys.exit(1)


def have_git() -> bool:
    return shutil.which("git") is not None


def clone(name: str, url: str, ref: str, sparse: list[str] | None, refresh: bool) -> None:
    dst = THIRD / name
    if dst.is_dir() and not refresh:
        print(f"  = {dst.relative_to(ROOT)}")
        return
    if not have_git():
        fail("git not found on PATH")
    if dst.exists():
        shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    print(f"  + {name} <- {url} @ {ref}")
    cmd = ["git", "clone", "--depth", "1", "--branch", ref]
    if sparse:
        cmd += ["--filter=blob:none", "--sparse"]
    cmd += [url, str(dst)]
    subprocess.run(cmd, check=True)
    if sparse:
        subprocess.run(["git", "-C", str(dst), "sparse-checkout", "set", *sparse],
                       check=True)


def layout_fmod() -> None:
    """Arrange the FMOD OpenHarmony package into the layout build_fmod.py wants.

    third_party/fmod-ohos/
        api/{core,studio}/{inc,lib/arm64-v8a}     as shipped
        linux/{core,studio}/{inc,lib/arm64}       what the SConstruct expects
    """
    api = THIRD / "fmod-ohos" / "api"
    if not (api / "core" / "inc" / "fmod.h").is_file():
        zips = sorted((ROOT / "downloads" / "fmod-official").glob("*openharmony*.zip"))
        if zips:
            print(f"  extracting {zips[-1].name}")
            with zipfile.ZipFile(zips[-1]) as z:
                z.extractall(THIRD / "fmod-ohos")
        else:
            fail("downloads/fmod-official/*openharmony*.zip missing -- "
                 "run scripts/fmod-ohos/fetch_fmod.py first")
    linux = THIRD / "fmod-ohos" / "linux"
    for part in ("core", "studio"):
        (linux / part / "inc").mkdir(parents=True, exist_ok=True)
        (linux / part / "lib" / "arm64").mkdir(parents=True, exist_ok=True)
        for f in (api / part / "inc").glob("*"):
            shutil.copyfile(f, linux / part / "inc" / f.name)
        for f in (api / part / "lib" / "arm64-v8a").glob("*.so"):
            shutil.copyfile(f, linux / part / "lib" / "arm64" / f.name)
    print(f"  = {linux.relative_to(ROOT)} (FMOD OpenHarmony layout)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="re-clone existing trees")
    ap.add_argument("--check", action="store_true", help="only report what is missing")
    ap.add_argument("--layout-fmod", action="store_true",
                    help="arrange downloads/fmod-official into third_party/fmod-ohos/linux")
    args = ap.parse_args()

    THIRD.mkdir(exist_ok=True)
    for name, url, ref, sparse in REPOS:
        dst = THIRD / name
        if args.check:
            print(f"  {'ok ' if dst.is_dir() else '-- '} {name} ({ref})")
            continue
        clone(name, url, ref, sparse, args.refresh)
    if args.layout_fmod:
        layout_fmod()
    if not args.check:
        print("\n  next: python scripts/build_engine.py --bundle")
    return 0


if __name__ == "__main__":
    sys.exit(main())
