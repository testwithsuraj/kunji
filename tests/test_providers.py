import json

import httpx
import pytest

from kunji.config import Config
from kunji.providers import BUILTIN, Message, ProviderError, make_provider, parse_ref, resolve_ref


def sse(*events: dict | str) -> bytes:
    lines = []
    for e in events:
        lines.append("data: " + (e if isinstance(e, str) else json.dumps(e)))
        lines.append("")
    return ("\n".join(lines) + "\n").encode()


def test_parse_ref_keeps_colons_in_model():
    assert parse_ref("ollama:qwen2.5:7b") == ("ollama", "qwen2.5:7b")
    assert parse_ref("openai") == ("openai", "")


def test_openai_stream_text_and_usage():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        seen["auth"] = request.headers["authorization"]
        body = sse(
            {"choices": [{"delta": {"content": "Hel"}}]},
            {"choices": [{"delta": {"content": "lo"}}]},
            {"choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": 2}},
            "[DONE]",
        )
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    p = make_provider(
        BUILTIN["openai"], api_key="sk-test-123456789", transport=httpx.MockTransport(handler)
    )
    events = list(p.stream("gpt-x", [Message("user", "hi")], system="be brief"))
    assert "".join(e.text for e in events if e.text) == "Hello"
    usage = [e.usage for e in events if e.usage][-1]
    assert (usage.input_tokens, usage.output_tokens) == (7, 2)
    assert seen["body"]["messages"][0] == {"role": "system", "content": "be brief"}
    assert seen["body"]["max_completion_tokens"] == 4096
    assert seen["auth"] == "Bearer sk-test-123456789"


def test_retries_without_stream_options_when_unsupported():
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        if "stream_options" in body:
            return httpx.Response(400, json={"error": {"message": "Unknown field stream_options"}})
        return httpx.Response(
            200, content=sse({"choices": [{"delta": {"content": "ok"}}]}, "[DONE]")
        )

    p = make_provider(
        BUILTIN["groq"], api_key="gsk_abcdefghijkl", transport=httpx.MockTransport(handler)
    )
    text = "".join(e.text for e in p.stream("m", [Message("user", "x")]) if e.text)
    assert text == "ok"
    assert len(calls) == 2 and "stream_options" not in calls[1]
    assert calls[1]["max_tokens"] == 4096


def test_anthropic_stream():
    events_body = "\n".join(
        [
            "event: message_start",
            'data: {"type":"message_start","message":{"usage":{"input_tokens":11}}}',
            "",
            'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Hi"}}',
            "",
            'data: {"type":"message_delta","usage":{"output_tokens":3}}',
            "",
            'data: {"type":"message_stop"}',
            "",
        ]
    ).encode()

    def handler(request):
        assert request.headers["x-api-key"] == "sk-ant-abcdefghijkl"
        assert request.headers["anthropic-version"]
        body = json.loads(request.content)
        assert body["system"][0]["text"] == "sys"
        return httpx.Response(200, content=events_body)

    p = make_provider(
        BUILTIN["anthropic"], api_key="sk-ant-abcdefghijkl", transport=httpx.MockTransport(handler)
    )
    events = list(p.stream("claude-x", [Message("user", "hey")], system="sys"))
    assert "".join(e.text for e in events if e.text) == "Hi"
    usage = [e.usage for e in events if e.usage][-1]
    assert (usage.input_tokens, usage.output_tokens) == (11, 3)


def test_auth_error_is_redacted_and_has_hint():
    key = "sk-secret-abcdef1234567890"

    def handler(request):
        return httpx.Response(401, json={"error": {"message": f"Incorrect API key: {key}"}})

    p = make_provider(BUILTIN["openai"], api_key=key, transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderError) as info:
        list(p.stream("m", [Message("user", "x")]))
    assert key not in info.value.message
    assert info.value.status == 401
    assert "kunji keys add openai" in info.value.hint


def test_rate_limit_is_retryable():
    p = make_provider(
        BUILTIN["openai"],
        api_key="sk-abcdefghijkl",
        transport=httpx.MockTransport(lambda r: httpx.Response(429, json={})),
    )
    with pytest.raises(ProviderError) as info:
        list(p.stream("m", [Message("user", "x")]))
    assert info.value.retryable


