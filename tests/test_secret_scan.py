"""Secret warning before sending (#222). Providers are mocked; nothing touches the network."""

import json

import httpx
import keyring
import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.output import DummyOutput
from typer.testing import CliRunner

import kunji.chat as chat_mod
import kunji.engine as engine
from kunji import attachments, history, secret_scan
from kunji.chat import ChatSession
from kunji.cli import app
from kunji.config import Config, ConfigError, validate_setting
from kunji.constants import KEYRING_SERVICE

runner = CliRunner()

OPENAI = "sk-" + "a1B2c3D4e5F6g7H8i9J0k1L2"
ANTHROPIC = "sk-ant-" + "api03-Zy9Xw8Vu7Ts6Rq5Po4Nm3"
GITHUB = "ghp_" + "A" * 36
GITHUB_PAT = "github_pat_" + "B1" * 15
AWS = "AKIA" + "ABCDEFGHIJKLMNOP"
SLACK = "xoxb-" + "1234567890-abcdefghij"
GOOGLE = "AIza" + "S" * 35
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dBjftJeZ4CVPmB92K27uhbUJU1p1r"
PEM = "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\nabc123\n-----END RSA PRIVATE KEY-----"


@pytest.mark.parametrize(
    "secret",
    [OPENAI, ANTHROPIC, GITHUB, GITHUB_PAT, AWS, SLACK, GOOGLE, JWT, PEM],
)
def test_known_formats_are_found(secret):
    found = secret_scan.scan(f"token = {secret}\n", "message")
    assert [f.value for f in found] == [secret]
    assert found[0].line == 1
    assert secret not in found[0].masked


def test_anthropic_key_is_one_finding_not_two():
    found = secret_scan.scan(ANTHROPIC, "message")
    assert len(found) == 1 and found[0].kind == "Anthropic key"


def test_line_numbers_and_plain_text():
    found = secret_scan.scan(f"hello\nworld\nKEY={AWS}", "x")
    assert found[0].line == 3
    assert secret_scan.scan("sk-short and ghp_nope and nothing to see", "x") == []


def test_stored_provider_key_is_found():
    keyring.set_password(KEYRING_SERVICE, "groq", "plainsecretvalue99")
    cfg = Config.load()
    known = secret_scan.known_keys(cfg)
    assert "plainsecretvalue99" in known
    found = secret_scan.scan("my key is plainsecretvalue99 ok", "message", known)
    assert [f.kind for f in found] == ["Your stored API key"]


def test_redact_text_removes_every_value():
    out = secret_scan.redact_text(f"a {OPENAI} b {AWS}\n{PEM}")
    assert OPENAI not in out and AWS not in out and "PRIVATE KEY" not in out
    assert out.count(secret_scan.REDACTED) == 3


def test_attachments_are_scanned_with_their_name(tmp_path):
    f = tmp_path / ".env"
    f.write_text(f"A=1\nTOKEN={GITHUB}\n")
    items = attachments.load_many([str(f)])
    found = secret_scan.scan_message("hi", items)
    assert found[0].source.endswith(".env") and found[0].line == 2
    clean = secret_scan.redact_attachments(items)
    assert GITHUB not in clean[0].text and GITHUB in items[0].text


@pytest.mark.parametrize("width", [40, 60, 80, 120, 200])
def test_card_is_masked_and_fits(console_at, width):
    console = console_at(width)
    console.print(secret_scan.card(secret_scan.scan(f"x\n{OPENAI}\n{AWS}", "notes.txt")))
    out = console.export_text()
    assert OPENAI not in out and AWS not in out
    assert "notes.txt:2" in out.replace("\n", "") or "notes.txt" in out
    assert all(len(line) <= width for line in out.splitlines())


def test_setting_defaults_on_and_validates():
    assert secret_scan.enabled(Config.load())
    validate_setting("security.secret_scan", False)
    with pytest.raises(ConfigError):
        validate_setting("security.secret_scan", "no")


# Chat ---------------------------------------------------------------------------------


