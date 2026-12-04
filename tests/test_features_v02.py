"""Saved prompts, chat history and file attachments."""

import json
import os
import subprocess

import httpx
import pytest
from typer.testing import CliRunner

from kunji import attachments, history, prompts
from kunji.cli import _rewrite_prompt_shortcut, app
from kunji.config import Config

runner = CliRunner()


# Prompts --------------------------------------------------------------------


def test_builtins_and_render():
    names = set(prompts.all_prompts())
    assert {
        "commit",
        "explain",
        "review",
        "fix",
        "summarize",
        "translate",
        "tests",
        "grammar",
        "docstring",
    } <= names
    grammar = prompts.render(prompts.get("@grammar"), "their going to the market tomorow")
    assert "their going to the market tomorow" in grammar
    assert "{input}" not in grammar
    assert "corrected text only" in grammar
    text = prompts.render(prompts.get("@explain"), "def f(): return {1: 2}")
    assert "def f(): return {1: 2}" in text  # braces survive (no str.format)
    assert "{input}" not in text
    doc = prompts.get("@docstring")
    assert doc.builtin
    text = prompts.render(doc, "def f(x):\n    return {x: 1}")
    assert "def f(x):\n    return {x: 1}" in text
    assert "{input}" not in text
    assert "logic" in text.lower()


def test_tests_prompt_in_builtins():
    p = prompts.get("tests")
    assert p.builtin
    assert p.description == "Generate unit tests for the supplied code using pytest"
    text = prompts.render(p, "def add(a, b): return a + b")
    assert "def add(a, b): return a + b" in text
    assert "{input}" not in text
    assert "pytest" in text.lower()


def test_render_requires_input():
    with pytest.raises(prompts.PromptError):
        prompts.render(prompts.get("explain"), "")


def test_user_prompt_overrides_and_parses_description():
    prompts.save("explain", "Explain like I'm five:\n\n{input}", "Simple explain")
    p = prompts.get("explain")
    assert not p.builtin and p.description == "Simple explain"
    assert prompts.render(p, "gravity").startswith("Explain like I'm five")
    assert prompts.remove("explain")
    assert prompts.get("explain").builtin


def test_template_without_input_appends_text():
    prompts.save("tone", "Rewrite politely.")
    assert prompts.render(prompts.get("tone"), "send it now").endswith("send it now")


def test_invalid_names():
    with pytest.raises(prompts.PromptError):
        prompts.save("Bad Name", "x")
    with pytest.raises(prompts.PromptError):
        prompts.get("does-not-exist")


def test_git_diff_in_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / "a.txt").write_text("hello\n")
    subprocess.run(["git", "add", "a.txt"], cwd=repo, check=True)
    text = prompts.render(prompts.get("commit"), "", cwd=repo)
    assert "+hello" in text and "```diff" in text


def test_git_diff_outside_repo(tmp_path):
    with pytest.raises(prompts.PromptError):
        prompts.git_diff(tmp_path)


def test_at_shortcut_rewrites_argv():
    assert _rewrite_prompt_shortcut(["kunji", "@commit", "-m", "x"]) == [
        "kunji",
        "run-prompt",
        "commit",
        "-m",
        "x",
    ]
    assert _rewrite_prompt_shortcut(["kunji", "chat"]) == ["kunji", "chat"]


def test_at_shortcut_after_root_options():
    assert _rewrite_prompt_shortcut(["kunji", "--plain", "@commit", "-m", "x"]) == [
        "kunji",
        "--plain",
        "run-prompt",
        "commit",
        "-m",
        "x",
    ]
    assert _rewrite_prompt_shortcut(["kunji", "-m", "@odd", "chat"]) == [
        "kunji",
        "-m",
        "@odd",
        "chat",
    ]


def test_prompts_cli_add_list_remove():
    added = runner.invoke(
        app,
        [
            "prompts",
            "add",
            "standup",
            "--text",
            "Turn into a standup update:\n{input}",
            "-d",
            "Standup",
        ],
    )
    assert added.exit_code == 0
    listed = runner.invoke(app, ["prompts"])
    assert "@standup" in listed.output and "@commit" in listed.output
    assert runner.invoke(app, ["prompts", "remove", "standup"]).exit_code == 0


