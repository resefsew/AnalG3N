"""Visual theme for AnalG3N Loader - matches the on-goggles AnalG3N 'DJI Dark'
Cascade menu palette (mods/mods/analog-menu/themes/dji-dark/theme.json)."""

from __future__ import annotations

# Palette (hex) ------------------------------------------------------------
BG        = "#0E1014"   # window ground
PANEL     = "#11151B"   # raised panel
PANEL_HI  = "#161B23"   # hover / selected rail item
TEXT      = "#FFFFFF"   # primary text
DATA      = "#7DE3FF"   # data / values (light cyan)
ACCENT    = "#00D1C1"   # accent (teal)
BORDER    = "#2FD3C8"   # teal border
QUIET     = "#9AA7B4"   # muted / secondary
LINE      = "#2A2F3A"   # separators
OK        = "#2EE658"   # success
WARN      = "#FFC24B"   # warning
ERR       = "#FF6B6B"   # error

# Fonts --------------------------------------------------------------------
FONT_MONO    = ("Consolas", 10)
FONT_MONO_SM = ("Consolas", 9)
FONT_LOG     = ("Consolas", 9)
FONT_TITLE   = ("Consolas", 20, "bold")
FONT_SUB     = ("Consolas", 10)
FONT_BTN     = ("Consolas", 12, "bold")
FONT_RAIL    = ("Consolas", 11, "bold")
FONT_STATUS  = ("Consolas", 10, "bold")


def apply_ttk(style) -> None:
    """Style the ttk widgets we use (Progressbar, Treeview) to the palette."""
    try:
        style.theme_use("clam")
    except Exception:
        pass
    style.configure(
        "AG3N.Horizontal.TProgressbar",
        troughcolor="#0A0C10",
        bordercolor="#0A0C10",
        background=ACCENT,
        lightcolor=ACCENT,
        darkcolor=ACCENT,
        thickness=4,
    )
    style.configure(
        "AG3N.Treeview",
        background=PANEL,
        fieldbackground=PANEL,
        foreground=TEXT,
        rowheight=26,
        bordercolor=LINE,
        font=FONT_MONO_SM,
    )
    style.configure(
        "AG3N.Treeview.Heading",
        background=PANEL_HI,
        foreground=DATA,
        font=FONT_MONO_SM,
        relief="flat",
    )
    style.map("AG3N.Treeview", background=[("selected", PANEL_HI)],
              foreground=[("selected", DATA)])
