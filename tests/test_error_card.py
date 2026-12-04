"""Every provider failure renders as an ErrorCard: title, reason, a Try line, redacted details."""

import io
import re

import httpx
import pytest
from typer.testing import CliRunner

from kunji import i18n, usage
from kunji.chat import ChatSession, save_models_cache
from kunji.cli import app
from kunji.config import Config
from kunji.engine import stream_turn
from kunji.errors import kind_of, provider_error_card
from kunji.providers import BUILTIN, Message, ProviderError
from kunji.ui import ErrorCard

WIDTHS = [40, 80, 200]
KEY = "sk-secret-123456789"
OPENAI = BUILTIN["openai"]


@pytest.fixture(autouse=True)
def _openai_key(isolated, monkeypatch):
    """A key so requests reach the mock transport (conftest clears real keys)."""
    monkeypatch.setenv("OPENAI_API_KEY", KEY)


def _plain(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def _flat(console) -> str:
    return " ".join(console.export_text(styles=False, clear=False).split())


def _lines(console) -> list[str]:
    return console.export_text(styles=False, clear=False).splitlines()


def fail_with(status=None, body="", headers=None, exc=None, spec=OPENAI, model="gpt-4o"):
    """The real ProviderError a provider raises for this response, via httpx.MockTransport."""

    def handler(request):
        if exc is not None:
            raise exc("boom " + KEY, request=request)
        return httpx.Response(status, text=body, headers=headers or {})

    cfg = Config.load()
    with pytest.raises(ProviderError) as info:
        stream_turn(
            cfg,
            spec,
            model,
            [Message("user", "hi")],
            transport=httpx.MockTransport(handler),
            record=False,
        )
    return info.value


CASES = [
    # id, kwargs, expected kind, title, try command
    (
        "auth",
        dict(status=401, body='{"error": {"message": "bad key"}}'),
        "auth",
        "Key rejected",
        "kunji keys add openai",
    ),
    (
        "forbidden",
        dict(status=403, body="nope"),
        "auth",
        "Key rejected",
        "kunji keys add openai",
    ),
    (
        "notfound",
        dict(status=404, body='{"error": {"message": "no such model"}}'),
        "notfound",
        "Model not found",
        "kunji models openai",
    ),
    (
        "rate",
        dict(status=429, body="slow down", headers={"retry-after": "30"}),
        "rate",
        "Rate limit reached",
        "kunji config set fallback",
    ),
    (
        "credits402",
        dict(status=402, body='{"error": {"message": "payment required"}}'),
        "credits",
        "Out of credits",
        "kunji keys add openai",
    ),
    (
        "credits429",
        dict(status=429, body='{"error": {"code": "insufficient_quota", "message": "quota"}}'),
        "credits",
        "Out of credits",
        "kunji keys add openai",
    ),
    (
        "context",
        dict(
            status=400,
            body='{"error": {"message": "maximum context length is 8192 tokens"}}',
        ),
        "context",
        "Conversation too long",
        "kunji models openai",
    ),
    (
        "read_timeout",
        dict(exc=httpx.ReadTimeout),
        "timeout",
        "No answer in time",
        "kunji config set network.timeout 360",
    ),
    (
        "connect_timeout",
        dict(exc=httpx.ConnectTimeout),
        "timeout",
        "No answer in time",
        "kunji config set network.connect_timeout 60",
    ),
    (
        "dns",
        dict(exc=lambda msg, request: httpx.ConnectError("Name or service not known " + KEY)),
        "dns",
        "Cannot find the server",
        "kunji doctor",
    ),
    (
        "proxy",
        dict(exc=lambda msg, request: httpx.ProxyError("proxy refused " + KEY)),
        "proxy",
        "Proxy problem",
        "kunji config set network.proxy",
    ),
    (
        "network",
        dict(exc=lambda msg, request: httpx.ConnectError("refused " + KEY)),
        "network",
        "Cannot connect",
        "kunji doctor",
    ),
    (
        "server",
        dict(status=503, body="down"),
        "server",
        "Provider error",
        "kunji doctor",
    ),
    (
        "other",
        dict(status=418, body="teapot"),
        "other",
        "Request failed",
        None,
    ),
]


@pytest.mark.parametrize("width", WIDTHS)
@pytest.mark.parametrize("case", CASES, ids=[c[0] for c in CASES])
def test_provider_error_card_at_every_width(console_at, case, width):
    _, kwargs, kind, title, command = case
    exc = fail_with(**kwargs)
    assert kind_of(exc) == kind
    console = console_at(width)
    console.print(provider_error_card(exc, spec=OPENAI, model="gpt-4o", secret=KEY))
    for line in _lines(console):
        assert len(line) <= width, f"overflow at {width}: {line!r}"
    text = _flat(console)
    assert f"✗ {title}" in text
    assert KEY not in console.export_text(clear=False)
    if command:
        assert "Try" in text
        # a command wraps at narrow widths, so compare without line breaks
        joined = re.sub(r"[\s\u2500-\u257f]", "", console.export_text(styles=False, clear=False))
        assert "".join(command.split()) in joined


def test_details_are_redacted(console_at):
    exc = fail_with(status=401, body='{"error": {"message": "bad ' + KEY + '"}}')
    console = console_at(120)
    # Even a raw message that still holds the key is masked before display.
    raw = ProviderError("OpenAI rejected " + KEY, status=401)
    console.print(provider_error_card(raw, spec=OPENAI, secret=KEY))
    console.print(provider_error_card(exc, spec=OPENAI, secret=KEY))
    out = console.export_text(clear=False)
    assert KEY not in out
    assert "Details" in out


def test_rate_limit_shows_the_wait(console_at):
    console = console_at(80)
    exc = fail_with(status=429, body="slow", headers={"retry-after": "30"})
    console.print(provider_error_card(exc, spec=OPENAI, in_chat=True))
    text = _flat(console)
    assert "Wait 30 s" in text
    assert "/retry" not in text  # the failed question is already dropped from the chat


def test_model_not_found_suggests_close_matches(console_at):
    save_models_cache("openai", ["gpt-4o", "gpt-4o-mini", "o3", "text-embedding-3-small"])
    exc = fail_with(status=404, body="no such model", model="gpt-4o-minni")
    assert exc.extra["model"] == "gpt-4o-minni"
    console = console_at(120)
    console.print(provider_error_card(exc, spec=OPENAI, in_chat=True))
    text = _flat(console)
    assert "gpt-4o-mini" in text
    assert "/model openai:gpt-4o-mini" in text


def test_model_not_found_in_chat_lists_the_current_models(console_at):
    exc = fail_with(status=404, body="no such model", model="zzz")
    console = console_at(120)
    console.print(provider_error_card(exc, spec=OPENAI, in_chat=True))
    assert re.search(r"/models(\s|$)", _flat(console))
    assert "/models openai" not in _flat(console)  # /models takes a name filter, not a provider


def test_server_error_in_chat_does_not_suggest_retry(console_at):
    exc = fail_with(status=503, body="down")
    console = console_at(100)
    console.print(provider_error_card(exc, spec=OPENAI, in_chat=True))
    assert "/retry" not in _flat(console)


def test_forbidden_with_a_quota_code_is_a_credits_error():
    body = '{"error": {"code": "insufficient_quota", "message": "You exceeded your quota"}}'
    assert kind_of(fail_with(status=403, body=body)) == "credits"


def test_error_body_that_fails_to_read_still_gives_a_provider_error():
    class Broken(httpx.SyncByteStream):
        def __iter__(self):
            raise httpx.ReadError("connection dropped")

    response = httpx.Response(503, stream=Broken())
    from kunji.providers import make_provider

    with make_provider(OPENAI, api_key=KEY) as provider:
        exc = provider._error_from_response(response)
    assert exc.status == 503


def test_card_without_spec_uses_the_provider_on_the_error(console_at):
    exc = fail_with(status=401, body="no")
    console = console_at(80)
    console.print(provider_error_card(exc))
    assert "kunji keys add openai" in _flat(console)


def test_context_too_long_in_chat_suggests_new_not_undo(console_at):
    exc = fail_with(status=400, body="This model's maximum context length is 8192 tokens")
    console = console_at(100)
    console.print(provider_error_card(exc, spec=OPENAI, in_chat=True))
    text = _flat(console)
    assert "/new" in text
    assert "/undo" not in text  # it would delete the previous, successful answer


def test_card_is_translated(console_at):
    exc = fail_with(status=401, body="no")
    console = console_at(80)
    i18n.set_language("hi")
    try:
        console.print(provider_error_card(exc, spec=OPENAI))
    finally:
        i18n.set_language("en")
    text = _flat(console)
    assert "Key स्वीकार नहीं हुई" in text
    assert "आज़माएँ" in text
    assert "kunji keys add openai" in text


@pytest.mark.parametrize("width", WIDTHS)
def test_plain_card_renders_without_optional_parts(console_at, width):
    console = console_at(width)
    console.print(ErrorCard("Something broke"))
    assert "✗ Something broke" in _flat(console)
    assert "Try" not in _flat(console)


# Call sites ---------------------------------------------------------------------


def _chat(monkeypatch, ref="openai:gpt-4o"):
    monkeypatch.setenv("OPENAI_API_KEY", KEY)
    cfg = Config.load()
    cfg.set("default_model", ref)
    return ChatSession(cfg)


def test_chat_turn_failure_renders_card(console_at, monkeypatch):
    console = console_at(80)
    session = _chat(monkeypatch)
    exc = fail_with(status=401, body="bad " + KEY)

    def boom(*args, **kwargs):
        raise exc

    monkeypatch.setattr("kunji.chat.stream_turn", boom)
    assert session.send("hello") is False
    text = _flat(console)
    assert "✗ Key rejected" in text
    assert "kunji keys add openai" in text
    assert KEY not in console.export_text(clear=False)


def test_chat_budget_block_renders_card(console_at, monkeypatch):
    console = console_at(80)
    session = _chat(monkeypatch)
    session.cfg.set("budget.daily.openai", 1)
    usage.record("openai", "gpt-4o", 10, 10, 2.0)
    assert session.budget_allows(OPENAI) is False
    text = _flat(console)
    assert "✗ Daily budget reached" in text
    assert "kunji budget set openai <amount>" in text


def test_chat_models_failure_renders_card(console_at, monkeypatch):
    console = console_at(80)
    session = _chat(monkeypatch)
    from kunji.providers import make_provider as real

    def patched(spec, **kwargs):
        return real(
            spec,
            transport=httpx.MockTransport(lambda request: httpx.Response(401, text="no")),
            **kwargs,
        )

    monkeypatch.setattr("kunji.chat.make_provider", patched)
    session.command("/models")
    assert "✗ Key rejected" in _flat(console)


def test_chat_unknown_model_renders_card(console_at, monkeypatch):
    console = console_at(80)
    session = _chat(monkeypatch)
    session.command("/model nosuch:thing")
    assert "✗ Request failed" in _flat(console)


def test_ask_failure_renders_card(console_at, monkeypatch):
    from kunji import cli
    from kunji.providers import make_provider as real

    console = console_at(80)

    def patched(spec, transport=None, **kwargs):
        return real(
            spec,
            transport=httpx.MockTransport(lambda request: httpx.Response(401, text="bad " + KEY)),
            **kwargs,
        )

    monkeypatch.setattr("kunji.engine.make_provider", patched)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    monkeypatch.setattr("sys.argv", ["kunji", "ask", "-m", "openai:gpt-4o", "hello"])
    with pytest.raises(SystemExit) as info:
        cli.main()
    assert info.value.code == 1
    text = _flat(console)
    assert "✗ Key rejected" in text
    assert "kunji keys add openai" in text
    assert KEY not in console.export_text(clear=False)


def test_main_renders_provider_errors_as_card(console_at, monkeypatch):
    console = console_at(80)
    exc = fail_with(status=429, body="slow", headers={"retry-after": "5"})
    from kunji import cli

    def boom():
        raise exc

    monkeypatch.setattr(cli, "app", boom)
    monkeypatch.setattr("sys.argv", ["kunji", "ask", "x"])
    with pytest.raises(SystemExit) as info:
        cli.main()
    assert info.value.code == 1
    text = _flat(console)
    assert "✗ Rate limit reached" in text
    assert "Wait 5 s" in text


def test_compare_failed_lane_renders_card(console_at, monkeypatch):
    from kunji import compare as compare_mod
    from kunji.engine import stream_turn as real

    console = console_at(80)
    monkeypatch.setenv("OPENAI_API_KEY", KEY)

    def patched(*args, **kwargs):
        return real(
            *args,
            transport=httpx.MockTransport(lambda request: httpx.Response(401, text="bad " + KEY)),
            record=False,
            **kwargs,
        )

    monkeypatch.setattr(compare_mod, "stream_turn", patched)
    cfg = Config.load()
    compare_mod.run_compare(cfg, "hello", ["openai:gpt-4o"])
    text = _flat(console)
    assert "openai:gpt-4o: Key rejected" in text
    assert "kunji keys add openai" in text
    assert KEY not in console.export_text(clear=False)


def test_compare_returns_lanes_with_their_cards_even_when_a_card_is_slow(monkeypatch):
    import time

    from kunji import compare as compare_mod

    real_card = compare_mod.provider_error_card

    def slow_card(*args, **kwargs):
        time.sleep(0.3)  # a 404 card reads the cached model list
        return real_card(*args, **kwargs)

    def fail(*args, **kwargs):
        raise ProviderError("down", status=503)

    monkeypatch.setattr(compare_mod, "provider_error_card", slow_card)
    monkeypatch.setattr(compare_mod, "stream_turn", fail)
    lanes = compare_mod.collect_lanes(Config.load(), "hi", ["openai:gpt-4o"], live=True)
    assert lanes[0].error
    assert lanes[0].card is not None


def test_keys_test_failure_renders_card(console_at, monkeypatch):
    from kunji import cli
    from kunji.providers import make_provider as real

    console = console_at(80)
    monkeypatch.setenv("OPENAI_API_KEY", KEY)

    def patched(spec, **kwargs):
        return real(
            spec,
            transport=httpx.MockTransport(lambda request: httpx.Response(401, text="bad")),
            **kwargs,
        )

    monkeypatch.setattr(cli, "make_provider", patched)
    result = CliRunner().invoke(app, ["keys", "test", "openai"])
    assert result.exit_code == 1
    text = _flat(console)
    assert "✗ Key rejected" in text
    assert "kunji keys add openai" in text
