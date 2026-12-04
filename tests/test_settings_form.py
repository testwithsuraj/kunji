"""The full-screen Settings form: schema, validation, keyboard flow and layout at 40-200 columns."""

from __future__ import annotations

import asyncio
import copy
import tomllib
from typing import Any

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.data_structures import Size
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from kunji import home as home_mod
from kunji import settings_schema
from kunji.config import Config, ConfigError, config_path
from kunji.ui.fullscreen_form import Field, FormApp, terminal_size_ok
from kunji.ui.theme import apply_theme

UP, DOWN, RIGHT, LEFT, SHIFT_TAB = "\x1b[A", "\x1b[B", "\x1b[C", "\x1b[D", "\x1b[Z"
TAB, ENTER, CTRL_S, CTRL_C = "\t", "\r", "\x13", "\x03"


class SizedOutput(DummyOutput):
    def __init__(self, columns: int, rows: int) -> None:
        self._size = Size(rows=rows, columns=columns)

    def get_size(self) -> Size:
        return self._size


def screen_text(app: Any) -> list[str]:
    screen = app.renderer.last_rendered_screen
    rows = []
    for y in range(screen.height):
        cells = screen.data_buffer[y]
        rows.append("".join(cells[x].char for x in range(screen.width)).rstrip())
    return rows


async def _wait_for(ready: Any, timeout: float = 10.0) -> None:
    """Poll until `ready()`; fixed sleeps made these tests flaky on a loaded machine."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not ready() and loop.time() < deadline:
        await asyncio.sleep(0.01)


async def _settled(app: Any, task: Any, timeout: float = 10.0) -> list[str]:
    """The screen once it has stopped changing (keys are handled asynchronously)."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    lines: list[str] = []
    same = 0
    while same < 5 and not task.done() and loop.time() < deadline:
        await asyncio.sleep(0.02)
        now = screen_text(app) if app.renderer.last_rendered_screen is not None else []
        same = same + 1 if now == lines else 0
        lines = now
    return [] if task.done() else lines


def drive(
    make: Any, keys: str, columns: int = 80, rows: int = 40
) -> tuple[Any, list[str], FormApp]:
    """Run the form, type `keys`, take a screenshot of the text, then wait for it to exit."""

    async def go() -> tuple[Any, list[str], FormApp]:
        with (
            create_pipe_input() as pipe,
            create_app_session(input=pipe, output=SizedOutput(columns, rows)),
        ):
            form = make()
            task = asyncio.ensure_future(form.application.run_async())
            await _wait_for(lambda: form.application.renderer.last_rendered_screen is not None)
            pipe.send_text(keys)
            lines = await _settled(form.application, task)
            if not task.done():
                pipe.send_text(CTRL_C)
            return await task, lines, form

    return asyncio.run(go())


def settings_form(cfg: Config | None = None) -> FormApp:
    cfg = cfg or Config.load()
    return FormApp(settings_schema.form_fields(cfg), settings_schema.initial_values(cfg))


def keys_for(key: str) -> str:
    """Keystrokes that move focus from the first field to `key`."""
    index = [s.field.key for s in settings_schema.SETTINGS].index(key)
    return DOWN * index


# Schema and validation ---------------------------------------------------------------


def errors(key: str, raw: str) -> str | None:
    field = next(s.field for s in settings_schema.SETTINGS if s.field.key == key)
    assert field.validate is not None
    return field.validate(raw)


@pytest.mark.parametrize(
    ("key", "raw", "ok"),
    [
        ("display.usd_rate", "84.5", True),
        ("display.usd_rate", "abc", False),
        ("display.usd_rate", "0", False),
        ("display.usd_rate", "-3", False),
        ("display.usd_rate", "nan", False),
        ("chat.keep_days", "0", True),
        ("chat.keep_days", "30", True),
        ("chat.keep_days", "-1", False),
        ("chat.keep_days", "1.5", False),
        ("chat.keep_days", "soon", False),
        ("chat.system_prompt", "", True),
        ("chat.system_prompt", "Be brief.", True),
    ],
)
def test_text_validation(key: str, raw: str, ok: bool) -> None:
    assert (errors(key, raw) is None) is ok


