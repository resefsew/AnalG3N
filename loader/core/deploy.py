"""Pure-Python port of odji_analog_start.sh (N3 branch): FLASH TO RAM + ROLLBACK.

No Git Bash. Every step runs through the bundled adb.exe. All targets are under
/data/local/tmp (RAM-backed, wiped on reboot) - zero /vendor or /system writes.
Payload files come from assets/payload (swappable; see manifest.json).
"""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

from . import paths
from .adb import Adb, AdbError

ODJI = "/data/local/tmp/odji"


class FlashError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Pre-flight checks
# ---------------------------------------------------------------------------
def preflight(adb: Adb, manifest: dict, reference: dict):
    """Return (hard_fail: list[str], soft_warn: list[str], info: dict).

    hard_fail non-empty -> do NOT flash. Messages are plain-language.
    """
    hard: list[str] = []
    soft: list[str] = []
    info: dict = {}

    serial = adb.first_online()
    if not serial:
        hard.append("No goggles over ADB. Connect them and press ACTIVATE ADB first.")
        return hard, soft, info
    info["serial"] = serial

    if not adb.is_rooted():
        hard.append("ADB is not root on the goggles. Reboot the goggles and re-activate ADB.")

    want_dev = manifest.get("target_device", "e3t_zv300")
    want_ver = manifest.get("required_external_version", "01.00.09.00")
    ver_label = manifest.get("required_firmware_label", "0900")
    dev_label = manifest.get("target_device_label", "DJI Goggles N3")

    props = adb.getprops([
        "ro.product.device", "dji.prop.external_version",
        "ro.dji.build.version", "ro.build.version.incremental", "ro.boot.hw_version",
    ])
    info["props"] = props

    got_dev = props.get("ro.product.device", "")
    got_ver = props.get("dji.prop.external_version", "")

    if got_dev != want_dev:
        hard.append(f"Wrong goggles model: detected '{got_dev or 'unknown'}', "
                    f"need '{want_dev}' ({dev_label}).")
    if got_ver != want_ver:
        hard.append(f"Wrong firmware: detected '{got_ver or 'unknown'}', "
                    f"need '{want_ver}' (version {ver_label}).")

    # Soft reference checks (warn only).
    for key, exp in (reference.get("soft") or {}).items():
        got = props.get(key, "")
        if got and got != exp:
            soft.append(f"{key} = '{got}' (reference goggles had '{exp}').")

    # Free space.
    min_kb = int(manifest.get("min_free_kb", 20480))
    free = adb.free_kb("/data/local/tmp")
    info["free_kb"] = free
    if free is not None and free < min_kb:
        hard.append(f"Not enough free space in /data/local/tmp: "
                    f"{free // 1024} MB free, need ~{min_kb // 1024} MB.")

    return hard, soft, info


# ---------------------------------------------------------------------------
# Payload verification
# ---------------------------------------------------------------------------
def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_payload(log) -> None:
    """Host-side SHA256 check of the N3 package (mirrors `sha256sum -c SHA256SUMS`)."""
    n3 = paths.payload_dir() / "n3"
    sums = n3 / "SHA256SUMS"
    if not sums.exists():
        raise FlashError("Payload is incomplete: n3/SHA256SUMS missing from assets.")
    for line in sums.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        want, _, name = line.partition(" ")
        name = name.strip().lstrip("*").strip()
        f = n3 / name
        if not f.exists():
            raise FlashError(f"Payload file missing: {name}")
        got = _sha256_file(f)
        if got.lower() != want.lower():
            raise FlashError(f"Payload checksum mismatch for {name} - corrupted download?")
        log(f"  verified {name}")
    log("Payload integrity OK.")


# ---------------------------------------------------------------------------
# FLASH
# ---------------------------------------------------------------------------
_MODS = [
    "mod_display_hook.so", "mod_input_guard.so", "mod_switch_aircraft.so",
    "mod_analog_menu.so", "mod_sdr_view.so", "mod_sounds.so",
    "mod_background.so", "mod_cal_hide.so",
]


