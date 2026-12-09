"""Tests verifying chat slash commands registry and documentation alignment."""

import re
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import urlsplit

import pyperclip

from kunji.chat import ChatSession
from kunji.config import Config
from kunji.providers import Message
from kunji.ui.input import SLASH_COMMANDS


def test_command_registry_exposed_and_valid():
    """Verify ChatSession exposes its registered commands without duplication."""
    commands = ChatSession.registered_commands()
    assert commands, "No commands registered in ChatSession"
    for cmd in commands:
        assert cmd.startswith("/"), f"Command {cmd} should start with '/'"
    # Verify exit commands and command handlers are accounted for
    for exit_cmd in ChatSession.EXIT_COMMANDS:
        assert exit_cmd in commands
    for handler_cmd in ChatSession.COMMAND_HANDLERS:
        assert handler_cmd in commands


def test_every_command_in_help_output(console_at):
    """Verify every registered command appears in the /help output and SLASH_COMMANDS."""
    commands = ChatSession.registered_commands()
    console = console_at(120)
    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    session = ChatSession(cfg)
    session.cmd_help("")
    help_output = console.export_text(styles=False, clear=False)

    for cmd in commands:
        # Match the command token ensuring boundaries so aliases like /q match accurately
        pattern = rf"(?<![a-zA-Z0-9_-]){re.escape(cmd)}(?![a-zA-Z0-9_-])"
        assert re.search(pattern, help_output), (
            f"Registered command {cmd} missing from /help output"
        )
        assert cmd in SLASH_COMMANDS, f"Registered command {cmd} missing from SLASH_COMMANDS"


def test_every_command_in_readme_in_chat_table():
    """Verify every registered command appears in the README.md 'In chat' table."""
    commands = ChatSession.registered_commands()
    readme_path = Path(__file__).resolve().parent.parent / "README.md"
    readme_text = readme_path.read_text(encoding="utf-8")

    assert "### In chat" in readme_text, "Missing '### In chat' section in README.md"
    in_chat_section = readme_text.split("### In chat", 1)[1].split("\n## ", 1)[0]

    for cmd in commands:
        pattern = rf"(?<![a-zA-Z0-9_-]){re.escape(cmd)}(?![a-zA-Z0-9_-])"
        assert re.search(pattern, in_chat_section), (
            f"Registered command {cmd} missing from README.md 'In chat' table"
        )


def test_aliases_behavior():
    """Verify command aliases map to expected behavior."""
    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    session = ChatSession(cfg)

    # Exit aliases
    for cmd in ("/exit", "/quit", "/q"):
        assert session.command(cmd) == "exit"

    # Clear / new aliases map to same handler
    assert ChatSession.COMMAND_HANDLERS["/clear"] == ChatSession.COMMAND_HANDLERS["/new"]


def test_copy_uses_latest_assistant_response(console_at, monkeypatch):
    console = console_at(120)
    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    session = ChatSession(cfg)
    session.messages.extend(
        [
            Message("assistant", "Older reply"),
            Message("assistant", "Latest reply"),
            Message("user", "Follow-up question"),
        ]
    )
    copy = Mock()
    monkeypatch.setattr("kunji.chat.pyperclip.copy", copy)

    session.command("/copy")

    copy.assert_called_once_with("Latest reply")
    assert "Copied the latest assistant response" in console.export_text(styles=False)


def test_copy_without_assistant_response(console_at, monkeypatch):
    console = console_at(120)
    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    session = ChatSession(cfg)
    copy = Mock()
    monkeypatch.setattr("kunji.chat.pyperclip.copy", copy)

    session.command("/copy")

    copy.assert_not_called()
    assert "No response to copy yet." in console.export_text(styles=False)


