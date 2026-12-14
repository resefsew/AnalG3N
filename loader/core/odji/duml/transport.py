"""USB transport for the DUML pipe: MI4, bulk OUT 0x04 / IN 0x85.

pyusb is imported lazily so the frame layer and the unit tests work on any
python without pyusb installed. Every read is bounded: one
``dev.read(EP_IN, 512, timeout_ms)`` call — no retry loops here; the client
decides how long to keep polling within its own deadline.
"""

from __future__ import annotations

import glob
import os
import sys

VID_DJI = 0x2CA3
PID_GOGGLES_N3 = 0x0020

IFACE_DUML = 0x04
EP_OUT_DUML = 0x04
EP_IN_DUML = 0x85
READ_SIZE = 512  # MI4 bulk IN max packet size is 512 (USB 2.0 high-speed)


class TransportError(RuntimeError):
    pass


# -- backend selection -----------------------------------------------------
# On Windows the goggles' MI4 is driven by libusb-win32, so the only usable
# pyusb backend is libusb0 — and it needs a 64-bit libusb0.dll, which the copy
# in System32 (x86) cannot provide. We therefore locate a 64-bit libusb0.dll
# ourselves and hand pyusb an explicit backend; on Linux/macOS pyusb keeps
# auto-detecting libusb-1.0.

LIBUSB0_ENV = "OPENDJI_LIBUSB0_DLL"
LIBUSB0_LOCAL = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), os.pardir, "libusb0.dll"
)

_BACKEND = None
_BACKEND_TRIED = False
_BACKEND_ERROR: "str | None" = None


def _libusb0_candidates() -> "list[str]":
    """Absolute paths of candidate 64-bit libusb0.dll copies, best first."""
    raw = [os.environ.get(LIBUSB0_ENV, ""), LIBUSB0_LOCAL]
    root = os.environ.get("SystemRoot", r"C:\Windows")
    pattern = os.path.join(root, "System32", "DriverStore", "FileRepository",
                           "*", "amd64", "libusb0.dll")
    # The libusbK package ships a 64-bit libusb0.dll; prefer it over other
    # vendors' copies (Arduino, etc.).
    raw.extend(sorted(glob.glob(pattern),
                      key=lambda p: ("libusbk" not in p.lower(), p)))
    seen: "set[str]" = set()
    out: "list[str]" = []
    for cand in raw:
        if not cand:
            continue
        cand = os.path.abspath(cand)
        key = cand.lower()
        if key in seen or not os.path.isfile(cand):
            continue
        seen.add(key)
        out.append(cand)
    return out


def get_backend():
    """Return a pyusb backend, or None to let pyusb auto-detect one."""
    global _BACKEND, _BACKEND_TRIED, _BACKEND_ERROR
    if _BACKEND_TRIED:
        return _BACKEND
    _BACKEND_TRIED = True
    if sys.platform != "win32":
        return None
    try:
        from usb.backend import libusb0
    except ImportError:
        import usb
        _BACKEND_ERROR = (
            f"pyusb {getattr(usb, '__version__', '?')} has no libusb0 backend "
            "module, which libusb-win32 needs; install pyusb>=1.2.1: "
            f"{_pyusb_hint()} -m pip install -U pyusb"
        )
        return None
    candidates = _libusb0_candidates()
    for path in candidates:
        try:
            backend = libusb0.get_backend(find_library=lambda _name, p=path: p)
        except Exception:  # wrong architecture, broken DLL, ...
            backend = None
        if backend is not None:
            _BACKEND = backend
            _BACKEND_ERROR = None
            return backend
    _BACKEND_ERROR = (
        "no usable 64-bit libusb0.dll found; set "
        f"{LIBUSB0_ENV}=<path>\\libusb0.dll (searched: "
        + (", ".join(candidates) or "no candidates") + ")"
    )
    return None


def device_present(vid: int = VID_DJI, pid: int = PID_GOGGLES_N3) -> bool:
    """True if the device is enumerable by pyusb (no external tools)."""
    try:
        import usb.core
    except ImportError:
        return False
    try:
        return usb.core.find(idVendor=vid, idProduct=pid,
                             backend=get_backend()) is not None
    except Exception:  # NoBackendError, USBError, ...
        return False


def usb_diagnosis(vid: int = VID_DJI, pid: int = PID_GOGGLES_N3) -> "str | None":
    """Actionable reason the USB stack cannot see the goggles, or None.

    None means the stack is fine (device either present or simply unplugged);
    the caller's own "no goggles" message is enough in that case.
    """
    try:
        import usb.core
    except ImportError:
        return f"pyusb is not installed for this python ({_pyusb_hint()})"
    backend = get_backend()
    if sys.platform == "win32" and backend is None:
        return _BACKEND_ERROR
    try:
        usb.core.find(idVendor=vid, idProduct=pid, backend=backend)
    except usb.core.NoBackendError as exc:
        return f"no USB backend available: {exc}"
    except Exception as exc:  # permissions, driver mismatch, ...
        return f"USB error while scanning: {exc}"
    return None


