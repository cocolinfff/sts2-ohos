#!/usr/bin/env python3
"""Splice the multiplayer panel into the port's Index.ets.

The panel is ArkTS that has to live inside the existing `struct Index`: state
fields above `build()`, and overlay widgets as the last child of build()'s Row so
they draw on top of the XComponent surface.

The snippets live next to this file as .ets.txt and are inserted literally --
embedding ArkTS in Python string literals means escaping quotes and newlines
twice, which is how the first attempt produced a syntax error instead of a panel.

Re-running is safe and *updates* an earlier splice, so editing the .ets.txt files
and rebuilding is enough.
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE_MARKER = "  // HSTS_NET_PANEL"
OVERLAY_MARKER = "      // overlay.ets.txt"
FILEIO_IMPORT = "import { fileIo } from '@kit.CoreFileKit';"
SOCKET_IMPORT = "import { socket } from '@kit.NetworkKit';"


class PanelError(RuntimeError):
    pass


def _drop_previous_splice(text: str) -> str:
    if STATE_MARKER not in text:
        return text

    # state block: from its marker up to build()
    start = text.index(STATE_MARKER)
    build = text.index("  build() {", start)
    text = text[:start] + text[build:]

    # overlay: from its marker up to (not including) the Row's closing brace
    if OVERLAY_MARKER in text:
        start = text.index(OVERLAY_MARKER)
        row_close = text.find("\n    }\n", start)
        if row_close < 0:
            raise PanelError("Index.ets: Row close not found while replacing the panel")
        text = text[:start] + text[row_close + 1:]

    return text


def _dedupe_imports(text: str) -> str:
    """One fileIo import, one socket import.

    patch_index_mp_host inserts fileIo too; a duplicate import is a hard ArkTS
    compile error, not a warning, and it reappears every time an idempotent patch
    runs against a file that already has it.
    """
    kept: list[str] = []
    seen: set[str] = set()
    for line in text.splitlines(keepends=True):
        for single in (FILEIO_IMPORT, SOCKET_IMPORT):
            if line.startswith(single):
                if single in seen:
                    line = ""
                seen.add(single)
        kept.append(line)
    return "".join(kept)


def patch(index_ets: Path) -> bool:
    text = index_ets.read_text(encoding="utf-8")
    original = text

    text = _drop_previous_splice(text)
    text = _dedupe_imports(text)

    state = (HERE / "state.ets.txt").read_text(encoding="utf-8")
    overlay = (HERE / "overlay.ets.txt").read_text(encoding="utf-8")

    if SOCKET_IMPORT not in text:
        anchor = "import { resourceManager } from '@kit.LocalizationKit';\n"
        if anchor not in text:
            raise PanelError("Index.ets: resourceManager import not found")
        text = text.replace(anchor, anchor + SOCKET_IMPORT + "\n", 1)

    if "  build() {\n" not in text:
        raise PanelError("Index.ets: build() not found")
    text = text.replace("  build() {\n", state + "\n  build() {\n", 1)

    # Row() { XComponent... } .width(...) -- the first "    }" after build()
    # closes the Row. Inserting at the struct's end instead makes the panel a
    # second root node, which ArkTS rejects.
    build_at = text.index("  build() {")
    row_close = text.find("\n    }\n", build_at)
    if row_close < 0:
        raise PanelError("Index.ets: end of build()'s Row not found")
    text = text[:row_close] + "\n" + overlay + text[row_close:]

    if text == original:
        return False

    index_ets.write_text(text, encoding="utf-8")
    return True


if __name__ == "__main__":
    print(("patched " if patch(Path(sys.argv[1])) else "unchanged ") + sys.argv[1])
