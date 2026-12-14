"""Driver-independent USB presence + one-click driver install (Windows).

The loader talks to the goggles' DUML interface (MI_04) through the
libusb-win32 driver. On a *clean* PC that driver is not bound to MI_04, so the
libusb0 backend cannot even enumerate the goggles -- which made the loader look
like the goggles were not connected at all, unless they were already in ADB
mode (ADB is enumerated by adb.exe / WinUSB instead).

This module fixes the blind spot:

* ``goggles_physically_present()`` asks Windows itself (SetupAPI) whether a
  device with VID 2CA3 / PID 0020 is plugged in, **regardless of which driver
  is bound**. So the loader can say "goggles connected -- driver needed"
  instead of "not found".

* ``launch_driver_installer()`` starts the bundled, unmodified Zadig elevated
  (UAC) so the user can bind the ``libusb-win32`` driver to MI_04 in a couple of
  clicks. Zadig is GUI; success is confirmed afterwards by re-checking whether
  the libusb0 backend can now open MI_04 (that check lives in ``core.duml``).

Everything here is Windows-only and degrades to "unknown / not applicable" on
other platforms, so imports never fail.
"""

from __future__ import annotations

import sys

from . import paths

VENDOR_ID = 0x2CA3
PRODUCT_ID = 0x0020

# Substring every matching USB instance id contains, e.g.
#   USB\VID_2CA3&PID_0020&MI_04\6&1a2b3c&0&0004
_HWID_FRAGMENT = f"VID_{VENDOR_ID:04X}&PID_{PRODUCT_ID:04X}"


def is_windows() -> bool:
    return sys.platform == "win32"


# --------------------------------------------------------------- detection
def device_instance_ids() -> "list[str]":
    """All present USB instance ids for the goggles (2ca3:0020), driver-agnostic.

    Uses SetupAPI (SetupDiGetClassDevs + SetupDiGetDeviceInstanceId) so it sees
    the device no matter which function driver is bound. Returns [] on any
    failure or on non-Windows.
    """
    if not is_windows():
        return []
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return []

    try:
        setupapi = ctypes.WinDLL("setupapi", use_last_error=True)

        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        class SP_DEVINFO_DATA(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("ClassGuid", GUID),
                ("DevInst", wintypes.DWORD),
                ("Reserved", ctypes.c_size_t),  # ULONG_PTR
            ]

        DIGCF_PRESENT = 0x02
        DIGCF_ALLCLASSES = 0x04
        ERROR_NO_MORE_ITEMS = 259
        ERROR_INSUFFICIENT_BUFFER = 122
        INVALID = ctypes.c_void_p(-1).value

        setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
        setupapi.SetupDiGetClassDevsW.argtypes = [
            ctypes.c_void_p, wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD]
        setupapi.SetupDiEnumDeviceInfo.restype = wintypes.BOOL
        setupapi.SetupDiEnumDeviceInfo.argtypes = [
            ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(SP_DEVINFO_DATA)]
        setupapi.SetupDiGetDeviceInstanceIdW.restype = wintypes.BOOL
        setupapi.SetupDiGetDeviceInstanceIdW.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(SP_DEVINFO_DATA),
            wintypes.LPWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
        setupapi.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL
        setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]

        hdev = setupapi.SetupDiGetClassDevsW(
            None, "USB", None, DIGCF_PRESENT | DIGCF_ALLCLASSES)
        if not hdev or hdev == INVALID:
            return []

        found: "list[str]" = []
        try:
            info = SP_DEVINFO_DATA()
            info.cbSize = ctypes.sizeof(SP_DEVINFO_DATA)
            index = 0
            frag = _HWID_FRAGMENT.upper()
            while True:
                if not setupapi.SetupDiEnumDeviceInfo(hdev, index, ctypes.byref(info)):
                    if ctypes.get_last_error() == ERROR_NO_MORE_ITEMS:
                        break
                    break
                index += 1
                req = wintypes.DWORD(0)
                buf = ctypes.create_unicode_buffer(512)
                ok = setupapi.SetupDiGetDeviceInstanceIdW(
                    hdev, ctypes.byref(info), buf, 512, ctypes.byref(req))
                if not ok:
                    if ctypes.get_last_error() == ERROR_INSUFFICIENT_BUFFER and req.value:
                        buf = ctypes.create_unicode_buffer(req.value + 1)
                        ok = setupapi.SetupDiGetDeviceInstanceIdW(
                            hdev, ctypes.byref(info), buf, req.value + 1,
                            ctypes.byref(req))
                    if not ok:
                        continue
                iid = buf.value or ""
                if frag in iid.upper():
                    found.append(iid)
        finally:
            setupapi.SetupDiDestroyDeviceInfoList(hdev)
        return found
    except Exception:
        return []


def goggles_physically_present() -> bool:
    """True if the goggles (2ca3:0020) are plugged in, whatever driver is bound."""
    return bool(device_instance_ids())


# --------------------------------------------------------------- installer
def installer_available() -> bool:
    """True if the bundled Zadig driver installer is present."""
    try:
        return is_windows() and paths.zadig_exe().is_file()
    except Exception:
        return False


# Exact, click-by-click steps the UI shows before/while Zadig is open.
ZADIG_STEPS = (
    "A driver-installer window (Zadig) will open as administrator.\n"
    "In it:\n"
    "  1. Menu: Options -> List All Devices (tick it).\n"
    "  2. In the dropdown pick the goggles' BULK pipe, shown as\n"
    "     \"BULK Interface (Interface 4)\"  (USB ID 2CA3 0020).\n"
    "     Do NOT pick \"RNDIS (Interface 2)\".\n"
    "  3. Set the target driver (the box to the RIGHT of the green arrow) to\n"
    "     libusb-win32  (use the up/down arrows). NOT WinUSB.\n"
    "  4. Click \"Replace Driver\" / \"Install Driver\" and wait for success.\n"
    "  5. Close Zadig and press ACTIVATE ADB."
)


def launch_driver_installer() -> "tuple[bool, str]":
    """Launch the bundled Zadig elevated (UAC). Returns (launched, message).

    This only starts the installer; it returns as soon as Zadig is up. The
    caller confirms the driver afterwards by re-checking the DUML pipe.
    """
    if not is_windows():
        return False, "Driver installation is only needed on Windows."
    exe = paths.zadig_exe()
    if not exe.is_file():
        return False, (
            "Bundled driver installer (Zadig) not found at "
            f"{exe}. Reinstall the loader, or install the driver manually "
            "with Zadig (https://zadig.akeo.ie/).")
    try:
        import ctypes
        SW_SHOWNORMAL = 1
        # ShellExecuteW with 'runas' triggers the UAC elevation prompt.
        rc = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", str(exe), None, str(exe.parent), SW_SHOWNORMAL)
        rc = int(rc)
        if rc > 32:
            return True, "Driver installer started (accept the admin prompt)."
        if rc in (5, 1223):  # SE_ERR_ACCESSDENIED / ERROR_CANCELLED
            return False, (
                "Administrator permission was declined, so the driver was not "
                "installed. Press INSTALL USB DRIVER again and choose Yes.")
        return False, f"Could not start the driver installer (code {rc})."
    except Exception as exc:
        return False, f"Could not start the driver installer: {exc}"