def test_run_prompt_end_to_end(monkeypatch):
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200, content=b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n'
        )

    import kunji.engine as engine

    real = engine.make_provider
    monkeypatch.setattr(
        engine,
        "make_provider",
        lambda spec, **kw: real(spec, transport=httpx.MockTransport(handler)),
    )
    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    cfg.save()
    result = runner.invoke(app, ["run-prompt", "summarize", "a long text", "--raw"])
    assert result.exit_code == 0, result.output
    assert "ok" in result.output
    assert "a long text" in seen["body"]["messages"][-1]["content"]


# History --------------------------------------------------------------------


def test_history_save_find_search_delete():
    rec = history.new_record("openai:gpt-x")
    rec.messages = [
        {"role": "user", "content": "How do I reverse a list in Python?"},
        {"role": "assistant", "content": "Use reversed() or slicing [::-1]."},
    ]
    history.save(rec)
    assert rec.title.startswith("How do I reverse")
    assert history.find(rec.id[:4]).id == rec.id
    assert history.latest().id == rec.id
    hits = history.search("slicing")
    assert hits and "slicing" in hits[0].snippet
    assert "## You" in history.to_markdown(rec)
    history.delete(rec.id)
    assert history.list_all() == []
    with pytest.raises(history.HistoryError):
        history.find("zzz")


def test_history_cli():
    rec = history.new_record("groq:llama")
    rec.messages = [{"role": "user", "content": "hello there"}]
    history.save(rec)
    listed = runner.invoke(app, ["history"])
    assert rec.id in listed.output
    assert rec.id in runner.invoke(app, ["history", "search", "hello"]).output
    assert runner.invoke(app, ["history", "delete", rec.id]).exit_code == 0


def _saved_chat():
    rec = history.new_record("groq:llama")
    rec.system = "Be brief."
    rec.messages = [
        {"role": "user", "content": "Say नमस्ते"},
        {"role": "assistant", "content": "नमस्ते! 👋"},
    ]
    history.save(rec)
    return rec


