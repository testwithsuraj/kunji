"""kunji chat --no-history: one private chat without changing chat.history."""

import httpx
import pytest
from typer.testing import CliRunner

import kunji.cli as cli
import kunji.engine as engine
from kunji import chat as chat_module
from kunji import history
from kunji.chat import ChatSession
from kunji.cli import app
from kunji.config import Config, data_dir

runner = CliRunner()
HINT = "This chat won't be saved"


@pytest.fixture
def mocked_chat(monkeypatch):
    """Ollama chat with a mocked provider; ChatSession.run sends one message then returns."""

    def handler(request):
        return httpx.Response(
            200, content=b'data: {"choices":[{"delta":{"content":"hi!"}}]}\n\ndata: [DONE]\n\n'
        )

    real = engine.make_provider
    monkeypatch.setattr(
        engine,
        "make_provider",
        lambda spec, **kw: real(spec, transport=httpx.MockTransport(handler)),
    )
    monkeypatch.setattr(cli, "require_interactive", lambda *a, **k: None)
    monkeypatch.setattr(ChatSession, "run", lambda self: (self.header(), self.send("hello")))
    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    cfg.set("chat.history", True)
    cfg.save()


def chats_files():
    folder = data_dir() / "chats"
    return list(folder.rglob("*")) if folder.exists() else []


def test_flag_writes_nothing_even_with_history_enabled(mocked_chat):
    result = runner.invoke(app, ["chat", "--no-history"])
    assert result.exit_code == 0, result.output
    assert chats_files() == []
    assert history.list_all() == []
    assert Config.load().get("chat.history") is True  # setting untouched


def test_default_still_saves(mocked_chat):
    assert runner.invoke(app, ["chat"]).exit_code == 0
    assert len(history.list_all()) == 1


def test_direct_call_like_the_menu_still_saves(mocked_chat):
    cli.chat(model=None, system=None, resume=None, last=False, no_history=False)
    assert len(history.list_all()) == 1


def test_root_model_shortcut_still_saves(mocked_chat):
    assert runner.invoke(app, ["--model", "ollama:llama"]).exit_code == 0
    assert len(history.list_all()) == 1


@pytest.mark.parametrize("width", [40, 80, 140])
def test_header_hint_only_with_flag(mocked_chat, console_at, width):
    console = console_at(width)
    cfg = Config.load()
    ChatSession(cfg, no_history=True).header()
    text = " ".join(console.export_text().split())
    assert HINT in text
    console = console_at(width)
    ChatSession(cfg).header()
    assert HINT not in " ".join(console.export_text().split())


def test_resume_with_flag_leaves_saved_chat_untouched(mocked_chat):
    rec = history.new_record("ollama:llama")
    rec.messages = [{"role": "user", "content": "old"}, {"role": "assistant", "content": "x"}]
    history.save(rec)
    session = ChatSession(Config.load(), resume=history.find(rec.id), no_history=True)
    session.send("more")
    assert session.messages[-1].role == "assistant"
    assert len(history.find(rec.id).messages) == 2
    assert len(history.list_all()) == 1


def test_flag_produces_a_reply_and_writes_nothing(mocked_chat):
    session = ChatSession(Config.load(), no_history=True)
    session.send("hello")
    assert any(m.role == "assistant" for m in session.messages)
    assert chats_files() == []


@pytest.mark.parametrize("no_history", [True, False])
def test_input_history_file_only_without_flag(monkeypatch, no_history):
    seen = {}

    class FakeSession:
        def prompt(self, message, default=""):
            raise EOFError

    def fake_chat_prompt(history_file, *args, **kwargs):
        seen["file"] = history_file
        return FakeSession()

    monkeypatch.setattr(chat_module, "chat_prompt", fake_chat_prompt)
    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    cfg.save()
    ChatSession(Config.load(), no_history=no_history).run()
    if no_history:
        assert seen["file"] is None
        assert not (data_dir() / "history.txt").exists()
    else:
        assert seen["file"] == str(data_dir() / "history.txt")
