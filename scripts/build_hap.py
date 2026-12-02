#!/usr/bin/env python3
"""Step 1 of the five-command device chain: produce the unsigned HAP.

Pipeline (Hunciv's scripts/build_hap.py adapted to the Godot bundle template):

  1. Unpack build/engine-src/bin/openharmony_release_arm64-v8a.zip
     (produced by `scripts/build_engine.py --bundle`) into build/host/.
  2. Fix template config: bundleName -> com.unciv.harmonyos, ability/orientation,
     and nativeLib.collectAllLibs=true (otherwise hvigor only packs **/*.so*
     and drops the .pck in rawfile -- Hunciv hit exactly this).
  3. Reuse the proven hvigor toolchain from poc/host (package.json/.npmrc/
     node_modules) -- the public SDK has no ohpm.
  4. Stage the payload: sts2.so + GDExtension libs into entry/libs/arm64-v8a/,
     patched PCK into entry/src/main/resources/rawfile/.
  5. hvigor assembleHap -> entry-default-unsigned.hap
     `--sign` chains scripts/sign_hap.py.

Usage:
    uv run --no-project python -I scripts/build_hap.py --clean
    uv run --no-project python -I scripts/build_hap.py --clean --sign
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _env  # noqa: E402  (loads hsts.env, HSTS_BUILD)

# The engine build is variant-independent; the beta package reuses it.
_ENGINE_BIN = _env.BUILD / "engine-src" / "bin"
if not (_ENGINE_BIN / "openharmony_release_arm64-v8a.zip").is_file():
    _ENGINE_BIN = ROOT / "build" / "engine-src" / "bin"
BUNDLE_ZIP = _ENGINE_BIN / "openharmony_release_arm64-v8a.zip"
HOST = _env.BUILD / "host"
POC_HOST = ROOT / "poc" / "host"
PAYLOAD = _env.BUILD / "hap-payload"

SDK = _env.OHOS_SDK.parent          # hvigor wants the dir holding <api>/
JDK = _env.HOST_JDK
OUT = HOST / "entry" / "build" / "default" / "outputs" / "default"
UNSIGNED = OUT / "entry-default-unsigned.hap"

BUNDLE_NAME = "com.hsts1.sts2"
# The device already carries Hunciv's com.unciv.harmonyos (versionCode 5_000_400),
# and bm refuses an equal-or-lower versionCode with 9568263 "install version
# downgrade". Stay on the same bundle because the Huawei debug profile cached by
# HoKit is bound to it; just climb above it. --clean re-applies this.
VERSION_CODE = 6_000_000
VERSION_NAME = "6.0.0-hsts1"
APP_LABEL = "Slay the Spire 2"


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


def fail(msg: str) -> None:
    print(f" !! {msg}", file=sys.stderr)
    sys.exit(1)


def patch_json5(path: Path, repl: list[tuple[str, str]]) -> None:
    s = path.read_text(encoding="utf-8")
    for old, new in repl:
        if old not in s and new not in s:
            fail(f"{path.name}: anchor not found: {old!r}")
        s = s.replace(old, new, 1)
    path.write_text(s, encoding="utf-8")


def unpack_template(clean: bool) -> None:
    if not BUNDLE_ZIP.is_file():
        fail(f"{BUNDLE_ZIP} missing -- run scripts/build_engine.py --bundle first")
    if clean and HOST.exists():
        shutil.rmtree(HOST)
    HOST.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(BUNDLE_ZIP) as z:
        z.extractall(HOST)
    print(f"  unpacked template -> {HOST}")

    # Bundle name (reuse the Hunciv device/signing context).
    app_json = HOST / "AppScope" / "app.json5"
    patch_json5(app_json,
                [("org.godotengine.template", BUNDLE_NAME),
                 ('"versionCode": 1000000', f'"versionCode": {VERSION_CODE}'),
                 ('"versionName": "1.0.0"', f'"versionName": "{VERSION_NAME}"')])
    label = HOST / "AppScope" / "resources" / "base" / "element" / "string.json"
    if label.is_file():
        s = label.read_text(encoding="utf-8")
        if '"value": "template"' in s:
            label.write_text(s.replace('"value": "template"', f'"value": "{APP_LABEL}"', 1),
                             encoding="utf-8")
            print(f"  app label -> {APP_LABEL}")
    # The window title comes from the ability label, not AppScope/app_name.
    ability = HOST / "entry" / "src" / "main" / "resources" / "base" / "element" / "string.json"
    if ability.is_file():
        s = ability.read_text(encoding="utf-8")
        if '"name": "EntryAbility_label"' in s and '"value": "label"' in s:
            ability.write_text(
                s.replace('"value": "label"', f'"value": "{APP_LABEL}"', 1),
                encoding="utf-8")
            print(f"  ability label -> {APP_LABEL}")
    # PC: landscape/unspecified, no phone-only portrait lock. Drop "phone"
    # from deviceTypes: the OpenHarmony SDK 23 device-define has no syscap
    # set for phone, so hvigor fails 00303060 "intersection ... is empty".
    # Hunciv also only allows 2in1/tablet on this device.
    mod = HOST / "entry" / "src" / "main" / "module.json5"
    patch_json5(mod, [('"orientation": "portrait"', '"orientation": "unspecified"')])
    s = mod.read_text(encoding="utf-8")
    if '"phone"' in s:
        s = s.replace('      "phone",\n', '').replace('"phone", ', '')
        mod.write_text(s, encoding="utf-8")
        print("  module.json5 deviceTypes: dropped phone -> 2in1/tablet")
    # hvigor default only packs **/*.so*; the .pck lives in rawfile.
    bp = HOST / "entry" / "build-profile.json5"
    s = bp.read_text(encoding="utf-8")
    if "collectAllLibs" not in s:
        s = s.replace('"buildOption": {',
                      '"buildOption": {\n    "nativeLib": { "collectAllLibs": true },', 1)
        bp.write_text(s, encoding="utf-8")
        print("  added nativeLib.collectAllLibs=true")
    # Proven hvigor toolchain from the working PoC.
    # The bundle template is a DevEco/HarmonyOS config (targetSdkVersion
    # "5.1.0(18)", runtimeOS HarmonyOS) but our SDK is the OpenHarmony API-23
    # bundle. Replacing these two files is what made the PoC build work:
    #   - root build-profile.json5 -> compileSdkVersion 23 / runtimeOS OpenHarmony
    #   - hvigor-config.json5      -> modelVersion 6.0.1 (hvigor 6.26.22)
    # Without this hvigor fails 00303312 "Cannot find the corresponding SDK
    # version under the specified SDK path".
    for name in ("package.json", ".npmrc", "build-profile.json5", "local.properties"):
        src = POC_HOST / name
        if src.is_file():
            shutil.copyfile(src, HOST / name)
            print(f"  reused PoC {name}")
    # hvigor-config.json5: use the PoC's modelVersion 6.0.1 (matches hvigor
    # 6.26.22). The root oh-package.json5 MUST agree, so change ONLY its
    # modelVersion field -- replacing the whole file would drop the template's
    # libentry.so dependency declared in entry/oh-package.json5's project model.
    hvigor_cfg = POC_HOST / "hvigor" / "hvigor-config.json5"
    if hvigor_cfg.is_file():
        shutil.copyfile(hvigor_cfg, HOST / "hvigor" / "hvigor-config.json5")
        print("  reused PoC hvigor/hvigor-config.json5 (modelVersion 6.0.1)")
    if not POC_HOST.is_dir():
        print("  --  poc/host not present: keeping the template hvigor config")
    root_pkg = HOST / "oh-package.json5"
    s = root_pkg.read_text(encoding="utf-8")
    if '"modelVersion": "5.0.5"' in s:
        s = s.replace('"modelVersion": "5.0.5"', '"modelVersion": "6.0.1"', 1)
        root_pkg.write_text(s, encoding="utf-8")
        print("  root oh-package.json5 modelVersion -> 6.0.1")
    # Copy the PoC's hvigor toolchain only if the marker module is missing.
    # A previously interrupted copytree leaves a truncated tree, so validate.
    nm_src, nm_dst = POC_HOST / "node_modules", HOST / "node_modules"
    marker = Path("@ohos/hvigor/src/base/boot/hooks/exit.js")
    if nm_src.is_dir() and not (nm_dst / marker).is_file():
        if nm_dst.exists():
            shutil.rmtree(nm_dst)
            print("  dropped incomplete build/host/node_modules")
        shutil.copytree(nm_src, nm_dst)
        if not (nm_dst / marker).is_file():
            fail(f"copied node_modules is incomplete (missing {marker})")
        print("  reused poc/host/node_modules (hvigor)")
    if not (nm_dst / marker).is_file():
        # No PoC toolchain to copy: fetch hvigor from the registry instead.
        print("  npm install (hvigor toolchain) ...")
        npm = shutil.which("npm")
        if not npm:
            fail("npm not found on PATH -- install Node.js 18+ to build the HAP")
        r = subprocess.run([npm, "install", "--no-audit", "--no-fund"],
                           cwd=HOST, text=True)
        if r.returncode != 0 or not (nm_dst / marker).is_file():
            fail("npm install did not provide a usable hvigor toolchain")

    # ArkTS NAPI type package: libentry.so declaration.
    types_src = HOST / "entry" / "src" / "main" / "cpp" / "types" / "libentry"
    types_dst = HOST / "entry" / "oh_modules" / "libentry.so"
    if types_src.is_dir():
        types_dst.parent.mkdir(parents=True, exist_ok=True)
        if types_dst.exists():
            shutil.rmtree(types_dst)
        shutil.copytree(types_src, types_dst)
        print("  staged ArkTS NAPI types: libentry.so")


def stage_payload() -> None:
    libs = HOST / "entry" / "libs" / "arm64-v8a"
    raw = HOST / "entry" / "src" / "main" / "resources" / "rawfile"
    libs.mkdir(parents=True, exist_ok=True)
    raw.mkdir(parents=True, exist_ok=True)
    if not PAYLOAD.is_dir():
        fail(f"{PAYLOAD} missing -- run scripts/stage_payload.py first")
    for f in PAYLOAD.iterdir():
        if not f.is_file():
            continue
        if f.name.endswith(".pck") or f.name == "_cl_":
            # _cl_ is a rawfile Godot reads for its command line; .pck is the
            # game content. Both live in resources/rawfile/.
            copy_if_changed(f, raw / f.name)
            print(f"  rawfile  {f.name} ({f.stat().st_size/1e6:.1f} MB)")
        else:
            copy_if_changed(f, libs / f.name)
            print(f"  lib      {f.name} ({f.stat().st_size/1e6:.1f} MB)")


def build(sign: bool) -> None:
    hvigor = HOST / "node_modules" / "@ohos" / "hvigor" / "bin" / "hvigor.js"
    if not hvigor.is_file():
        fail(f"hvigor not at {hvigor}")
    java = JDK / ("java.exe" if os.name == "nt" else "java")
    if not java.is_file():
        fail(f"java not at {java}")
    env = dict(os.environ)
    env["DEVECO_SDK_HOME"] = str(SDK)
    env["OHOS_BASE_SDK_HOME"] = str(SDK)  # newer hvigor also checks this
    env["PATH"] = str(JDK) + os.pathsep + env.get("PATH", "")
    cmd = ["node", str(hvigor), "assembleHap", "-p", "product=default",
           "-p", "buildMode=debug", "--no-daemon"]
    print(f"  $ {' '.join(cmd)} (cwd={HOST})")
    r = subprocess.run(cmd, cwd=HOST, env=env)
    if r.returncode != 0:
        fail("hvigor assembleHap failed")
    if not UNSIGNED.is_file():
        fail(f"build reported success but no .hap at {UNSIGNED}")
    print(f"\n  {UNSIGNED} ({UNSIGNED.stat().st_size/1e6:.1f} MB)")
    if sign:
        subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "sign_hap.py"),
                        "--hap", str(UNSIGNED)], check=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clean", action="store_true", help="re-unpack the template from scratch")
    ap.add_argument("--sign", action="store_true", help="then run sign_hap.py (needs a device for UDID)")
    ap.add_argument("--skip-unpack", action="store_true", help="reuse build/host as-is")
    args = ap.parse_args()
    if not args.skip_unpack:
        unpack_template(args.clean)
    # Host overrides live outside the bundle template so --clean cannot lose
    # them (crash guard / stdio evidence layer, see scripts/patch_host.py).
    subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "patch_host.py")],
                   check=True)
    # Bundle name / label / version / icon (scripts/apply_identity.py).
    subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "apply_identity.py")],
                   check=True)
    stage_payload()
    build(args.sign)


if __name__ == "__main__":
    main()
