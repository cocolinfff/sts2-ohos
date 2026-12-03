#!/usr/bin/env python3
"""Publish the Steam relay as one self-contained exe the user can double-click.

Double-clicking used to do nothing useful and the relay needed the game's
managed assemblies next to it, so the published exe carries everything except
those two files: the relay locates the game install (Steam libraries, STS2_DIR,
or --game) and copies them next to itself on first run.

    python scripts/pack_relay.py            -> build/relay/HstsRelay-win-x64.zip

Needs the game install once, at build time, to compile against its
Steamworks.NET.dll (STS2_DIR in hsts.env or the environment).
"""

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RELAY = ROOT / "tools" / "hsts-relay"
DIST = ROOT / "build" / "relay"
STAGE = DIST / "publish"
RID = "win-x64"

README = """\
HstsRelay -- 让 MateBook 上的《杀戮尖塔 2》能加入 Steam 好友的房间

一、用法
  1. 这台 PC 上先启动 Steam 并登录（账号需要拥有游戏，好友是这个账号的好友）。
  2. 关闭这台 PC 上的游戏本体。
  3. 双击 HstsRelay.exe。首次运行会自动找出游戏目录，把
     Steamworks.NET.dll / steam_api64.dll 复制到本文件旁边。
     找不到时用命令行指定：
         HstsRelay.exe --game "D:\\SteamLibrary\\steamapps\\common\\Slay the Spire 2" serve
  4. 窗口里会打印类似
         address  192.168.1.10:33772
     把这个地址填进 MateBook 上游戏主界面左上角「联机」面板，保存后重启游戏。
  5. 保持这个窗口别关：它必须留在大厅里，游戏期间一直在转发。

二、注意
  - 好友那边不需要任何改动，照常开多人大厅等人。
  - 好友看到的加入者是本机 Steam 账号。
  - 防火墙需要放行 TCP 33772；以管理员身份运行时程序会自己加规则。
  - 一台中转服务一个设备。

三、排错
  - SteamAPI_Init failed：Steam 没开/没登录/离线模式，或没拥有游戏。
  - 面板显示连不上：地址写错、防火墙拦截、不在同一网段。
  - 进房几秒被踢：本窗口被关了，或账号离开了大厅。
"""


def run(cmd: list[str], **kw) -> None:
    print("  $ " + " ".join(cmd))
    subprocess.run(cmd, check=True, cwd=kw.pop("cwd", ROOT), **kw)


def main() -> int:
    if not os.environ.get("STS2_DIR") and (ROOT / "hsts.env").is_file():
        for line in (ROOT / "hsts.env").read_text(encoding="utf-8").splitlines():
            if line.startswith("STS2_DIR="):
                os.environ["STS2_DIR"] = line.split("=", 1)[1].strip().strip('"')

    game = os.environ.get("STS2_DIR")
    if not game or not Path(game).is_dir():
        print("!! STS2_DIR is not set (hsts.env or the environment)", file=sys.stderr)
        return 1

    if STAGE.is_dir():
        shutil.rmtree(STAGE)
    DIST.mkdir(parents=True, exist_ok=True)

    # Single file, self-contained: no .NET on the user's PC, nothing to unpack.
    run(["dotnet", "publish", str(RELAY), "-c", "Release", "-r", RID,
         "--self-contained", "true",
         "-p:PublishSingleFile=true",
         "-p:IncludeNativeLibrariesForSelfExtract=true",
         "-p:EnableCompressionInSingleFile=true",
         "-p:DebugType=none",
         "-o", str(STAGE), "--nologo", "-v", "q"])

    exe = STAGE / "HstsRelay.exe"
    if not exe.is_file():
        print(f"!! publish produced no exe in {STAGE}", file=sys.stderr)
        return 1

    (STAGE / "README.txt").write_text(README, encoding="utf-8")

    archive = DIST / f"HstsRelay-{RID}.zip"
    if archive.is_file():
        archive.unlink()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(STAGE.iterdir()):
            z.write(f, f.name)

    print(f"\n  {exe.name}   {exe.stat().st_size / 1e6:.1f} MB")
    print(f"  {archive.name}  {archive.stat().st_size / 1e6:.1f} MB -> {archive}")
    print("  run it, then put the printed address into the port's 联机 panel")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
