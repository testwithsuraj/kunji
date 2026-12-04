import json

import httpx
import pytest
from typer.testing import CliRunner

from kunji import keystore
from kunji.cli import app, load_config
from kunji.providers import status as pstatus

runner = CliRunner()

SECRET = "sk-secret-value-1234567890"


def _handler(request: httpx.Request) -> httpx.Response:
    host = request.url.host
    if host == "api.openai.com":
        return httpx.Response(200, json={"data": [{"id": "gpt-x"}]})
    if host == "api.groq.com":
        return httpx.Response(401, json={"error": {"message": f"bad key {SECRET}"}})
    if host == "openrouter.ai":
        raise httpx.ReadTimeout("slow", request=request)
    return httpx.Response(500, text="boom")


@pytest.fixture
def transport(monkeypatch):
    monkeypatch.setattr(pstatus, "TEST_TRANSPORT", httpx.MockTransport(_handler))


def _setup():
    keystore.set_key("openai", "sk-openai-key-abcdef")
    keystore.set_key("groq", SECRET)
    keystore.set_key("openrouter", "sk-or-key-abcdef")


def test_check_all_reports_ok_rejected_and_timeout(transport):
    _setup()
    cfg = load_config()
    results = {r.id: r for r in pstatus.check_all(cfg)}
    assert set(results) == {"openai", "groq", "openrouter"}
    assert results["openai"].ok and results["openai"].code == "ok"
    assert results["openai"].latency_ms is not None
    assert results["groq"].code == "key_rejected" and results["groq"].status == 401
    assert results["openrouter"].code == "timeout"
    assert SECRET not in json.dumps([r.as_dict() for r in results.values()])


def test_configured_provider_without_key_is_no_key(transport):
    cfg = load_config()
    cfg.set("providers.openai", {"default_model": "gpt-x"})
    (result,) = pstatus.check_all(cfg)
    assert result.id == "openai" and not result.ok and result.code == "no_key"


def test_custom_providers_are_checked_with_and_without_key(transport):
    cfg = load_config()
    cfg.set(
        "custom_providers.lmstudio", {"base_url": "http://localhost:1234/v1", "needs_key": False}
    )
    cfg.set("custom_providers.keyed", {"base_url": "http://example.test/v1", "needs_key": True})
    results = {r.id: r for r in pstatus.check_all(cfg)}
    assert set(results) == {"lmstudio", "keyed"}
    assert results["lmstudio"].code == "server_error"  # the mock answers 500 for unknown hosts
    assert results["keyed"].code == "no_key"


def test_short_keys_are_masked_in_error_text(monkeypatch):
    short = "k3y-1"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": f"bad key {short}"}})

    monkeypatch.setattr(pstatus, "TEST_TRANSPORT", httpx.MockTransport(handler))
    keystore.set_key("groq", short)
    (result,) = pstatus.check_all(load_config())
    assert result.code == "key_rejected"
    assert short not in json.dumps(result.as_dict())


def test_unconfigured_providers_are_skipped(transport):
    assert pstatus.check_all(load_config()) == []


def test_cli_json_and_exit_code(transport):
    _setup()
    result = runner.invoke(app, ["providers", "status", "--json"])
    assert result.exit_code == 1
    assert SECRET not in result.output
    by_id = {p["id"]: p for p in json.loads(result.stdout)["providers"]}
    assert by_id["openai"]["ok"] is True
    assert by_id["groq"]["reason"] == "key_rejected"
    assert by_id["openrouter"]["reason"] == "timeout"


def test_cli_exit_zero_when_all_ok(transport):
    keystore.set_key("openai", "sk-openai-key-abcdef")
    result = runner.invoke(app, ["providers", "status"])
    assert result.exit_code == 0
    assert "OpenAI" in result.output


def test_cli_nothing_configured(transport):
    result = runner.invoke(app, ["providers", "status"])
    assert result.exit_code == 0
    assert "kunji keys add" in result.output
    empty = runner.invoke(app, ["providers", "status", "--json"])
    assert json.loads(empty.stdout) == {"providers": []}


@pytest.mark.parametrize("width", [40, 80, 200])
def test_table_fits_width(transport, console_at, monkeypatch, width):
    from kunji import cli

    _setup()
    console = console_at(width)
    monkeypatch.setattr(cli, "console", console)
    result = runner.invoke(app, ["providers", "status"])
    assert result.exit_code == 1
    text = console.export_text()
    assert SECRET not in text
    # at 40 columns the longest reason is cut with an ellipsis
    assert ("401 key rejected" if width > 40 else "401 key") in text
    assert "timeout" in text
    assert all(len(line) <= width for line in text.splitlines())


def _openrouter_handler(request: httpx.Request) -> httpx.Response:
    """/models is public and always 200; only /key checks the key (as on openrouter.ai)."""
    if request.url.path.endswith("/models"):
        return httpx.Response(200, json={"data": [{"id": "openai/gpt-x"}]})
    if request.url.path.endswith("/key"):
        return httpx.Response(401, json={"error": {"message": "User not found."}})
    return httpx.Response(404)


def test_openrouter_revoked_key_is_rejected_even_though_models_is_public(monkeypatch):
    monkeypatch.setattr(pstatus, "TEST_TRANSPORT", httpx.MockTransport(_openrouter_handler))
    keystore.set_key("openrouter", "sk-or-revoked-abcdef")
    (result,) = pstatus.check_all(load_config())
    assert result.id == "openrouter" and not result.ok
    assert result.code == "key_rejected" and result.status == 401


def test_openrouter_valid_key_is_ok(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/key"
        assert request.headers["authorization"] == "Bearer sk-or-good-abcdef"
        return httpx.Response(200, json={"data": {"label": "x"}})

    monkeypatch.setattr(pstatus, "TEST_TRANSPORT", httpx.MockTransport(handler))
    keystore.set_key("openrouter", "sk-or-good-abcdef")
    (result,) = pstatus.check_all(load_config())
    assert result.ok and result.code == "ok"


def test_keys_test_rejects_revoked_openrouter_key(monkeypatch):
    from kunji import cli
    from kunji.providers import make_provider as real

    def patched(spec, **kwargs):
        return real(spec, transport=httpx.MockTransport(_openrouter_handler), **kwargs)

    monkeypatch.setattr(cli, "make_provider", patched)
    keystore.set_key("openrouter", "sk-or-revoked-abcdef")
    result = runner.invoke(app, ["keys", "test", "openrouter"])
    assert result.exit_code == 1
