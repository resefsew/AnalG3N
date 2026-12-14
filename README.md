<div align="center">

# AnalG3N — N3 port

**One of the first analog-FPV mods for the DJI Goggles N3 — and yes, it was vibe-coded.**

Native 5.8 GHz analog (CVBS) video on the DJI Goggles N3, loaded **into RAM only**,
so a reboot always brings back 100 % stock firmware.

![License](https://img.shields.io/badge/License-GPL--3.0--or--later-D97706?style=flat-square&labelColor=1B2430)
![Device](https://img.shields.io/badge/DJI_Goggles_N3-e3t__zv300-00D1C1?style=flat-square&labelColor=1B2430)
![Firmware](https://img.shields.io/badge/firmware-0900_required-2FD3C8?style=flat-square&labelColor=1B2430)
![Mode](https://img.shields.io/badge/mode-RAM--only_volatile-9AA7B4?style=flat-square&labelColor=1B2430)
![Status](https://img.shields.io/badge/status-experimental-FF6B6B?style=flat-square&labelColor=1B2430)

</div>

> This is an experimental fork that ports **[AnalG3N](https://codeberg.org/yi5/AnalG3N)**
> to the **DJI Goggles N3**. It was built on pure enthusiasm (and impatience), by one
> person, at their own expense. The author does not believe something like this should
> be paid — or at least not expensive — especially when it is vibe-coded and lives in a
> community like this one. **Results are not guaranteed.** Use it only on your own
> hardware and read the disclaimers below.

---

## ⚠️ Read this first

- **RAM-only.** The mod is loaded into volatile memory (`/data/local/tmp/odji/`).
  Nothing is written to `/system` or `/vendor`. **A reboot fully restores stock
  firmware.** Flashing to internal memory has **not** been attempted — on purpose,
  to rule out bricking.
- **Stop with the program, not with a reboot.** While the mod is running, stop it
  with **ROLLBACK** in the loader before you power-cycle the goggles. The effect of a
  direct reboot while running has not been fully validated yet.
- **O4 is unavailable while the mod runs.** Because everything lives in RAM, DJI's own
  O4 digital video cannot be used at the same time as the mod. Reboot (or ROLLBACK) to
  get O4 back.
- **Firmware `0900` is required** (`01.00.0900`). The loader checks this and refuses to
  run on anything else.
- **RX-only.** As in upstream AnalG3N, the transmit register space (`TXDFE`) is
  hard-blocked — the goggles only receive.

---

## ⚠️ Disclaimer — use at your own risk

**You use this software entirely at your own risk.** This is experimental, vibe-coded,
unofficial software that modifies the firmware behaviour of your DJI Goggles N3. It
comes with **absolutely no warranty of any kind** (see `LICENSE`).

- **The author is NOT responsible for any damage, bricked, or non-functional devices,**
  lost data, voided warranties, or any other consequence of using this software,
  the loader, or anything in this repository.
- Results are **not guaranteed.** The mod has so far only ever been loaded into
  **volatile RAM**; flashing to internal memory has **not** been attempted, precisely to
  avoid bricking — but no one can promise your hardware will behave like the author's.
- Only run this on **hardware you own** and are willing to lose.
- If you are not comfortable with the above, **do not use this software.** By using it
  you accept full responsibility for anything that happens to your device.

---

## Status on the N3

The N3 port is a work in progress. Not every upstream feature can be restored yet,
because the firmware is loaded into RAM and different AI models worked on different
parts of it. This is **not** the full list.

| Area | State on N3 |
|---|---|
| Boot the modded firmware into RAM | ✅ works |
| ADB activation (one click; auto-installs the USB driver if missing) | ✅ works |
| Flash to RAM + one-click rollback | ✅ works |
| Analog video, B/W | ✅ solid (~50 FPS on the test signal) |
| Analog video, colour | ✅ works (use **FINE TUNE −1** if a channel tears) |
| Receiver sensitivity (**RX gain**) adjustment | ✅ works (did not work before) |
| Dual-antenna reception (ANT3) | ✅ works |
| **MRC** diversity mode | ⚠️ works, but currently lags |
| Battery charge value | ✅ restored |
| Experimental **L1C2** patch (N3-specific) | ✅ applied |
| Analog **DVR** (video recording) | ❔ not done / not verified yet — hard to approach with the RAM-loading method |
| 1080p USB-C screen mirror / OBS bridge | ❔ upstream feature, not verified on N3 yet |
| Flash to **internal memory** | ⛔ not attempted (bricking risk) |

---

## What was fixed for the N3

Porting to the N3 meant getting things working again that did not run on this model.
This is described as *what was restored*, not as the code that did it:

- **The modded firmware runs on the N3 at all.** The starting point was firmware that
  would not boot/compose correctly on this model; it now boots (into RAM) and drives
  the display.
- **Analog video works.** Live 5.8 GHz CVBS analog instead of a black or broken screen.
- **Colour was restored** and no longer tears across the picture on a stable signal.
- **Frame rate was raised** to a usable level (around 50 FPS in B/W, ~45–49 in colour
  on the test signal), instead of the earlier stuttering 10–25 FPS.
- **Dual-antenna reception (ANT3)** brings the picture in on the N3. The **MRC**
  diversity mode also works, but currently lags.
- **Receiver sensitivity (`RX gain`) adjustment was added** — it did not work before,
  and now lets you tune how sensitive the receiver is to the incoming signal.
- **A custom experimental patch, `L1C2`,** developed together with AI specifically for
  the DJI Goggles N3.
- **The battery charge value** is read and shown correctly again.
- **Per-channel fine tuning (`FINE TUNE`)** was added, to line the receiver up with a
  transmitter whose frequency has drifted.
- **One-click ADB activation + flash-to-RAM + rollback** from the included loader.

This is **not the full list** — different AI models worked on different parts of the
firmware. And because everything is loaded into RAM, **not every stock function can be
restored yet**; that is also why O4 cannot be used while the mod is running.

---

## The AnalG3N Loader (included)

A small Windows program that does the whole thing in a few clicks — **no Python and no
Git Bash required** (everything is bundled). It lives in [`loader/`](loader/); a
prebuilt executable is in [`loader/release/AnalG3N-Loader/`](loader/release/AnalG3N-Loader/).

![AnalG3N Loader](docs/media/loader-ui.png)

It can:

- **ACTIVATE ADB** — enable root ADB on the goggles in one click, using the proven
  OpenDJI DUML method (bundled).
- **INSTALL USB DRIVER** — on a clean PC the goggles' DUML interface (MI_04) has no
  libusb driver bound, so the loader cannot open it. The loader detects the goggles
  anyway and, in one click (admin / UAC), installs the `libusb-win32` driver on MI_04
  via the bundled, unmodified Zadig. This step appears only when it is actually needed.
- **FLASH TO RAM** — upload and start the AnalG3N analog stack in volatile memory.
- **ROLLBACK** — stop analog, reset the radio and return to the stock UI.

It constantly shows device status (no device / connected / driver needed / ADB), checks that the model
is an N3 (`e3t_zv300`) and that firmware is `0900`, verifies the payload, and writes a
plain-language log of everything it does.

**After FLASH TO RAM** the AnalG3N mod starts on the goggles with its own on-screen
menu. Open that menu by pressing and **holding the control nub up** (push it away from
you), then select **START ANALOG FPV**. The analog picture appears a few seconds later.

---

## Demo

Analog running live on the DJI Goggles N3:

https://github.com/resefsew/AnalG3N/raw/main/docs/media/demo.mp4

(If the player does not load, [download the clip](docs/media/demo.mp4).)

---

## Future

The project is meant to keep going if there is any support or motivation — other N3
projects are being built in parallel, and new features can follow. Some stock functions
still need to be brought back, and flashing to internal memory is the obvious next
frontier once it can be done safely.

---

## Credits

Huge thanks to the people whose work and information made this possible:

| | |
|---|---|
| **N3 port author** | [resefsew.ee](https://resefsew.ee/) |
| **ADB + root access** | [LAP87 / OpenDJI](https://github.com/LAP87/OpenDJI) |
| **First to run analog on the goggles** | [yi5 / AnalG3N](https://codeberg.org/yi5/AnalG3N) |
| **Restored colour & raised the frame rate** | [SkinyShark / djAI](https://github.com/SkinyShark/djAI) |

Thank you to everyone, for everything.

---

## Support the author

Everything here was done on pure enthusiasm and at the author's own expense. If you want
to support it:

**USDT (Solana / SOL):** `7De7X3YUpwG9JezBk3RyF5ipiPubvbmwjjjhxCM9yKjt`

---

## License & Attribution

AnalG3N (upstream mod version **v9.1**) is licensed under the **GNU General Public
License v3.0 or later** — see [`LICENSE`](LICENSE). This applies to the project as a
whole, this N3 port and the loader included.

AnalG3N is derived from **[LAP87 / OpenDJI](https://github.com/LAP87/OpenDJI)**. Code
taken from OpenDJI remains `Copyright (c) 2026 LAP87` and was received under the MIT
License; that notice is kept in [`LICENSE.MIT`](LICENSE.MIT), and the unmodified OpenDJI
code bundled with the loader (its DUML/ADB activation) keeps its MIT header in
[`loader/core/odji/`](loader/core/odji/).

Bundled third-party components in the loader: Android Platform-Tools `adb` (Apache-2.0),
`libusb0.dll` (LGPL/BSD), and JetBrains Mono (SIL Open Font License 1.1, see
`loader/assets/fonts/OFL.txt`).

---

<div align="center">
<sub>Experimental. Not affiliated with DJI. Use at your own risk, on your own hardware.</sub>
</div>
