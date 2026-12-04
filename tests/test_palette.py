"""Ctrl+K command palette: matcher, item collection, speed and key binding."""

import asyncio
import time

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from kunji import history
from kunji.ui import palette as pal
from kunji.ui.input import SLASH_COMMANDS, PaletteRequested, chat_prompt

CTRL_K = "\x0b"
CTRL_R = "\x12"


def _items(models=()):
    return pal.collect_items(
        SLASH_COMMANDS,
        {"explain": "Explain code", "commit": "Write a commit message"},
        models,
        {"fast": "groq:llama"},
        [("abc123", "Planning a trip", "openai:gpt-4o")],
    )


def test_fuzzy_needs_letters_in_order():
    assert pal.fuzzy_score("mdl", "/model") is not None
    assert pal.fuzzy_score("ldm", "/model") is None
    assert pal.fuzzy_score("", "anything") == 0


def test_fuzzy_prefers_prefix_and_consecutive_letters():
    assert pal.fuzzy_score("mod", "/model") > pal.fuzzy_score("mod", "/more-or-dull")


def test_filter_ranks_best_first_and_keeps_order_when_empty():
    items = _items()
    assert [i.label for i in pal.filter_items(items, "")] == [i.label for i in items]
    assert pal.filter_items(items, "mdl")[0].label in {"/model", "/models"}
    assert pal.filter_items(items, "zzzzqq") == []


def test_filter_matches_description_words():
    found = pal.filter_items(_items(), "clipboard")
    assert [i.label for i in found] == ["/copy"]


def test_collect_items_kinds_and_actions():
    items = {i.label: i for i in _items(["openai:gpt-4o", "fast"])}
    assert items["/help"].run and items["/help"].text == "/help"
    assert not items["/model"].run  # needs an argument
    assert items["/exit"].shortcut == "ctrl+d"
    assert items["/history"].shortcut == ""  # ctrl+r searches typed input, it is not /history
    assert items["@explain"].kind == "prompt" and not items["@explain"].run
    assert items["@explain"].text == "@explain "
    assert items["fast"].kind == "alias" and items["fast"].text == "/model fast"
    assert items["openai:gpt-4o"].kind == "model" and items["openai:gpt-4o"].run
    assert items["Planning a trip"].kind == "chat"
    assert "gpt-4o" in items["Planning a trip"].description
    # an alias is not listed a second time as a model
    assert [i.kind for i in _items(["fast"]) if i.label == "fast"] == ["alias"]


def test_opens_fast_with_500_models():
    models = [f"prov{n % 20}:model-{n}" for n in range(600)]
    best = 1.0
    for _ in range(5):
        with create_app_session(output=DummyOutput()):  # no real console on Windows CI
            start = time.perf_counter()
            items = _items(models)
            found = pal.filter_items(items, "mod5")
            pal.render_rows(found, 0, 80)
            pal.build_palette(items)
            best = min(best, time.perf_counter() - start)
    assert found
    assert best < 0.1  # best of five, so a busy CI machine does not flake it


@pytest.mark.parametrize("width", [20, 40, 80, 200])
def test_rows_fit_width_and_mark_current(width):
    rows = pal.render_rows(_items([f"openai:model-{n}" for n in range(30)]), 3, width)
    text = "".join(part for _, part in rows)
    lines = text.split("\n")
    assert len(lines) == pal.MAX_ROWS
    assert all(pal.cell_len(line) <= max(width, 20) for line in lines)
    assert sum(line.startswith("❯ ") for line in lines) == 1


def test_rows_scroll_to_selection():
    items = _items([f"openai:model-{n}" for n in range(30)])
    text = "".join(p for _, p in pal.render_rows(items, len(items) - 1, 80))
    assert text.split("\n")[-1].startswith("❯ ")


def test_rows_empty_message():
    assert "Nothing matches" in "".join(p for _, p in pal.render_rows([], 0, 80))


def _run_palette(keys, items):
    async def run():
        with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
            app = pal.build_palette(items)
            task = asyncio.ensure_future(app.run_async())
            await asyncio.sleep(0.05)
            pipe.send_text(keys)
            return await task

    return asyncio.run(run())