def test_copy_handles_unavailable_clipboard(console_at, monkeypatch):
    console = console_at(120)
    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    session = ChatSession(cfg)
    session.messages.append(Message("assistant", "Latest reply"))
    copy = Mock(side_effect=pyperclip.PyperclipException("Clipboard unavailable"))
    monkeypatch.setattr("kunji.chat.pyperclip.copy", copy)

    session.command("/copy")

    copy.assert_called_once_with("Latest reply")
    output = console.export_text(styles=False)
    assert "Could not copy to the clipboard." in output
    assert "Copied the latest assistant response" not in output


def _retry_session(monkeypatch, seen, status=200):
    import httpx

    import kunji.engine as engine

    def handler(request):
        seen.append(str(request.url))
        if status != 200:
            return httpx.Response(status, json={"error": {"message": "model not found"}})
        return httpx.Response(
            200, content=b'data: {"choices":[{"delta":{"content":"again"}}]}\n\ndata: [DONE]\n\n'
        )

    real = engine.make_provider
    monkeypatch.setattr(
        engine,
        "make_provider",
        lambda spec, **kw: real(spec, transport=httpx.MockTransport(handler)),
    )
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    session = ChatSession(cfg)
    session.messages = [Message("user", "hi"), Message("assistant", "old")]
    return session


def test_retry_with_model_answers_once_with_it(console_at, monkeypatch):
    from kunji import usage

    console = console_at(120)
    seen = []
    session = _retry_session(monkeypatch, seen)
    session.command("/retry groq:llama-3.3-70b-versatile")
    assert [m.content for m in session.messages] == ["hi", "again"]
    assert urlsplit(seen[0]).hostname == "api.groq.com"
    assert "llama-3.3-70b-versatile" in console.export_text(styles=False, clear=False)
    assert usage.spent_today_usd("groq") is not None
    assert session.ref == "ollama:llama"  # back to the current model
    session.command("/retry")
    assert urlsplit(seen[1]).hostname != "api.groq.com"


def test_retry_with_bad_model_changes_nothing(console_at, monkeypatch):
    console = console_at(120)
    seen = []
    session = _retry_session(monkeypatch, seen)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    for arg in ("nonsense:x", "openai:gpt-4o"):
        session.command("/retry " + arg)
    assert [m.content for m in session.messages] == ["hi", "old"]
    assert seen == []
    assert "No API key" in console.export_text(styles=False, clear=False)


def test_retry_rejected_model_keeps_question_and_answer(console_at, monkeypatch):
    console = console_at(120)
    seen = []
    session = _retry_session(monkeypatch, seen, status=404)
    session.known_tokens, session.known_messages, session.known_ref = 50, 2, "ollama:llama"
    session.command("/retry groq:does-not-exist")
    assert seen  # the provider was asked and refused
    assert [(m.role, m.content) for m in session.messages] == [("user", "hi"), ("assistant", "old")]
    assert (session.known_tokens, session.known_messages, session.known_ref) == (
        50,
        2,
        "ollama:llama",
    )
    assert "Nothing was sent" in console.export_text(styles=False, clear=False)


def test_plain_retry_failure_keeps_question_and_answer(console_at, monkeypatch):
    console_at(120)
    session = _retry_session(monkeypatch, [], status=404)
    session.command("/retry")
    assert [(m.role, m.content) for m in session.messages] == [("user", "hi"), ("assistant", "old")]


def test_retry_blocked_by_budget_changes_nothing(console_at, monkeypatch):
    from kunji import usage

    console = console_at(120)
    seen = []
    session = _retry_session(monkeypatch, seen)
    session.cfg.set("budget.daily", {"groq": 1})
    monkeypatch.setattr(usage, "spent_today_usd", lambda provider=None: 5.0)
    session.command("/retry groq:llama-3.3-70b-versatile")
    assert seen == []
    assert [(m.role, m.content) for m in session.messages] == [("user", "hi"), ("assistant", "old")]
    assert "Daily budget reached" in console.export_text(styles=False, clear=False)


