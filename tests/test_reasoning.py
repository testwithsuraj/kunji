"""Reasoning effort (/think, chat.reasoning), thinking events, the lane and /thoughts."""

import json

import httpx
import pytest

from kunji import history
from kunji.chat import ChatSession
from kunji.config import Config, ConfigError, validate_setting
from kunji.engine import stream_turn
from kunji.providers import BUILTIN, Message, make_provider
from kunji.ui.components import StreamView, ThinkingLane, thought_summary


def sse(*events):
    lines = []
    for e in events:
        lines.append("data: " + (e if isinstance(e, str) else json.dumps(e)))
        lines.append("")
    return ("\n".join(lines) + "\n").encode()


def transport(events, seen):
    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200, content=sse(*events), headers={"content-type": "text/event-stream"}
        )

    return httpx.MockTransport(handler)


def anthropic_events():
    return [
        {"type": "message_start", "message": {"usage": {"input_tokens": 5}}},
        {
            "type": "content_block_delta",
            "delta": {"type": "thinking_delta", "thinking": "Let me think. "},
        },
        {"type": "content_block_delta", "delta": {"type": "signature_delta", "signature": "x"}},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "42"}},
        {"type": "message_delta", "usage": {"output_tokens": 30}},
        {"type": "message_stop"},
    ]


def test_anthropic_thinking_request_and_events():
    seen = {}
    p = make_provider(
        BUILTIN["anthropic"], api_key="k-123456789", transport=transport(anthropic_events(), seen)
    )
    events = list(p.stream("claude", [Message("user", "q")], max_tokens=4096, reasoning="medium"))
    assert seen["body"]["thinking"] == {"type": "enabled", "budget_tokens": 8192}
    assert seen["body"]["max_tokens"] > 8192
    assert "temperature" not in seen["body"]
    assert [e.thinking for e in events if e.thinking] == ["Let me think. "]
    assert "".join(e.text for e in events if e.text) == "42"


def test_anthropic_off_sends_no_thinking():
    seen = {}
    p = make_provider(
        BUILTIN["anthropic"], api_key="k-123456789", transport=transport(anthropic_events(), seen)
    )
    list(p.stream("claude", [Message("user", "q")], max_tokens=4096))
    assert "thinking" not in seen["body"]
    assert seen["body"]["max_tokens"] == 4096


def test_anthropic_keeps_large_max_tokens():
    seen = {}
    p = make_provider(
        BUILTIN["anthropic"], api_key="k-123456789", transport=transport(anthropic_events(), seen)
    )
    list(p.stream("claude", [Message("user", "q")], max_tokens=50_000, reasoning="low"))
    assert seen["body"]["max_tokens"] == 50_000


@pytest.mark.parametrize("field", ["reasoning_content", "reasoning"])
def test_openai_compat_reasoning_deltas_and_effort(field):
    seen = {}
    events = [
        {"choices": [{"delta": {field: "hmm"}}]},
        {"choices": [{"delta": {"content": "ok"}}]},
        "[DONE]",
    ]
    p = make_provider(
        BUILTIN["openai"], api_key="sk-test-123456789", transport=transport(events, seen)
    )
    out = list(p.stream("o3", [Message("user", "q")], reasoning="high"))
    assert seen["body"]["reasoning_effort"] == "high"
    assert [e.thinking for e in out if e.thinking] == ["hmm"]
    assert [e.text for e in out if e.text] == ["ok"]


def test_openai_compat_off_sends_no_effort():
    seen = {}
    p = make_provider(
        BUILTIN["openai"],
        api_key="sk-test-123456789",
        transport=transport([{"choices": [{"delta": {"content": "x"}}]}, "[DONE]"], seen),
    )
    list(p.stream("m", [Message("user", "q")]))
    assert "reasoning_effort" not in seen["body"]


def test_validate_setting():
    validate_setting("chat.reasoning", "high")
    with pytest.raises(ConfigError):
        validate_setting("chat.reasoning", "max")
    with pytest.raises(ConfigError):
        validate_setting("chat.save_thinking", "yes")


def run_turn(cfg, level=None):
    seen, thoughts = {}, []
    result = stream_turn(
        cfg,
        BUILTIN["anthropic"],
        "claude",
        [Message("user", "q")],
        transport=transport(anthropic_events(), seen),
        record=False,
        on_thinking=thoughts.append,
        reasoning=level,
    )
    return result, seen, thoughts


