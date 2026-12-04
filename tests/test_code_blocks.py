"""Code blocks: header, line numbers, wrapping, theme, numbering while streaming, and /copy code."""

from __future__ import annotations

import io
import re
from unittest.mock import Mock

import pytest
from rich.console import Console

from kunji.chat import ChatSession
from kunji.config import Config
from kunji.providers import Message
from kunji.ui.components import Capped, _LiveAnswer, answer, code_blocks
from kunji.ui.theme import THEME, apply_theme

LONG = "\n".join(f"x{i} = {i}" for i in range(1, 21))  # 20 lines
SHORT = "print('hi')\nprint('there')"
TEXT = f"Intro\n\n```python\n{SHORT}\n```\n\nMiddle\n\n```sh\n{LONG}\n```\n\nEnd\n"


def render(renderable, width: int, styles: bool = False) -> str:
    console = Console(
        file=io.StringIO(),
        width=width,
        legacy_windows=False,  # the Windows console would report one column less
        height=60,
        force_terminal=True,
        color_system="truecolor",
        theme=THEME,
        record=True,
    )
    console.print(renderable)
    return console.export_text(styles=styles)


def test_code_blocks_are_extracted_in_order():
    blocks = code_blocks(TEXT)
    assert [b.language for b in blocks] == ["python", "sh"]
    assert blocks[0].code == SHORT
    assert blocks[1].code == LONG
    assert code_blocks("no code here") == []


def test_code_blocks_without_language_and_indented():
    blocks = code_blocks("```\nplain\n```\n\n    indented\n")
    assert [(b.language, b.code) for b in blocks] == [("text", "plain"), ("text", "indented")]


@pytest.mark.parametrize("width", [40, 80, 200])
def test_header_shows_language_lines_and_number(width):
    out = render(answer(TEXT), width)
    assert "python · 2 lines · [1]" in out
    assert "sh · 20 lines · [2]" in out


def test_header_for_a_single_line():
    assert "text · 1 line · [1]" in render(answer("```\nx\n```\n"), 80)


@pytest.mark.parametrize("width", [60, 80, 200])
def test_line_numbers_only_on_long_blocks_on_wide_terminals(width):
    out = render(answer(TEXT), width)
    assert re.search(r"^\s*20 x20 = 20", out, re.M)
    assert not re.search(r"^\s*1 print", out, re.M)  # the short block has none


def test_no_line_numbers_below_60_columns():
    out = render(answer(TEXT), 40)
    assert not re.search(r"^\s*20 x20", out, re.M)
    assert "x20 = 20" in out


def test_exactly_15_lines_has_no_line_numbers():
    code = "\n".join(f"y{i} = 0" for i in range(1, 16))
    assert not re.search(r"^\s*15 y15", render(answer(f"```py\n{code}\n```\n"), 80), re.M)


@pytest.mark.parametrize("width", [40, 80, 200])
def test_long_lines_wrap_inside_the_width(width):
    code = "value = " + " + ".join(["alpha"] * 60)
    out = render(Capped(answer(f"```python\n{code}\n```\n"), 500), width)
    assert all(len(line) <= width for line in out.splitlines())
    assert out.replace("\n", "").replace(" ", "").count("alpha") == 60


def test_theme_follows_display_theme():
    dark = render(answer("```python\nx = 1\n```\n"), 80, styles=True)
    apply_theme("light")
    light = render(answer("```python\nx = 1\n```\n"), 80, styles=True)
    assert dark != light
    assert "48;2;39;40;34" in dark  # monokai background
    assert "48;2;39;40;34" not in light


def test_live_view_numbers_blocks_like_the_final_answer():
    live = _LiveAnswer().update(TEXT)
    got = render(live, 80)
    assert "[1]" in got and "[2]" in got
    assert got.count("[1]") == 1 and got.count("[2]") == 1