def test_retry_completes_model_names():
    from prompt_toolkit.completion import CompleteEvent
    from prompt_toolkit.document import Document

    from kunji.ui.input import SlashCompleter

    completer = SlashCompleter(lambda: ["groq:llama-3.3-70b-versatile"], lambda: [])
    got = list(completer.get_completions(Document("/retry groq"), CompleteEvent()))
    assert [c.text for c in got] == ["groq:llama-3.3-70b-versatile"]


def _toolbar_session(n_files: int) -> ChatSession:
    from pathlib import Path

    from kunji.attachments import Attachment

    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    session = ChatSession(cfg)
    session.pending = [Attachment(Path(f"f{i}.py"), "x", 1) for i in range(n_files)]
    return session


def test_toolbar_shows_pending_files_only_when_present():
    assert "file" not in _toolbar_session(0).toolbar_text(width=120)
    assert "\U0001f4ce 1 file  ·" in _toolbar_session(1).toolbar_text(width=120)
    assert "\U0001f4ce 2 files  ·  /help" in _toolbar_session(2).toolbar_text(width=120)


def test_toolbar_keeps_files_on_narrow_terminals():
    from rich.cells import cell_len

    session = _toolbar_session(2)
    line = session.toolbar_text(width=40)
    assert cell_len(line) <= 40
    assert "2 files" in line and session.ref in line
    assert "/help" not in line
    assert cell_len(_toolbar_session(0).toolbar_text(width=40)) <= 40


def test_toolbar_shortens_long_model_names_at_every_width():
    from rich.cells import cell_len

    from kunji.attachments import Attachment

    ref = "groq:llama-3.3-70b-versatile"
    for n_files in (0, 2):
        session = _toolbar_session(n_files)
        session.cfg.set("default_model", ref)
        session = ChatSession(session.cfg)
        session.pending = [Attachment(Path(f"f{i}.py"), "x", 1) for i in range(n_files)]
        for width in range(40, 201):
            line = session.toolbar_text(width=width)
            assert cell_len(line) <= width, (width, line)
            if n_files:
                assert f"{n_files} files" in line
        narrow = session.toolbar_text(width=40)
        assert narrow.strip().startswith("groq:")
        assert ("…" in narrow) == bool(n_files)
        assert ref in session.toolbar_text(width=200)


def _budget_session(monkeypatch, spent_usd, limits=None, provider_spent=None):
    from kunji import usage

    monkeypatch.delenv("NO_COLOR", raising=False)
    session = _toolbar_session(0)
    session.cfg.set("budget.daily", {"all": 2} if limits is None else limits)
    monkeypatch.setattr(
        usage,
        "spent_today_usd",
        lambda provider=None: (
            provider_spent if provider and provider_spent is not None else spent_usd
        ),
    )
    return session


def test_toolbar_budget_bar_text_and_colours(monkeypatch):
    cases = [
        (0.0, "▱" * 10, "0%", "class:bar-ok"),
        (1.7, "▰" * 9 + "▱", "85%", "class:bar-warn"),
        (2.0, "▰" * 10, "100%", "class:bar-error"),
        (0.38, "▰▰" + "▱" * 8, "19%", "class:bar-ok"),
    ]
    for spent, glyphs, pct, cls in cases:
        session = _budget_session(monkeypatch, spent)
        fragments = session.toolbar(width=120)
        text = session.toolbar_text(width=120)
        assert f"{glyphs} {pct} of $2.00  ·  /help" in text, text
        assert (cls, pct) in fragments


def test_toolbar_budget_bar_caps_over_budget(monkeypatch):
    session = _budget_session(monkeypatch, 2.4)
    text = session.toolbar_text(width=120)
    assert "▰" * 10 + " 120% of $2.00" in text
    assert "▱" not in text


def test_toolbar_budget_bar_just_under_full_is_not_full(monkeypatch):
    text = _budget_session(monkeypatch, 1.999).toolbar_text(width=120)
    assert "▰" * 9 + "▱ 99% of $2.00" in text


