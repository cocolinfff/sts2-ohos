#!/usr/bin/env python3
"""Apply the Hsts1 host layer on top of the Godot OpenHarmony bundle template.

`build/engine-src/bin/openharmony_release_arm64-v8a.zip` is the stock Godot
template and is re-extracted by `build_hap.py --clean`, so host changes must
live outside it and be re-applied every build:

  host/overrides/                 copied verbatim into build/host/
  patch CMakeLists.txt            + crash_guard.cpp, + ability_runtime
  patch napi_init.cpp             call hsts_host_boot() before godot_init()

Everything here is idempotent: running it on an already-patched tree is a no-op
(counts as "present"), which is what --skip-unpack needs.

Why the host layer exists: the stock template only wires
XComponent -> godot_init(). If the engine or the NativeAOT payload dies during
startup, nothing is left behind (the platform fault dump is root-only). The
layer redirects stdout/stderr into the app sandbox and installs a fatal-signal
handler that writes crash.txt with pc/registers/backtrace, so the next device
run produces evidence instead of a silent exit.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import _env  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
HOST = _env.BUILD / "host"
OVERRIDES = ROOT / "host" / "overrides"


def fail(msg: str) -> None:
    print(f" !! {msg}", file=sys.stderr)
    sys.exit(1)


def replace_once(path: Path, old: str, new: str, label: str) -> bool:
    s = path.read_text(encoding="utf-8")
    if new in s:
        return False
    if old not in s:
        fail(f"{path.relative_to(HOST)}: anchor for {label} not found")
    path.write_text(s.replace(old, new, 1), encoding="utf-8")
    print(f"  {label}")
    return True


def copy_overrides() -> None:
    if not OVERRIDES.is_dir():
        fail(f"{OVERRIDES} missing")
    for src in sorted(OVERRIDES.rglob("*")):
        if src.is_dir():
            continue
        dst = HOST / src.relative_to(OVERRIDES)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.is_file() and dst.read_bytes() == src.read_bytes():
            continue
        shutil.copyfile(src, dst)
        print(f"  override {dst.relative_to(HOST)}")


def patch_cmake() -> None:
    NL = chr(10)  # real newline for file content
    cmake = HOST / "entry" / "src" / "main" / "cpp" / "CMakeLists.txt"
    if not cmake.is_file():
        fail(f"{cmake} missing -- unpack the template first")
    replace_once(cmake,
                 "add_library(entry SHARED napi_init.cpp)",
                 "add_library(entry SHARED napi_init.cpp crash_guard.cpp)",
                 "CMakeLists: add crash_guard.cpp")
    replace_once(cmake,
                 "libhilog_ndk.z.so libace_ndk.z.so",
                 "libhilog_ndk.z.so ability_runtime libace_ndk.z.so",
                 "CMakeLists: link ability_runtime")

    # LAN multiplayer: bake the host address into the native layer so a dev
    # build works on the first launch (crash_guard.cpp: export_lan_host).
    mp_host = os.environ.get("HSTS_MP_HOST", "").strip()
    marker = "# HSTS_MP_HOST"
    text = cmake.read_text(encoding="utf-8")
    if marker in text:
        lines = [ln for ln in text.splitlines() if marker not in ln
                 and "HSTS_DEFAULT_MP_HOST" not in ln]
        text = NL.join(lines) + NL
        cmake.write_text(text, encoding="utf-8")
    if mp_host:
        text += (marker + NL +
                 'target_compile_definitions(entry PRIVATE HSTS_DEFAULT_MP_HOST="'
                 + mp_host + '")' + NL)
        cmake.write_text(text, encoding="utf-8")
        print(f"  CMakeLists: HSTS_DEFAULT_MP_HOST={mp_host}")


def patch_napi() -> None:
    src = HOST / "entry" / "src" / "main" / "cpp" / "napi_init.cpp"
    if not src.is_file():
        fail(f"{src} missing")
    replace_once(src,
                 '#include "bridge_openharmony.h"\n',
                 '#include "bridge_openharmony.h"\n#include "crash_guard.h"\n',
                 "napi_init.cpp: include crash_guard.h")
    replace_once(src,
                 "\tevent.y = y_double;\n\tgodot_mouse(&event);",
                 "\tevent.y = y_double;\n"
                 "\tif (type_uint != 2) {\n"
                 "\t\tOH_LOG_INFO(LOG_APP, \"hsts mouse type=%{public}u button=%{public}u mask=%{public}u x=%{public}d y=%{public}d\",\n"
                 "\t\t\t\ttype_uint, button_uint, mask_uint, (int)x_double, (int)y_double);\n"
                 "\t}\n"
                 "\tgodot_mouse(&event);",
                 "napi_init.cpp: log mouse press/release")
    replace_once(src,
                 "\tgodot_init(resourceManager, nativeWindow, windowId, windowWidth, windowHeight, &allowed_permissions[0]);",
                 "\thsts_host_boot();\n\n"
                 "\tgodot_init(resourceManager, nativeWindow, windowId, windowWidth, windowHeight, &allowed_permissions[0]);",
                 "napi_init.cpp: hsts_host_boot() before godot_init()")


def patch_index_ets() -> None:
    src = HOST / "entry" / "src" / "main" / "ets" / "pages" / "Index.ets"
    if not src.is_file():
        fail(f"{src} missing")
    current = src.read_text(encoding="utf-8")
    if "HSTS mouse type=" in current and "raw=${event.x}" in current and "HSTS touch raw=" in current:
        return
    replace_once(src,
                 "struct Index {\n  context =",
                 "struct Index {\n"
                 "  // Hsts1: ArkUI may report MouseButton.None on release; reuse the last\n"
                 "  // real button so NClickableControl sees a matching press/release pair.\n"
                 "  lastMouseButton: number = 1\n"
                 "  context =",
                 "Index.ets: lastMouseButton field")
    old = """        .onMouse((event) => {
          let button = this.convertMouseButton(event.button)
          let type = this.convertMouseAction(event.action)
          if (button == 0 && type != 2) {
            return;
          }
          let ctx = this.getUIContext()
          let mouseEvent: SimplifiedMouseEvent = {
            type: type,
            button: button,
            mask: 0,
            x: ctx.vp2px(event.x),
            y: ctx.vp2px(event.y),
          };
          if (event.pressedButtons) {
            for (let index = 0; index < event.pressedButtons.length; index++) {
              mouseEvent.mask |= 1 << this.convertMouseButton(event.pressedButtons[index])
            }
          }
          plugin.inputMouse(mouseEvent);
        })"""
    new = """        .onMouse((event) => {
          let button = this.convertMouseButton(event.button)
          let type = this.convertMouseAction(event.action)
          // ArkUI can report None on release; reuse the last real button so
          // NClickableControl (potions, cards, ...) gets press AND release.
          if (button == 0 && type != 2) {
            button = this.lastMouseButton
          }
          if (button != 0) {
            this.lastMouseButton = button
          }
          if (button == 0 && type != 2) {
            return
          }
          let ctx = this.getUIContext()
          let mouseEvent: SimplifiedMouseEvent = {
            type: type,
            button: button,
            mask: 0,
            x: ctx.vp2px(event.x),
            y: ctx.vp2px(event.y),
          };
          if (event.pressedButtons) {
            for (let index = 0; index < event.pressedButtons.length; index++) {
              // Godot MouseButtonMask is 1 << (button - 1), not 1 << button.
              mouseEvent.mask |= 1 << (this.convertMouseButton(event.pressedButtons[index]) - 1)
            }
          }
          if (type != 2) {
            console.info(`HSTS mouse type=${type} button=${button} mask=${mouseEvent.mask} raw=${event.x},${event.y} px=${mouseEvent.x},${mouseEvent.y}`)
          }
          plugin.inputMouse(mouseEvent);
        })"""
    replace_once(src, old, new, "Index.ets: mouse release fallback + mask + log")
    replace_once(src,
                 '          plugin.inputTouch(events);\n        })',
                 '          if (events.length > 0) {\n            console.info(`HSTS touch raw=${event.touches[0].x},${event.touches[0].y} px=${events[0].x},${events[0].y}`)\n          }\n          plugin.inputTouch(events);\n        })',
                 "Index.ets: log touch raw/px")


def patch_index_dedupe() -> None:
    """Drop the mouse half of a trackpad click.

    On the MateBook a trackpad click is delivered to ArkUI as *both* a touch
    event and a mouse event (same position, ~1 ms apart).  Both are forwarded
    to Godot, so one physical click becomes two press/release pairs: the first
    pair opens a potion popup (NPotionHolder.OnRelease) and the second closes it
    again -- which is why potions only worked with the touchscreen.  Touch taps
    themselves only produce a touch event, so they were unaffected.

    The touch event always arrives first and Godot's emulate_mouse_from_touch
    already turns it into a complete mouse press/release, so any mouse event
    that lands within 80 ms and 24 px of the last touch is a duplicate.
    """
    src = HOST / "entry" / "src" / "main" / "ets" / "pages" / "Index.ets"
    if not src.is_file():
        fail(f"{src} missing")
    replace_once(src,
                 "  lastMouseButton: number = 1\n",
                 "  lastMouseButton: number = 1\n"
                 "  // Hsts1: dedupe the mouse half of a trackpad click (see\n"
                 "  // patch_host.py: patch_index_dedupe).\n"
                 "  lastTouchTime: number = 0\n"
                 "  lastTouchX: number = 0\n"
                 "  lastTouchY: number = 0\n",
                 "Index.ets: lastTouch* fields")
    replace_once(src,
                 "            console.info(`HSTS touch raw=${event.touches[0].x},${event.touches[0].y} px=${events[0].x},${events[0].y}`)\n"
                 "          }\n"
                 "          plugin.inputTouch(events);\n",
                 "            console.info(`HSTS touch raw=${event.touches[0].x},${event.touches[0].y} px=${events[0].x},${events[0].y}`)\n"
                 "            this.lastTouchTime = Date.now()\n"
                 "            this.lastTouchX = events[0].x\n"
                 "            this.lastTouchY = events[0].y\n"
                 "          }\n"
                 "          plugin.inputTouch(events);\n",
                 "Index.ets: record last touch")
    replace_once(src,
                 "          plugin.inputMouse(mouseEvent);\n"
                 "        })\n"
                 "        .onAxisEvent",
                 "          if (button == 1 && this.lastTouchTime != 0 &&\n"
                 "              Date.now() - this.lastTouchTime <= 80 &&\n"
                 "              Math.abs(mouseEvent.x - this.lastTouchX) <= 24 &&\n"
                 "              Math.abs(mouseEvent.y - this.lastTouchY) <= 24) {\n"
                 "            // Duplicate of the touch event ArkUI delivered just before.\n"
                 "            if (type != 2) {\n"
                 "              console.info(`HSTS dedupe mouse type=${type} px=${mouseEvent.x},${mouseEvent.y}`)\n"
                 "            }\n"
                 "            return\n"
                 "          }\n"
                 "          plugin.inputMouse(mouseEvent);\n"
                 "        })\n"
                 "        .onAxisEvent",
                 "Index.ets: drop duplicate mouse events")


def patch_index_mp_host() -> None:
    """Copy the LAN host hint out of rawfile into the app sandbox at startup.

    hdc cannot write into the app sandbox from the shell user, and the game's
    ENet join path needs an address (see patches/STS2Ohos/LanMultiplayerPatches.cs).
    The build stages `rawfile/mp_host.txt`; ArkTS can read rawfile, so it copies
    the value to <filesDir>/mp_host.txt before the engine starts and the host
    layer exports it as HSTS_MP_HOST.
    """
    src = HOST / "entry" / "src" / "main" / "ets" / "pages" / "Index.ets"
    if not src.is_file():
        fail(f"{src} missing")
    replace_once(src,
                 "import { resourceManager } from '@kit.LocalizationKit';\n",
                 "import { resourceManager } from '@kit.LocalizationKit';\n"
                 "import { fileIo } from '@kit.CoreFileKit';\n",
                 "Index.ets: fileIo import")
    replace_once(src,
                 "  aboutToAppear() {\n",
                 "  aboutToAppear() {\n"
                 "    this.stageMpHost()\n",
                 "Index.ets: stageMpHost() call")
    replace_once(src,
                 "  aboutToAppear() {\n    this.stageMpHost()\n",
                 "  // Hsts1: rawfile/mp_host.txt -> <filesDir>/mp_host.txt so the\n"
                 "  // native host layer can export HSTS_MP_HOST before godot_init.\n"
                 "  stageMpHost() {\n"
                 "    try {\n"
                 "      const bytes = this.context.resourceManager.getRawFileContentSync('mp_host.txt')\n"
                 "      let text = ''\n"
                 "      for (let i = 0; i < bytes.length; i++) {\n"
                 "        text += String.fromCharCode(bytes[i])\n"
                 "      }\n"
                 "      text = text.trim()\n"
                 "      if (text.length == 0) {\n"
                 "        return\n"
                 "      }\n"
                 "      const path = this.context.filesDir + '/mp_host.txt'\n"
                 "      const file = fileIo.openSync(path, fileIo.OpenMode.CREATE |\n"
                 "        fileIo.OpenMode.TRUNC | fileIo.OpenMode.WRITE_ONLY)\n"
                 "      fileIo.writeSync(file.fd, text + String.fromCharCode(10))\n"
                 "      fileIo.closeSync(file)\n"
                 "      console.info(`HSTS mp host -> ${text}`)\n"
                 "    } catch (e) {\n"
                 "      console.info(`HSTS mp host: no rawfile hint (${e})`)\n"
                 "    }\n"
                 "  }\n\n"
                 "  aboutToAppear() {\n    this.stageMpHost()\n",
                 "Index.ets: stageMpHost() body")
    print("  Index.ets: mp_host staging")


def patch_manifest() -> None:
    """Declare INTERNET so the ENet/LAN path can open sockets.

    The Godot template ships `"requestPermissions": []`, and on OpenHarmony a
    missing `ohos.permission.INTERNET` makes socket() fail. The symptom is not
    an error but an ENet connection timeout, because sendto failures are
    swallowed by the transport.
    """
    path = HOST / "entry" / "src" / "main" / "module.json5"
    if not path.is_file():
        fail(f"{path} missing")
    text = path.read_text(encoding="utf-8")
    if "ohos.permission.INTERNET" in text:
        return
    nl = chr(10)
    perm = nl.join([
        "      {",
        "        \"name\": \"ohos.permission.INTERNET\"",
        "      }",
    ])
    marker = '"requestPermissions": [],'
    if marker in text:
        text = text.replace(
            marker, '"requestPermissions": [' + nl + perm + nl + "    ],", 1)
    else:
        marker2 = '"requestPermissions": ['
        if marker2 not in text:
            fail("module.json5 has no requestPermissions field")
        text = text.replace(marker2, marker2 + nl + perm + ",", 1)
    path.write_text(text, encoding="utf-8")
    print("  module.json5: + ohos.permission.INTERNET")

def main() -> int:
    if not (HOST / "entry").is_dir():
        fail(f"{HOST} is not an unpacked template -- run build_hap.py without --skip-unpack")
    copy_overrides()
    patch_cmake()
    patch_napi()
    patch_index_ets()
    patch_index_dedupe()
    patch_index_mp_host()
    patch_index_net_panel()
    patch_manifest()
    return 0


def patch_index_net_panel() -> None:
    """Add the relay address / reachability overlay (see scripts/net_panel/)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from net_panel import patch as net_panel_patch

    src = HOST / "entry" / "src" / "main" / "ets" / "pages" / "Index.ets"
    if not src.is_file():
        fail(f"{src} missing")
    try:
        if net_panel_patch.patch(src):
            print("  Index.ets: multiplayer panel added")
    except Exception as exc:                      # noqa: BLE001 - build-time check
        fail(f"net panel: {exc}")

if __name__ == "__main__":
    sys.exit(main())
