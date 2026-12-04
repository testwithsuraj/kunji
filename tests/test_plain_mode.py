"""Plain mode (display.plain, --plain, TERM=dumb): no boxes or live views, full sentences,
tables as `label: value` lines. Also the WCAG AA contrast check for both themes."""

import io
import os
import re
import sys

import pytest
from rich.console import Console
from typer.testing import CliRunner

from kunji.config import ConfigError, validate_setting
from kunji.ui import (
    Card,
    Column,
    Frame,
    ResponsiveTable,
    Steps,
    StreamView,
    Strip,
    answer,
    error,
    form,
    is_plain,
    set_plain_flag,
    set_plain_setting,
    stream_live,
    success,
    theme,
    warn,
)
from kunji.ui.theme import DARK, LIGHT, THEME

BOX = re.compile("[─│┌┐└┘╭╮╰╯═━┃▰▱]")
WIDTHS = [40, 80, 200]


@pytest.fixture(autouse=True)
def _reset_plain(monkeypatch):
    monkeypatch.setenv("TERM", "xterm-256color")
    set_plain_flag(False)
    set_plain_setting(False)
    yield
    set_plain_flag(False)
    set_plain_setting(False)


def text_of(renderable, width):
    console = Console(width=width, record=True, theme=THEME, force_terminal=True)
    console.print(renderable)
    return console.export_text()


ROWS = [["anthropic", "claude-sonnet", "ready"], ["openai", "gpt-5", "no key"]]
COLUMNS = [Column("Provider", min_width=8), Column("Model", min_width=8), Column("State")]


# Switching it on ---------------------------------------------------------------------------


def test_off_by_default():
    assert is_plain() is False


def test_setting_turns_it_on():
    set_plain_setting(True)
    assert is_plain() is True


@pytest.mark.parametrize("value", ["true", 1, "yes", None])
def test_only_a_real_true_counts(value):
    set_plain_setting(value)
    assert is_plain() is False


def test_flag_turns_it_on():
    set_plain_flag()
    assert is_plain() is True


@pytest.mark.parametrize(
    "term, expected", [("dumb", True), ("DUMB", True), ("xterm", False), ("", False)]
)
def test_term_dumb_turns_it_on(term, expected):
    assert is_plain({"TERM": term}) is expected


def test_term_dumb_from_the_environment(monkeypatch):
    monkeypatch.setenv("TERM", "dumb")
    assert is_plain() is True


def test_config_default_and_validation():
    from kunji.config import DEFAULTS

    assert DEFAULTS["display"]["plain"] is False
    validate_setting("display.plain", True)
    with pytest.raises(ConfigError):
        validate_setting("display.plain", "yes")


def test_plain_flag_on_the_command_line(tmp_path, monkeypatch):
    from kunji import cli

    monkeypatch.setenv("KUNJI_HOME", str(tmp_path))
    monkeypatch.setattr(cli, "welcome", lambda cfg: None)
    result = CliRunner().invoke(cli.app, ["--plain"])
    assert result.exit_code == 0, result.output
    assert is_plain() is True


def test_config_set_applies_it_at_once(tmp_path, monkeypatch):
    from kunji import cli

    monkeypatch.setenv("KUNJI_HOME", str(tmp_path))
    result = CliRunner().invoke(cli.app, ["config", "set", "display.plain", "true"])
    assert result.exit_code == 0, result.output
    assert is_plain() is True


def test_settings_form_is_not_offered_in_plain_mode(monkeypatch):
    from kunji import home

    monkeypatch.setattr(home, "interactive", lambda: True)
    monkeypatch.setattr(
        "shutil.get_terminal_size", lambda fallback=(80, 24): os.terminal_size((120, 40))
    )
    assert home.form_available() is True
    set_plain_flag(True)
    assert home.form_available() is False
    set_plain_flag(False)
    set_plain_setting(True)
    assert home.form_available() is False


# Colour ------------------------------------------------------------------------------------