def test_gemini_models_strip_prefix():
    def handler(request):
        return httpx.Response(200, json={"data": [{"id": "models/gemini-flash"}, {"id": "b"}]})

    p = make_provider(
        BUILTIN["gemini"], api_key="AIza-abcdefghijkl", transport=httpx.MockTransport(handler)
    )
    assert p.list_models() == ["b", "gemini-flash"]


def test_missing_key_gives_hint():
    with pytest.raises(ProviderError) as info:
        make_provider(BUILTIN["openai"])
    assert "kunji keys add openai" in info.value.hint


def test_ollama_needs_no_key():
    p = make_provider(BUILTIN["ollama"])
    assert p.api_key is None


def test_resolve_ref_uses_provider_default(tmp_path):
    cfg = Config.load(tmp_path / "c.toml")
    cfg.set("providers.groq", {"default_model": "llama"})
    spec, model = resolve_ref(cfg, "groq")
    assert (spec.id, model) == ("groq", "llama")
    with pytest.raises(ProviderError):
        resolve_ref(cfg, "nope:x")


def _timeout_provider(cfg=None, exc=httpx.ReadTimeout, provider="openai"):
    def handler(request):
        raise exc("timed out sk-secret-123456789", request=request)

    return make_provider(
        BUILTIN[provider],
        api_key="sk-secret-123456789",
        transport=httpx.MockTransport(handler),
        cfg=cfg,
    )


def test_timeouts_default_unchanged():
    t = _timeout_provider().client.timeout
    assert (t.connect, t.read, t.write, t.pool) == (10.0, 180.0, 30.0, 10.0)
    t = _timeout_provider(Config.load()).client.timeout
    assert (t.connect, t.read, t.write, t.pool) == (10.0, 180.0, 30.0, 10.0)


def test_configured_timeouts_reach_client():
    cfg = Config.load()
    cfg.set("network.timeout", 600)
    cfg.set("network.connect_timeout", 2.5)
    t = _timeout_provider(cfg).client.timeout
    assert (t.connect, t.read, t.write, t.pool) == (2.5, 600.0, 30.0, 10.0)


@pytest.mark.parametrize(
    "bad", [-5, 0, "abc", True, float("inf"), float("nan"), [1], 10**400, 1e12, 86401]
)
def test_invalid_timeouts_fall_back_to_default(bad):
    cfg = Config.load()
    cfg.set("network.timeout", bad)
    cfg.set("network.connect_timeout", bad)
    t = _timeout_provider(cfg).client.timeout
    assert (t.connect, t.read) == (10.0, 180.0)


def test_read_timeout_error_names_setting_and_redacts():
    cfg = Config.load()
    cfg.set("network.timeout", 30)
    p = _timeout_provider(cfg)
    with pytest.raises(ProviderError) as info:
        p.list_models()
    assert "network.timeout" in info.value.hint
    assert "30 s" in info.value.message
    assert "sk-secret-123456789" not in info.value.message + info.value.hint
    assert info.value.retryable


def test_connect_timeout_error_names_setting():
    p = _timeout_provider(exc=httpx.ConnectTimeout)
    with pytest.raises(ProviderError) as info:
        list(p.stream("gpt-4o", [Message("user", "hi")]))
    assert "network.connect_timeout" in info.value.hint
    assert "10 s" in info.value.message


def test_ollama_hint_only_on_connect_failures():
    read = _timeout_provider(exc=httpx.ReadTimeout, provider="ollama")
    with pytest.raises(ProviderError) as info:
        read.list_models()
    assert "network.timeout" in info.value.hint
    assert "Is Ollama running" not in info.value.hint
    connect = _timeout_provider(exc=httpx.ConnectTimeout, provider="ollama")
    with pytest.raises(ProviderError) as info:
        connect.list_models()
    assert "network.connect_timeout" in info.value.hint
    assert "Is Ollama running" in info.value.hint


def test_other_network_errors_keep_old_message():
    p = _timeout_provider(exc=httpx.ConnectError, provider="ollama")
    with pytest.raises(ProviderError) as info:
        p.list_models()
    assert info.value.message.startswith("Could not reach")
    assert "ollama serve" in info.value.hint