def flash(adb: Adb, manifest: dict, reference: dict, log, progress) -> None:
    """Deploy the volatile AnalG3N stack to RAM and start the daemon + UI.
    Raises FlashError on any hard failure."""
    pl = paths.payload_dir()
    n3, common, mods = pl / "n3", pl / "common", pl / "mods"

    progress(0.02)
    log("[1/6] Pre-flight checks...")
    hard, soft, info = preflight(adb, manifest, reference)
    for w in soft:
        log(f"  note: {w}")
    if hard:
        raise FlashError("Cannot flash:\n  - " + "\n  - ".join(hard))
    log(f"  model {info['props'].get('ro.product.device')} / "
        f"fw {info['props'].get('dji.prop.external_version')} / root OK"
        + (f" / {info['free_kb']//1024} MB free" if info.get('free_kb') else ""))

    progress(0.12)
    log("[2/6] Verifying payload integrity...")
    verify_payload(log)

    progress(0.22)
    log("[3/6] Preparing folders on the goggles...")
    adb.shell(f"mkdir -p {ODJI}/mods {ODJI}/themes {ODJI}/bg")

    # ---- push core engine ----
    log("[4/6] Uploading analog engine + RF switcher...")
    pushes = [
        (common / "s2_usb3_ctl",      "/data/local/tmp/s2_usb3_ctl"),
        (n3 / "s2_sdr_daemon",        "/data/local/tmp/s2_sdr_daemon"),
        (common / "die_probe",        "/data/local/tmp/die_probe"),
        (n3 / "s2_rf_switch.sh",      f"{ODJI}/s2_rf_switch.sh"),
        (common / "s2_ap_hook_g3.bin", f"{ODJI}/s2_ap_hook_g3.bin"),
        (n3 / "s2_ap_hook.bin",       f"{ODJI}/s2_ap_hook.bin"),
    ]
    for i, (local, remote) in enumerate(pushes):
        if not local.exists():
            raise FlashError(f"Payload file missing: {local.name}")
        adb.push(local, remote)
        log(f"  -> {local.name}")
        progress(0.22 + 0.18 * (i + 1) / len(pushes))

    # N3 integrity re-check on device (daemon + rf + hook).
    checks = {
        "/data/local/tmp/s2_sdr_daemon": n3 / "s2_sdr_daemon",
        f"{ODJI}/s2_rf_switch.sh":       n3 / "s2_rf_switch.sh",
        f"{ODJI}/s2_ap_hook.bin":        n3 / "s2_ap_hook.bin",
    }
    for remote, local in checks.items():
        got = adb.sha256(remote)
        if got and got.lower() != _sha256_file(local).lower():
            raise FlashError(f"Upload mismatch on device: {local.name} (bad transfer).")
    adb.shell("chmod +x /data/local/tmp/s2_usb3_ctl /data/local/tmp/s2_sdr_daemon "
              f"/data/local/tmp/die_probe {ODJI}/s2_rf_switch.sh")

    # ---- push UI mods ----
    progress(0.42)
    log("[5/6] Uploading UI mods, themes and wallpapers...")
    loader = mods / "libodji_loader.so"
    if not loader.exists():
        raise FlashError("libodji_loader.so missing from payload.")
    adb.push(loader, f"{ODJI}/libodji_loader.so")
    for i, mod in enumerate(_MODS):
        src = mods / mod
        if not src.exists():
            raise FlashError(f"Required mod missing from payload: {mod}")
        adb.push(src, f"{ODJI}/mods/{mod}")
        progress(0.46 + 0.18 * (i + 1) / len(_MODS))
    log(f"  -> loader + {len(_MODS)} core mods")

    # N3-only menu inject.
    mi = mods / "mod_menu_inject.so"
    if mi.exists():
        adb.push(mi, f"{ODJI}/mods/mod_menu_inject.so")
        adb.shell(f"touch {ODJI}/menu-inject-on")
        log("  -> mod_menu_inject.so (N3 native menu)")
    else:
        adb.shell(f"rm -f {ODJI}/mods/mod_menu_inject.so {ODJI}/menu-inject-on")

    # themes + wallpapers
    themes = pl / "themes"
    if themes.is_dir():
        for t in sorted(themes.iterdir()):
            if t.is_dir():
                adb.push(t, f"{ODJI}/themes/")
    wp = pl / "wallpapers"
    if wp.is_dir():
        for w in sorted(wp.glob("*.jpg")):
            adb.push(w, f"{ODJI}/bg/")
    log("  -> themes + wallpapers")

    # ---- start daemon ----
    progress(0.72)
    log("[6/6] Starting the analog daemon and overlay UI...")
    start_daemon = (
        "pkill -x s2_sdr_daemon 2>/dev/null || killall s2_sdr_daemon 2>/dev/null || true\n"
        f"rm -f {ODJI}/DISABLED {ODJI}/rf-popup.txt {ODJI}/sdr-shm.bin {ODJI}/sdr-canvas.bin {ODJI}/analog-on\n"
        "sleep 0.2\n"
        f"nohup /data/local/tmp/s2_sdr_daemon --daemon >{ODJI}/sdr-daemon.log 2>&1 </dev/null &\n"
        "sleep 0.8\n"
        f"cat {ODJI}/sdr-daemon.log"
    )
    adb.shell(start_daemon, timeout=30)
    log("  analog daemon started.")

    progress(0.84)
    start_ui = (
        "setprop dji.glasses_service 0\n"
        "sleep 0.6\n"
        "pkill -x dji_glasses 2>/dev/null || true\n"
        "sleep 0.4\n"
        f"rm -f {ODJI}/loader.log {ODJI}/ui.log\n"
        f"LD_PRELOAD={ODJI}/mods/mod_display_hook.so:{ODJI}/mods/mod_input_guard.so:"
        f"{ODJI}/mods/mod_sounds.so:{ODJI}/mods/mod_background.so:{ODJI}/libodji_loader.so "
        f"ODJI_MODS_DIR={ODJI}/mods ODJI_STATE_DIR={ODJI} "
        "nohup /system/bin/dji_glasses -g -f "
        f">{ODJI}/ui.log 2>&1 </dev/null &\n"
        "sleep 2\n"
        "ps -A | grep '[d]ji_glasses' || true"
    )
    adb.shell(start_ui, timeout=30)

    # Verify UI + mods actually loaded (the classic black-screen guard).
    glasses = adb.shell("ps -A 2>/dev/null | grep '[d]ji_glasses' || true")
    mods_ok = adb.shell(f"grep -c 'mod loaded:' {ODJI}/loader.log 2>/dev/null || echo 0").strip()
    try:
        n_mods = int(mods_ok.split()[-1])
    except (ValueError, IndexError):
        n_mods = 0
    progress(0.97)
    if glasses and n_mods > 0:
        log(f"  OK: dji_glasses running, {n_mods} UI mod(s) loaded.")
    elif glasses:
        log("  WARNING: dji_glasses is running but 0 UI mods loaded - overlay may be black.")
        log(f"           Check {ODJI}/ui.log on the goggles.")
    else:
        raise FlashError("dji_glasses did not stay running - overlay failed to start. "
                         f"Check {ODJI}/ui.log on the goggles.")

    progress(1.0)
    log("")
    log("The AnalG3N mod now starts on the goggles with its own on-screen menu.")
    log("Open that menu: press and HOLD the control nub UP (push it away from you).")
    log("In the menu, select START ANALOG FPV.")
    log("The analog picture appears a few seconds after that (give it a moment).")
    log("Finished.")


