"""ACTIVATE ADB on DJI Goggles N3 (fw 0900).

This drives the proven OpenDJI blackbox-DUML method in-process. The heavy
lifting lives in the vendored, unmodified OpenDJI code under ``core/odji``
(github.com/LAP87/OpenDJI, MIT, (c) 2026 LAP87) — the exact same chain the
original command-line tool uses, which is known to work on this hardware:

  1. open the goggles' DUML interface MI4 (2ca3:0020) through the
     **libusb-win32** driver + a 64-bit ``libusb0.dll`` (bundled in assets);
  2. open a root shell over the RNDIS link (169.254.60.2:4444);
  3. pre-authorise the host ADB key, arm a 300 s safety watchdog;
  4. switch the USB composition to add ``acm,adb`` and set root adbd;
  5. wait for the ``adb`` device and create ``/data/keep_adb`` to keep it.

Everything is undone by a reboot (the watchdog reverts automatically if ADB
never comes up). Nothing is flashed.

On Windows the DUML interface is driven by libusb-win32, NOT WinUSB —
libusb-1.0/WinUSB can enumerate the node but every I/O fails with
"Entity not found". That was the cause of the earlier activation failure.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

from . import paths

VENDOR_ID = 0x2CA3
PRODUCT_ID = 0x0020
IFACE_DUML = 0x04          # MI4
EP_OUT, EP_IN = 0x04, 0x85


class DumlError(RuntimeError):
    pass


class DriverNeededError(DumlError):
    """The goggles are connected, but MI_04 has no libusb driver bound yet.

    The GUI catches this to point the user at the INSTALL USB DRIVER step
    instead of showing a generic 'not found' error.
    """
    pass


# One-time driver setup, only shown if the DUML pipe cannot be opened. A 64-bit
# libusb0.dll is bundled, so on most PCs no setup is needed; this is the fallback
# for a clean machine that has never had the libusb-win32 driver bound to MI4.
_DRIVER_HINT = (
    "One-time USB driver setup (needed only on a PC that has never used the "
    "goggles for DUML):\n"
    "  * Easiest: press INSTALL USB DRIVER (first step) — it runs Zadig for you.\n"
    "  Or manually with Zadig (https://zadig.akeo.ie/):\n"
    "  1. Options -> List All Devices.\n"
    "  2. Select \"BULK Interface (Interface 4)\" of 2CA3:0020 "
    "(NOT \"RNDIS (Interface 2)\").\n"
    "  3. Pick 'libusb-win32' and click Replace Driver (NOT WinUSB).\n"
    "  4. Re-plug the goggles and press ACTIVATE ADB."
)


# --------------------------------------------------------------------- env
def _prepare_env() -> None:
    """Point the vendored transport at our bundled libusb0.dll and adb.exe."""
    dll = paths.libusb0_dll()
    if dll.exists():
        os.environ.setdefault("OPENDJI_LIBUSB0_DLL", str(dll))
        # setdefault keeps a user override; but if the override is missing, fix it
        if not Path(os.environ["OPENDJI_LIBUSB0_DLL"]).is_file():
            os.environ["OPENDJI_LIBUSB0_DLL"] = str(dll)
    adb = paths.adb_exe()
    if adb.exists():
        os.environ["OPENDJI_ADB"] = str(adb)


def _transport():
    _prepare_env()
    from .odji.duml import transport as tp
    return tp


# --------------------------------------------------------------------- usb
def pyusb_available() -> bool:
    try:
        import usb.core  # noqa: F401
        return True
    except Exception:
        return False


def _backend():
    """The libusb backend the proven OpenDJI transport uses (libusb0 on Windows)."""
    try:
        return _transport().get_backend()
    except Exception:
        return None


def _usb_find(**kw):
    import usb.core
    be = _backend()
    if be is not None:
        return usb.core.find(backend=be, **kw)
    return usb.core.find(**kw)


def usb_goggles_present() -> bool:
    """True if the goggles (2ca3:0020) are enumerable. Best-effort."""
    try:
        return _transport().device_present(VENDOR_ID, PRODUCT_ID)
    except Exception:
        try:
            return any(_usb_find(find_all=True, idVendor=VENDOR_ID,
                                 idProduct=PRODUCT_ID) or [])
        except Exception:
            return False


def _find_duml_iface(dev):
    """Return the MI4 DUML interface (number 4, EP 0x04/0x85) or None.

    Used by the PACKAGES tab to tell whether the driver can actually open the
    DUML pipe. Mirrors the check in the vendored transport.
    """
    try:
        try:
            cfg = dev.get_active_configuration()
        except Exception:
            return None
        for itf in cfg:
            if itf.bInterfaceNumber == IFACE_DUML:
                eps = {ep.bEndpointAddress for ep in itf}
                if EP_OUT in eps and EP_IN in eps:
                    return itf
    except Exception:
        return None
    return None


def driver_diagnosis() -> "str | None":
    """Plain-language reason the DUML pipe cannot be opened, or None if fine."""
    try:
        return _transport().usb_diagnosis(VENDOR_ID, PRODUCT_ID)
    except Exception as exc:
        return str(exc)


# ----------------------------------------------------------------- adb key
def _ensure_adb_key(log) -> str:
    """Make sure a host ADB key exists; return the path to the public key.

    adb authorises connections against ``~/.android/adbkey``; we generate one
    there if absent so the adb server uses the same key we pre-authorise on the
    goggles. Only generated when missing — an existing key is left untouched.
    """
    import subprocess

    home = Path.home() / ".android"
    pub = home / "adbkey.pub"
    if pub.exists():
        return str(pub)
    home.mkdir(parents=True, exist_ok=True)
    adb = str(paths.adb_exe())
    log("No ADB key found — generating a one-time key pair...")
    try:
        subprocess.run([adb, "keygen", str(home / "adbkey")],
                       capture_output=True, text=True, timeout=30,
                       creationflags=_NO_WINDOW)
    except Exception as exc:
        raise DumlError(f"could not run adb keygen: {exc}")
    if not pub.exists():
        raise DumlError("adb keygen did not create a key — cannot pre-authorise ADB.")
    # A server started earlier may hold a different key in memory; reload it.
    try:
        subprocess.run([adb, "kill-server"], capture_output=True, text=True,
                       timeout=20, creationflags=_NO_WINDOW)
    except Exception:
        pass
    log(f"ADB key ready: {pub}")
    return str(pub)


_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW


def _adb_online() -> bool:
    """True if an authorised ADB device is already present (bundled adb)."""
    import subprocess
    adb = str(paths.adb_exe())
    try:
        out = subprocess.run([adb, "devices"], capture_output=True, text=True,
                             timeout=15, creationflags=_NO_WINDOW).stdout
    except Exception:
        return False
    return any(line.strip().endswith("\tdevice") for line in out.splitlines())


# --------------------------------------------------------------------- log
class _LogPump:
    """Forward captured stdout/stderr lines to the GUI log and nudge progress."""

    _MARKS = (
        ("net shell: up", 0.30),
        ("adb key:", 0.50),
        ("watchdog: armed", 0.62),
        ("switch sent", 0.76),
        ("polling for an adb device", 0.80),
        ("adb up", 1.0),
    )

    def __init__(self, log, progress):
        self._log = log
        self._progress = progress
        self._buf = ""

    def write(self, s):
        self._buf += s
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            self._emit(line)

    def _emit(self, line):
        line = line.rstrip()
        if not line:
            return
        self._log(line)
        if self._progress:
            low = line.lower()
            for key, val in self._MARKS:
                if key in low:
                    self._progress(val)
                    break

    def flush(self):
        if self._buf.strip():
            self._emit(self._buf)
            self._buf = ""


# ---------------------------------------------------------------- activate
def activate(log, progress=None, adb_wait: float = 120.0, watchdog: float = 300.0):
    """Activate ADB with the proven OpenDJI blackbox method.

    Returns True on success. Raises DumlError with a plain-language cause on
    failure (no device, driver not bound, net shell unreachable, etc.).
    """
    if not pyusb_available():
        raise DumlError(
            "pyusb is not available in this build. Open the PACKAGES tab. "
            "(Only ADB activation needs it.)")

    # ADB only needs to be activated once per boot. If it is already up, do NOT
    # run the activation chain again — re-running it after a successful activation
    # fails at the RNDIS step (the USB-network state has already changed).
    if _adb_online():
        log("ADB is already active on these goggles — nothing to do.")
        log("You only need to activate ADB once per boot. Finished — FLASH TO RAM.")
        if progress:
            progress(1.0)
        return True

    log("Before activating ADB, make sure:")
    log("  1. The goggles are powered ON (not asleep).")
    log("  2. OTG / wired mode is enabled on the goggles:")
    log("     Settings -> About -> OTG Wired Connection.")
    log("  3. The goggles are connected to this PC by USB-C.")
    log("")

    tp = _transport()

    # Device + driver preflight with a human-readable reason on failure.
    #
    # usb_goggles_present() uses the libusb0 backend, which only sees MI_04 once
    # the libusb-win32 driver is bound. On a clean PC that driver is missing, so
    # here we additionally ask Windows itself (SetupAPI) whether the goggles are
    # physically plugged in, to tell "driver needed" apart from "not connected".
    if not usb_goggles_present():
        from . import winusb
        if winusb.goggles_physically_present():
            raise DriverNeededError(
                "The goggles ARE connected, but the USB driver needed to "
                "activate ADB is not installed on this PC yet.\n"
                "Press INSTALL USB DRIVER (left panel) — it installs the "
                "libusb-win32 driver on the goggles' MI_04 interface — then "
                "press ACTIVATE ADB again.")
        hint = driver_diagnosis()
        if hint and "no usable" not in hint.lower() and "no USB backend" not in hint:
            raise DumlError(
                "Cannot reach the goggles over USB — the USB driver stack has a "
                f"problem:\n  {hint}\n" + _DRIVER_HINT)
        raise DumlError(
            "No goggles on USB (2ca3:0020).\n"
            "Power the goggles ON, enable OTG/wired mode "
            "(Settings -> About -> OTG Wired Connection), connect USB-C, and retry.")

    log("Goggles found on USB. Opening the DUML channel (MI4)...")
    if progress:
        progress(0.12)

    key = _ensure_adb_key(log)

    from .odji import exp_blackbox_rce as x

    args = SimpleNamespace(
        send=True, yes=True, wait=0.6,
        adb_key=key, adb_wait=adb_wait, adb_watchdog=watchdog,
        no_net_shell=False,
    )

    import contextlib

    pump = _LogPump(log, progress)
    rc = 99
    try:
        with contextlib.redirect_stdout(pump), contextlib.redirect_stderr(pump):
            with tp.UsbTransport.find(vid=VENDOR_ID, pid=PRODUCT_ID) as t:
                from .odji.duml.client import DumlClient
                client = DumlClient(t, source=x.SRC, seq=0xE000)

                def ex(cs, cid, payload, label):
                    req = client.send(x.DST, cs, cid, payload, cmd_type=0x40)
                    frames = []
                    end = time.monotonic() + args.wait
                    while time.monotonic() < end:
                        frames.extend(client.drain(0.1))
                    reps = [f for f in frames if f.seq == req.seq
                            and (f.cmd_set, f.cmd_id) == (cs, cid)]
                    return reps[0].payload if reps else None

                rc = x.enable_adb(args, ex)
    except tp.TransportError as exc:
        pump.flush()
        raise DumlError(
            f"Could not open the DUML channel: {exc}\n" + _DRIVER_HINT)
    except DumlError:
        pump.flush()
        raise
    except Exception as exc:
        pump.flush()
        raise DumlError(f"ADB activation failed: {type(exc).__name__}: {exc}")
    finally:
        pump.flush()

    if rc == 0:
        if progress:
            progress(1.0)
        log("Finished — ADB is active. You can now FLASH TO RAM.")
        return True

    # The warning above can be a false alarm: the composition switch may have
    # worked even though the net-shell / polling step reported a problem. Confirm
    # against adb before declaring failure.
    if _adb_online():
        if progress:
            progress(1.0)
        log("ADB is actually up now — activation succeeded despite the warning above.")
        log("Finished — you can FLASH TO RAM.")
        return True

    reasons = {
        7: ("The RNDIS root shell could not be reached.\n"
            "NOTE: ADB only needs to be activated ONCE per boot. If you already "
            "activated it successfully, you do not need to run this again — just "
            "FLASH TO RAM.\n"
            "If ADB is really not up: power the goggles ON, enable "
            "Settings -> About -> OTG Wired Connection, re-plug USB-C, and retry. "
            "If it keeps failing, reboot the goggles (that restores stock) and "
            "activate once, fresh."),
        8: "Could not write the ADB key onto the goggles (shell staging failed).",
        9: "Safety watchdog could not be armed — activation was aborted on purpose.",
        10: (f"No ADB device appeared within {int(adb_wait)} s. The watchdog will "
             f"restore the stock USB mode after {int(watchdog)} s on its own."),
    }
    raise DumlError(reasons.get(rc, f"ADB activation failed (code {rc})."))