def test_overlay_enter_returns_best_match():
    chosen = _run_palette("exp\r", _items())
    assert chosen is not None and chosen.label == "@explain"


def test_overlay_arrows_move_selection():
    first = _run_palette("\r", _items())
    second = _run_palette("\x1b[B\r", _items())
    assert first.label == "/help" and second.label == "/model"


def test_overlay_escape_closes_without_choice():
    assert _run_palette("exp\x1b", _items()) is None


def test_overlay_enter_with_no_match_returns_none():
    assert _run_palette("zzzzqq\r", _items()) is None


def _prompt_with(keys):
    async def run():
        with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
            session = chat_prompt(None, lambda: [], lambda: [])
            task = asyncio.ensure_future(session.prompt_async())
            await asyncio.sleep(0.05)
            pipe.send_text(keys)
            return await task

    return asyncio.run(run())


def test_ctrl_k_requests_palette_and_keeps_typed_text(monkeypatch):
    monkeypatch.setattr(pal, "palette_available", lambda: True)
    with pytest.raises(PaletteRequested) as caught:
        _prompt_with(f"hello{CTRL_K}")
    assert caught.value.text == "hello"


def test_ctrl_k_is_ignored_during_history_search(monkeypatch):
    monkeypatch.setattr(pal, "palette_available", lambda: True)
    assert _prompt_with(f"hello{CTRL_R}abc{CTRL_K}\r\r") == "hello"


def test_ctrl_k_does_nothing_without_a_terminal(monkeypatch):
    monkeypatch.setattr(pal, "palette_available", lambda: False)
    assert _prompt_with(f"hello{CTRL_K}\r") == "hello"


def test_palette_unavailable_on_dumb_terminal(monkeypatch):
    monkeypatch.setenv("TERM", "dumb")
    assert pal.palette_available() is False


def test_recent_chats_newest_first_and_limited(tmp_path, monkeypatch):
    monkeypatch.setenv("KUNJI_HOME", str(tmp_path))
    for n in range(12):
        record = history.new_record("openai:gpt-4o")
        record.title = f"chat {n}"
        record.updated = 1000 + n
        history.save(record)
    got = history.recent(5)
    assert len(got) == 5
    assert [r.updated for r in got] == sorted((r.updated for r in got), reverse=True)


def _run_chat(monkeypatch, steps, choices):
    """Drive ChatSession.run: `steps` are prompt results (str, or PaletteRequested/EOFError)."""
    from kunji import chat as chat_module
    from kunji.chat import ChatSession
    from kunji.config import Config

    defaults, ran = [], []

    class FakeSession:
        def prompt(self, message, default=""):
            defaults.append(default)
            step = steps.pop(0)
            if isinstance(step, BaseException):
                raise step
            return step

    monkeypatch.setattr(chat_module, "chat_prompt", lambda *a, **k: FakeSession())
    monkeypatch.setattr(chat_module, "open_palette", lambda items: choices.pop(0))
    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    cfg.save()
    session = ChatSession(Config.load())
    monkeypatch.setattr(session, "command", lambda line: ran.append(line))
    session.run()
    return defaults, ran


def test_chat_runs_chosen_command(monkeypatch):
    run_it = pal.Item("command", "/cost", "", "/cost", True)
    defaults, ran = _run_chat(monkeypatch, [PaletteRequested("half"), EOFError()], [run_it])
    assert ran == ["/cost"]
    assert defaults == ["", ""]


def test_chat_inserts_chosen_prompt_into_input(monkeypatch):
    insert = pal.Item("prompt", "@explain", "", "@explain ", False)
    defaults, ran = _run_chat(monkeypatch, [PaletteRequested("x"), EOFError()], [insert])
    assert ran == [] and defaults == ["", "@explain "]


def test_chat_escape_restores_typed_text(monkeypatch):
    defaults, ran = _run_chat(monkeypatch, [PaletteRequested("half typed"), EOFError()], [None])
    assert ran == [] and defaults == ["", "half typed"]