def _fresh_console(monkeypatch, **env):
    for name in ("NO_COLOR", "FORCE_COLOR"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(theme, "_console", None)
    monkeypatch.setattr(sys, "stdout", io.StringIO())  # a pipe, even under `pytest -s`
    return theme.get_console()


def test_force_color_turns_colour_on_in_a_pipe(monkeypatch):
    console = _fresh_console(monkeypatch, FORCE_COLOR="1", TERM="xterm-256color")
    assert console.color_system is not None
    assert not console.no_color


def test_no_force_color_means_no_colour_in_a_pipe(monkeypatch):
    console = _fresh_console(monkeypatch, TERM="xterm-256color")
    assert console.color_system is None


def test_no_color_still_wins_over_style(monkeypatch):
    console = _fresh_console(monkeypatch, NO_COLOR="1", FORCE_COLOR="1")
    assert console.no_color


# Components --------------------------------------------------------------------------------


@pytest.mark.parametrize("width", WIDTHS)
def test_table_is_label_value_lines(width):
    set_plain_setting(True)
    out = text_of(ResponsiveTable(COLUMNS, ROWS, title="Providers"), width)
    assert not BOX.search(out)
    assert "Providers" in out
    for line in ("Provider: anthropic", "Model: claude-sonnet", "State: no key"):
        assert line in out
    assert out.count("Provider:") == 2


@pytest.mark.parametrize("width", WIDTHS)
def test_table_keeps_columns_narrow_screens_would_hide(width):
    set_plain_setting(True)
    columns = [Column("Name"), Column("Cost", priority=2), Column("Notes", priority=3)]
    out = text_of(ResponsiveTable(columns, [["a", "$1", "fast"]]), width)
    assert "Notes: fast" in out


def test_empty_table_says_so():
    set_plain_setting(True)
    assert "Nothing here yet." in text_of(ResponsiveTable(COLUMNS, [], title="Providers"), 80)


def test_selected_row_is_announced():
    set_plain_setting(True)
    out = text_of(ResponsiveTable(COLUMNS, ROWS, selected=1), 80)
    assert "This row is selected." in out


@pytest.mark.parametrize("width", WIDTHS)
def test_card_and_strip_and_frame_have_no_box(width):
    set_plain_setting(True)
    card = text_of(Card([("Provider", "Anthropic"), ("Model", "sonnet")], title="Chat"), width)
    strip = text_of(Strip([("Provider", "Anthropic"), ("Model", "sonnet")], title="Chat"), width)
    frame = text_of(Frame("hello", title="Reply"), width)
    for out in (card, strip, frame):
        assert not BOX.search(out)
    assert "Provider: Anthropic" in card
    assert "Model: sonnet" in strip
    assert "Reply" in frame and "hello" in frame


def test_the_same_components_are_boxed_when_not_plain():
    out = text_of(Card([("Provider", "Anthropic")]), 80)
    assert BOX.search(out)


def test_form_is_label_value_lines():
    set_plain_setting(True)
    out = text_of(form("Add provider", [("Name", "groq"), ("Key", "****")]), 80)
    assert not BOX.search(out)
    assert "Name: groq" in out and "Key: ****" in out


def test_answer_is_the_raw_markdown():
    set_plain_setting(True)
    out = text_of(answer("# Title\n\n- one\n- two"), 80)
    assert "# Title" in out and "- one" in out


@pytest.mark.parametrize("width", WIDTHS)
def test_messages_are_sentences(console_at, width):
    console_at(width)
    set_plain_setting(True)
    success("Key saved", "stored in the keychain")
    warn("Budget almost used", "Raise it in config")
    error("No such model")
    out = " ".join(theme.get_console().export_text().split())
    assert "Success: Key saved. stored in the keychain." in out
    assert "Warning: Budget almost used." in out
    assert "Raise it in config." in out
    assert "Error: No such model." in out
    assert "✓" not in out and "✗" not in out


def test_steps_print_sentences_and_do_not_redraw():
    set_plain_setting(True)
    stream = io.StringIO()
    console = Console(file=stream, width=80, force_terminal=True)
    with Steps(console) as steps:
        steps.run("Verifying key", lambda: None, done="3 models")
        with pytest.raises(RuntimeError):
            steps.run("Fetching prices", _boom)
        steps.warn("Saving", "disk is slow")
    out = stream.getvalue()
    assert "\x1b[?25l" not in out  # a Live view hides the cursor
    assert "Working on: Verifying key." in out
    assert re.search(r"Finished: Verifying key\. Took [\d.]+s\. 3 models\.", out)
    assert re.search(r"Failed: Fetching prices\. Took [\d.]+s\. boom\.", out)
    assert re.search(r"Warning: Saving\. Took [\d.]+s\. disk is slow\.", out)


def _boom():
    raise RuntimeError("boom")


def test_stream_live_prints_one_sentence_and_no_live_view():
    set_plain_setting(True)
    stream = io.StringIO()
    console = Console(file=stream, width=80, force_terminal=True)
    view = StreamView()
    with stream_live(view, console):
        view.text = "partial answer"
        view.countdown = 5
        view.countdown = 4
    out = stream.getvalue()
    assert "Waiting for the answer." in out
    assert out.count("Rate limited. Retrying in 5 seconds.") == 1
    assert "partial answer" not in out  # the answer is printed once, when it is finished
    assert "\x1b[?25l" not in out


def test_stream_live_is_a_live_view_when_not_plain():
    from rich.live import Live

    console = Console(file=io.StringIO(), width=80, force_terminal=True)
    assert isinstance(stream_live(StreamView(), console), Live)


def test_compare_lane_sentences():
    from kunji.compare import Lane, _lane_sentence

    failed = Lane("a:one")
    failed.error = "no key set"
    assert _lane_sentence(failed) == "a:one failed: no key set"


# Contrast ----------------------------------------------------------------------------------


def _lum(h: str) -> float:
    c = [int(h[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


# The page is the terminal's own background: black for the dark theme, white for the light one.
@pytest.mark.parametrize(
    "palette, page", [(DARK, "#000000"), (LIGHT, "#ffffff")], ids=["dark", "light"]
)
def test_both_themes_meet_wcag_aa_for_text(palette, page):
    for name in ("accent", "warn", "error", "dim", *[f"shimmer{i}" for i in range(3)]):
        colour = (
            palette.shimmer[int(name[-1])] if name.startswith("shimmer") else getattr(palette, name)
        )
        assert contrast(colour, page) >= 4.5, (name, colour)
    pairs = [
        (palette.chip_fg, palette.chip_bg),
        (palette.button_fg, palette.accent),
        (palette.muted_fg, palette.muted_bg),
        (palette.menu_fg, palette.menu_bg),
        (palette.dim, palette.menu_bg),
        (palette.chip_fg, palette.menu_current_meta_bg),
    ]
    for fg, bg in pairs:
        assert contrast(fg, bg) >= 4.5, (fg, bg)