def test_live_view_renders_a_finished_code_block_once(monkeypatch):
    seen: list[str] = []
    original = _LiveAnswer._render

    def spy(console, options, markdown_text, gap, first=1, trimmed=None):
        seen.append(markdown_text)
        return original(console, options, markdown_text, gap, first, trimmed)

    monkeypatch.setattr(_LiveAnswer, "_render", staticmethod(spy))
    text = "```python\na = 1\n```\n\nSecond paragraph\n\n```sh\nls\n"
    live = _LiveAnswer()
    console = Console(file=io.StringIO(), width=80, height=30, force_terminal=True, theme=THEME)
    start = text.index("```sh\n")
    console.print(live.update(text[: start + 6]))  # the first two blocks are settled now
    seen.clear()
    for end in range(start + 7, len(text) + 1):
        console.print(live.update(text[:end]))
    assert not any("a = 1" in s for s in seen)  # not drawn again
    assert any("ls" in s and "a = 1" not in s for s in seen)  # the open block alone
    assert "sh · 1 line · [2]" in render(live, 80)


def test_live_view_keeps_line_numbers_of_a_trimmed_open_block():
    code = "\n".join(f"v{i} = {i}" for i in range(1, 101))
    console = Console(
        file=io.StringIO(),
        width=80,
        height=10,
        legacy_windows=False,
        force_terminal=True,
        theme=THEME,
        record=True,
    )
    console.print(_LiveAnswer().update(f"```python\n{code}\n"))
    out = console.export_text()
    assert "python · 100 lines · [1]" in out
    assert re.search(r"^\s*100 v100 = 100", out, re.M)
    assert re.search(r"^\s*92 v92 = 92", out, re.M)


@pytest.fixture
def session(console_at):
    console = console_at(120)
    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    s = ChatSession(cfg)
    s.messages.append(Message("assistant", TEXT))
    return s, console


def test_copy_code_copies_last_block(session, monkeypatch):
    s, console = session
    copy = Mock()
    monkeypatch.setattr("kunji.chat.pyperclip.copy", copy)
    s.command("/copy code")
    copy.assert_called_once_with(LONG)
    assert "Copied code block [2] (sh)" in console.export_text(styles=False)


def test_copy_code_n_copies_that_block(session, monkeypatch):
    s, console = session
    copy = Mock()
    monkeypatch.setattr("kunji.chat.pyperclip.copy", copy)
    s.command("/copy code 1")
    copy.assert_called_once_with(SHORT)
    assert "Copied code block [1] (python)" in console.export_text(styles=False)


@pytest.mark.parametrize("arg", ["0", "3", "x", "-1"])
def test_copy_code_with_a_bad_number(session, monkeypatch, arg):
    s, console = session
    copy = Mock()
    monkeypatch.setattr("kunji.chat.pyperclip.copy", copy)
    s.command(f"/copy code {arg}")
    copy.assert_not_called()
    out = console.export_text(styles=False)
    assert f"There is no code block {arg}." in out
    assert "has 2" in out


def test_copy_code_without_code_blocks(console_at, monkeypatch):
    console = console_at(120)
    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    s = ChatSession(cfg)
    s.messages.append(Message("assistant", "just words"))
    copy = Mock()
    monkeypatch.setattr("kunji.chat.pyperclip.copy", copy)
    s.command("/copy code")
    copy.assert_not_called()
    assert "has no code blocks" in console.export_text(styles=False)


def test_copy_all_copies_the_whole_answer(session, monkeypatch):
    s, console = session
    copy = Mock()
    monkeypatch.setattr("kunji.chat.pyperclip.copy", copy)
    s.command("/copy all")
    copy.assert_called_once_with(TEXT)
    assert "Copied the latest assistant response" in console.export_text(styles=False)


def test_plain_copy_is_unchanged(session, monkeypatch):
    s, _ = session
    copy = Mock()
    monkeypatch.setattr("kunji.chat.pyperclip.copy", copy)
    s.command("/copy")
    copy.assert_called_once_with(TEXT)


def test_copy_unknown_option(session, monkeypatch):
    s, console = session
    copy = Mock()
    monkeypatch.setattr("kunji.chat.pyperclip.copy", copy)
    s.command("/copy nonsense")
    copy.assert_not_called()
    assert "Unknown option: nonsense" in console.export_text(styles=False)
