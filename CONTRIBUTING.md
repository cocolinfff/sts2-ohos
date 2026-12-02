# Contributing

Thanks for helping! A few ground rules keep this port legal and reproducible.

## Hard rules

1. **Never commit game files.** No `*.pck`, no `data_sts2_windows_x86_64/`,
   no extracted art/audio/fonts, no game icon. `.gitignore` covers the common
   paths; double-check `git status` before pushing.
2. **Never commit third-party binaries.** No `*.so`, `*.dll`, `*.hap`, `*.p7b`,
   keystores, certificates or provisioning profiles.
3. **No machine-specific paths in code.** Use `scripts/_env.py`
   (`OHOS_SDK`, `HOST_JDK`, `STS2_DIR`, `HDC`), or `hsts.env` locally.
4. Patch scripts must be **idempotent**: `build_hap.py --skip-unpack` re-runs
   `patch_host.py` on an already patched tree on every build.

## Useful contributions

- Reproducing the port on another HarmonyOS device (X86? other GPU) and adding
  the numbers to `docs/PERFORMANCE.md`.
- Reducing the first-use Vulkan pipeline hitch (screen prewarming, pipeline
  cache tuning).
- Cleaning up `scripts/fmod-ohos/` — the Android-library experiment is dead
  code kept only as documentation; a `docs/` write-up would let us delete it.
- Documentation: every "myth" you had to disprove while porting belongs in
  `docs/`.

## Testing checklist before a pull request

```bash
python scripts/patch_engine.py --check      # patches applied cleanly
python tools/patch_pck.py --verify          # PCK directory + injected settings
python scripts/build_hap.py --skip-unpack   # HAP builds
python scripts/run_device.py install && python scripts/run_device.py launch
```

Report device model, HarmonyOS version and the `[hsts] perf` lines you observed.

## Code style

- Python: 4 spaces, `from __future__ import annotations`, no dependencies beyond
  the standard library (`pillow` only for icon staging).
- C++/ArkTS patches: keep them small and commented with *why* the platform needs
  the change, not *what* the line does -- the diff already says that.
- GDScript injected into the game: avoid depending on game classes; use
  `has_method` / `get_node_or_null` so a game update degrades instead of crashing.