def test_keep_days_uses_the_config_rule() -> None:
    assert "whole number of days" in (errors("chat.keep_days", "x") or "")


def test_every_setting_has_a_label_help_and_unique_key() -> None:
    keys = [s.field.key for s in settings_schema.SETTINGS]
    assert len(keys) == len(set(keys))
    for s in settings_schema.SETTINGS:
        assert s.field.label and s.field.help
        assert s.field.kind != "choice" or s.field.choices


def test_currency_accepts_any_three_letter_code() -> None:
    assert errors("display.currency", "AED") is None
    assert errors("display.currency", " aed ") is None
    assert errors("display.currency", "DOLLARS") is not None
    assert errors("display.currency", "") is not None


def test_entering_aed_saves_it_uppercase() -> None:
    cfg = Config.load()
    edited = settings_schema.initial_values(cfg) | {
        "display.currency": "aed",
        "display.usd_rate": "3.67",
    }
    settings_schema.apply(cfg, edited)
    data = tomllib.loads(config_path().read_text())
    assert data["display"]["currency"] == "AED"
    assert cfg.get("display.currency") == "AED"


def test_typing_aed_in_the_form_returns_it() -> None:
    result, _, _ = drive(settings_form, "\x05" + "\x7f" * 3 + "aed" + CTRL_S)
    assert result["display.currency"] == "aed"


def test_failed_save_leaves_live_settings_unchanged_and_prunes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def full_disk(path: Any, data: bytes) -> None:
        raise OSError("No space left on device")

    monkeypatch.setattr("kunji.config.atomic_write", full_disk)
    cfg = Config.load()
    before = copy.deepcopy(cfg.data)
    edited = settings_schema.initial_values(cfg) | {"chat.keep_days": "1", "display.theme": "light"}
    with pytest.raises(ConfigError, match="Could not save"):
        settings_schema.apply(cfg, edited)
    assert cfg.data == before
    assert cfg.get("chat.keep_days") == 0


def test_a_new_setting_shows_up_without_other_changes(monkeypatch: pytest.MonkeyPatch) -> None:
    extra = settings_schema.Setting(Field("chat.history", "Extra toggle", "bool", "Help."))
    monkeypatch.setattr(settings_schema, "SETTINGS", (*settings_schema.SETTINGS, extra))
    _, lines, _ = drive(settings_form, "")
    assert any("Extra toggle" in line for line in lines)


def test_apply_writes_only_when_something_changed() -> None:
    cfg = Config.load()
    assert settings_schema.apply(cfg, settings_schema.initial_values(cfg)) == []
    assert not config_path().exists()


def test_apply_rejects_invalid_values() -> None:
    cfg = Config.load()
    edited = settings_schema.initial_values(cfg) | {"chat.keep_days": "-4"}
    with pytest.raises(ConfigError):
        settings_schema.apply(cfg, edited)
    assert not config_path().exists()


def test_apply_resets_the_rate_for_usd() -> None:
    cfg = Config.load()
    cfg.set("display.currency", "INR")
    cfg.set("display.usd_rate", 84.0)
    edited = settings_schema.initial_values(cfg) | {"display.currency": "USD"}
    settings_schema.apply(cfg, edited)
    assert cfg.get("display.usd_rate") == 1.0


# Keyboard flow -----------------------------------------------------------------------


def test_lists_every_setting_on_one_screen() -> None:
    _, lines, _ = drive(settings_form, "", columns=100, rows=60)
    screen = "\n".join(lines)
    for s in settings_schema.SETTINGS:
        assert s.field.label in screen
    assert "Save" in screen and "Cancel" in screen


