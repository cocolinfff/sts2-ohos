#!/usr/bin/env python3
"""Set the app identity (bundle, label, version, icon) on an unpacked template.

The Godot OpenHarmony template ships `com.example.godot` style metadata; the
upstream port needs its own identity so it can coexist with the game vendor's
build and be published under a stable bundle name.

Everything here is idempotent so `build_hap.py --skip-unpack` can re-run it.

Inputs (all optional, env overrides in brackets):
    bundle   com.sts2ohos.port        [HSTS_BUNDLE]
    label    StS2 OHOS Port           [HSTS_APP_LABEL]
    version  1.0.0                    [HSTS_VERSION_NAME]
    code     1000000                  [HSTS_VERSION_CODE]
    icon     host/assets/app_icon.png

The icon comes from the user's own game install (`images/icon_1024.png` inside
SlayTheSpire2.pck), because the port reuses the original artwork and must not
redistribute it. The extracted copy is cached in `host/assets/game_icon.png`
(git-ignored); if no install is available the bundled placeholder is used so the
build still works for contributors who cannot obtain the game files.

The icon is written both as a single-layer `$media:app_icon` (1024x1024) and as
a layered foreground/background pair, because HarmonyOS honours whichever form
`app.json5` references; the single-layer file is what we reference so the art is
not double-scaled by the launcher's parallax animation.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _env  # noqa: E402  (loads hsts.env)

HOST = _env.BUILD / "host"
ASSETS = ROOT / "host" / "assets"
ICON = ASSETS / "app_icon.png"            # placeholder shipped with the port
GAME_ICON = ASSETS / "game_icon.png"      # extracted from the user's install
ICON_IN_PCK = "images/icon_1024.png"

BUNDLE = os.environ.get("HSTS_BUNDLE", "com.sts2ohos.port")
LABEL = os.environ.get("HSTS_APP_LABEL", "StS2 OHOS Port")
VERSION_NAME = os.environ.get("HSTS_VERSION_NAME", "1.0.0")
VERSION_CODE = int(os.environ.get("HSTS_VERSION_CODE", "1000000"))
# Background of the layered icon, sampled from the art's own night sky.
BG_COLOR = (11, 18, 48, 255)


def fail(msg: str) -> None:
    print(f" !! {msg}", file=sys.stderr)
    sys.exit(1)


def extract_game_icon() -> Path | None:
    """Pull `images/icon_1024.png` out of the user's own PCK (cached)."""
    if GAME_ICON.is_file():
        return GAME_ICON
    pck = os.environ.get("HSTS_PCK")
    if not pck:
        env = ROOT / "hsts.env"
        sts2 = os.environ.get("STS2_DIR", "")
        pck = str(Path(sts2) / "SlayTheSpire2.pck") if sts2 else ""
    if not pck or not Path(pck).is_file():
        print("  --  game PCK not found; using the bundled placeholder icon")
        return None
    sys.path.insert(0, str(ROOT / "tools"))
    import pck_dump  # noqa: E402

    with open(pck, "rb") as f:
        hdr = pck_dump.read_header(f)
        _count, entries = pck_dump.read_entries(f, hdr)
        hit = next((e for e in entries if e["path"] == ICON_IN_PCK), None)
        if hit is None:
            print(f"  --  {ICON_IN_PCK} not in PCK; using placeholder icon")
            return None
        f.seek(hdr["file_base"] + hit["offset"])
        data = f.read(hit["size"])
    ASSETS.mkdir(parents=True, exist_ok=True)
    GAME_ICON.write_bytes(data)
    print(f"  icon <- {Path(pck).name}:{ICON_IN_PCK} ({len(data)} bytes)")
    return GAME_ICON


def write_icons() -> None:
    source = extract_game_icon() or ICON
    if not source.is_file():
        fail(f"{source} missing")
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        fail("pillow is required for icon staging (uv run --with pillow)")

    app_media = HOST / "AppScope" / "resources" / "base" / "media"
    entry_media = HOST / "entry" / "src" / "main" / "resources" / "base" / "media"
    app_media.mkdir(parents=True, exist_ok=True)
    entry_media.mkdir(parents=True, exist_ok=True)

    src = Image.open(source).convert("RGBA")
    if src.size != (1024, 1024):
        src = src.resize((1024, 1024), Image.LANCZOS)

    # 1. Single-layer icon referenced by app.json5.
    src.save(app_media / "app_icon.png")

    # 2. Layered pair: flat background + the same art as foreground. Kept in
    #    sync in case the launcher prefers $media:layered_image.
    corner = src.getpixel((4, 4))
    bg_color = corner if corner[3] > 0 else BG_COLOR
    bg = Image.new("RGBA", (1024, 1024), bg_color)
    bg.save(app_media / "background.png")
    src.save(app_media / "foreground.png")

    # 3. Splash/start icon used by the ability window.
    entry_media.mkdir(parents=True, exist_ok=True)
    src.resize((144, 144), Image.LANCZOS).save(entry_media / "startIcon.png")
    print(f"  icon -> AppScope + entry media ({LABEL})")


def patch_app_json() -> None:
    p = HOST / "AppScope" / "app.json5"
    if not p.is_file():
        fail(f"{p} missing")
    text = p.read_text(encoding="utf-8")
    # app.json5 is JSON5 but the template's content is plain JSON with a single
    # object; rewrite the scalar fields line by line to keep the formatting.
    replacements = {
        "\"bundleName\"": f'"bundleName": "{BUNDLE}"',
        "\"vendor\"": f'"vendor": "sts2ohos"',
        "\"versionCode\"": f'"versionCode": {VERSION_CODE}',
        "\"versionName\"": f'"versionName": "{VERSION_NAME}"',
        "\"icon\"": '"icon": "$media:app_icon"',
        "\"label\"": '"label": "$string:app_name"',
    }
    out = []
    for line in text.splitlines():
        stripped = line.strip()
        for key, new in replacements.items():
            if stripped.startswith(key + ":"):
                indent = line[: len(line) - len(line.lstrip())]
                line = f"{indent}{new},"
                break
        out.append(line)
    p.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"  app.json5 -> {BUNDLE} {VERSION_NAME} ({VERSION_CODE})")


def patch_labels() -> None:
    for rel in ("AppScope/resources/base/element/string.json",
                "entry/src/main/resources/base/element/string.json"):
        p = HOST / rel
        if not p.is_file():
            continue
        data = json.loads(p.read_text(encoding="utf-8"))
        for item in data.get("string", []):
            if item.get("name") == "app_name":
                item["value"] = LABEL
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                     encoding="utf-8")

    # entry module strings: the ability label is what users see in Recents.
    p = HOST / "entry" / "src" / "main" / "resources" / "zh_CN" / "element" / "string.json"
    for rel, label in ((("entry/src/main/resources/base/element/string.json"), LABEL),
                       ("entry/src/main/resources/zh_CN/element/string.json", LABEL)):
        p = HOST / rel
        if not p.is_file():
            continue
        data = json.loads(p.read_text(encoding="utf-8"))
        for item in data.get("string", []):
            if item.get("name") == "EntryAbility_label":
                item["value"] = label
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                     encoding="utf-8")
    print(f"  label -> {LABEL}")


def main() -> int:
    if not (HOST / "entry").is_dir():
        fail(f"{HOST} is not an unpacked template -- run build_hap.py without --skip-unpack")
    write_icons()
    patch_app_json()
    patch_labels()
    return 0


if __name__ == "__main__":
    sys.exit(main())
