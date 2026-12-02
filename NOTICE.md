# Third-party notices

This repository contains **only porting glue**: scripts, patches, and
documentation. It does not ship the game, its assets, or any prebuilt third-party
binary. Everything below is either fetched by the user's scripts or required as a
build input that the user must obtain under its own license.

## Slay the Spire 2

Copyright (c) Mega Crit Games. All rights reserved.

The game itself (PCK, assemblies, artwork, audio, fonts, icons) is **not**
included and is not licensed by this repository. You must own a copy to build.
"Slay the Spire" and "Slay the Spire 2" are trademarks of Mega Crit Games.
This project is unofficial and not affiliated with or endorsed by Mega Crit.
The app icon is extracted at build time from the user's own game files; no
game artwork is committed here (the bundled `host/assets/app_icon.png` is an
original placeholder drawn for this project).

## Godot Engine

MIT License, Copyright (c) 2014-present Godot Engine contributors.
`scripts/patch_engine.py` patches a Godot 4.5.1 source tree that
`scripts/fetch_deps.py` clones from the upstream repository. No engine binaries
are redistributed here.

## godot-cpp

MIT License, Copyright (c) 2017-present Godot Engine contributors.
Cloned by `scripts/fetch_deps.py`; used to build the GDExtensions.

## FMOD Engine (Firelight Technologies)

FMOD is proprietary. Neither the FMOD Engine nor its OpenHarmony binaries are
redistributed by this repository. `scripts/fmod-ohos/fetch_fmod.py` downloads the
package from fmod.com using **your own** FMOD account; your use is governed by the
FMOD license you accepted there, including its attribution requirements for
published builds.

## godot-fmod (utopia-rise)

MIT License. Cloned by `scripts/fetch_deps.py`; this is the Godot binding that
`scripts/build_fmod.py` compiles for OpenHarmony.

## Spine Runtimes

Copyright (c) Esoteric Software LLC. The Spine Runtimes are **not** redistributed
here. `scripts/fetch_deps.py` clones the public `spine-runtimes` repository, and
`scripts/build_spine.py` compiles the runtime for OpenHarmony. Running Spine
Runtimes in a product requires a Spine license from Esoteric Software; obtain one
if you distribute the result.

## .NET / NativeAOT

MIT License, Copyright (c) .NET Foundation and Contributors. The .NET 9 SDK is
used locally to produce the `sts2.so` payload; no runtime binaries are committed.

## OpenHarmony SDK / DevEco Studio

Copyright (c) Huawei Technologies Co., Ltd. Not redistributed. Install the SDK
yourself and point `OHOS_SDK` at it.

## HoKit signing toolchain

The optional `scripts/sign_hap_hokit.py` drives a locally installed HoKit and
your own Huawei developer credentials. No keys, certificates, or provisioning
profiles are included in this repository.