def test_engine_collects_thinking_and_reads_config(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k-123456789")
    cfg = Config.load()
    cfg.set("chat.reasoning", "low")
    result, seen, thoughts = run_turn(cfg)
    assert seen["body"]["thinking"]["budget_tokens"] == 2048
    assert result.thinking == "Let me think. "
    assert result.text == "42"
    assert thoughts == ["Let me think. "]
    assert result.thinking_seconds >= 0


def make_session(monkeypatch, **chat):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k-123456789")
    cfg = Config.load()
    cfg.set("default_model", "anthropic:claude")
    for k, v in chat.items():
        cfg.set(f"chat.{k}", v)
    return cfg, ChatSession(cfg)


def answer_once(session, monkeypatch):
    from kunji import chat as chat_mod

    real = chat_mod.stream_turn
    monkeypatch.setattr(
        chat_mod,
        "stream_turn",
        lambda *a, **kw: real(*a, **{**kw, "transport": transport(anthropic_events(), {})}),
    )
    assert session.send("what is it?")


def test_thinking_not_saved_by_default(monkeypatch, console_at):
    console_at(80)
    cfg, session = make_session(monkeypatch, reasoning="medium")
    answer_once(session, monkeypatch)
    assert session.messages[-1].thinking == "Let me think. "
    saved = history.load(session.record.id) if hasattr(history, "load") else None
    blob = json.dumps(session.record.messages)
    assert "Let me think" not in blob
    assert saved is None or "Let me think" not in json.dumps(saved.messages)


def test_thinking_saved_when_enabled(monkeypatch, console_at):
    console_at(80)
    cfg, session = make_session(monkeypatch, reasoning="medium", save_thinking=True)
    answer_once(session, monkeypatch)
    assert session.record.messages[-1]["meta"]["thinking"] == "Let me think. "


@pytest.mark.parametrize("width", [40, 80, 200])
def test_summary_and_thoughts_command(monkeypatch, console_at, width):
    console = console_at(width)
    cfg, session = make_session(monkeypatch, reasoning="medium")
    answer_once(session, monkeypatch)
    out = console.export_text(styles=False, clear=False)
    assert "Thought for" in out and "tokens" in out
    session.cmd_thoughts("")
    assert "Let me think." in console.export_text(styles=False, clear=False)


def test_thoughts_without_reasoning(monkeypatch, console_at):
    console = console_at(80)
    cfg, session = make_session(monkeypatch)
    session.messages.append(Message("assistant", "hi"))
    session.cmd_thoughts("")
    assert "No reasoning" in console.export_text(styles=False, clear=False)


def test_think_command(monkeypatch, console_at):
    console = console_at(80)
    cfg, session = make_session(monkeypatch)
    session.command("/think high")
    assert session.reasoning == "high"
    session.command("/think bogus")
    assert session.reasoning == "high"
    assert "Unknown reasoning level" in console.export_text(styles=False, clear=False)
    assert cfg.get("chat.reasoning") == "off"


@pytest.mark.parametrize("width", [40, 64, 120, 200])
def test_thinking_lane_shows_last_lines(console_at, width):
    console = console_at(width)
    view = StreamView(motion=False)
    view.thinking = "\n".join(f"step number {i} of the long reasoning" for i in range(10))
    console.print(view)
    out = console.export_text(styles=False, clear=False)
    assert "step number 9" in out and "step number 7" in out
    assert "step number 6" not in out
    assert all(len(line) <= width for line in out.splitlines())
    console.print(ThinkingLane("x" * 500))
    assert all(len(line) <= width for line in console.export_text(clear=False).splitlines())


def test_thought_summary_text():
    assert thought_summary(12.0, 1800).plain.strip() == "Thought for 12.0s · 1.8k tokens"
    assert thought_summary(1.0, 40).plain.strip() == "Thought for 1.0s · 40 tokens"


def test_config_set_reasoning_off_is_kept_as_text():
    from typer.testing import CliRunner

    from kunji.cli import app

    runner = CliRunner()
    assert runner.invoke(app, ["config", "set", "chat.reasoning", "high"]).exit_code == 0
    result = runner.invoke(app, ["config", "set", "chat.reasoning", "off"])
    assert result.exit_code == 0, result.output
    assert Config.load().get("chat.reasoning") == "off"


def test_estimated_usage_counts_thinking_tokens(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k-123456789")
    events = [
        {
            "type": "content_block_delta",
            "delta": {"type": "thinking_delta", "thinking": "t" * 400},
        },
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "42"}},
        {"type": "message_stop"},
    ]
    result = stream_turn(
        Config.load(),
        BUILTIN["anthropic"],
        "claude",
        [Message("user", "q")],
        transport=transport(events, {}),
        record=False,
        reasoning="low",
    )
    assert result.usage.estimated
    assert result.usage.reasoning_tokens >= 100
    assert result.usage.output_tokens >= result.usage.reasoning_tokens