def test_toolbar_budget_uses_display_currency(monkeypatch):
    session = _budget_session(monkeypatch, 1.0, {"all": 200})
    session.cfg.set("display.currency", "INR")
    session.cfg.set("display.usd_rate", 100)
    text = session.toolbar_text(width=120)
    assert "50% of ₹200" in text, text


def test_toolbar_budget_picks_the_stricter_scope(monkeypatch):
    session = _budget_session(monkeypatch, 1.0, {"all": 10, "ollama": 1}, provider_spent=0.9)
    assert "90% of $1.00" in session.toolbar_text(width=120)
    session = _budget_session(monkeypatch, 9.0, {"all": 10, "ollama": 100}, provider_spent=0.9)
    assert "90% of $10.00" in session.toolbar_text(width=120)


def test_toolbar_budget_tie_on_state_shows_highest_ratio(monkeypatch):
    session = _budget_session(monkeypatch, 7.5, {"all": 10, "ollama": 10}, provider_spent=1.0)
    text = session.toolbar_text(width=120)
    assert "▰" * 8 + "▱▱ 75% of $10.00" in text, text


def test_toolbar_budget_non_finite_spend_falls_back_to_text(monkeypatch):
    for bad in (float("inf"), float("nan")):
        session = _budget_session(monkeypatch, bad)
        assert "today" in session.toolbar_text(width=120)
        assert "▰" not in session.toolbar_text(width=120)
        assert "?" in session.toolbar_text(width=40) or "today" in session.toolbar_text(width=40)
        for w in (120, 60, 40, 30, 20):
            session.toolbar(width=w)


def test_toolbar_without_budget_keeps_today_text(monkeypatch):
    session = _budget_session(monkeypatch, 0.38, {})
    text = session.toolbar_text(width=120)
    assert "today $0.38" in text and "▰" not in text and "▱" not in text


def test_toolbar_no_color_uses_plain_text(monkeypatch):
    session = _budget_session(monkeypatch, 0.38)
    monkeypatch.setenv("NO_COLOR", "1")
    text = session.toolbar_text(width=120)
    assert "today $0.38 / $2.00" in text and "▰" not in text
    monkeypatch.setenv("NO_COLOR", "")
    assert "▰" in session.toolbar_text(width=120)


def test_toolbar_budget_degrades_at_every_width(monkeypatch):
    from rich.cells import cell_len

    for n_files in (0, 2):
        session = _budget_session(monkeypatch, 1.7)
        session.pending = _toolbar_session(n_files).pending
        for width in range(40, 201):
            text = session.toolbar_text(width=width)
            assert cell_len(text) <= width, (width, text)
            assert session.ref in text
            if n_files:
                assert "2 files" in text
        wide = session.toolbar_text(width=200)
        assert "▰" in wide and "/help" in wide
        mid = session.toolbar_text(width=50 if not n_files else 58)
        assert "▰" in mid and "/help" not in mid
        narrow = session.toolbar_text(width=40)
        assert "▰" not in narrow and "/help" not in narrow
        assert ("$2.00" in narrow) == (not n_files)


def test_toolbar_fragments_work_as_prompt_toolkit_toolbar(monkeypatch):
    from prompt_toolkit.formatted_text import to_formatted_text

    from kunji.ui.input import prompt_style

    fragments = to_formatted_text(_budget_session(monkeypatch, 1.7).toolbar(width=120))
    assert fragments
    names = {name for rule, _ in prompt_style().style_rules for name in [rule]}
    for style, _ in fragments:
        assert style.removeprefix("class:") in names


def test_toolbar_budget_falls_back_to_percent_then_nothing(monkeypatch):
    session = _budget_session(monkeypatch, 1.7)
    session.cfg.set("default_model", "anthropic:claude-sonnet-4-5")
    session = ChatSession(session.cfg)
    fragments = session.toolbar(width=40)
    assert (("class:bar-warn", "85%")) in fragments
    assert session.toolbar_text(width=40) == f" {session.ref}  ·  85%"
    assert "%" not in session.toolbar_text(width=32)
