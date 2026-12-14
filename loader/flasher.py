#!/usr/bin/env python3
"""AnalG3N Loader - GUI to activate ADB and flash the volatile AnalG3N analog
FPV stack into RAM on DJI Goggles N3 (firmware 0900), with one-click rollback.

Pure Python + Tkinter. Bundles adb.exe and the AnalG3N payload under ./assets,
so a built .exe needs neither Python nor Git Bash. The look mirrors the
on-goggles AnalG3N Cascade menu: flat dark panels, rounded rows, small pills.
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
import webbrowser
from tkinter import ttk

from core import paths, theme, fonts
from core.adb import Adb
from core import checks, deploy

try:
    from core import duml
    _HAVE_DUML = True
except Exception:
    _HAVE_DUML = False

try:
    from core import winusb
    _HAVE_WINUSB = True
except Exception:
    _HAVE_WINUSB = False

try:
    from PIL import Image, ImageDraw, ImageFont, ImageTk
    _HAVE_PIL = True
except Exception:
    _HAVE_PIL = False

APP_TITLE = "AnalG3N Loader for N3"
CRYPTO_SOL = "7De7X3YUpwG9JezBk3RyF5ipiPubvbmwjjjhxCM9yKjt"
STRIP = "#0A0C10"
CHIP = "#39414F"     # muted chip outline (status / version pills)
CONTOUR = "#1A212B"  # faint topographic line art in the ANALOG card
CHEVRON = "›"   # ›
DOT = "●"
BARS = "▃▅▇"


class LoaderApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.adb = Adb()
        self.manifest = paths.load_manifest()
        self.reference = paths.load_reference()
        self.q: queue.Queue = queue.Queue()
        self.busy = False
        self._last_status = None
        self._active = "flash"
        self._pill_cache = {}
        self._font_cache = {}
        self.FAM = fonts.load()

        root.title(f"{APP_TITLE} v{paths.LOADER_VERSION}")
        root.configure(bg=theme.BG)
        root.geometry("1120x700")
        root.minsize(940, 620)

        theme.apply_ttk(ttk.Style(root))

        self._build_strip()
        self._build_body()
        self._show("flash")

        self.root.after(80, self._drain_queue)
        self._start_status_poller()

    # ---------------------------------------------------------- drawing
    @staticmethod
    def _round_rect(c, x1, y1, x2, y2, r, **kw):
        r = min(r, (x2 - x1) / 2, (y2 - y1) / 2)
        pts = [
            x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
            x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
            x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
        ]
        return c.create_polygon(pts, smooth=True, **kw)

    @staticmethod
    def _hex(c):
        c = c.lstrip("#")
        return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))

    def _font(self, px, bold=True):
        key = (px, bold)
        if key in self._font_cache:
            return self._font_cache[key]
        f = None
        candidates = [fonts.ttf_path(bold), fonts.ttf_path(not bold),
                      "consolab.ttf", "C:/Windows/Fonts/consolab.ttf", "cour.ttf"]
        for name in candidates:
            if not name:
                continue
            try:
                f = ImageFont.truetype(name, px)
                break
            except Exception:
                continue
        if f is None:
            f = ImageFont.load_default()
        self._font_cache[key] = f
        return f

    def _pill_image(self, text, color, outline=None, dot=None):
        """Rounded chip: box drawn at 4x then downscaled (smooth curves), text
        drawn at native size (crisp). ``outline`` colours the border apart from
        the text; ``dot`` draws a small status dot at the left inside the pill."""
        outline = outline or color
        key = (text, color, outline, dot)
        if key in self._pill_cache:
            return self._pill_cache[key]
        s = 4
        padx, h = 9, 21
        fnt = self._font(11)
        probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
        tw = int(round(probe.textlength(text, font=fnt)))
        dot_w = 15 if dot else 0
        w = tw + padx * 2 + dot_w
        tc = self._hex(color)
        oc = self._hex(outline)
        shape = Image.new("RGBA", (w * s, h * s), (0, 0, 0, 0))
        ds = ImageDraw.Draw(shape)
        ds.rounded_rectangle([s, s, w * s - s - 1, h * s - s - 1], radius=6 * s,
                             outline=oc + (255,), width=round(1.2 * s))
        img = shape.resize((w, h), Image.LANCZOS)
        d = ImageDraw.Draw(img)
        if dot:
            dc = self._hex(dot)
            rd = 3.0
            cx = padx + rd - 1
            cy = h / 2.0
            d.ellipse([cx - rd, cy - rd, cx + rd, cy + rd], fill=dc + (255,))
        tx0 = padx + dot_w
        bb = d.textbbox((0, 0), text, font=fnt)
        d.text((tx0 - bb[0], (h - (bb[3] - bb[1])) / 2 - bb[1]),
               text, font=fnt, fill=tc + (255,))
        ph = ImageTk.PhotoImage(img)
        self._pill_cache[key] = ph
        return ph

    def _pill(self, parent, text, color, outline=None, dot=None, bg=None):
        bg = bg if bg is not None else theme.BG
        if _HAVE_PIL:
            ph = self._pill_image(text, color, outline, dot)
            return tk.Label(parent, image=ph, bg=bg, bd=0, highlightthickness=0)
        return tk.Label(parent, text=text, bg=bg, fg=color,
                        font=(self.FAM, 8, "bold"))

    def _pill_on(self, c, x_right, cy, text, color, outline=None):
        if _HAVE_PIL:
            ph = self._pill_image(text, color, outline)
            c.create_image(x_right, cy, image=ph, anchor="e")
            return x_right - ph.width()
        w = 16 + len(text) * 7
        self._round_rect(c, x_right - w, cy - 9, x_right, cy + 9, 7,
                         fill="", outline=color, width=1)
        c.create_text(x_right - w / 2, cy + 1, text=text, fill=color,
                      font=(self.FAM, 8, "bold"))
        return x_right - w

    def _hair(self, parent):
        return tk.Frame(parent, bg=theme.LINE, height=1)

    def _menu_row(self, parent, label, cmd, secondary="", pill=None,
                  pill_color=theme.ACCENT, chevron=True):
        H = 82 if secondary else 60
        c = tk.Canvas(parent, height=H, bg=theme.BG, highlightthickness=0, bd=0, cursor="hand2")
        c.pack(fill="x", padx=18, pady=7)
        state = {"hover": False}

        def draw(_=None):
            c.delete("all")
            w = c.winfo_width() or 560
            hover = state["hover"] and not self.busy
            fill = theme.PANEL_HI if hover else theme.PANEL
            border = theme.BORDER if hover else theme.LINE
            self._round_rect(c, 2, 2, w - 2, H - 2, 16, fill=fill,
                             outline=border, width=1)
            if secondary:
                c.create_text(24, 31, text=label, fill=theme.TEXT,
                              font=(self.FAM, 14, "bold"), anchor="w")
                c.create_text(24, 54, text=secondary, fill=theme.QUIET,
                              font=(self.FAM, 9), anchor="w")
            else:
                c.create_text(24, H / 2 + 1, text=label, fill=theme.TEXT,
                              font=(self.FAM, 14, "bold"), anchor="w")
            rx = w - 22
            if chevron:
                c.create_text(rx, H / 2, text=CHEVRON, fill=theme.QUIET,
                              font=(self.FAM, 17), anchor="e")
                rx -= 26
            if pill:
                self._pill_on(c, rx, H / 2, pill, pill_color)

        c.bind("<Configure>", draw)
        c.bind("<Enter>", lambda e: (state.update(hover=True), draw()))
        c.bind("<Leave>", lambda e: (state.update(hover=False), draw()))
        c.bind("<Button-1>", lambda e: None if self.busy else cmd())
        return c

    # ---------------------------------------------------------- header card
    def _header_image(self, w, h):
        key = ("hdr", w, h)
        if key in self._pill_cache:
            return self._pill_cache[key]
        s = 2
        W, Hh = w * s, h * s
        r = 16 * s
        img = Image.new("RGBA", (W, Hh), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([s, s, W - s, Hh - s], radius=r,
                            fill=self._hex(theme.PANEL) + (255,))
        # faint concentric topographic contour, top-right
        cx, cy = int(W * 0.80), int(Hh * 0.46)
        cc = self._hex(CONTOUR)
        for i in range(7):
            rr = (i + 1) * 15 * s
            d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr],
                      outline=cc + (255,), width=max(1, s))
        # clip everything to the rounded card
        mask = Image.new("L", (W, Hh), 0)
        ImageDraw.Draw(mask).rounded_rectangle([s, s, W - s, Hh - s], radius=r, fill=255)
        img.putalpha(mask)
        ImageDraw.Draw(img).rounded_rectangle(
            [s, s, W - s, Hh - s], radius=r,
            outline=self._hex(theme.LINE) + (255,), width=max(1, round(1.2 * s)))
        ph = ImageTk.PhotoImage(img.resize((w, h), Image.LANCZOS))
        self._pill_cache[key] = ph
        return ph

    def _header_card(self, parent, title, sub):
        H = 88
        c = tk.Canvas(parent, height=H, bg=theme.BG, highlightthickness=0, bd=0)
        c.pack(fill="x", padx=18, pady=(14, 7))

        def draw(_=None):
            c.delete("all")
            w = c.winfo_width() or 560
            if _HAVE_PIL:
                ph = self._header_image(w, H)
                c.create_image(0, 0, image=ph, anchor="nw")
            else:
                self._round_rect(c, 2, 2, w - 2, H - 2, 16, fill=theme.PANEL,
                                 outline=theme.LINE, width=1)
            c.create_text(24, 34, text=title, fill=theme.TEXT,
                          font=(self.FAM, 19, "bold"), anchor="w")
            c.create_text(24, 60, text=sub, fill=theme.QUIET,
                          font=(self.FAM, 10), anchor="w")

        c.bind("<Configure>", draw)
        return c

    # ---------------------------------------------------------- top strip
    def _build_strip(self):
        bar = tk.Frame(self.root, bg=STRIP, height=46)
        bar.pack(side="top", fill="x")
        bar.pack_propagate(False)
        self.strip_left = tk.Frame(bar, bg=STRIP)
        self.strip_left.pack(side="left", padx=10)
        right = tk.Frame(bar, bg=STRIP)
        right.pack(side="right", padx=10)
        mod = self.manifest.get("analg3n_version", "?")
        n3 = self.manifest.get("n3_port_version", "?")
        for txt in (f"LDR v{paths.LOADER_VERSION}", f"MOD v{mod}", f"N3 v{n3}"):
            self._pill(right, txt, theme.QUIET, outline=CHIP, bg=STRIP).pack(
                side="left", padx=3)
        self._set_status_chips([("CHECKING", theme.TEXT, CHIP, theme.QUIET)])

    def _set_status_chips(self, chips):
        """chips: list of (text, text_color, outline_color, dot_color|None)."""
        for w in self.strip_left.winfo_children():
            w.destroy()
        for text, tcolor, ocolor, dot in chips:
            self._pill(self.strip_left, text, tcolor, outline=ocolor, dot=dot,
                       bg=STRIP).pack(side="left", padx=3)

    def _draw_dev_box(self):
        c = self.rail_dev
        c.delete("all")
        w = c.winfo_width() or 180
        self._round_rect(c, 2, 2, w - 2, 38, 13, fill=theme.PANEL,
                         outline=theme.LINE, width=1)
        c.create_text(w / 2, 21, text=self._dev_text, fill=self._dev_color,
                      font=(self.FAM, 11, "bold"))

    # ---------------------------------------------------------- body
    def _build_body(self):
        body = tk.Frame(self.root, bg=theme.BG)
        body.pack(side="top", fill="both", expand=True)

        # Rail -------------------------------------------------------------
        rail = tk.Frame(body, bg=theme.BG, width=216)
        rail.pack(side="left", fill="y")
        rail.pack_propagate(False)
        tk.Frame(rail, bg=theme.LINE, width=1).pack(side="right", fill="y")

        head = tk.Frame(rail, bg=theme.BG)
        head.pack(fill="x", padx=16, pady=(16, 6))
        tk.Label(head, text="AnalG3N", bg=theme.BG, fg=theme.ACCENT,
                 font=(self.FAM, 17, "bold")).pack(side="left")
        self._pill(head, f"v{paths.LOADER_VERSION}", theme.BORDER).pack(side="left", padx=8, pady=4)
        tk.Label(rail, text="LOADER FOR N3", bg=theme.BG, fg=theme.QUIET,
                 font=(self.FAM, 9)).pack(anchor="w", padx=16)

        self.rail_items = {}
        rwrap = tk.Frame(rail, bg=theme.BG)
        rwrap.pack(fill="x", pady=(10, 0))
        for key, label, sub in (
            ("flash", "FLASH", "activate · flash · revert"),
            ("packages", "PACKAGES", "dependencies"),
            ("credits", "CREDITS", "about & support"),
        ):
            self._rail_item(rwrap, key, label, sub)

        foot = tk.Frame(rail, bg=theme.BG)
        foot.pack(side="bottom", fill="x", padx=14, pady=14)

        # device box (updated by _apply_status)
        self._dev_text = "no device"
        self._dev_color = theme.QUIET
        self.rail_dev = tk.Canvas(foot, height=40, bg=theme.BG,
                                  highlightthickness=0, bd=0)
        self.rail_dev.pack(fill="x")
        self.rail_dev.bind("<Configure>", lambda e: self._draw_dev_box())

        # reboot = stock box
        rb = tk.Canvas(foot, height=50, bg=theme.BG, highlightthickness=0, bd=0)
        rb.pack(fill="x", pady=(10, 0))

        def draw_rb(_=None):
            rb.delete("all")
            w = rb.winfo_width() or 180
            self._round_rect(rb, 2, 2, w - 2, 48, 13, fill=theme.PANEL,
                             outline=theme.LINE, width=1)
            rb.create_text(16, 18, text="reboot = stock", fill=theme.QUIET,
                           font=(self.FAM, 9), anchor="w")
            rb.create_text(16, 34, text="not recommended", fill=theme.ERR,
                           font=(self.FAM, 9, "bold"), anchor="w")

        rb.bind("<Configure>", draw_rb)

        # Content ----------------------------------------------------------
        self.content = tk.Frame(body, bg=theme.BG)
        self.content.pack(side="left", fill="both", expand=True)
        self.panels = {}
        self._build_flash()
        self._build_packages()
        self._build_credits()

        # Progress + log (slim, flat) -------------------------------------
        bottom = tk.Frame(self.root, bg=theme.BG)
        bottom.pack(side="bottom", fill="both")
        self._hair(bottom).pack(fill="x")
        self.progress = ttk.Progressbar(bottom, style="AG3N.Horizontal.TProgressbar",
                                        maximum=1000, mode="determinate")
        self.progress.pack(fill="x", padx=0, pady=0)
        logbar = tk.Frame(bottom, bg=STRIP)
        logbar.pack(fill="x")
        tk.Label(logbar, text="LOG", bg=STRIP, fg=theme.QUIET,
                 font=(self.FAM, 8)).pack(side="left", padx=(16, 0), pady=(6, 0))
        cp = tk.Label(logbar, text="copy", bg=STRIP, fg=theme.DATA,
                      font=(self.FAM, 8), cursor="hand2")
        cp.pack(side="right", padx=(0, 16), pady=(6, 0))
        cp.bind("<Button-1>", lambda e: self._copy_log())
        self.log = tk.Text(bottom, height=8, bg=STRIP, fg=theme.DATA,
                           insertbackground=theme.TEXT, font=(self.FAM, 9),
                           relief="flat", wrap="word",
                           padx=16, pady=8, highlightthickness=0, bd=0)
        self.log.pack(fill="both", padx=0, pady=0)
        self._make_readonly(self.log)
        self.log.tag_configure("err", foreground=theme.ERR)
        self.log.tag_configure("ok", foreground=theme.OK)
        self.log.tag_configure("warn", foreground=theme.WARN)
        self.log.tag_configure("dim", foreground=theme.QUIET)
        self._log("ready — connect the goggles to begin", "dim")

    def _rail_item(self, parent, key, label, sub):
        H = 48
        c = tk.Canvas(parent, height=H, bg=theme.BG, highlightthickness=0, bd=0, cursor="hand2")
        c.pack(fill="x", padx=8, pady=2)
        c._meta = (label, sub)
        self.rail_items[key] = c
        c.bind("<Configure>", lambda e, k=key: self._draw_rail(k))
        c.bind("<Button-1>", lambda e, k=key: self._show(k))

    def _draw_rail(self, key):
        c = self.rail_items[key]
        label, sub = c._meta
        c.delete("all")
        w = c.winfo_width() or 180
        H = 48
        on = (key == self._active)
        if on:
            self._round_rect(c, 3, 3, w - 3, H - 3, 13, fill=theme.PANEL, outline="")
            self._round_rect(c, 3, 10, 8, H - 10, 3, fill=theme.ACCENT, outline="")
        c.create_text(18, 18, text=label, fill=theme.ACCENT if on else theme.TEXT,
                      font=(self.FAM, 12, "bold"), anchor="w")
        c.create_text(18, 33, text=sub, fill=theme.QUIET, font=(self.FAM, 8), anchor="w")

    # ---------------------------------------------------------- panels
    def _panel(self, key):
        f = tk.Frame(self.content, bg=theme.BG)
        self.panels[key] = f
        return f

    def _title(self, parent, text, sub=""):
        tk.Label(parent, text=text, bg=theme.BG, fg=theme.TEXT,
                 font=(self.FAM, 15, "bold")).pack(anchor="w", padx=20, pady=(16, 1))
        if sub:
            tk.Label(parent, text=sub, bg=theme.BG, fg=theme.QUIET,
                     font=(self.FAM, 9), justify="left").pack(anchor="w", padx=20, pady=(0, 10))

    def _build_flash(self):
        p = self._panel("flash")
        self._header_card(p, "ANALOG",
                          f"{self.manifest.get('target_device_label','DJI Goggles N3')}"
                          f"   ·   firmware {self.manifest.get('required_firmware_label','0900')}"
                          f"   ·   volatile, RAM-only")
        self._menu_row(p, "ACTIVATE ADB", self.on_activate_adb,
                       "enable root ADB on the goggles (fw 0900)", pill="DUML")
        # Shown only on a clean PC where the MI_04 libusb driver is missing.
        self._driver_row = self._menu_row(
            p, "INSTALL USB DRIVER", self.on_install_driver,
            "one-time: bind libusb-win32 to MI_04 (needs admin)",
            pill="DRIVER", pill_color=theme.WARN)
        self._driver_row.pack_forget()
        self._row_flash = self._menu_row(p, "FLASH TO RAM", self.on_flash,
                       "upload & start the AnalG3N stack", pill="RAM")
        self._menu_row(p, "ROLLBACK", self.on_rollback,
                       "stop analog, reset radio, stock UI",
                       pill="REVERT", pill_color=theme.WARN)
        tk.Label(p, text="stop with ROLLBACK before you reboot — a direct reboot "
                         "while running is not fully validated yet.",
                 bg=theme.BG, fg=theme.QUIET, font=(self.FAM, 8),
                 wraplength=560, justify="left").pack(anchor="w", padx=20, pady=14)

    def _build_packages(self):
        p = self._panel("packages")
        self._title(p, "PACKAGES", "these are only needed for ACTIVATE ADB")
        self.pkg_host = tk.Frame(p, bg=theme.BG)
        self.pkg_host.pack(fill="x")
        self._refresh_packages()

    def _refresh_packages(self):
        if not hasattr(self, "pkg_host"):
            return
        for w in self.pkg_host.winfo_children():
            w.destroy()
        for st in checks.statuses():
            color = theme.OK if st.ok else (theme.WARN if st.required_for_adb else theme.ERR)
            state = "OK" if st.ok else "MISSING"
            sub = st.purpose + ("  ·  for ACTIVATE ADB" if st.required_for_adb else "")
            installable = st.can_install or st.key in ("winusb", "driver")
            cmd = (lambda k=st.key: self._install_pkg(k)) if installable else (lambda: None)
            self._menu_row(self.pkg_host, st.name, cmd, sub,
                           pill=state, pill_color=color, chevron=installable)

    def _build_credits(self):
        p = self._panel("credits")
        self._title(p, "CREDITS")
        box = tk.Frame(p, bg=theme.BG)
        box.pack(fill="both", expand=True, padx=20, pady=4)

        def cline(role, who, url=None):
            r = tk.Frame(box, bg=theme.BG)
            r.pack(anchor="w", fill="x", pady=4)
            tk.Label(r, text=role, bg=theme.BG, fg=theme.QUIET,
                     font=(self.FAM, 9), width=16, anchor="w").pack(side="left")
            w = tk.Label(r, text=who, bg=theme.BG,
                         fg=(theme.DATA if url else theme.TEXT),
                         font=(self.FAM, 10), cursor=("hand2" if url else ""))
            w.pack(side="left")
            if url:
                w.bind("<Button-1>", lambda e, u=url: webbrowser.open(u))

        cline("N3 port", "resefsew.ee", "https://resefsew.ee/")
        cline("ADB + root", "LAP87 / OpenDJI", "https://github.com/LAP87/OpenDJI")
        cline("first analog", "yi5 / AnalG3N", "https://codeberg.org/yi5/AnalG3N")
        cline("color + fps", "SkinyShark / djAI", "https://github.com/SkinyShark/djAI")
        cline("driver tool", "Zadig / libwdi · Akeo", "https://github.com/pbatard/libwdi")
        self._hair(box).pack(fill="x", pady=10)
        tk.Label(box, text="support · USDT (Solana / SOL)", bg=theme.BG,
                 fg=theme.QUIET, font=(self.FAM, 9)).pack(anchor="w")
        r = tk.Frame(box, bg=theme.BG)
        r.pack(anchor="w", fill="x", pady=4)
        ent = tk.Entry(r, bg=STRIP, fg=theme.ACCENT, font=(self.FAM, 9),
                       relief="flat", readonlybackground=STRIP, width=46, bd=0)
        ent.insert(0, CRYPTO_SOL)
        ent.configure(state="readonly")
        ent.pack(side="left", ipady=4)
        copy = tk.Label(r, text="  copy", bg=theme.BG, fg=theme.DATA,
                        font=(self.FAM, 9), cursor="hand2")
        copy.pack(side="left")
        copy.bind("<Button-1>", lambda e: self._copy(CRYPTO_SOL))
        self._hair(box).pack(fill="x", pady=10)
        mod = self.manifest.get("analg3n_version", "?")
        n3 = self.manifest.get("n3_port_version", "?")
        tk.Label(box, text=f"Loader for N3 v{paths.LOADER_VERSION}  ·  AnalG3N mod v{mod}  "
                           f"·  N3 port v{n3}", bg=theme.BG, fg=theme.QUIET,
                 font=(self.FAM, 9)).pack(anchor="w")

    # ---------------------------------------------------------- nav
    def _show(self, key):
        self._active = key
        for p in self.panels.values():
            p.pack_forget()
        self.panels[key].pack(fill="both", expand=True)
        for k in self.rail_items:
            self._draw_rail(k)

    def _copy(self, text):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self._log("wallet copied to clipboard", "dim")

    # ---------------------------------------------------------- logging
    def _make_readonly(self, text):
        """Read-only but still selectable/copyable (a disabled Text blocks
        mouse selection on Windows, so instead we block edits per-key and keep
        copy / select-all / navigation working)."""
        def guard(e):
            if (e.state & 0x4) and e.keysym.lower() in ("c", "a"):
                return  # Ctrl+C / Ctrl+A
            if e.keysym in ("Left", "Right", "Up", "Down", "Home", "End",
                            "Prior", "Next", "Shift_L", "Shift_R",
                            "Control_L", "Control_R"):
                return
            return "break"
        text.bind("<Key>", guard)

    def _copy_log(self):
        txt = self.log.get("1.0", "end-1c")
        self.root.clipboard_clear()
        self.root.clipboard_append(txt)
        self._log("log copied to clipboard", "dim")

    def _log(self, msg, tag=None):
        low = msg.lower()
        if tag is None:
            if any(x in low for x in ("error", "cannot", "fail", "wrong", "mismatch")):
                tag = "err"
            elif "warning" in low:
                tag = "warn"
            elif "finished" in low or low.endswith(" ok.") or low.endswith(" ok"):
                tag = "ok"
        self.log.insert("end", msg + "\n", tag or "")
        self.log.see("end")

    # ---------------------------------------------------------- queue
    def _drain_queue(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self._log(payload)
                elif kind == "progress":
                    self.progress["value"] = max(0, min(1000, int(payload * 1000)))
                elif kind == "status":
                    self._apply_status(payload)
                elif kind == "done":
                    self._job_done(payload)
        except queue.Empty:
            pass
        self.root.after(80, self._drain_queue)

    # ---------------------------------------------------------- status
    def _start_status_poller(self):
        def loop():
            import time
            while True:
                if not self.busy:
                    try:
                        st = self.adb.state()
                        libusb = False
                        if _HAVE_DUML:
                            try:
                                libusb = duml.usb_goggles_present()
                            except Exception:
                                libusb = False
                        phys = False
                        if _HAVE_WINUSB:
                            try:
                                phys = winusb.goggles_physically_present()
                            except Exception:
                                phys = False
                        usb = st.usb_present or libusb or phys
                        self.q.put(("status", {
                            "adb": st.adb_online, "usb": usb,
                            "phys": phys, "driver_ready": libusb,
                            "product": st.product, "ext": st.ext_version,
                            "rooted": st.rooted,
                        }))
                    except Exception:
                        pass
                time.sleep(1.5)
        threading.Thread(target=loop, daemon=True).start()

    def _apply_status(self, s: dict):
        if s == self._last_status:
            return
        self._last_status = s
        req = self.manifest.get("required_external_version", "01.00.09.00")
        label = self.manifest.get("required_firmware_label", "0900")
        if s["adb"]:
            prod = s.get("product") or "?"
            ext = s.get("ext") or "?"
            fw = label if ext == req else ext
            rooted = s.get("rooted")
            self._set_status_chips([
                ("ADB", theme.TEXT, CHIP, theme.OK),
                (prod, theme.TEXT, CHIP, None),
                (f"fw {fw}", theme.TEXT, CHIP, None),
                ("root" if rooted else "no-root",
                 theme.OK if rooted else theme.QUIET, CHIP, None),
            ])
            self._dev_text, self._dev_color = prod, theme.DATA
            self._set_driver_row(False)
        elif s.get("phys") and not s.get("driver_ready"):
            # Connected on a clean PC: MI_04 driver is missing.
            self._set_status_chips([
                ("NO ADB", theme.WARN, CHIP, theme.WARN),
                ("connected", theme.QUIET, CHIP, None),
                ("DRIVER NEEDED", theme.WARN, CHIP, theme.WARN),
            ])
            self._dev_text, self._dev_color = "driver needed", theme.WARN
            self._set_driver_row(True)
        elif s["usb"]:
            self._set_status_chips([
                ("NO ADB", theme.WARN, CHIP, theme.WARN),
                ("connected", theme.QUIET, CHIP, None),
                ("driver ok", theme.OK, CHIP, None),
            ])
            self._dev_text, self._dev_color = "no adb", theme.WARN
            self._set_driver_row(False)
        else:
            self._set_status_chips([
                ("NO DEVICE", theme.ERR, CHIP, theme.ERR),
            ])
            self._dev_text, self._dev_color = "no device", theme.QUIET
            self._set_driver_row(False)
        self._draw_dev_box()

    # ---------------------------------------------------------- jobs
    def _run_job(self, fn, title):
        if self.busy:
            return
        self.busy = True
        self.progress["value"] = 0
        self._log("")
        self._log(f"— {title} —", "dim")

        def worker():
            ok = True
            try:
                fn(lambda m: self.q.put(("log", m)),
                   lambda f: self.q.put(("progress", f)))
            except Exception as exc:
                ok = False
                self.q.put(("log", f"ERROR: {exc}"))
            self.q.put(("done", ok))
        threading.Thread(target=worker, daemon=True).start()

    def _job_done(self, ok):
        self.busy = False
        self._refresh_packages()
        if ok:
            self.progress["value"] = 1000

    def _install_pkg(self, key):
        self._run_job(lambda log, prog: checks.install(key, log), f"install {key}")

    def _set_driver_row(self, show: bool):
        """Reveal/hide the INSTALL USB DRIVER row (between ACTIVATE and FLASH)."""
        if not hasattr(self, "_driver_row"):
            return
        mapped = bool(self._driver_row.winfo_ismapped())
        if show and not mapped:
            self._driver_row.pack(fill="x", padx=18, pady=7, before=self._row_flash)
        elif not show and mapped:
            self._driver_row.pack_forget()

    def on_install_driver(self):
        self._show("flash")
        self._run_job(lambda log, prog: checks.install("driver", log),
                      "install usb driver")

    def on_activate_adb(self):
        if not _HAVE_DUML:
            self._log("ERROR: DUML module unavailable (pyusb missing).")
            self._show("packages")
            return
        s = self._last_status or {}
        if s.get("adb"):
            self._log("")
            self._log("ADB is already active on these goggles — activation is "
                      "not needed. Use FLASH TO RAM.", "ok")
            return
        # Clean PC: goggles are connected but MI_04 has no libusb driver yet.
        if s.get("phys") and not s.get("driver_ready"):
            self._set_driver_row(True)
            self._log("")
            self._log("The goggles are connected, but the USB driver needed to "
                      "activate ADB is not installed on this PC yet.", "warn")
            self._log("Press INSTALL USB DRIVER (just above FLASH TO RAM), finish "
                      "in Zadig, then press ACTIVATE ADB again.")
            return
        self._run_job(lambda log, prog: duml.activate(log, prog), "activate adb")

    def on_flash(self):
        self._run_job(
            lambda log, prog: deploy.flash(self.adb, self.manifest, self.reference, log, prog),
            "flash to ram")

    def on_rollback(self):
        self._run_job(lambda log, prog: deploy.rollback(self.adb, log, prog), "rollback")


def main():
    fonts.load()  # register bundled fonts before Tk enumerates families
    root = tk.Tk()
    LoaderApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