def test_stream_turn_applies_configured_timeout():
    from kunji import engine

    cfg = Config.load()
    cfg.set("network.timeout", 7)

    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(ProviderError) as info:
        engine.stream_turn(
            cfg,
            BUILTIN["ollama"],
            "llama3",
            [Message("user", "hi")],
            transport=httpx.MockTransport(handler),
            record=False,
        )
    assert "7 s" in info.value.message and "network.timeout" in info.value.hint


def test_deepinfra_builtin_listed_in_cli():
    from typer.testing import CliRunner

    from kunji.cli import app

    spec = BUILTIN["deepinfra"]
    assert spec.base_url == "https://api.deepinfra.com/v1/openai"
    assert spec.env_vars == ("DEEPINFRA_API_KEY",)
    assert spec.key_url == "https://deepinfra.com/dash/keys"
    result = CliRunner().invoke(app, ["providers"])
    assert result.exit_code == 0 and "DeepInfra" in result.output


def test_deepinfra_models_and_stream_use_openai_path_and_bearer_auth():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url), request.headers["authorization"]))
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "object": "list",
                    "data": [{"id": "meta-llama/Llama-3.3-70B-Instruct"}, {"id": "a/b"}],
                },
            )
        body = sse(
            {"choices": [{"delta": {"content": "Hi"}}]},
            {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 1}},
            "[DONE]",
        )
        return httpx.Response(200, content=body)

    p = make_provider(
        BUILTIN["deepinfra"], api_key="di-test-123456789", transport=httpx.MockTransport(handler)
    )
    assert p.list_models() == ["a/b", "meta-llama/Llama-3.3-70B-Instruct"]
    events = list(p.stream("a/b", [Message("user", "hi")]))
    assert "".join(e.text for e in events if e.text) == "Hi"
    assert seen[0] == (
        "GET",
        "https://api.deepinfra.com/v1/openai/models",
        "Bearer di-test-123456789",
    )
    assert seen[1] == (
        "POST",
        "https://api.deepinfra.com/v1/openai/chat/completions",
        "Bearer di-test-123456789",
    )


def test_sambanova_builtin_models_and_stream_use_bearer_auth():
    from typer.testing import CliRunner

    from kunji.cli import app

    spec = BUILTIN["sambanova"]
    assert spec.kind == "openai"
    assert spec.base_url == "https://api.sambanova.ai/v1"
    assert spec.env_vars == ("SAMBANOVA_API_KEY",)
    assert spec.key_url == "https://cloud.sambanova.ai/apis"

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url), request.headers["authorization"]))
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={"object": "list", "data": [{"id": "Meta-Llama-3.3-70B-Instruct"}]},
            )
        return httpx.Response(
            200,
            content=sse(
                {"choices": [{"delta": {"content": "Hi"}}]},
                {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 1}},
                "[DONE]",
            ),
        )

    p = make_provider(spec, api_key="sn-test-123456789", transport=httpx.MockTransport(handler))
    assert p.list_models() == ["Meta-Llama-3.3-70B-Instruct"]
    events = list(p.stream("Meta-Llama-3.3-70B-Instruct", [Message("user", "hi")]))
    assert "".join(e.text for e in events if e.text) == "Hi"
    assert seen == [
        ("GET", "https://api.sambanova.ai/v1/models", "Bearer sn-test-123456789"),
        (
            "POST",
            "https://api.sambanova.ai/v1/chat/completions",
            "Bearer sn-test-123456789",
        ),
    ]
    result = CliRunner().invoke(app, ["providers"])
    assert result.exit_code == 0 and "SambaNova Cloud" in result.output


def test_perplexity_builtin_listed_in_cli():
    from typer.testing import CliRunner

    from kunji.cli import app

    spec = BUILTIN["perplexity"]
    assert spec.kind == "openai"
    assert spec.base_url == "https://api.perplexity.ai/orchestrator/v1"
    assert spec.env_vars == ("PERPLEXITY_API_KEY",)
    assert spec.key_url == "https://console.perplexity.ai/project/keys"
    assert spec.openrouter_prefix is None
    result = CliRunner().invoke(app, ["providers"])
    assert result.exit_code == 0 and "Perplexity" in result.output