def test_arrow_and_tab_navigation_and_toggle() -> None:
    result, _, _ = drive(
        settings_form,
        keys_for("chat.history") + " " + TAB + DOWN + SHIFT_TAB + SHIFT_TAB + CTRL_S,
    )
    assert result is not None
    assert result["chat.history"] is False


def test_down_then_up_returns_to_the_same_field() -> None:
    result, _, _ = drive(settings_form, keys_for("chat.history") + DOWN + UP + " " + CTRL_S)
    assert result is not None and result["chat.history"] is False


def test_left_right_set_a_toggle_explicitly() -> None:
    result, _, _ = drive(settings_form, keys_for("chat.history") + LEFT + LEFT + RIGHT + CTRL_S)
    assert result is not None and result["chat.history"] is True
    result, _, _ = drive(settings_form, keys_for("chat.history") + LEFT + CTRL_S)
    assert result is not None and result["chat.history"] is False


def test_choice_list_cycles_with_space_and_arrows() -> None:
    result, _, _ = drive(settings_form, keys_for("display.theme") + " " + CTRL_S)
    assert result is not None and result["display.theme"] == "light"
    result, _, _ = drive(settings_form, keys_for("display.theme") + LEFT + CTRL_S)
    assert result is not None and result["display.theme"] == "auto"
    result, _, _ = drive(settings_form, keys_for("display.theme") + RIGHT + CTRL_S)
    assert result is not None and result["display.theme"] == "light"


def test_text_field_accepts_typing_and_space() -> None:
    keys = keys_for("chat.system_prompt") + "Be brief" + CTRL_S
    result, _, _ = drive(settings_form, keys)
    assert result is not None and result["chat.system_prompt"] == "Be brief"


def test_invalid_text_shows_an_error_and_blocks_save_until_fixed() -> None:
    go_to = keys_for("chat.keep_days")
    result, lines, form = drive(settings_form, go_to + "x" + CTRL_S)
    flat = " ".join(" ".join(lines).split())
    assert "whole number of days" in flat
    assert "Fix the fields" in flat
    assert result is None  # the Ctrl+C in `drive` cancelled, Save never went through
    result, lines, _ = drive(settings_form, go_to + "x" + CTRL_S + "\x7f\x7f" + "7" + CTRL_S)
    assert result is not None and result["chat.keep_days"] == "7"


def test_save_moves_focus_to_the_first_invalid_field() -> None:
    # "z" makes the rate invalid; Save from a later field must jump back to it, so the next
    # keystrokes land there and fix it.
    keys = keys_for("display.usd_rate") + "z" + DOWN * 5 + CTRL_S + "\x7f\x7f" + "5" + CTRL_S
    result, _, _ = drive(settings_form, keys)
    assert result is not None and result["display.usd_rate"] == "1.5"


def test_enter_moves_on_and_presses_buttons() -> None:
    total = len(settings_schema.SETTINGS)
    result, _, _ = drive(settings_form, ENTER * total + ENTER)  # lands on Save, presses it
    assert result is not None and result["display.currency"] == "USD"
    result, _, _ = drive(settings_form, ENTER * total + RIGHT + ENTER)  # Cancel
    assert result is None


def test_escape_cancels() -> None:
    result, _, _ = drive(settings_form, "\x1b")
    assert result is None


# Saving to config.toml ---------------------------------------------------------------


