import json
import struct
import zlib

import httpx
import pytest

from kunji.config import Config
from kunji.providers import BUILTIN, Message, ProviderError, make_provider, resolve_ref
from kunji.providers.bedrock import iter_event_stream

KEY = "ABSKtestbedrockkey123456"


def frame(event: str, payload: dict | str, message_type: str = "event", kind: str = ":event-type"):
    def header(name: str, value: str) -> bytes:
        n, v = name.encode(), value.encode()
        return bytes([len(n)]) + n + b"\x07" + struct.pack(">H", len(v)) + v

    headers = header(kind, event) + header(":message-type", message_type)
    body = (payload if isinstance(payload, str) else json.dumps(payload)).encode()
    total = 16 + len(headers) + len(body)
    prelude = struct.pack(">II", total, len(headers))
    prelude += struct.pack(">I", zlib.crc32(prelude))
    message = prelude + headers + body
    return message + struct.pack(">I", zlib.crc32(message))


def delta(text: str) -> bytes:
    return frame("contentBlockDelta", {"contentBlockIndex": 0, "delta": {"text": text}})


def test_stream_text_usage_and_request_shape(tmp_path):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        body = (
            frame("messageStart", {"role": "assistant"})
            + delta("Hel")
            + delta("lo")
            + frame("messageStop", {"stopReason": "end_turn"})
            + frame(
                "metadata",
                {"usage": {"inputTokens": 7, "outputTokens": 2, "cacheReadInputTokens": 3}},
            )
        )
        return httpx.Response(200, content=body)

    cfg = Config(path=tmp_path / "c.toml", data={"providers": {"bedrock": {"region": "eu-west-1"}}})
    p = make_provider(
        BUILTIN["bedrock"], api_key=KEY, transport=httpx.MockTransport(handler), cfg=cfg
    )
    events = list(
        p.stream(
            "anthropic.claude-3-5-sonnet-20241022-v2:0",
            [Message("user", "hi")],
            system="be brief",
            max_tokens=50,
        )
    )
    assert "".join(e.text or "" for e in events) == "Hello"
    usage = [e.usage for e in events if e.usage][0]
    assert (usage.input_tokens, usage.output_tokens, usage.cached_tokens) == (10, 2, 3)
    assert seen["url"] == (
        "https://bedrock-runtime.eu-west-1.amazonaws.com"
        "/model/anthropic.claude-3-5-sonnet-20241022-v2%3A0/converse-stream"
    )
    assert seen["auth"] == f"Bearer {KEY}"
    assert seen["body"]["system"] == [{"text": "be brief"}]
    assert seen["body"]["inferenceConfig"] == {"maxTokens": 50}
    assert seen["body"]["messages"] == [{"role": "user", "content": [{"text": "hi"}]}]


def test_region_from_env(monkeypatch):
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["host"] = request.url.host
        return httpx.Response(200, content=delta("x") + frame("messageStop", {}))

    p = make_provider(BUILTIN["bedrock"], api_key=KEY, transport=httpx.MockTransport(handler))
    list(p.stream("m", [Message("user", "hi")]))
    assert seen["host"] == "bedrock-runtime.ap-south-1.amazonaws.com"


def test_event_stream_split_across_chunks():
    data = delta("abc") + delta("def")
    chunks = [data[i : i + 5] for i in range(0, len(data), 5)]
    texts = [json.loads(p)["delta"]["text"] for _, p in iter_event_stream(iter(chunks))]
    assert texts == ["abc", "def"]


def test_corrupt_stream_is_a_provider_error():
    bad = bytearray(delta("abc"))
    bad[-6] ^= 0xFF
    p = make_provider(
        BUILTIN["bedrock"],
        api_key=KEY,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=bytes(bad))),
    )
    with pytest.raises(ProviderError):
        list(p.stream("m", [Message("user", "hi")]))


def test_mid_stream_exception_is_redacted_and_retryable():
    body = delta("a") + frame(
        "throttlingException",
        {"message": f"slow down {KEY}"},
        message_type="exception",
        kind=":exception-type",
    )
    p = make_provider(
        BUILTIN["bedrock"],
        api_key=KEY,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=body)),
    )
    with pytest.raises(ProviderError) as info:
        list(p.stream("m", [Message("user", "hi")]))
    assert info.value.retryable
    assert KEY not in str(info.value)


def test_http_error_never_shows_key():
    p = make_provider(
        BUILTIN["bedrock"],
        api_key=KEY,
        transport=httpx.MockTransport(
            lambda r: httpx.Response(403, json={"message": f"bad token {KEY}"})
        ),
    )
    with pytest.raises(ProviderError) as info:
        list(p.stream("m", [Message("user", "hi")]))
    assert info.value.status == 403
    assert KEY not in str(info.value)


def test_list_models_uses_control_plane(monkeypatch):
    monkeypatch.delenv("AWS_REGION", raising=False)
    monkeypatch.delenv("AWS_DEFAULT_REGION", raising=False)
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return httpx.Response(
            200,
            json={
                "modelSummaries": [
                    {"modelId": "b.model", "outputModalities": ["TEXT"]},
                    {"modelId": "a.model", "outputModalities": ["TEXT"]},
                    {"modelId": "img", "outputModalities": ["IMAGE"]},
                ]
            },
        )

    p = make_provider(BUILTIN["bedrock"], api_key=KEY, transport=httpx.MockTransport(handler))
    assert p.list_models() == ["a.model", "b.model"]
    assert seen["url"].startswith("https://bedrock.us-east-1.amazonaws.com/foundation-models")


def test_resolve_ref_keeps_model_colon(tmp_path):
    spec, model = resolve_ref(
        Config(path=tmp_path / "c.toml", data={}), "bedrock:anthropic.claude-3-haiku-20240307-v1:0"
    )
    assert spec.id == "bedrock" and model.endswith("v1:0")


def test_damaged_stream_message_is_translated_and_english_unchanged():
    from kunji.i18n import t

    assert t("bedrock.stream.damaged", detail="x") == "the response stream was damaged (x)"
    assert t("bedrock.stream.error") == "stream error"


def test_stream_ending_before_message_stop_is_a_retryable_error():
    body = delta("partial")
    p = make_provider(
        BUILTIN["bedrock"],
        api_key=KEY,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=body)),
    )
    with pytest.raises(ProviderError) as info:
        list(p.stream("m", [Message("user", "hi")]))
    assert info.value.retryable


def test_list_models_skips_models_that_cannot_stream(monkeypatch):
    monkeypatch.delenv("AWS_REGION", raising=False)
    monkeypatch.delenv("AWS_DEFAULT_REGION", raising=False)
    summaries = [
        {"modelId": "ok", "outputModalities": ["TEXT"], "responseStreamingSupported": True},
        {"modelId": "unknown", "outputModalities": ["TEXT"]},
        {"modelId": "nostream", "outputModalities": ["TEXT"], "responseStreamingSupported": False},
    ]
    p = make_provider(
        BUILTIN["bedrock"],
        api_key=KEY,
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"modelSummaries": summaries})
        ),
    )
    assert p.list_models() == ["ok", "unknown"]
