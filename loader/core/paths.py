"""Path resolution for AnalG3N Loader.

Assets (adb.exe + the AnalG3N payload) live in an ``assets`` folder that sits
NEXT TO the program (the .exe when frozen, the source tree otherwise). Keeping
them external - not baked into the executable - is deliberate: a user can drop a
newer AnalG3N build into ``assets/payload`` and edit ``assets/manifest.json``
without rebuilding or editing the program.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

LOADER_VERSION = "0.1.1"


def base_dir() -> Path:
    """Directory that holds the program and its ``assets`` folder."""
    if getattr(sys, "frozen", False):
        # PyInstaller one-file: sys.executable is the .exe; assets sit beside it.
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def assets_dir() -> Path:
    return base_dir() / "assets"


def adb_exe() -> Path:
    return assets_dir() / "adb" / "adb.exe"


def payload_dir() -> Path:
    return assets_dir() / "payload"


def libusb0_dll() -> Path:
    """64-bit libusb0.dll bundled for the libusb-win32 backend (ADB activation)."""
    return assets_dir() / "libusb0.dll"


def driver_dir() -> Path:
    return assets_dir() / "driver"


def zadig_exe() -> Path:
    """Bundled, unmodified Zadig — installs the libusb-win32 driver on MI_04."""
    return driver_dir() / "zadig.exe"


def manifest_path() -> Path:
    return assets_dir() / "manifest.json"


def reference_path() -> Path:
    return assets_dir() / "reference_profile.json"


def load_json(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def load_manifest() -> dict:
    try:
        return load_json(manifest_path())
    except Exception:
        return {}


def load_reference() -> dict:
    try:
        return load_json(reference_path())
    except Exception:
        return {"hard": {}, "soft": {}}