@pytest.fixture
def sent(monkeypatch):
    bodies: list[str] = []

    def handler(request):
        bodies.append(request.content.decode())
        body = (
            'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n'
            'data: {"usage":{"prompt_tokens":10,"completion_tokens":5},"choices":[]}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=body.encode())

    real = engine.make_provider
    monkeypatch.setattr(
        engine,
        "make_provider",
        lambda spec, **kw: real(spec, transport=httpx.MockTransport(handler)),
    )
    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    cfg.set("chat.history", True)
    cfg.save()
    return bodies


def _choose(monkeypatch, value):
    shown = []

    def fake_pick(message, choices, default=None):
        shown.append([c.value for c in choices])
        return value

    monkeypatch.setattr(chat_mod, "pick", fake_pick)
    return shown


def test_cancel_sends_nothing(sent, monkeypatch, console_at):
    console = console_at(80)
    shown = _choose(monkeypatch, "cancel")
    session = ChatSession(Config.load())
    assert session.send(f"use {OPENAI}") is False
    assert sent == [] and session.messages == []
    assert shown == [["redact", "send", "cancel"]]
    assert OPENAI not in console.export_text()


def test_ctrl_c_in_the_prompt_cancels(sent, monkeypatch, console_at):
    console_at(80)
    _choose(monkeypatch, None)
    assert ChatSession(Config.load()).send(f"use {OPENAI}") is False
    assert sent == []


def test_redact_and_send(sent, monkeypatch, console_at):
    console = console_at(80)
    _choose(monkeypatch, "redact")
    session = ChatSession(Config.load())
    assert session.send(f"use {OPENAI} please") is True
    assert OPENAI not in sent[0] and secret_scan.REDACTED in sent[0]
    assert OPENAI not in session.messages[0].content
    assert OPENAI not in console.export_text()
    assert OPENAI not in json.dumps(history.find(session.record.id).messages)


def test_send_anyway_sends_but_history_and_screen_stay_masked(sent, monkeypatch, console_at):
    console = console_at(80)
    _choose(monkeypatch, "send")
    session = ChatSession(Config.load())
    assert session.send(f"use {OPENAI} please") is True
    assert OPENAI in sent[0]
    assert OPENAI not in console.export_text()
    saved = history.find(session.record.id)
    assert OPENAI not in json.dumps(saved.messages) and OPENAI not in saved.title


def test_attached_file_is_redacted(sent, monkeypatch, console_at, tmp_path):
    console_at(80)
    _choose(monkeypatch, "redact")
    f = tmp_path / "app.env"
    f.write_text(f"TOKEN={GITHUB}\n")
    session = ChatSession(Config.load())
    session.pending = attachments.load_many([str(f)])
    assert session.send("explain") is True
    assert GITHUB not in sent[0]
    assert session.pending == []


def test_clean_message_is_not_interrupted(sent, monkeypatch, console_at):
    console_at(80)
    monkeypatch.setattr(chat_mod, "pick", lambda *a, **k: pytest.fail("should not ask"))
    assert ChatSession(Config.load()).send("hello there") is True


def test_setting_off_skips_the_check(sent, monkeypatch, console_at):
    console_at(80)
    cfg = Config.load()
    cfg.set("security.secret_scan", False)
    cfg.save()
    monkeypatch.setattr(chat_mod, "pick", lambda *a, **k: pytest.fail("should not ask"))
    assert ChatSession(Config.load()).send(f"use {OPENAI}") is True
    assert OPENAI in sent[0]


# kunji ask ------------------------------------------------------------------------------


def test_ask_refuses_piped_secret_with_exit_2(sent):
    result = runner.invoke(app, ["ask", "what is this"], input=f"KEY={OPENAI}\n")
    assert result.exit_code == 2
    assert sent == []
    assert OPENAI not in result.output


def test_ask_refuses_secret_in_file(sent, tmp_path):
    f = tmp_path / "c.txt"
    f.write_text(f"x\n{AWS}\n")
    result = runner.invoke(app, ["ask", "-f", str(f), "explain"])
    assert result.exit_code == 2 and sent == []
    assert AWS not in result.output


def test_ask_allow_secrets_sends(sent):
    result = runner.invoke(app, ["ask", "--allow-secrets", "what is this"], input=f"{OPENAI}\n")
    assert result.exit_code == 0
    assert OPENAI in sent[0]


def test_ask_setting_off_sends(sent):
    cfg = Config.load()
    cfg.set("security.secret_scan", False)
    cfg.save()
    result = runner.invoke(app, ["ask", "what is this"], input=f"{OPENAI}\n")
    assert result.exit_code == 0 and OPENAI in sent[0]


def test_redact_covers_the_union_of_overlapping_matches():
    out = secret_scan.redact_text(f"a {SLACK}-{GITHUB} b")
    assert "A" * 10 not in out
    out = secret_scan.redact_text(f"x sk-{'a' * 20}{PEM} y")
    assert "MIIEowIBAAKCAQEA" not in out and "abc123" not in out


def test_ask_scans_the_attachment_it_sends(sent, tmp_path, monkeypatch):
    f = tmp_path / "log.txt"
    f.write_text(f"x\n{AWS}\n")
    real = attachments.load_many
    calls = []

    def load_many(files):
        calls.append(1)
        if len(calls) == 1:
            return real(files)
        f.write_text("rotated, nothing here\n")  # the file changes after the first read
        return real(files)

    monkeypatch.setattr(attachments, "load_many", load_many)
    result = runner.invoke(app, ["ask", "-f", str(f), "explain"])
    assert result.exit_code == 2 and sent == []


def test_input_history_does_not_keep_secrets(tmp_path):
    from kunji.ui.input import chat_prompt

    path = tmp_path / "history.txt"
    with create_app_session(output=DummyOutput()):  # no real console on Windows CI
        session = chat_prompt(
            str(path),
            lambda: [],
            lambda: [],
            scrub=lambda text: secret_scan.redact_text(text),
        )
    session.history.store_string(f"deploy with {OPENAI} please")
    session.history.store_string("an ordinary question")
    saved = path.read_text(encoding="utf-8")
    assert OPENAI not in saved
    assert "an ordinary question" in saved