def test_perplexity_models_and_stream_use_orchestrator_path_and_bearer_auth():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url), request.headers["authorization"]))
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "object": "list",
                    "data": [{"id": "perplexity/kimi-k3"}, {"id": "perplexity/glm-5.3"}],
                },
            )
        body = sse(
            {"choices": [{"delta": {"content": "Hi"}}]},
            {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 1}},
            "[DONE]",
        )
        return httpx.Response(200, content=body)

    p = make_provider(
        BUILTIN["perplexity"], api_key="pplx-test-123456789", transport=httpx.MockTransport(handler)
    )
    assert p.list_models() == ["perplexity/glm-5.3", "perplexity/kimi-k3"]
    events = list(p.stream("perplexity/glm-5.3", [Message("user", "hi")]))
    assert "".join(e.text for e in events if e.text) == "Hi"
    assert seen[0] == (
        "GET",
        "https://api.perplexity.ai/orchestrator/v1/models",
        "Bearer pplx-test-123456789",
    )
    assert seen[1] == (
        "POST",
        "https://api.perplexity.ai/orchestrator/v1/chat/completions",
        "Bearer pplx-test-123456789",
    )


def test_perplexity_models_404_gives_friendly_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": {"message": "no such route"}})

    p = make_provider(
        BUILTIN["perplexity"], api_key="pplx-test-123456789", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(ProviderError) as info:
        p.list_models()
    assert info.value.status == 404
    assert "Perplexity: not found" in info.value.message and info.value.hint


def test_fireworks_builtin_listed_in_cli():
    from typer.testing import CliRunner

    from kunji.cli import app

    spec = BUILTIN["fireworks"]
    assert spec.kind == "openai"
    assert spec.base_url == "https://api.fireworks.ai/inference/v1"
    assert spec.env_vars == ("FIREWORKS_API_KEY",)
    assert spec.key_url == "https://app.fireworks.ai/settings/users/api-keys"
    result = CliRunner().invoke(app, ["providers"])
    assert result.exit_code == 0
    assert "Fireworks AI" in result.output


def test_fireworks_models_and_stream_use_openai_path_and_bearer_auth():
    model = "accounts/fireworks/models/glm-5p3-flash"
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url), request.headers["authorization"]))
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "object": "list",
                    "data": [{"id": model}, {"id": "accounts/fireworks/models/a"}],
                },
            )
        body = sse(
            {"choices": [{"delta": {"content": "Hi"}}]},
            {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 1}},
            "[DONE]",
        )
        return httpx.Response(200, content=body)

    p = make_provider(
        BUILTIN["fireworks"], api_key="fw-test-123456789", transport=httpx.MockTransport(handler)
    )
    assert p.list_models() == ["accounts/fireworks/models/a", model]
    events = list(p.stream(model, [Message("user", "hi")]))
    assert "".join(e.text for e in events if e.text) == "Hi"
    assert seen[0] == (
        "GET",
        "https://api.fireworks.ai/inference/v1/models",
        "Bearer fw-test-123456789",
    )
    assert seen[1] == (
        "POST",
        "https://api.fireworks.ai/inference/v1/chat/completions",
        "Bearer fw-test-123456789",
    )


def test_huggingface_builtin_listed_in_cli():
    from typer.testing import CliRunner

    from kunji.cli import app

    spec = BUILTIN["huggingface"]
    assert spec.kind == "openai"
    assert spec.base_url == "https://router.huggingface.co/v1"
    assert spec.env_vars == ("HF_TOKEN",)
    assert spec.key_url == "https://huggingface.co/settings/tokens"
    assert spec.openrouter_prefix is None
    result = CliRunner().invoke(app, ["providers"])
    assert result.exit_code == 0 and "Hugging Face" in result.output


