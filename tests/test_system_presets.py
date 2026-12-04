"""`/system @name` and `-s @name` use a saved prompt as the system prompt."""

from __future__ import annotations

import pytest
from prompt_toolkit.document import Document
from typer.testing import CliRunner

from kunji import prompts
from kunji.chat import ChatSession
from kunji.cli import app, resolve_system
from kunji.config import Config
from kunji.ui.input import SlashCompleter


@pytest.fixture
def session():
    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    return ChatSession(cfg)


def test_slash_system_uses_saved_prompt(session):
    prompts.save("reviewer", "You are a strict code reviewer.")
    session.cmd_system("@reviewer")
    assert session.system == "You are a strict code reviewer."
    assert session.system_source == "reviewer"


def test_builtin_prompts_are_looked_up(session):
    name = next(iter(prompts.BUILTIN))
    session.system = "keep me"
    session.cmd_system(f"@{name}")  # built-ins take input, so they are refused, not "not found"
    assert session.system == "keep me"
    with pytest.raises(prompts.PromptError, match="can't be a system prompt"):
        prompts.system_from_preset(f"@{name}")


@pytest.mark.parametrize("placeholder", ["{input}", "{git_diff}"])
def test_templates_with_placeholders_are_refused(session, placeholder):
    prompts.save("tmpl", f"Review this: {placeholder}")
    session.system = "keep me"
    session.cmd_system("@tmpl")
    assert session.system == "keep me"
    assert session.system_source is None


def test_unknown_preset_leaves_system_unchanged(session):
    session.system = "keep me"
    session.cmd_system("@nope")
    assert session.system == "keep me"


def test_plain_text_and_off_clear_source(session):
    prompts.save("reviewer", "Review.")
    session.cmd_system("@reviewer")
    session.cmd_system("Be brief.")
    assert (session.system, session.system_source) == ("Be brief.", None)
    session.cmd_system("@reviewer")
    session.cmd_system("off")
    assert (session.system, session.system_source) == ("", None)


def test_email_like_text_is_plain_text(session):
    session.cmd_system("@reviewer please be strict")
    assert session.system == "@reviewer please be strict"
    assert session.system_source is None


def test_no_arg_shows_source(session, console_at):
    console = console_at(120)
    prompts.save("reviewer", "Review.")
    session.cmd_system("@reviewer")
    session.cmd_system("")
    assert "(from @reviewer)" in console.export_text(styles=False, clear=False)


def test_resolve_system_expands_preset():
    prompts.save("reviewer", "Review it.")
    assert resolve_system("@reviewer", None) == "Review it."
    assert resolve_system("plain", None) == "plain"


def test_resolve_system_unknown_exits():
    import typer

    with pytest.raises(typer.Exit):
        resolve_system("@missing", None)


def test_ask_unknown_preset_exits_2():
    result = CliRunner().invoke(app, ["ask", "-s", "@missing", "hi"])
    assert result.exit_code == 2


def test_completion_after_system_at():
    comp = SlashCompleter(lambda: [], lambda: ["reviewer", "summary"])
    got = [c.text for c in comp.get_completions(Document("/system @re"), None)]
    assert got == ["@reviewer"]
