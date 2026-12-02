#!/usr/bin/env bash
#
# StS2 -> OpenHarmony NativeAOT payload build.
#
# Straight transcription of third_party/reference/sts2_nx/scripts/docker-entry.sh,
# minus Docker: WSL2 Ubuntu 26.04 + local .NET 9.0.315 + OHOS clang is enough
# (proved by poc/aot_hello). Run from WSL:
#
#   MSYS2_ARG_CONV_EXCL='*' wsl.exe -e bash /mnt/d/py/Hsts1/scripts/weave-and-aot.sh
#
# Pipeline:
#   Steam assemblies -> filter -> Cecil weave -> filter BCL -> ILC -> sts2.so
#
# Game artifacts are NEVER modified: everything is copied into build/weave/.
# scripts/verify_artifacts.py gates the inputs.
#
set -euo pipefail

# Paths come from hsts.env (or the environment). The file is git-ignored.
_here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ROOT="${ROOT:-$_here}"
if [ -f "$ROOT/hsts.env" ]; then
  set -a
  # shellcheck disable=SC1090
  . <(sed 's/\r$//' "$ROOT/hsts.env")
  set +a
fi
STEAM="${STS2_DIR:?set STS2_DIR in hsts.env}"
# Anything handed to the Linux toolchain needs a /mnt-style path.
win2wsl() { printf '%s' "$1" | sed -e 's|^\([A-Za-z]\):|/mnt/\L\1|' -e 's|\\|/|g'; }
wsl2win() { printf '%s' "$1" | sed -e 's|^/mnt/\([A-Za-z]\)/|\U\1:/|'; }
STEAM="$(win2wsl "$STEAM")"
export OHOS_SDK_WSL="$(win2wsl "${OHOS_SDK:?set OHOS_SDK in hsts.env}")"
DATA="$STEAM/data_sts2_windows_x86_64"
BUILD_DIR="${HSTS_BUILD:-build}"
WORK="$ROOT/$BUILD_DIR/weave"
RAW="$WORK/raw"
PATCHED="$WORK/patched"
WOVEN="$WORK/woven"
REFS="$WORK/refs"
OUT="$ROOT/$BUILD_DIR/dist"
AOT="$ROOT/aot"
SDK=/home/colin/.dotnet
REF_PACK=$(ls -d "$SDK"/packs/Microsoft.NETCore.App.Ref/*/ref/net9.0/ | tail -1)

export DOTNET_ROOT="$SDK"
export DOTNET_CLI_TELEMETRY_OPTOUT=1
export DOTNET_NOLOGO=1
export DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1
export PATH="$ROOT/scripts/clang-shims:$SDK:$PATH"

log() { echo; echo "=== $* ==="; }

log "0. preflight"
command -v clang >/dev/null || { echo "!! clang shim not on PATH"; exit 1; }
[ -f "$DATA/sts2.dll" ] || { echo "!! sts2.dll missing at $DATA"; exit 1; }
[ -f "$DATA/GodotSharp.dll" ] || { echo "!! GodotSharp.dll missing"; exit 1; }
[ -f "$REF_PACK/System.Runtime.dll" ] || { echo "!! net9.0 ref pack missing at $REF_PACK"; exit 1; }

# This round has NO mod support. Assert the seam is empty (config/mod_seam.md).
python3 - <<'PY'
import json, pathlib
root = pathlib.Path("/mnt/d/py/Hsts1")
ml = json.loads((root / "mods.lock.json").read_text())
if ml.get("mods"):
    raise SystemExit("!! mods.lock.json is not empty -- this round does not build with mods")
extra = [p.name for p in (root / "mods").iterdir() if p.name != ".gitkeep"]
if extra:
    raise SystemExit(f"!! mods/ is not empty: {extra}")
print("  mod seam verified empty")
PY

log "1. collect assemblies"
rm -rf "$WORK" "$OUT"
mkdir -p "$RAW" "$PATCHED" "$WOVEN" "$REFS" "$OUT"
cp "$DATA"/*.dll "$RAW/"
echo "  copied $(find "$RAW" -name '*.dll' | wc -l) DLLs from Steam"

# GodotSharp provenance: sts2.dll binds by simple name+version. If a from-source
# 4.5.1-stable build is present, it wins over the Steam (MegaDot custom) copy.
SRC_GLUE="$ROOT/build/godotsharp/GodotSharp.dll"
if [ -f "$SRC_GLUE" ]; then
    cp "$SRC_GLUE" "$RAW/GodotSharp.dll"
    echo "  using source-built GodotSharp.dll (4.5.1-stable glue)"
else
    echo "  using Steam GodotSharp.dll -- VERIFY interop surface matches custom 4.5.1 engine"
fi

log "2. build patch assembly + Cecil weave"
PATCH_PROJ="$ROOT/patches/STS2Ohos/STS2Switch.csproj"
if [ -f "$PATCH_PROJ" ]; then
    dotnet build "$PATCH_PROJ" -c Release -p:GameAssemblyDir="$RAW" --nologo
    PATCH_DLL=$(find "$ROOT/patches/STS2Ohos/bin/Release" -name 'STS2Switch.dll' | head -1)
    dotnet run --project "$ROOT/tools/StS2Patcher" -c Release -- \
        --game "$RAW" --patches "$PATCH_DLL" --out "$WOVEN" || {
        echo "!! weave failed -- a v0.111.1 method likely moved; use --list-types"; exit 1; }
    # carry the patch assemblies into the output so ILC sees them
    cp "$PATCH_DLL" "$WOVEN/"
    find "$(dirname "$PATCH_DLL")" -name 'STS2Switch.Attributes.dll' -exec cp {} "$WOVEN/" \;
else
    echo "  no patch project yet -- copying raw assemblies (weave stage pending)"
    cp -r "$RAW"/. "$WOVEN/"
fi

log "3. filter out BCL / native runtime assemblies"
# Framework-ness is decided by the SDK ref pack, NOT a hardcoded list.
# Steam ships a desktop System.Private.CoreLib alongside net9.0; feeding both
# to ILC gives "type exists in both ... CoreLib and System.Runtime".
for f in "$WOVEN"/*.dll; do
    n=$(basename "$f")
    [ -f "$REF_PACK/$n" ] && continue
    case "$n" in
        System.Private.*|clr*|coreclr.dll|hostfxr.dll|hostpolicy.dll|mscordaccore*|mscordbi.dll|mscorrc.dll|msquic.dll|Microsoft.DiaSymReader.Native.*|steam_api64.dll|System.IO.Compression.Native.dll|WindowsBase.dll|System.Windows.dll|Vortice.*|SharpGen.*) continue ;;
    esac
    cp "$f" "$REFS/"
done
echo "  $(find "$REFS" -name '*.dll' | wc -l) assemblies into ILC reference set"
for req in sts2.dll GodotSharp.dll; do
    [ -f "$REFS/$req" ] || { echo "!! required $req missing from filtered refs"; exit 1; }
done

log "4. generate rd.generated.xml from the ACTUAL input set"
GEN="$AOT/rd.generated.xml"
{
  echo '<Directives xmlns="http://schemas.microsoft.com/netfx/2013/01/metadata">'
  echo '  <Application>'
  for a in sts2 GodotSharp STS2Switch; do
      [ -f "$REFS/$a.dll" ] && echo "    <Assembly Name=\"$a\" Dynamic=\"Required All\" />"
  done
  echo '  </Application>'
  echo '</Directives>'
} > "$GEN"
cat "$GEN"

log "5. restore + NativeAOT publish (linux-musl-arm64)"
# The final link is performed by clang.exe (a Windows binary) through the WSL
# shim. It cannot resolve WSL-only paths such as /home/colin/.nuget/... , so
# stage the ILC native libs under /mnt/d/... where clang.exe can see them.
ILC_PKG="$HOME/.nuget/packages/runtime.linux-musl-arm64.microsoft.dotnet.ilcompiler/9.0.17"
ILC_NATIVE="$ROOT/build/ilc-native"
mkdir -p "$ILC_NATIVE/sdk" "$ILC_NATIVE/framework"
cp "$ILC_PKG"/sdk/*.o "$ILC_PKG"/sdk/*.a "$ILC_PKG"/sdk/*.dll "$ILC_NATIVE/sdk/"
cp "$ILC_PKG"/framework/*.a "$ILC_PKG"/framework/*.dll "$ILC_NATIVE/framework/"
echo "  staged ILC native libs into $ILC_NATIVE"

dotnet restore "$AOT/sts2.aot.csproj" --configfile "$AOT/NuGet.config" -r linux-musl-arm64
dotnet publish "$AOT/sts2.aot.csproj" -c Release --no-restore \
    -r linux-musl-arm64 --self-contained --nologo \
    -p:AotReferenceDir="$REFS" \
    -p:SysRoot="${OHOS_SDK_WSL}/native/sysroot"

log "6. collect + verify payload"
# NativeAOT for a Shared lib lands in .../linux-musl-arm64/native/<name>.so;
# older SDKs used .../publish/. Accept either, prefer the newest.
SO=$(find "$AOT/bin" -name '*.so' \( -path '*native*' -o -path '*publish*' \) -printf '%T@ %p\n' \
     | sort -rn | head -1 | cut -d' ' -f2-)
[ -n "$SO" ] || { echo "!! no .so produced"; exit 1; }
echo "  source: $SO"
cp "$SO" "$OUT/sts2.so"
file "$OUT/sts2.so"
echo
echo "  required export: godotsharp_game_main_init"
if ! nm -D --defined-only "$OUT/sts2.so" | grep -q 'godotsharp_game_main_init'; then
    echo "  !! MISSING godotsharp_game_main_init -- check UnmanagedEntryPointsAssembly"
    exit 1
fi
echo "  OK"
echo
echo "  payload: $OUT/sts2.so ($(stat -c %s "$OUT/sts2.so") bytes)"
echo "  sha256: $(sha256sum "$OUT/sts2.so" | cut -d' ' -f1)"

# HAP payload: ship a stripped copy (470 MB -> ~118 MB). The .exports version
# script keeps the dynamic symbol table, so godotsharp_game_main_init and the
# NativeAOT __start/__stop___managedcode markers survive --strip-all. Keep the
# unstripped sts2.so for crash-stack diagnosis.
STRIP=/mnt/d/py/Hunciv/sdk/ohos/23/native/llvm/bin/llvm-strip.exe
# llvm-strip.exe is a Windows binary: it needs a Windows-visible path, not the
# WSL /mnt/d form (same reason clang.exe needs the path-rewrite shim).
STRIPPED_WIN="$(wsl2win "${ROOT}/${BUILD_DIR}/dist/sts2.stripped.so")"
cp "$OUT/sts2.so" "$OUT/sts2.stripped.so"
"$STRIP" --strip-all "$STRIPPED_WIN"
if ! nm -D --defined-only "$OUT/sts2.stripped.so" | grep -q 'godotsharp_game_main_init'; then
    echo "  !! strip removed godotsharp_game_main_init -- do NOT ship this"; exit 1
fi
echo
echo "  HAP payload: $OUT/sts2.stripped.so ($(stat -c %s "$OUT/sts2.stripped.so") bytes, stripped)"
echo "  sha256:      $(sha256sum "$OUT/sts2.stripped.so" | cut -d' ' -f1)"