def test_huggingface_models_and_stream_use_router_path_and_bearer_auth():
    model = "deepseek-ai/DeepSeek-R1:fastest"
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url), request.headers["authorization"]))
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "object": "list",
                    "data": [{"id": "deepseek-ai/DeepSeek-R1"}, {"id": "Qwen/Qwen3-8B"}],
                },
            )
        body = sse(
            {"choices": [{"delta": {"content": "Hi"}}]},
            {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 1}},
            "[DONE]",
        )
        return httpx.Response(200, content=body)

    p = make_provider(
        BUILTIN["huggingface"], api_key="hf_test123456789", transport=httpx.MockTransport(handler)
    )
    assert p.list_models() == ["Qwen/Qwen3-8B", "deepseek-ai/DeepSeek-R1"]
    events = list(p.stream(model, [Message("user", "hi")]))
    assert "".join(e.text for e in events if e.text) == "Hi"
    assert seen[0] == (
        "GET",
        "https://router.huggingface.co/v1/models",
        "Bearer hf_test123456789",
    )
    assert seen[1] == (
        "POST",
        "https://router.huggingface.co/v1/chat/completions",
        "Bearer hf_test123456789",
    )


def test_huggingface_ref_keeps_routing_suffix_in_model():
    assert parse_ref("huggingface:deepseek-ai/DeepSeek-R1:fastest") == (
        "huggingface",
        "deepseek-ai/DeepSeek-R1:fastest",
    )


def test_cerebras_builtin_listed_in_cli():
    from typer.testing import CliRunner

    from kunji.cli import app

    spec = BUILTIN["cerebras"]
    assert spec.base_url == "https://api.cerebras.ai/v1"
    assert spec.env_vars == ("CEREBRAS_API_KEY",)
    assert spec.key_url == "https://cloud.cerebras.ai"
    assert spec.openrouter_prefix is None
    result = CliRunner().invoke(app, ["providers"])
    assert result.exit_code == 0 and "Cerebras" in result.output


def test_cerebras_models_and_stream_use_openai_path_and_bearer_auth():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url), request.headers["authorization"]))
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={"object": "list", "data": [{"id": "qwen-3.8-27b"}, {"id": "gpt-oss-120b"}]},
            )
        body = sse(
            {"choices": [{"delta": {"content": "Hi"}}]},
            {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 1}},
            "[DONE]",
        )
        return httpx.Response(200, content=body)

    p = make_provider(
        BUILTIN["cerebras"], api_key="csk-test-123456789", transport=httpx.MockTransport(handler)
    )
    assert p.list_models() == ["gpt-oss-120b", "qwen-3.8-27b"]
    events = list(p.stream("gpt-oss-120b", [Message("user", "hi")]))
    assert "".join(e.text for e in events if e.text) == "Hi"
    assert seen[0] == ("GET", "https://api.cerebras.ai/v1/models", "Bearer csk-test-123456789")
    assert seen[1] == (
        "POST",
        "https://api.cerebras.ai/v1/chat/completions",
        "Bearer csk-test-123456789",
    )


NEW_PROVIDERS = [
    ("moonshot", "Moonshot AI (Kimi)", "https://api.moonshot.ai/v1", "MOONSHOT_API_KEY"),
    (
        "qwen",
        "Alibaba Qwen",
        "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        "DASHSCOPE_API_KEY",
    ),
    ("zai", "Z.ai (GLM)", "https://api.z.ai/api/paas/v4", "ZAI_API_KEY"),
    ("minimax", "MiniMax", "https://api.minimax.io/v1", "MINIMAX_API_KEY"),
    ("cohere", "Cohere", "https://api.cohere.ai/compatibility/v1", "COHERE_API_KEY"),
    ("nvidia", "NVIDIA NIM", "https://integrate.api.nvidia.com/v1", "NVIDIA_API_KEY"),
    ("nebius", "Nebius Token Factory", "https://api.tokenfactory.nebius.com/v1", "NEBIUS_API_KEY"),
    ("vercel", "Vercel AI Gateway", "https://ai-gateway.vercel.sh/v1", "AI_GATEWAY_API_KEY"),
]


