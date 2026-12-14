"""Bundled-font loading.

JetBrains Mono (SIL Open Font License 1.1) ships under assets/fonts. On Windows
we register the .ttf files into the current process privately with
AddFontResourceExW(FR_PRIVATE) so Tkinter can use the "JetBrains Mono" family
without the user installing anything. PIL loads the .ttf by path directly.
If anything is missing we fall back to Consolas.
"""

from __future__ import annotations

import sys
import ctypes

from core import paths

PREFERRED = "JetBrains Mono"
FALLBACK = "Consolas"

_loaded_family = None


def _file(bold: bool = False):
    name = "JetBrainsMono-Bold.ttf" if bold else "JetBrainsMono-Regular.ttf"
    return paths.assets_dir() / "fonts" / name


def ttf_path(bold: bool = False):
    p = _file(bold)
    return str(p) if p.exists() else None


def load() -> str:
    """Register the bundled fonts for this process; return the family to use."""
    global _loaded_family
    if _loaded_family is not None:
        return _loaded_family
    family = FALLBACK
    try:
        if sys.platform.startswith("win") and _file(False).exists():
            FR_PRIVATE = 0x10
            ok = False
            for bold in (False, True):
                p = _file(bold)
                if p.exists():
                    n = ctypes.windll.gdi32.AddFontResourceExW(str(p), FR_PRIVATE, 0)
                    ok = ok or (n > 0)
            if ok:
                family = PREFERRED
    except Exception:
        family = FALLBACK
    _loaded_family = family
    return family
