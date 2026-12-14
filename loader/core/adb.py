"""Thin wrapper around the bundled adb.exe (pure Python, no Git Bash).

Every on-device action the loader performs goes through here. Commands run with
no console window so the GUI stays clean when frozen into an .exe.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import paths

# Hide child console windows on Windows.
_NOWIN = 0
if sys.platform == "win32":
    _NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


class AdbError(RuntimeError):
    def __init__(self, msg: str, code: int | None = None, output: str = ""):
        super().__init__(msg)
        self.code = code
        self.output = output


@dataclass
class DeviceState:
    usb_present: bool          # any DJI goggles USB (2ca3:0020) seen by adb/usb
    adb_online: bool           # adb reports a 'device' in state
    serial: str | None
    product: str | None        # ro.product.device
    ext_version: str | None    # dji.prop.external_version
    rooted: bool               # adb shell id -> uid 0


class Adb:
    def __init__(self, exe: Path | None = None):
        self.exe = str(exe or paths.adb_exe())

    # -- raw ---------------------------------------------------------------
    def _run(self, args: list[str], timeout: float = 25.0) -> subprocess.CompletedProcess:
        return subprocess.run(
            [self.exe, *args],
            capture_output=True, text=True, timeout=timeout,
            creationflags=_NOWIN,
        )

    def run(self, args: list[str], timeout: float = 25.0, check: bool = False) -> str:
        try:
            cp = self._run(args, timeout=timeout)
        except FileNotFoundError:
            raise AdbError("adb.exe is missing from the assets folder.")
        except subprocess.TimeoutExpired:
            raise AdbError(f"adb timed out: {' '.join(args)}")
        out = (cp.stdout or "") + (cp.stderr or "")
        if check and cp.returncode != 0:
            raise AdbError(f"adb failed ({cp.returncode}): {' '.join(args)}",
                           code=cp.returncode, output=out.strip())
        return out.strip()

    def shell(self, cmd: str, timeout: float = 25.0, check: bool = False) -> str:
        return self.run(["shell", cmd], timeout=timeout, check=check)

    def push(self, local: Path, remote: str, timeout: float = 60.0) -> None:
        out = self.run(["push", str(local), remote], timeout=timeout)
        low = out.lower()
        if "error" in low or "failed" in low or "cannot" in low:
            raise AdbError(f"push failed: {local.name} -> {remote}", output=out)

    # -- queries -----------------------------------------------------------
    def list_devices(self) -> list[tuple[str, str]]:
        out = self.run(["devices"])
        res = []
        for line in out.splitlines()[1:]:
            line = line.strip()
            if not line or line.startswith("*"):
                continue
            parts = line.split("\t")
            if len(parts) == 2:
                res.append((parts[0].strip(), parts[1].strip()))
        return res

    def first_online(self) -> str | None:
        for serial, state in self.list_devices():
            if state == "device":
                return serial
        return None

    def getprop(self, name: str) -> str:
        return self.shell(f"getprop {name}").strip()

    def getprops(self, names: list[str]) -> dict[str, str]:
        # One shell round-trip for all requested props.
        script = "; ".join(f'echo "{n}=$(getprop {n})"' for n in names)
        out = self.shell(script)
        res: dict[str, str] = {}
        for line in out.splitlines():
            if "=" in line:
                k, _, v = line.partition("=")
                res[k.strip()] = v.strip()
        return res

    def is_rooted(self) -> bool:
        return self.shell("id -u").strip() == "0"

    def free_kb(self, path: str = "/data/local/tmp") -> int | None:
        # df -k <path>; parse the 'Available' column from the data row.
        out = self.shell(f"df -k {path} 2>/dev/null")
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 4 and parts[0] != "Filesystem":
                for tok in parts[2:]:
                    if tok.isdigit():
                        # parts: Filesystem 1K-blocks Used Available ... -> Available is 4th
                        try:
                            return int(parts[3])
                        except (ValueError, IndexError):
                            return None
        return None

    def sha256(self, remote_path: str) -> str | None:
        out = self.shell(f"sha256sum {remote_path} 2>/dev/null")
        tok = out.split()
        return tok[0] if tok else None

    def state(self) -> DeviceState:
        """Snapshot used by the live status bar."""
        serial = self.first_online()
        devices = self.list_devices()
        usb_present = bool(devices)  # adb sees it in some state
        if not serial:
            return DeviceState(usb_present, False, None, None, None, False)
        props = self.getprops(["ro.product.device", "dji.prop.external_version"])
        rooted = self.is_rooted()
        return DeviceState(
            usb_present=True,
            adb_online=True,
            serial=serial,
            product=props.get("ro.product.device") or None,
            ext_version=props.get("dji.prop.external_version") or None,
            rooted=rooted,
        )
