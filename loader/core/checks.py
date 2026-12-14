"""Dependency / package checks for the Packages tab.

Only the ACTIVATE ADB path needs pyusb and a WinUSB driver. Plain flashing over
an already-active ADB needs none of that, so those rows are marked OPTIONAL and
are never forced on a user who only wants to flash.
"""

from __future__ import annotations

import subprocess
import sys
import webbrowser
from dataclasses import dataclass

from . import paths

ZADIG_URL = "https://zadig.akeo.ie/"
PYUSB_URL = "https://pypi.org/project/pyusb/"

_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


@dataclass
class PackageStatus:
    key: str
    name: str
    purpose: str
    ok: bool
    required_for_adb: bool   # needed for ACTIVATE ADB only
    detail: str
    can_install: bool
    install_label: str


def _pyusb_ok() -> bool:
    try:
        import usb.core  # noqa: F401
        return True
    except Exception:
        return False


def _duml_iface_ok() -> tuple[bool, str]:
    """Best-effort: is a goggles DUML interface reachable right now?"""
    try:
        from . import duml
    except Exception:
        return False, "pyusb missing"
    if not duml.pyusb_available():
        return False, "pyusb missing"
    try:
        if not duml.usb_goggles_present():
            hint = duml.driver_diagnosis()
            if hint:
                return False, hint
            return False, "goggles not on USB (connect to verify)"
        for dev in duml._usb_find(find_all=True, idVendor=duml.VENDOR_ID,
                                  idProduct=duml.PRODUCT_ID) or []:
            if duml._find_duml_iface(dev) is not None:
                return True, "DUML interface (MI4) reachable"
        return False, "libusb-win32 not bound to the DUML interface (MI4)"
    except Exception as exc:
        return False, f"{type(exc).__name__}"


def statuses() -> list[PackageStatus]:
    out: list[PackageStatus] = []

    # adb.exe (bundled)
    adb_ok = paths.adb_exe().exists()
    out.append(PackageStatus(
        "adb", "adb.exe (platform-tools)", "Talk to the goggles over ADB",
        adb_ok, required_for_adb=False,
        detail="bundled" if adb_ok else "MISSING from assets/adb",
        can_install=False, install_label=""))

    # pyusb (only for ACTIVATE ADB)
    pu = _pyusb_ok()
    frozen = getattr(sys, "frozen", False)
    out.append(PackageStatus(
        "pyusb", "pyusb", "Send the DUML ADB-enable command",
        pu, required_for_adb=True,
        detail="available" if pu else ("bundled build expected" if frozen else "not installed"),
        can_install=not pu and not frozen, install_label="pip install"))

    # NOTE: the USB-driver row was removed on request. The goggles' DUML
    # interface (MI4) needs the libusb-win32 driver, but the bundled 64-bit
    # libusb0.dll makes it work out of the box on machines that already have it
    # (e.g. after using OpenDJI). If a clean PC lacks it, ACTIVATE ADB prints
    # the one-time Zadig setup steps itself (see core/duml.py _DRIVER_HINT).

    return out


def install(key: str, log) -> bool:
    """Perform / guide the install for a package row. Returns True on success."""
    if key == "pyusb":
        if getattr(sys, "frozen", False):
            log("This build already bundles pyusb; nothing to install.")
            return _pyusb_ok()
        log("Installing pyusb (pip)...")
        try:
            cp = subprocess.run([sys.executable, "-m", "pip", "install", "pyusb"],
                                capture_output=True, text=True, creationflags=_NOWIN,
                                timeout=180)
            log((cp.stdout or "").strip()[-500:])
            if cp.returncode != 0:
                log("pip failed:")
                log((cp.stderr or "").strip()[-500:])
                return False
            log("pyusb installed.")
            return True
        except Exception as exc:
            log(f"Could not run pip: {exc}")
            return False

    if key == "winusb":
        log("The goggles' DUML interface (MI4) must use the libusb-win32 driver.")
        log("A 64-bit libusb0.dll is already bundled with this program, so you")
        log("only need to bind the driver once with Zadig:")
        log("  1. Download & run Zadig (opening now).")
        log("  2. Options -> List All Devices.")
        log("  3. Select the DJI entry 2CA3:0020, interface MI_04 (DUML).")
        log("  4. Pick 'libusb-win32' as the target driver.")
        log("  5. Click 'Replace Driver'.")
        log("  6. Re-plug the goggles, then press ACTIVATE ADB.")
        log("Note: WinUSB does NOT work for this device — it must be libusb-win32.")
        try:
            webbrowser.open(ZADIG_URL)
        except Exception:
            log(f"Open this URL manually: {ZADIG_URL}")
        return True

    log("Nothing to install for this item.")
    return False
