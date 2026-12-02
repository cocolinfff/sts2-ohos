"""Machine-specific paths for the StS2-on-OpenHarmony build scripts.

Nothing in this repository hardcodes an install location. Either export the
variables below, or copy `hsts.env.example` to `hsts.env` (git-ignored) and fill
in your own paths -- scripts import this module and it loads that file first.

    OHOS_SDK    OpenHarmony SDK root, the directory that contains
                `native/`, `toolchains/` and `ets/` (DevEco Studio: <sdk>/23)
    HOST_JDK    JDK 17/21 `bin` directory used by hvigor and hap-sign-tool
    STS2_DIR    Slay the Spire 2 install (the folder holding SlayTheSpire2.pck)
    DOTNET_SYSROOT  linux-musl-arm64 NativeAOT sysroot (optional override)

`hdc` is resolved from OHOS_SDK; if the SDK ships it elsewhere, set HDC.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / "hsts.env"


def _load_env_file() -> None:
    if not ENV_FILE.is_file():
        return
    for raw in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        # Real environment wins so CI can override without editing the file.
        if key and key not in os.environ:
            os.environ[key] = value


_load_env_file()


def require(name: str) -> Path:
    value = os.environ.get(name)
    if not value:
        print(f" !! {name} is not set -- copy hsts.env.example to hsts.env "
              f"(or export {name})", file=sys.stderr)
        sys.exit(2)
    return Path(value)


def optional(name: str, default: str | None = None) -> Path | None:
    value = os.environ.get(name, default)
    return Path(value) if value else None


# Per-variant build root, so the stable and beta packages can be produced side
# by side (HSTS_BUILD=build-beta) without clobbering each other.
BUILD = ROOT / os.environ.get("HSTS_BUILD", "build")

OHOS_SDK = require("OHOS_SDK")
HOST_JDK = require("HOST_JDK")
STS2_DIR = os.environ.get("STS2_DIR", "")
# Where the managed assemblies live inside the install.
STS2_DATA_DIR = os.path.join(STS2_DIR, "data_sts2_windows_x86_64") if STS2_DIR else ""

PCK = Path(os.environ["HSTS_PCK"]) if os.environ.get("HSTS_PCK") else (
    Path(STS2_DIR) / "SlayTheSpire2.pck" if STS2_DIR else None)
HDC = Path(os.environ.get("HDC", OHOS_SDK / "toolchains" / "hdc.exe"))
HAP_SIGN_TOOL = OHOS_SDK / "toolchains" / "lib" / "hap-sign-tool.jar"
CLANG = OHOS_SDK / "native" / "llvm" / "bin" / "clang.exe"
CLANGXX = OHOS_SDK / "native" / "llvm" / "bin" / "clang++.exe"
SYSROOT = OHOS_SDK / "native" / "sysroot"


def wsl_path(p: Path) -> str:
    """Windows path -> WSL path, for toolchain shims executed from bash."""
    text = str(p).replace("\\", "/")
    if len(text) > 1 and text[1] == ":":
        return f"/mnt/{text[0].lower()}{text[2:]}"
    return text


def summary() -> str:
    return (f"OHOS_SDK={OHOS_SDK}\nHOST_JDK={HOST_JDK}\nSTS2_DIR={STS2_DIR or '(unset)'}\n"
            f"hdc={HDC} ({'ok' if HDC.is_file() else 'missing'})")