def test_save_writes_config_toml(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(home_mod, "form_available", lambda: True)
    monkeypatch.setattr(
        "kunji.ui.fullscreen_form.run_form",
        lambda *a, **k: initial_with(chat_history=False, keep_days="14", currency="INR", rate="84"),
    )
    home = home_mod.Home()
    home.do_settings()
    data = tomllib.loads(config_path().read_text())
    assert data["chat"]["history"] is False
    assert data["chat"]["keep_days"] == 14
    assert data["display"]["currency"] == "INR"
    assert data["display"]["usd_rate"] == 84.0


def initial_with(chat_history: bool, keep_days: str, currency: str, rate: str) -> dict[str, Any]:
    cfg = Config.load()
    return settings_schema.initial_values(cfg) | {
        "chat.history": chat_history,
        "chat.keep_days": keep_days,
        "display.currency": currency,
        "display.usd_rate": rate,
    }


def test_cancel_writes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(home_mod, "form_available", lambda: True)
    monkeypatch.setattr("kunji.ui.fullscreen_form.run_form", lambda *a, **k: None)
    home_mod.Home().do_settings()
    assert not config_path().exists()


def test_end_to_end_through_the_application_writes_the_file() -> None:
    edited, _, _ = drive(settings_form, "\x05" + "\x7f" * 3 + "INR" + CTRL_S)  # USD -> INR
    assert edited is not None
    settings_schema.apply(Config.load(), edited | {"display.usd_rate": "84"})
    data = tomllib.loads(config_path().read_text())
    assert data["display"]["currency"] == "INR"
    assert data["display"]["usd_rate"] == 84.0


def test_saving_a_theme_switches_the_palette() -> None:
    try:
        cfg = Config.load()
        edited = settings_schema.initial_values(cfg) | {"display.theme": "light"}
        assert settings_schema.apply(cfg, edited) == ["display.theme"]
        from kunji.ui.theme import LIGHT, palette

        assert palette() is LIGHT
    finally:
        apply_theme("dark")


# Fallback ----------------------------------------------------------------------------


def test_form_unavailable_without_a_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(home_mod, "interactive", lambda: False)
    assert home_mod.form_available() is False


def test_terminal_size_limits() -> None:
    assert terminal_size_ok(40, 12)
    assert not terminal_size_ok(39, 24)
    assert not terminal_size_ok(80, 11)


def test_falls_back_to_questions_when_the_form_cannot_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called: list[str] = []
    monkeypatch.setattr(home_mod, "form_available", lambda: True)

    def broken(*a: Any, **k: Any) -> None:
        raise OSError("no console")

    monkeypatch.setattr("kunji.ui.fullscreen_form.run_form", broken)
    monkeypatch.setattr(home_mod.Home, "_settings_menu", lambda self: called.append("menu"))
    home_mod.Home().do_settings()
    assert called == ["menu"]


def test_non_terminal_uses_the_question_menu(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[str] = []
    monkeypatch.setattr(home_mod, "form_available", lambda: False)
    monkeypatch.setattr(home_mod.Home, "_settings_menu", lambda self: called.append("menu"))
    home_mod.Home().do_settings()
    assert called == ["menu"]


# Layout at every width ---------------------------------------------------------------


@pytest.mark.parametrize("columns", [40, 41, 50, 63, 64, 80, 100, 120, 160, 200])
@pytest.mark.parametrize("theme", ["dark", "light"])
def test_layout_fits_every_width(columns: int, theme: str) -> None:
    apply_theme(theme)
    try:
        _, lines, _ = drive(settings_form, keys_for("chat.keep_days") + "x", columns, rows=60)
    finally:
        apply_theme("dark")
    screen = "\n".join(lines)
    for s in settings_schema.SETTINGS:
        assert s.field.label in screen, (columns, s.field.label)
    assert all(len(line) <= columns for line in lines)
    assert "Save" in screen and "Cancel" in screen
    assert "whole number of days" in " ".join(screen.split())  # visible, not clipped
    assert "❯ Delete chats after" in screen


@pytest.mark.parametrize("columns", [40, 80])
def test_short_terminal_scrolls_to_the_focused_field(columns: int) -> None:
    _, lines, _ = drive(settings_form, DOWN * (len(settings_schema.SETTINGS) - 1), columns, rows=14)
    screen = "\n".join(lines)
    assert "Price list" in screen and "Save" in screen