class UsbTransport:
    """Owns the pyusb device handle and the MI4 interface claim."""

    def __init__(
        self,
        dev,
        iface: int = IFACE_DUML,
        ep_out: int = EP_OUT_DUML,
        ep_in: int = EP_IN_DUML,
        on_wire=None,
    ) -> None:
        self.dev = dev
        self.iface = iface
        self.ep_out = ep_out
        self.ep_in = ep_in
        self._claimed = False
        self.on_wire = on_wire  # optional callable(direction: str, data: bytes)

    def _emit(self, direction: str, data: bytes) -> None:
        if self.on_wire is not None:
            try:
                self.on_wire(direction, data)
            except Exception:
                pass

    # -- discovery ---------------------------------------------------------

    @classmethod
    def find(
        cls,
        vid: int = VID_DJI,
        pid: int = PID_GOGGLES_N3,
        iface: int = IFACE_DUML,
        ep_out: int = EP_OUT_DUML,
        ep_in: int = EP_IN_DUML,
        on_wire=None,
    ) -> "UsbTransport":
        """Find the goggles and claim the DUML interface, or raise.

        Raises TransportError with an actionable message when the device is
        absent or the interface cannot be claimed (permissions/udev).
        """
        try:
            import usb.core
            import usb.util
        except ImportError as exc:  # pragma: no cover - environment issue
            raise TransportError(
                "pyusb is not installed in this python; install with: "
                "pip install -r requirements.txt"
            ) from exc

        backend = get_backend()
        try:
            devs = list(usb.core.find(find_all=True, idVendor=vid,
                                      idProduct=pid, backend=backend) or [])
        except usb.core.NoBackendError as exc:
            raise TransportError(
                usb_diagnosis() or f"no USB backend available: {exc}"
            ) from exc
        if not devs:
            raise TransportError(
                f"no goggles {vid:04x}:{pid:04x} on USB — connect in PC/OTG "
                "mode (Settings > About > OTG Wired Connection) and retry"
            )

        # Validate the DUML interface exists in the active configuration.
        # On Windows (libusb-win32), each composite interface appears as a separate handle.
        dev = None
        intf = None
        seen_ifaces: list[int] = []
        last_cfg_err: Exception | None = None
        for candidate in devs:
            try:
                cfg = candidate.get_active_configuration()
            except (usb.core.USBError, NotImplementedError, ValueError) as exc:
                # some backends/drivers expose the node but cannot read the
                # whole composite configuration; try the next handle.
                last_cfg_err = exc
                continue
            for i in cfg:
                seen_ifaces.append(i.bInterfaceNumber)
                if i.bInterfaceNumber == iface:
                    endpoints = {ep.bEndpointAddress for ep in i}
                    if ep_out in endpoints and ep_in in endpoints:
                        dev = candidate
                        intf = i
                        break
            if dev is not None:
                break

        if dev is None or intf is None:
            if not seen_ifaces and last_cfg_err is not None:
                raise TransportError(f"cannot read active configuration: {last_cfg_err}") from last_cfg_err
            raise TransportError(
                f"interface {iface} (MI{iface}) with endpoints 0x{ep_out:02x}/0x{ep_in:02x} "
                f"not found; exposed interfaces: "
                + ", ".join(str(n) for n in sorted(set(seen_ifaces)))
            )

        try:
            if dev.is_kernel_driver_active(intf.bInterfaceNumber):
                dev.detach_kernel_driver(intf.bInterfaceNumber)
        except (NotImplementedError, usb.core.USBError):
            pass  # no kernel driver bound — fine
        try:
            usb.util.claim_interface(dev, intf.bInterfaceNumber)
        except usb.core.USBError as exc:
            raise TransportError(
                f"cannot claim MI{iface} ({exc}); check udev rules "
                "(50-dji-rea.rules / 99-dji.rules) and group membership"
            ) from exc

        t = cls(dev, iface=intf.bInterfaceNumber, ep_out=ep_out, ep_in=ep_in,
                on_wire=on_wire)
        t._claimed = True
        return t

    # -- io ----------------------------------------------------------------

    def write(self, data: bytes, timeout_ms: int = 1000) -> int:
        """Write raw bytes to the bulk OUT endpoint; returns bytes written."""
        self._emit("TX", data)
        try:
            return self.dev.write(self.ep_out, data, timeout_ms)
        except Exception as exc:
            raise TransportError(f"bulk OUT 0x{self.ep_out:02x}: {exc}") from exc

    def read(self, timeout_ms: int = 100) -> bytes:
        """One bounded read from the bulk IN endpoint (<= READ_SIZE bytes).

        A timeout returns b"" — never raises for an empty endpoint, never
        loops.
        """
        try:
            data = bytes(self.dev.read(self.ep_in, READ_SIZE, timeout_ms))
        except Exception as exc:
            # libusb-1.0 signals a timeout as errno ETIMEDOUT ("timed out");
            # libusb0-dll as errno None with "timeout error"; any other error
            # (disconnect, stall, no device) is fatal.
            msg = str(exc).lower()
            if (getattr(exc, "errno", None) == 110
                    or "timed out" in msg or "timeout" in msg):
                return b""
            raise TransportError(f"bulk IN 0x{self.ep_in:02x}: {exc}") from exc
        if data:
            self._emit("RX", data)
        return data

    def close(self) -> None:
        if self._claimed:
            try:
                import usb.util

                usb.util.dispose_resources(self.dev)
            except Exception:
                pass
            self._claimed = False

    def __enter__(self) -> "UsbTransport":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def describe(transport: UsbTransport) -> str:
    """One-line device description for logs."""
    d = transport.dev
    try:
        product = f" {d.product}"
    except Exception:
        product = ""
    return f"{d.idVendor:04x}:{d.idProduct:04x} bus {d.bus} addr {d.address}{product}"


def _pyusb_hint() -> str:  # pragma: no cover - cosmetic helper
    return sys.executable
