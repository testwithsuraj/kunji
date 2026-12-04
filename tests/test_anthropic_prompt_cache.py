"""Anthropic prompt caching: request breakpoints, the setting, and the savings shown."""

import json
import time

import httpx
import pytest

from kunji import usage
from kunji.catalog import Catalog
from kunji.chat import meta_line
from kunji.config import Config, cache_dir
from kunji.engine import stream_turn
from kunji.providers import BUILTIN, Message

EPHEMERAL = {"type": "ephemeral"}
USAGE_START = {
    "type": "message_start",
    "message": {
        "usage": {
            "input_tokens": 200_000,
            "cache_read_input_tokens": 800_000,
            "cache_creation_input_tokens": 0,
        }
    },
}


def _sse(*events: dict) -> bytes:
    return "".join(f"data: {json.dumps(e)}\n\n" for e in events).encode()


def _reply() -> bytes:
    return _sse(
        USAGE_START,
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hi"}},
        {"type": "message_delta", "usage": {"output_tokens": 100_000}},
        {"type": "message_stop"},
    )


def _price_cache() -> None:
    path = cache_dir() / "openrouter_prices.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    prices = {"anthropic/claude-z": [3.0, 15.0, 0.3, 3.75]}
    path.write_text(json.dumps({"fetched_at": time.time(), "prices": prices}))


def _run(data: dict, messages: list[Message], system: str = "You are terse."):
    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, content=_reply())

    cfg = Config(path=cache_dir() / "c.toml", data={"network": {"catalog": True}, **data})
    result = stream_turn(
        cfg,
        BUILTIN["anthropic"],
        "claude-z",
        messages,
        system=system,
        catalog=Catalog(cfg),
        transport=httpx.MockTransport(handler),
    )
    return cfg, result, sent[0]


HISTORY = [Message("user", "q1"), Message("assistant", "a1"), Message("user", "q2")]


def test_request_marks_system_and_last_stable_message(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-abcdefghijkl")
    _, _, body = _run({}, HISTORY)
    assert body["system"] == [
        {"type": "text", "text": "You are terse.", "cache_control": EPHEMERAL}
    ]
    assert body["messages"][1]["content"] == [
        {"type": "text", "text": "a1", "cache_control": EPHEMERAL}
    ]
    assert body["messages"][0]["content"] == "q1"
    assert body["messages"][2]["content"] == "q2"


def test_single_message_only_marks_system(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-abcdefghijkl")
    _, _, body = _run({}, [Message("user", "hi")])
    assert body["system"][0]["cache_control"] == EPHEMERAL
    assert body["messages"] == [{"role": "user", "content": "hi"}]


def test_setting_false_sends_no_breakpoints(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-abcdefghijkl")
    cfg = {"providers": {"anthropic": {"prompt_cache": False}}}
    _, _, body = _run(cfg, HISTORY)
    assert body["system"] == "You are terse."
    assert "cache_control" not in json.dumps(body)


def test_saved_amount_matches_recorded_usage(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-abcdefghijkl")
    _price_cache()
    cfg, result, _ = _run({}, HISTORY)
    (entry,) = usage.entries()
    assert (entry["in"], entry["cached_in"]) == (1_000_000, 800_000)
    # Recomputed from the recorded payload: cached input at 0.3 instead of 3 per 1M.
    full = entry["in"] * 3.0 + entry["out"] * 15.0
    paid = (entry["in"] - entry["cached_in"]) * 3.0 + entry["cached_in"] * 0.3 + entry["out"] * 15.0
    assert result.cost_usd == pytest.approx(paid / 1e6) == pytest.approx(entry["cost"])
    assert result.saved_usd == pytest.approx((full - paid) / 1e6) == pytest.approx(2.16)
    line = meta_line(result, cfg).plain
    assert "1,000,000 in (800,000 cached) · saved $2.16 · " in line


def test_no_saving_shown_without_cache_hits(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-abcdefghijkl")
    _price_cache()
    body = _sse(
        {"type": "message_start", "message": {"usage": {"input_tokens": 500}}},
        {"type": "message_delta", "usage": {"output_tokens": 5}},
    )
    cfg = Config(path=cache_dir() / "c.toml", data={"network": {"catalog": True}})
    result = stream_turn(
        cfg,
        BUILTIN["anthropic"],
        "claude-z",
        HISTORY,
        catalog=Catalog(cfg),
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=body)),
    )
    assert result.saved_usd is None
    assert "cached" not in meta_line(result, cfg).plain
    assert "saved" not in meta_line(result, cfg).plain
