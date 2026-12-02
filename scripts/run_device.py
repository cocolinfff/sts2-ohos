#!/usr/bin/env python3
"""Drive the real device over hdc: install, launch, capture, pull evidence.

Methodology is Hunciv's (D:\\py\\Hunciv\\scripts\\run_device.py), adapted to the
StS2 / Godot / NativeAOT port. Three independent evidence channels, because a
silent death inside engine or managed startup leaves no UI and no exit code:

  hilog          ArkTS stages + engine/native mirror (tag LIB_GODOT etc.)
  stdout/stderr  app sandbox files, redirected by the bootstrap NAPI layer
  crash.txt      signal-handler scene written before re-raise

Sandbox path the app sees:  /data/storage/el2/base/files
The path hdc sees:          /data/app/el2/100/base/<bundle>/files  (= DATA_DIR)

Device access goes through scripts/device.py (single pinned hdc.exe path,
supports `hdc tconn <ip>:<port>` for wireless). Every command pins -t <target>
so a stray COM/UART entry cannot be picked.

Commands (the five-step chain):
    python -I scripts/run_device.py info
    python -I scripts/run_device.py install [--hap ...] [--connect ip:port]
    python -I scripts/run_device.py launch  [--connect ip:port] [--ps K V]...
    python -I scripts/run_device.py logs    [--seconds N] [--all]
    python -I scripts/run_device.py pull
    python -I scripts/run_device.py stop
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import _env  # noqa: E402

# `python -I` does not put the script's own directory on sys.path; add it
# explicitly so the shared device module resolves regardless of cwd.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import device as dev  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = _env.BUILD / "device"

BUNDLE = os.environ.get("HSTS_BUNDLE", "com.sts2ohos.port")
# generate_bundle's template declares "EntryAbility"; the PoC used PocAbility.
# Override with --ability if the final host renames it.
ABILITY = "EntryAbility"
DATA_DIR = f"/data/app/el2/100/base/{BUNDLE}/files"
SIGNED_HAP = _env.BUILD / "device" / "entry-default-hokit-signed.hap"

# ArkTS / engine / native mirror tags. Extend as the host grows; `--all` bypasses.
OUR_TAGS = ("LIB_GODOT", "LIB_ENTRY", "HstsPoc", "HstsHost", "GameAbility",
            "EntryAbility", "Exit", "FileBridge", "godot", "mono", "Godot")
EVIDENCE = ("crash.txt", "stderr.log", "stdout.log",
            "crash.txt.prev", "stderr.log.prev", "stdout.log.prev")


def fail(msg: str) -> None:
    print(f" !! {msg}", file=sys.stderr)
    sys.exit(1)


def cmd_info(args: argparse.Namespace) -> None:
    key = dev.ensure_device(args.connect)
    print(f"  target      {key}")
    for label, a in [
        ("udid", ("shell", "bm", "get", "--udid")),
        ("deviceType", ("shell", "param", "get", "const.product.devicetype")),
        ("apiVersion", ("shell", "param", "get", "const.ohos.apiversion")),
        ("osVersion", ("shell", "param", "get", "const.ohos.fullname")),
        ("abi", ("shell", "param", "get", "const.product.cpu.abilist")),
    ]:
        print(f"  {label:12} {dev.hdc(*a, check=False, target=key).strip()}")


def cmd_install(args: argparse.Namespace) -> None:
    key = dev.ensure_device(args.connect)
    hap = args.hap
    if not hap.exists():
        fail(f"{hap} missing -- run scripts/sign_hap.py first")
    print(f"  installing {hap.name} ({hap.stat().st_size / 1e6:.1f} MB) to {key}")
    out = dev.hdc("install", "-r", str(hap), target=key)
    print(out.strip())
    if "success" not in out.lower():
        fail("install did not report success (check the signing trust root; see docs/SIGNING.md)")


def cmd_launch(args: argparse.Namespace) -> None:
    key = dev.ensure_device(args.connect)
    ability = args.ability or ABILITY
    argv = ["shell", "aa", "start", "-a", ability, "-b", BUNDLE]
    # Generic want.parameters passthrough for Godot command line / dev flags.
    # aa treats a leading '-' as its own option; the ArkTS side puts it back.
    for k, v in args.ps:
        argv += ["--ps", k, v.lstrip("-") if v.startswith("-") else v]
    print(f"  $ hdc -t {key} {' '.join(argv)}")
    print(dev.hdc(*argv, target=key).strip())


def cmd_stop(args: argparse.Namespace) -> None:
    key = dev.ensure_device(args.connect)
    print(dev.hdc("shell", "aa", "force-stop", BUNDLE, check=False, target=key).strip() or "  stopped")


def cmd_logs(args: argparse.Namespace) -> None:
    key = dev.ensure_device(args.connect)
    OUT.mkdir(parents=True, exist_ok=True)
    raw = OUT / f"hilog-{time.strftime('%Y%m%d-%H%M%S')}.txt"
    print(f"  capturing to {raw}")
    print("  (Ctrl-C to stop; raw stream is kept whole, console is filtered)")

    pat = re.compile("|".join(re.escape(t) for t in OUR_TAGS))
    deadline = time.time() + args.seconds if args.seconds else None
    with raw.open("w", encoding="utf-8") as fh:
        proc = subprocess.Popen([str(dev.HDC), "-t", key, "hilog"],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", bufsize=1)
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                fh.write(line)
                fh.flush()
                if args.all or pat.search(line):
                    sys.stdout.write(line)
                if deadline and time.time() > deadline:
                    break
        except KeyboardInterrupt:
            pass
        finally:
            proc.terminate()
    print(f"\n  {raw}")


def cmd_pull(args: argparse.Namespace) -> None:
    key = dev.ensure_device(args.connect)
    OUT.mkdir(parents=True, exist_ok=True)
    got = 0
    for name in EVIDENCE:
        local = OUT / name
        out = dev.hdc("file", "recv", f"{args.data_dir}/{name}", str(local),
                      check=False, target=key)
        if local.exists() and local.stat().st_size > 0:
            print(f"  {name:20} {local.stat().st_size:>10,} bytes")
            got += 1
        elif args.verbose:
            print(f"  {name:20} -- {out.strip().splitlines()[-1] if out.strip() else 'absent'}")
    if not got:
        print(f"  nothing under {args.data_dir}")
        print(f"  the app may never have reached redirect_io(); check "
              f"'hdc shell ls /data/app/el2/100/base/{BUNDLE}'")
    else:
        print(f"\n  {OUT}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def with_connect(p):
        p.add_argument("--connect", metavar="IP:PORT",
                       help="wireless: hdc tconn this endpoint when nothing is Connected "
                            "(default from sts2.lock.json / HSTS1_HDC_ENDPOINT)")
        return p

    with_connect(sub.add_parser("info", help="device type, API, ABI, UDID")).set_defaults(fn=cmd_info)

    p = with_connect(sub.add_parser("install", help="hdc install -r the signed HAP"))
    p.add_argument("--hap", type=Path, default=SIGNED_HAP)
    p.set_defaults(fn=cmd_install)

    p = with_connect(sub.add_parser("launch", help="aa start the game ability"))
    p.add_argument("--ability", help="override ability name (default GameAbility)")
    p.add_argument("--ps", nargs=2, action="append", default=[], metavar=("KEY", "VALUE"),
                   help="want.parameters passthrough (repeatable), e.g. --ps mainPack /path/sts2.pck")
    p.set_defaults(fn=cmd_launch)

    with_connect(sub.add_parser("stop", help="aa force-stop")).set_defaults(fn=cmd_stop)

    p = with_connect(sub.add_parser("logs", help="stream hilog, keep the raw capture"))
    p.add_argument("--seconds", type=int, default=0, help="0 = until Ctrl-C")
    p.add_argument("--all", action="store_true", help="do not filter the console")
    p.set_defaults(fn=cmd_logs)

    p = with_connect(sub.add_parser("pull", help="fetch stdout/stderr/crash logs from sandbox"))
    p.add_argument("--data-dir", default=DATA_DIR)
    p.add_argument("--verbose", action="store_true")
    p.set_defaults(fn=cmd_pull)

    args = ap.parse_args()
    try:
        args.fn(args)
    except RuntimeError as e:
        fail(str(e))


if __name__ == "__main__":
    main()
