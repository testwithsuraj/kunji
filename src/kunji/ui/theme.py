"""Kunji's visual language: monochrome + one accent, inspired by Daytona's CLI.

Every colour is an explicit hex value. Named ANSI colours like "white" or "black"
are remapped by terminal themes (Windows Terminal renders "white" as light grey),
which made labels unreadable — hex colours look the same everywhere.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

from rich.console import Console
from rich.theme import Theme

THEME_CHOICES = ("dark", "light", "auto")


@dataclass(frozen=True)
class Palette:
    accent: str
    warn: str
    error: str
    dim: str
    border: str
    chip_fg: str
    chip_bg: str
    button_fg: str
    muted_fg: str
    muted_bg: str
    # Moving highlight on "Thinking…": resting text, then the band edge, then its core.
    shimmer: tuple[str, str, str]
    menu_bg: str
    menu_fg: str
    menu_current_meta_bg: str
    scrollbar_bg: str
    code_theme: str
    syntax_theme: str


DARK = Palette(
    accent="#3ddc84",
    warn="#f5a35c",
    error="#ff6b6b",
    dim="#8b8b8b",
    border="#4b4b4b",
    chip_fg="#0b0b0b",
    chip_bg="#ececec",
    button_fg="#0b0b0b",
    muted_fg="#f0f0f0",
    muted_bg="#333333",
    shimmer=("#8b8b8b", "#b4b4b4", "#ececec"),
    menu_bg="#1e1e1e",
    menu_fg="#e6e6e6",
    menu_current_meta_bg="#cfcfcf",
    scrollbar_bg="#2a2a2a",
    code_theme="monokai",
    syntax_theme="ansi_dark",
)

# Contrast against #ffffff: accent 5.4, warn 5.9, error 5.9, dim 6.7 (all above 4.5);
# border 3.4 (above 3); chip and button text on their fills 14.2 and 5.4.
LIGHT = Palette(
    accent="#117a3c",
    warn="#9a5200",
    error="#c0262d",
    dim="#5c5c5c",
    border="#8a8a8a",
    chip_fg="#ffffff",
    chip_bg="#2b2b2b",
    button_fg="#ffffff",
    muted_fg="#1a1a1a",
    muted_bg="#dcdcdc",
    shimmer=("#5c5c5c", "#3a3a3a", "#111111"),
    menu_bg="#f0f0f0",
    menu_fg="#1a1a1a",
    menu_current_meta_bg="#4a4a4a",
    scrollbar_bg="#e0e0e0",
    code_theme="vs",
    syntax_theme="vs",
)

PALETTES = {"dark": DARK, "light": LIGHT}


def detect_background(environ: dict[str, str] | None = None) -> str:
    """Best effort: "light" when COLORFGBG (`fg;bg`) says the background is 7 or 15, else "dark"."""
    env = os.environ if environ is None else environ
    value = env.get("COLORFGBG", "")
    background = value.rsplit(";", 1)[-1].strip()
    return "light" if background in ("7", "15") else "dark"


def resolve_theme(name: str) -> str:
    if name == "auto":
        return detect_background()
    return name if name in PALETTES else "dark"


def _styles(p: Palette) -> dict[str, str]:
    return {
        "k.dim": p.dim,
        "k.label": p.dim,
        "k.accent": p.accent,
        "k.ok": p.accent,
        "k.warn": p.warn,
        "k.err": p.error,
        "k.border": p.border,
        "k.title": "bold",
        "k.chip": f"bold {p.chip_fg} on {p.chip_bg}",
        "k.selected": f"{p.chip_fg} on {p.chip_bg}",
        "k.button": f"bold {p.button_fg} on {p.accent}",
        "k.button.muted": f"{p.muted_fg} on {p.muted_bg}",
        "k.code": p.accent,
        "markdown.code": p.accent,
        "markdown.link": p.accent,
        "markdown.link_url": p.dim,
        "markdown.block_quote": p.dim,
        "markdown.h2": f"bold underline {p.accent}",
        "markdown.h3": f"bold {p.accent}",
        "markdown.h4": f"italic {p.accent}",
        "markdown.hr": p.border,
        "markdown.item.bullet": p.dim,
        "markdown.item.number": p.dim,
    }


_palette: Palette = DARK
THEME = Theme(_styles(DARK))


def palette() -> Palette:
    """The active palette. Read it when building a style, never cache it at import time."""
    return _palette


def apply_theme(name: str) -> str:
    """Switch every colour to "dark", "light" or "auto". Returns the palette name in use.

    `THEME` is updated in place, so consoles that already exist pick the change up.
    """
    global _palette
    resolved = resolve_theme(name)
    _palette = PALETTES[resolved]
    THEME.styles.clear()
    THEME.styles.update(Theme(_styles(_palette)).styles)
    return resolved


_plain_flag = False
_plain_setting = False


def set_plain_flag(value: bool = True) -> None:
    """--plain on the command line: plain output for this run, whatever the config says."""
    global _plain_flag
    _plain_flag = value


def set_plain_setting(value: object) -> None:
    """display.plain from the config; anything but a real `true` means off."""
    global _plain_setting
    _plain_setting = value is True


def is_plain(environ: Mapping[str, str] | None = None) -> bool:
    """True for screen-reader friendly output: no boxes or live views, tables as lines.

    On when `--plain` is given, `display.plain = true`, or TERM=dumb (a terminal that cannot
    redraw). Colour is separate: NO_COLOR turns it off and FORCE_COLOR turns it on (Rich reads
    both).
    """
    env = os.environ if environ is None else environ
    return _plain_flag or _plain_setting or env.get("TERM", "").strip().lower() == "dumb"


_console: Console | None = None
_err_console: Console | None = None


def get_console() -> Console:
    global _console
    if _console is None:
        _console = Console(theme=THEME, highlight=False)
    return _console


def get_err_console() -> Console:
    global _err_console
    if _err_console is None:
        _err_console = Console(theme=THEME, highlight=False, stderr=True)
    return _err_console


def set_console(console: Console) -> None:
    """Used by tests to capture output at a fixed width."""
    global _console, _err_console
    _console = console
    _err_console = console