@pytest.mark.parametrize(("pid", "name", "base_url", "env_var"), NEW_PROVIDERS)
def test_more_builtins_listed_in_cli(pid, name, base_url, env_var):
    from typer.testing import CliRunner

    from kunji.cli import app

    spec = BUILTIN[pid]
    assert spec.kind == "openai"
    assert spec.name == name
    assert spec.base_url == base_url
    assert spec.env_vars == (env_var,)
    assert spec.key_url.startswith("https://")
    assert spec.openrouter_prefix is None
    result = CliRunner().invoke(app, ["providers"])
    assert result.exit_code == 0 and name in result.output


@pytest.mark.parametrize(("pid", "name", "base_url", "env_var"), NEW_PROVIDERS)
def test_more_builtins_models_and_stream_use_openai_path_and_bearer_auth(
    pid, name, base_url, env_var
):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url), request.headers["authorization"]))
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200, json={"object": "list", "data": [{"id": "model-b"}, {"id": "model-a"}]}
            )
        body = sse(
            {"choices": [{"delta": {"content": "Hi"}}]},
            {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 1}},
            "[DONE]",
        )
        return httpx.Response(200, content=body)

    p = make_provider(
        BUILTIN[pid], api_key="test-key-123456789", transport=httpx.MockTransport(handler)
    )
    assert p.list_models() == ["model-a", "model-b"]
    events = list(p.stream("model-a", [Message("user", "hi")]))
    assert "".join(e.text for e in events if e.text) == "Hi"
    assert seen[0] == ("GET", f"{base_url}/models", "Bearer test-key-123456789")
    assert seen[1] == ("POST", f"{base_url}/chat/completions", "Bearer test-key-123456789")


# --- provider:model parsing edge cases (parse_ref / resolve_ref) ---


@pytest.mark.parametrize(
    ("ref", "expected"),
    [
        ("ollama:qwen2.5:7b", ("ollama", "qwen2.5:7b")),
        ("ollama:llama3.1:8b-instruct-q4_K_M", ("ollama", "llama3.1:8b-instruct-q4_K_M")),
        ("groq:openai/gpt-oss-20b", ("groq", "openai/gpt-oss-20b")),
        (
            "openrouter:meta-llama/llama-3.3-70b:free",
            ("openrouter", "meta-llama/llama-3.3-70b:free"),
        ),
        ("groq : gpt-x", ("groq", "gpt-x")),
        ("  groq:gpt-x  ", ("groq", "gpt-x")),
        ("groq:  gpt-x", ("groq", "gpt-x")),
        ("groq:", ("groq", "")),
        ("groq: ", ("groq", "")),
        ("groq", ("groq", "")),
        ("  groq  ", ("groq", "")),
        ("", ("", "")),
        (":model", ("", "model")),
        ("::", ("", ":")),
    ],
)
def test_parse_ref_edge_cases(ref, expected):
    assert parse_ref(ref) == expected


def test_resolve_ref_model_with_colons_and_slashes():
    spec, model = resolve_ref(Config.load(), "ollama:qwen2.5:7b")
    assert (spec.id, model) == ("ollama", "qwen2.5:7b")
    spec, model = resolve_ref(Config.load(), "groq:openai/gpt-oss-20b")
    assert (spec.id, model) == ("groq", "openai/gpt-oss-20b")


def test_resolve_ref_strips_spaces_around_parts():
    spec, model = resolve_ref(Config.load(), "  groq : llama-3.3-70b  ")
    assert (spec.id, model) == ("groq", "llama-3.3-70b")


@pytest.mark.parametrize("ref", ["groq:", "groq", "groq: "])
def test_resolve_ref_without_model_asks_for_one(ref):
    with pytest.raises(ProviderError) as info:
        resolve_ref(Config.load(), ref)
    assert "Groq" in info.value.message
    assert "kunji use groq:<model>" in info.value.hint
    assert "kunji models groq" in info.value.hint


@pytest.mark.parametrize("ref", ["groq:", "groq"])
def test_resolve_ref_without_model_uses_provider_default(ref):
    cfg = Config.load()
    cfg.set("providers.groq.default_model", "llama-3.3-70b")
    spec, model = resolve_ref(cfg, ref)
    assert (spec.id, model) == ("groq", "llama-3.3-70b")