# ---------------------------------------------------------------------------
# ROLLBACK
# ---------------------------------------------------------------------------
def rollback(adb: Adb, log, progress) -> None:
    """Port of odji_analog_start.sh --stop: stop daemon, reset RF, restore stock UI."""
    if not adb.first_online():
        raise FlashError("No goggles over ADB - nothing to roll back.")

    progress(0.05)
    log("[1/3] Stopping the analog receiver...")
    stop_rx = (
        "command -v pidof >/dev/null || exit 1\n"
        "pkill -x s2_sdr_daemon 2>/dev/null || killall s2_sdr_daemon 2>/dev/null || true\n"
        "sleep 1\n"
        "if pidof s2_sdr_daemon >/dev/null 2>&1; then exit 1; fi\n"
        f"rm -f {ODJI}/analog-on {ODJI}/sdr-canvas.bin {ODJI}/sdr-shm.bin {ODJI}/rf-popup.txt\n"
        "echo RX_STOPPED"
    )
    out = adb.shell(stop_rx, timeout=20)
    rx_ok = "RX_STOPPED" in out
    if not rx_ok:
        log("  WARNING: receiver did not confirm stop; will still restore the UI.")

    progress(0.35)
    log("[2/3] Resetting the radio back to stock...")
    if rx_ok:
        rf = adb.shell(f"test -x {ODJI}/s2_rf_switch.sh && "
                       f"/system/bin/sh {ODJI}/s2_rf_switch.sh revert", timeout=25)
        if "RF_RESET_CHECKED usb=" in rf:
            log("  radio reset confirmed.")
        else:
            log("  WARNING: radio reset not confirmed by the device script.")
    else:
        log("  skipped (receiver stop unconfirmed).")

    progress(0.6)
    log("[3/3] Restoring the stock DJI interface...")
    restore_ui = (
        "ui_rc=0\n"
        'trap "setprop dji.glasses_service 1; exit 1" HUP INT TERM\n'
        "if setprop dji.glasses_service 0; then\n"
        "  pkill -x dji_glasses 2>/dev/null || true\n"
        "  i=0\n"
        "  while [ \"$i\" -lt 5 ] && pidof dji_glasses >/dev/null; do sleep 1; i=$((i+1)); done\n"
        "  if pidof dji_glasses >/dev/null; then pkill -9 -x dji_glasses 2>/dev/null || true; sleep 1; fi\n"
        "  if pidof dji_glasses >/dev/null; then ui_rc=1; fi\n"
        "else\n"
        "  ui_rc=1\n"
        "fi\n"
        "setprop dji.glasses_service 1 || exit 1\n"
        "trap - HUP INT TERM\n"
        "i=0; up=0\n"
        "while [ \"$i\" -lt 12 ]; do\n"
        "  sleep 1\n"
        "  if [ \"$(getprop init.svc.dji_glasses)\" = running ]; then up=$((up+1)); else up=0; fi\n"
        "  if [ \"$up\" -ge 3 ]; then echo UI_UP; exit \"$ui_rc\"; fi\n"
        "  i=$((i+1))\n"
        "done\n"
        "echo UI_TIMEOUT; exit 1"
    )
    out = adb.shell(restore_ui, timeout=40)
    progress(0.95)
    if "UI_UP" in out:
        log("  stock DJI interface is back up.")
    else:
        log("  WARNING: stock UI did not confirm start - check the goggles.")

    progress(1.0)
    log("")
    log("Reverted. You can reboot the goggles now; ADB will drop and everything")
    log("returns to stock. Finished.")
