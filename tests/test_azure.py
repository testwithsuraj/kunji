import json

import httpx
import pytest
from typer.testing import CliRunner

from kunji import keystore
from kunji.cli import app
from kunji.config import Config
from kunji.providers import Message, ProviderError, make_provider, resolve_ref
from kunji.providers.registry import all_specs

runner = CliRunner()
KEY = "azure-secret-key-123456"


def _sse(*events: dict | str) -> bytes:
    lines = [f"data: {e if isinstance(e, str) else json.dumps(e)}\n" for e in events]
    return "\n".join(lines).encode()


def _azure_cfg(**entry) -> Config:
    cfg = Config.load()
    cfg.set("providers.azure", {"resource": "acme", **entry})
    return cfg


def _stream(cfg: Config, model: str = "my-gpt4o"):
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["headers"] = request.headers
        seen["body"] = json.loads(request.content)
        body = _sse(
            {"choices": [{"delta": {"content": "Hi"}}]},
            {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 2}},
            "[DONE]",
        )
        return httpx.Response(200, content=body)

    spec, _ = resolve_ref(cfg, f"azure:{model}")
    p = make_provider(spec, api_key=KEY, transport=httpx.MockTransport(handler), cfg=cfg)
    events = list(p.stream(model, [Message("user", "hi")]))
    return seen, events


def test_deployment_url_api_key_header_and_usage():
    seen, events = _stream(_azure_cfg())
    assert seen["url"] == (
        "https://acme.openai.azure.com/openai/deployments/my-gpt4o/chat/completions"
        "?api-version=2024-10-21"
    )
    assert seen["headers"]["api-key"] == KEY
    assert "authorization" not in seen["headers"]
    assert seen["body"]["model"] == "my-gpt4o"
    assert "max_completion_tokens" in seen["body"]
    assert "".join(e.text for e in events if e.text) == "Hi"
    usage = [e.usage for e in events if e.usage][0]
    assert (usage.input_tokens, usage.output_tokens) == (5, 2)


def test_custom_api_version():
    seen, _ = _stream(_azure_cfg(api_version="2025-01-01-preview"))
    assert seen["url"].endswith("?api-version=2025-01-01-preview")


def test_v1_base_url():
    cfg = _azure_cfg(base_url="https://acme.openai.azure.com/openai/v1/")
    seen, _ = _stream(cfg)
    assert seen["url"] == "https://acme.openai.azure.com/openai/v1/chat/completions"
    assert seen["headers"]["api-key"] == KEY


def test_deployment_name_is_url_encoded():
    seen, _ = _stream(_azure_cfg(), model="a/b c")
    assert "/deployments/a%2Fb%20c/chat/completions" in seen["url"]


def test_bad_resource_name_is_ignored():
    cfg = _azure_cfg(resource="evil.example.com/x")
    assert all_specs(cfg)["azure"].base_url == ""
    with pytest.raises(ProviderError, match="resource"):
        make_provider(all_specs(cfg)["azure"], api_key=KEY)


def test_error_does_not_leak_key():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": f"bad key {KEY}"}})

    cfg = _azure_cfg()
    p = make_provider(all_specs(cfg)["azure"], api_key=KEY, transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderError) as exc:
        list(p.stream("d", [Message("user", "hi")]))
    assert KEY not in str(exc.value)


def test_keys_add_asks_for_resource_and_verifies(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers["api-key"]
        return httpx.Response(200, json={"data": []})

    real = make_provider
    monkeypatch.setattr(
        "kunji.cli.make_provider",
        lambda spec, api_key=None, cfg=None, **kw: real(
            spec, api_key=api_key, cfg=cfg, transport=httpx.MockTransport(handler)
        ),
    )
    result = runner.invoke(
        app,
        ["keys", "add", "azure", "--resource", "acme", "--key-stdin", "-m", "my-gpt4o"],
        input=KEY + "\n",
    )
    assert result.exit_code == 0, result.output
    assert seen["url"].startswith("https://acme.openai.azure.com/openai/models?api-version=")
    assert seen["key"] == KEY
    assert keystore.get_key("azure", ("AZURE_OPENAI_API_KEY",))[0] == KEY
    cfg = Config.load()
    assert cfg.get("providers.azure.resource") == "acme"
    assert cfg.get("default_model") == "azure:my-gpt4o"


def test_keys_add_rejects_missing_resource():
    result = runner.invoke(
        app, ["keys", "add", "azure", "--key-stdin", "--no-verify"], input=KEY + "\n"
    )
    assert result.exit_code == 1


def test_azure_resource_messages_are_translated():
    from kunji.i18n import set_language, t

    try:
        set_language("hi")
        assert (
            t("azure.resource.unset", name="Azure OpenAI")
            != "No Azure resource set for Azure OpenAI."
        )
        with pytest.raises(ProviderError) as info:
            make_provider(all_specs(_azure_cfg(resource="bad/x"))["azure"], api_key=KEY)
        assert "Azure OpenAI" in str(info.value)
        assert "No Azure resource set" not in str(info.value)
    finally:
        set_language("en")


def test_azure_resource_english_text_unchanged():
    with pytest.raises(ProviderError) as info:
        make_provider(all_specs(_azure_cfg(resource="bad/x"))["azure"], api_key=KEY)
    assert "No Azure resource set for Azure OpenAI." in str(info.value)


def test_home_add_provider_passes_plain_resource_default(monkeypatch):
    """Home calls keys_add directly, so `resource` must not be a Typer OptionInfo."""
    import typer

    from kunji import cli
    from kunji.home import Home

    monkeypatch.setattr(cli, "_choose_provider", lambda cfg: "azure")
    with pytest.raises(typer.Exit):  # no resource known, not a tty: clean error, no crash
        Home._keys_add(object.__new__(Home))


def test_failed_key_entry_keeps_previous_resource():
    cfg = _azure_cfg()
    cfg.save()
    result = runner.invoke(
        app,
        ["keys", "add", "azure", "--resource", "other", "--key-stdin", "--no-verify"],
        input="\n",
    )
    assert result.exit_code == 1
    assert Config.load().get("providers.azure.resource") == "acme"


def test_azure_refuses_cleartext_base_url():
    cfg = _azure_cfg(base_url="http://acme.openai.azure.com")
    with pytest.raises(ProviderError) as exc:
        make_provider(all_specs(cfg)["azure"], api_key=KEY)
    assert "https" in str(exc.value)
