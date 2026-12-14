# Security, Safety Rules & Recovery

This repository is the **N3 port of AnalG3N** — experimental, vibe-coded software that
runs on **personally owned** DJI Goggles N3 for interoperability, diagnostics and repair.
The N3 work is **RAM-only**: nothing is flashed to internal storage.

---

## 1. Safety rules

1. **Own hardware only.** Never run root, DUML, or flashing tools against equipment you
   do not own.
2. **Receive-only RF.** No transmit, jamming or spoofing. As in upstream AnalG3N the
   transmit register space (`TXDFE`) is hard-blocked and tuning is restricted to valid
   5 GHz receive bands — the goggles only receive.
3. **Nothing is written to internal storage on the N3.** The loader starts the analog
   stack in **volatile RAM** only. Flashing to internal memory has **not** been attempted
   on the N3 — on purpose, to avoid bricking. Do not write `/system` or `/vendor`.
4. **Stop with the program, not a reboot.** While the mod runs, stop it with **ROLLBACK**
   in the loader; the effect of a direct reboot while running is not fully validated yet.

---

## 2. Recovery on the N3

Because the N3 mod lives entirely in **volatile RAM**, recovery is simple:

- **A reboot (power-cycle) restores 100% stock firmware.** **ROLLBACK** in the loader
  does the same without a reboot.
- Firmware **`0900`** (`01.00.0900`) is required; the loader checks this and refuses to
  run on anything else.

> **Inherited upstream tooling — not verified on the N3.** This repository also carries
> the upstream **G3 / Sparrow2** recovery and root tooling (`tools/safe-restore/`,
> `tools/root/`, parts of `sdr/`), e.g. `safe_restore.py` and `rescue_die.py`. Those were
> written and tested for the **G3** platform and have **NOT been verified on the N3**.
> Do not rely on them for N3 recovery — on the N3, a reboot is the recovery path.

---

## 3. Repository privacy & hygiene

Before pushing changes or logs to a public fork, never commit:

- Device serial numbers, ADB IDs, personal MACs, private LAN IPs, or personal
  paths/usernames.
- Raw DJI flight logs (`flight_record/`, `*.DAT`, `DJIFlightRecord*`).
- Extracted DJI vendor binaries (`*.img`, `bootarea*`, firmware archives).

---

## Reporting

Open a GitHub issue on this repository. This is experimental software provided with **no
warranty**; see the Disclaimer in the README — you use it entirely at your own risk, and
the author is not responsible for any damage or bricked devices.