def test_resolve_ref_explicit_model_beats_provider_default():
    cfg = Config.load()
    cfg.set("providers.groq.default_model", "llama-3.3-70b")
    assert resolve_ref(cfg, "groq:other")[1] == "other"


def test_resolve_ref_unknown_provider_has_friendly_error():
    with pytest.raises(ProviderError) as info:
        resolve_ref(Config.load(), "nope:some-model")
    assert info.value.message == "Unknown provider 'nope'."
    assert info.value.hint.startswith("Known providers: ")
    for pid in BUILTIN:
        assert pid in info.value.hint


def test_resolve_ref_unknown_provider_lists_custom_providers():
    cfg = Config.load()
    cfg.set("custom_providers.lmstudio", {"base_url": "http://localhost:1234/v1"})
    with pytest.raises(ProviderError) as info:
        resolve_ref(cfg, "nope:m")
    assert "lmstudio" in info.value.hint


def test_resolve_ref_empty_ref_uses_default_model():
    cfg = Config.load()
    cfg.set("default_model", "ollama:qwen2.5:7b")
    spec, model = resolve_ref(cfg, None)
    assert (spec.id, model) == ("ollama", "qwen2.5:7b")


@pytest.mark.parametrize("ref", ["", " ", "\t\n"])
def test_resolve_ref_blank_ref_uses_default_model(ref):
    cfg = Config.load()
    cfg.set("default_model", "ollama:qwen2.5:7b")
    spec, model = resolve_ref(cfg, ref)
    assert (spec.id, model) == ("ollama", "qwen2.5:7b")


@pytest.mark.parametrize("ref", [None, "", "  "])
def test_resolve_ref_blank_default_model_is_unset(ref):
    cfg = Config.load()
    cfg.set("default_model", "  ")
    with pytest.raises(ProviderError) as info:
        resolve_ref(cfg, ref)
    assert info.value.message == "No model selected yet."


def test_resolve_ref_empty_ref_without_default_model():
    with pytest.raises(ProviderError) as info:
        resolve_ref(Config.load(), None)
    assert info.value.message == "No model selected yet."
    assert "kunji keys add" in info.value.hint


@pytest.mark.parametrize("ref", [":model", ":"])
def test_resolve_ref_empty_provider_is_unknown(ref):
    with pytest.raises(ProviderError) as info:
        resolve_ref(Config.load(), ref)
    assert info.value.message == "Unknown provider ''."


def test_resolve_ref_custom_provider_from_config():
    cfg = Config.load()
    cfg.set(
        "custom_providers.lmstudio",
        {"name": "LM Studio", "base_url": "http://localhost:1234/v1", "needs_key": False},
    )
    cfg.save()
    cfg = Config.load()  # round-trip through config.toml like `kunji providers add`
    spec, model = resolve_ref(cfg, "lmstudio:qwen/qwen3-8b:q4")
    assert (spec.id, spec.name, spec.custom) == ("lmstudio", "LM Studio", True)
    assert spec.base_url == "http://localhost:1234/v1"
    assert spec.needs_key is False
    assert model == "qwen/qwen3-8b:q4"


def test_resolve_ref_custom_provider_without_model():
    cfg = Config.load()
    cfg.set("custom_providers.lmstudio", {"name": "LM Studio", "base_url": "http://x/v1"})
    with pytest.raises(ProviderError) as info:
        resolve_ref(cfg, "lmstudio:")
    assert "LM Studio" in info.value.message
    assert "kunji use lmstudio:<model>" in info.value.hint


def test_resolve_ref_ignores_invalid_custom_providers():
    cfg = Config.load()
    cfg.set("custom_providers.nourl", {"name": "No URL"})
    cfg.set("custom_providers.Bad_Id", {"base_url": "http://x/v1"})
    for ref in ("nourl:m", "Bad_Id:m"):
        with pytest.raises(ProviderError) as info:
            resolve_ref(cfg, ref)
        assert info.value.message.startswith("Unknown provider")


def test_resolve_ref_provider_id_is_case_sensitive():
    with pytest.raises(ProviderError) as info:
        resolve_ref(Config.load(), "Groq:gpt-x")
    assert info.value.message == "Unknown provider 'Groq'."
