# Contributing

This repository is the **N3 port of AnalG3N** — an experimental, vibe-coded fork for the
DJI Goggles N3. It is licensed under **GPL-3.0-or-later** and is owner-controlled. By
submitting a contribution you agree to license it under GPL-3.0-or-later. Small, focused
pull requests are welcome.

## What we accept

- Original code, original findings and original tooling.
- Material derived from **public** protocol documentation, public specifications, or
  interfaces you documented yourself by black-box observation of **your own** hardware.
- Bug reports and test cases that reproduce a problem, with the device and firmware named.

## What we do not accept

- Code, strings, assets or documentation taken from a closed-source or proprietary DJI
  product (firmware, apps, SDKs), whether decompiled, extracted, scraped or copied by hand.
- DJI vendor binaries, blobs or firmware images.

> **Note on the bundled binaries.** The Windows loader under `loader/` ships a few
> **freely redistributable, open-source** helper binaries as dependencies — `adb.exe`
> (Google platform-tools), `libusb0.dll` (libusb-win32) and `zadig.exe` (Zadig / libwdi,
> GPLv3, unmodified — see `loader/assets/driver/README-zadig.txt`). These are tools the
> loader runs; they are not DJI material. Contributions may rely on them but should not
> add new proprietary binaries.

## How to submit

1. Fork, branch from the current `main`, and keep the change scoped to one concern.
2. **There is no enforced CI or branch protection on this fork yet**, so please run the
   relevant checks locally before opening a pull request, for example:

   ```sh
   python3 -m unittest discover -s mods/tests -p 'test_odji_ctl.py'
   cd sdr && gcc -O2 -Wall analog_routes.c test_analog_routes.c -o /tmp/t && /tmp/t
   ```

   (A `test` workflow exists under `.github/workflows/`, inherited from upstream, but it
   is not currently a required, gating check here.)
3. Describe what you measured or changed, and on **which device and firmware build**.
   "It works for me" is not a test result — name the device, the build and what you ran.

## Scope and tone

Findings state what was observed, on which unit, with which method — and stay scoped to
that. Negative results are reported as "not observed on this build", not as general
claims. This is an early, **not-100%-guaranteed** port (RAM-only, no internal flash
attempted): be honest about what is and is not verified on the N3.
