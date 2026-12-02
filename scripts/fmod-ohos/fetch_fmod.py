#!/usr/bin/env python3
"""Fetch the FMOD engine/Studio API packages with a free FMOD account.

The OpenHarmony build is not linked from the download page (it is sales-gated),
but the download API is driven purely by (path, filename), so we probe the
plausible directory/file names and report what the server answers.
"""
import json
import os
import sys
import urllib.parse

import requests

USER = os.environ["FMOD_USER"]
PWD = os.environ["FMOD_PWD"]
VER = os.environ.get("FMOD_VER", "2.03.06")
VERC = VER.replace(".", "")


def login() -> str:
    r = requests.post("https://www.fmod.com/api-login", auth=(USER, PWD), timeout=30)
    r.raise_for_status()
    data = r.json()
    tok = data.get("token")
    if not tok:
        raise SystemExit(f"login failed: {json.dumps(data)[:300]}")
    print("login ok")
    return tok


def try_path(tok: str, path: str, filename: str) -> bool:
    url = ("https://www.fmod.com/api-get-download-link?path="
           + urllib.parse.quote(path) + "&filename=" + urllib.parse.quote(filename)
           + "&user=" + urllib.parse.quote(USER))
    r = requests.get(url, headers={"Authorization": f"Bearer {tok}"}, timeout=60)
    body = r.text[:300].replace("\n", " ")
    print(f"[{r.status_code}] {path}{filename}")
    print(f"      {body}")
    if r.status_code != 200:
        return False
    try:
        link = r.json().get("url")
    except Exception:
        return False
    if not link:
        return False
    out = f"downloads/fmod-official/{filename}"
    os.makedirs(os.path.dirname(out), exist_ok=True)
    print(f"      downloading -> {out}")
    with requests.get(link, stream=True, timeout=600) as dl:
        dl.raise_for_status()
        with open(out, "wb") as f:
            for chunk in dl.iter_content(1 << 20):
                f.write(chunk)
    print(f"      saved {os.path.getsize(out)} bytes")
    return True


def main() -> int:
    tok = login()
    platforms = ["OpenHarmony", "HarmonyOS", "harmonyos", "openharmony", "OHOS", "Openharmony"]
    names = [
        f"fmodstudioapi{VERC}openharmony.tar.gz",
        f"fmodstudioapi{VERC}harmonyos.tar.gz",
        f"fmodstudioapi{VERC}ohos.tar.gz",
        f"fmodstudioapi{VER}openharmony.tar.gz",
        f"fmodstudioapi{VERC}android.tar.gz",
    ]
    ok = False
    for p in platforms:
        base = f"files/fmodstudio/api/{p}/"
        for n in names:
            if try_path(tok, base, n):
                ok = True
    for p in ["Windows", "Android"]:
        base = f"files/fmodstudio/api/{p}/"
        n = f"fmodstudioapi{VERC}{'win-installer.exe' if p == 'Windows' else 'android.tar.gz'}"
        ok = try_path(tok, base, n) or ok
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