def test_history_export_defaults_to_markdown(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rec = _saved_chat()

    result = runner.invoke(app, ["history", "export", rec.id])

    assert result.exit_code == 0, result.output
    text = (tmp_path / f"kunji-chat-{rec.id}.md").read_text(encoding="utf-8")
    assert "## You" in text
    assert "नमस्ते" in text
    assert not (tmp_path / f"kunji-chat-{rec.id}.json").exists()


def test_history_export_json_writes_the_whole_record(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rec = _saved_chat()

    result = runner.invoke(app, ["history", "export", rec.id[:4], "--format", "json"])

    assert result.exit_code == 0, result.output
    path = tmp_path / f"kunji-chat-{rec.id}.json"
    assert not (tmp_path / f"kunji-chat-{rec.id}.md").exists()
    raw = path.read_text(encoding="utf-8")
    assert "नमस्ते" in raw  # not \u-escaped
    data = json.loads(raw)
    assert data["id"] == rec.id
    assert data["model"] == "groq:llama"
    assert data["system"] == "Be brief."
    assert data["title"] == rec.title
    assert data["messages"] == rec.messages
    assert set(data) == {
        "id",
        "model",
        "created",
        "updated",
        "title",
        "system",
        "messages",
        "parent_id",
        "branch_at",
    }


def test_history_export_json_respects_output_and_short_flag(tmp_path):
    rec = _saved_chat()
    target = tmp_path / "chat.json"

    result = runner.invoke(app, ["history", "export", rec.id, "-f", "JSON", "-o", str(target)])

    assert result.exit_code == 0, result.output
    assert json.loads(target.read_text(encoding="utf-8"))["id"] == rec.id


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
@pytest.mark.parametrize("fmt", ["md", "json"])
def test_history_export_is_private_to_the_user(tmp_path, monkeypatch, fmt):
    monkeypatch.chdir(tmp_path)
    rec = _saved_chat()

    result = runner.invoke(app, ["history", "export", rec.id, "--format", fmt])

    assert result.exit_code == 0, result.output
    mode = (tmp_path / f"kunji-chat-{rec.id}.{fmt}").stat().st_mode & 0o777
    assert mode == 0o600


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_history_export_leaves_the_folder_and_an_existing_file_mode_alone(tmp_path, monkeypatch):
    folder = tmp_path / "shared"
    folder.mkdir()
    folder.chmod(0o755)
    target = folder / "chat.json"
    target.write_text("old", encoding="utf-8")
    target.chmod(0o644)
    rec = _saved_chat()

    result = runner.invoke(app, ["history", "export", rec.id, "-f", "json", "-o", str(target)])

    assert result.exit_code == 0, result.output
    assert json.loads(target.read_text(encoding="utf-8"))["id"] == rec.id
    assert target.stat().st_mode & 0o777 == 0o600
    assert folder.stat().st_mode & 0o777 == 0o755


@pytest.mark.skipif(os.name != "posix", reason="symbolic links")
def test_history_export_replaces_a_symlink_instead_of_writing_through_it(tmp_path):
    victim = tmp_path / "victim.txt"
    victim.write_text("keep me", encoding="utf-8")
    link = tmp_path / "chat.json"
    link.symlink_to(victim)
    rec = _saved_chat()

    result = runner.invoke(app, ["history", "export", rec.id, "-f", "json", "-o", str(link)])

    assert result.exit_code == 0, result.output
    assert victim.read_text(encoding="utf-8") == "keep me"
    assert not link.is_symlink()
    assert json.loads(link.read_text(encoding="utf-8"))["id"] == rec.id


def test_history_export_does_not_create_missing_folders(tmp_path):
    rec = _saved_chat()
    target = tmp_path / "missing" / "chat.md"

    result = runner.invoke(app, ["history", "export", rec.id, "-o", str(target)])

    assert result.exit_code != 0
    assert not target.parent.exists()


def test_history_export_rejects_unknown_format(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rec = _saved_chat()

    result = runner.invoke(app, ["history", "export", rec.id, "--format", "xml"])

    assert result.exit_code == 2
    assert "--format" in result.output
    assert "json" in result.output
    assert list(tmp_path.glob("kunji-chat-*")) == []


def test_home_history_menu_exports_markdown(tmp_path, monkeypatch):
    from kunji import home as home_mod

    monkeypatch.chdir(tmp_path)
    rec = _saved_chat()
    answers = iter([rec.id, "export"])
    monkeypatch.setattr(home_mod, "select", lambda *a, **k: next(answers))
    monkeypatch.setattr(home_mod.checkin, "check_updates_in_background", lambda cfg: None)

    home_mod.Home().do_history()

    text = (tmp_path / f"kunji-chat-{rec.id}.md").read_text(encoding="utf-8")
    assert "## You" in text
    assert not (tmp_path / f"kunji-chat-{rec.id}.json").exists()


def test_history_limit_rejects_zero_and_negative():
    result = runner.invoke(app, ["history", "--limit", "0"])
    assert result.exit_code == 2
    assert "limit must be greater than 0" in result.output.lower()
    result = runner.invoke(app, ["history", "--limit", "-5"])
    assert result.exit_code == 2
    assert "limit must be greater than 0" in result.output.lower()


def test_chat_session_saves_and_resumes(monkeypatch):
    from kunji.chat import ChatSession

    def handler(request):
        return httpx.Response(
            200, content=b'data: {"choices":[{"delta":{"content":"hi!"}}]}\n\ndata: [DONE]\n\n'
        )

    import kunji.engine as engine

    real = engine.make_provider
    monkeypatch.setattr(
        engine,
        "make_provider",
        lambda spec, **kw: real(spec, transport=httpx.MockTransport(handler)),
    )
    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    session = ChatSession(cfg)
    session.send("hello")
    assert session.record is not None
    saved = history.find(session.record.id)
    assert [m["role"] for m in saved.messages] == ["user", "assistant"]

    resumed = ChatSession(cfg, resume=saved)
    assert resumed.ref == "ollama:llama" and len(resumed.messages) == 2
    resumed.send("again")
    assert len(history.find(saved.id).messages) == 4


def test_history_can_be_turned_off(monkeypatch):
    from kunji.chat import ChatSession

    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    cfg.set("chat.history", False)
    session = ChatSession(cfg)
    from kunji.providers import Message

    session.messages = [Message("user", "x"), Message("assistant", "y")]
    session.save()
    assert history.list_all() == []


# Attachments ----------------------------------------------------------------


def test_attach_text_file(tmp_path):
    f = tmp_path / "main.py"
    f.write_text("print('hi')\n")
    a = attachments.load(str(f))
    out = attachments.with_files("what does this do?", [a])
    assert "```python" in out and "print('hi')" in out and out.startswith("what does")


def test_attach_rejects_binary_big_missing_and_dirs(tmp_path):
    (tmp_path / "x.bin").write_bytes(b"\x00\x01\x02")
    with pytest.raises(attachments.AttachmentError):
        attachments.load(str(tmp_path / "x.bin"))
    (tmp_path / "big.txt").write_text("a" * (attachments.MAX_FILE_BYTES + 1))
    with pytest.raises(attachments.AttachmentError):
        attachments.load(str(tmp_path / "big.txt"))
    with pytest.raises(attachments.AttachmentError):
        attachments.load(str(tmp_path / "nope.txt"))
    with pytest.raises(attachments.AttachmentError):
        attachments.load(str(tmp_path))


def test_attach_handles_backticks(tmp_path):
    f = tmp_path / "README.md"
    f.write_text("```bash\necho hi\n```\n")
    out = attachments.render([attachments.load(str(f))])
    assert out.count("````") == 2


def test_chat_file_command(tmp_path, console_at):
    from kunji.chat import ChatSession

    console_at(80)
    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    session = ChatSession(cfg)
    f = tmp_path / "notes.txt"
    f.write_text("todo: ship v0.2")
    session.command(f"/file {f}")
    assert len(session.pending) == 1
    session.command("/file clear")
    assert session.pending == []


# Home menu ------------------------------------------------------------------


def test_home_menu_choices_adapt_to_setup():
    from kunji.home import EXIT, Home

    home = Home()
    values = [getattr(c, "value", None) for c in home.main_choices()]
    assert values[0] == "add_provider" and EXIT in values and "chat" not in values
    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    cfg.save()
    home = Home()
    values = [getattr(c, "value", None) for c in home.main_choices()]
    assert values[0] == "chat" and "add_provider" not in values
    for value in values:
        if value and value.strip() and value != EXIT:
            assert hasattr(home, f"do_{value}"), value


@pytest.mark.parametrize("action, days", [("week", 7), ("month", 30)])
def test_home_usage_menu_shows_table_not_json(monkeypatch, action, days):
    from kunji import home as home_mod

    calls = []
    monkeypatch.setattr(home_mod, "select", lambda *a, **k: action)
    monkeypatch.setattr("kunji.cli.usage_cmd", lambda *a, **k: calls.append((a, k.get("as_json"))))
    monkeypatch.setattr(home_mod.checkin, "check_updates_in_background", lambda cfg: None)
    home_mod.Home().do_usage()
    assert calls == [((days,), False)]


@pytest.mark.parametrize("action", ["week", "month"])
def test_home_usage_menu_prints_table_not_csv(monkeypatch, capsys, action):
    from kunji import home as home_mod
    from kunji import usage

    usage.record("openai", "gpt-4o", 100, 50, 0.25)
    monkeypatch.setattr(home_mod, "select", lambda *a, **k: action)
    monkeypatch.setattr(home_mod.checkin, "check_updates_in_background", lambda cfg: None)
    home_mod.Home().do_usage()
    out = capsys.readouterr().out
    assert "Usage" in out and "gpt-4o" in out
    assert "input_tokens" not in out and "\r\n" not in out


def test_plain_kunji_without_tty_shows_welcome():
    result = runner.invoke(app, [])
    assert result.exit_code == 0 and "kunji keys add" in result.output
