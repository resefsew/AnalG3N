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


def _driver_state() -> tuple[bool, str]:
    """Three-state view of the MI_04 USB driver, driver-agnostic where possible.

    (True, ...)  libusb-win32 is bound and the loader can open MI_04.
    (False, ...) goggles are physically connected but the driver is missing.
    (False, ...) goggles not connected (cannot tell / install needs the device).
    """
    try:
        from . import duml, winusb
    except Exception:
        return False, "unavailable"
    if not duml.pyusb_available():
        return False, "pyusb missing"
    try:
        if duml.usb_goggles_present():
            return True, "libusb-win32 bound to MI_04 — ready"
    except Exception:
        pass
    try:
        if winusb.goggles_physically_present():
            return False, "goggles connected — driver NOT installed (click Install driver)"
    except Exception:
        pass
    return False, "connect the goggles to check / install"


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

    # USB driver (libusb-win32 on MI_04) — only for ACTIVATE ADB. The bundled
    # Zadig can install it in a couple of clicks, so this is one-click-ish now.
    try:
        from . import winusb
        win = winusb.is_windows()
        inst = winusb.installer_available()
    except Exception:
        win, inst = sys.platform == "win32", False
    drv_ok, drv_detail = _driver_state()
    out.append(PackageStatus(
        "driver", "USB driver (libusb-win32 on MI_04)",
        "Let the loader open the goggles' DUML pipe to activate ADB",
        drv_ok, required_for_adb=True,
        detail=drv_detail,
        can_install=win and inst and not drv_ok,
        install_label="Install driver"))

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

    if key in ("driver", "winusb"):
        from . import winusb, duml
        if sys.platform != "win32":
            log("The USB driver is only needed on Windows.")
            return False
        try:
            if duml.usb_goggles_present():
                log("The driver is already installed — libusb-win32 is bound to MI_04.")
                return True
        except Exception:
            pass
        if not winusb.goggles_physically_present():
            log("Connect and power on the goggles first (OTG/wired mode),")
            log("then press Install driver again — the installer needs to see them.")
            return False
        if not winusb.installer_available():
            log("Bundled driver installer (Zadig) is missing.")
            log(f"Install the driver manually: {ZADIG_URL}")
            try:
                webbrowser.open(ZADIG_URL)
            except Exception:
                pass
            return False
        for line in winusb.ZADIG_STEPS.splitlines():
            log(line)
        log("")
        ok, msg = winusb.launch_driver_installer()
        log(msg)
        return ok

    log("Nothing to install for this item.")
    return False
