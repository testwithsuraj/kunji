"""--max-cost: a per-run spending cap for chat, ask and compare."""

import json
import time

import httpx
import pytest
from typer.testing import CliRunner

import kunji.cli as cli
from kunji import engine
from kunji.catalog import Catalog
from kunji.cli import app
from kunji.config import Config, cache_dir
from kunji.engine import CostCapError, RunCap, stream_turn
from kunji.providers import BUILTIN, Message

runner = CliRunner()
SPEC = BUILTIN["openai"]
CHUNK = "x" * 40  # 10 estimated tokens


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-123456789")


def _sse(n: int) -> bytes:
    events = [{"choices": [{"delta": {"content": CHUNK}}]} for _ in range(n)]
    lines = [f"data: {json.dumps(e)}\n" for e in events] + ["data: [DONE]\n"]
    return "\n".join(lines).encode()


def _transport(n: int = 50):
    return httpx.MockTransport(lambda r: httpx.Response(200, content=_sse(n)))


def _cfg(**extra) -> Config:
    cfg = Config.load()
    # $1 per 1M input tokens, $1000 per 1M output tokens: one 10-token chunk costs $0.01.
    cfg.set("pricing", {"openai:gpt-x": {"input": 1, "output": 1000}})
    for key, value in extra.items():
        cfg.set(key.replace("__", "."), value)
    return cfg


def _turn(cfg, cap, text="hi", n=50):
    return stream_turn(
        cfg,
        SPEC,
        "gpt-x",
        [Message("user", text)],
        catalog=Catalog(cfg),
        transport=_transport(n),
        cap=cap,
    )


def test_streaming_stops_at_the_limit_and_keeps_the_partial_answer():
    cfg = _cfg()
    cap = RunCap(cfg, 0.05)
    result = _turn(cfg, cap)
    assert result.capped
    assert 0 < len(result.text) < 50 * len(CHUNK)
    assert cap.hit
    # The cost of the partial answer is still recorded, and it is near the limit.
    assert result.cost_usd is not None and 0.04 <= result.cost_usd <= 0.08


def test_no_cap_streams_everything():
    cfg = _cfg()
    result = _turn(cfg, None, n=5)
    assert not result.capped
    assert result.text == CHUNK * 5


def test_under_the_limit_is_not_capped():
    cfg = _cfg()
    cap = RunCap(cfg, 10.0)
    result = _turn(cfg, cap, n=5)
    assert not result.capped and not cap.hit
    assert cap.spent_usd == pytest.approx(result.cost_usd)


def test_input_estimate_over_the_limit_refuses_before_sending():
    cfg = _cfg()
    cfg.set("pricing", {"openai:gpt-x": {"input": 1_000_000, "output": 1}})
    sent = []

    def handler(request):
        sent.append(request)
        return httpx.Response(200, content=_sse(1))

    with pytest.raises(CostCapError):
        stream_turn(
            cfg,
            SPEC,
            "gpt-x",
            [Message("user", "a" * 400)],
            catalog=Catalog(cfg),
            transport=httpx.MockTransport(handler),
            cap=RunCap(cfg, 1.0),
        )
    assert sent == []


def test_spent_so_far_counts_against_later_turns():
    cfg = _cfg()
    cap = RunCap(cfg, 0.05)
    _turn(cfg, cap)
    with pytest.raises(CostCapError):
        _turn(cfg, cap)


def test_limit_is_in_the_display_currency():
    cfg = _cfg(display__currency="INR", display__usd_rate=100)
    cap = RunCap(cfg, 5.0)  # 5 rupees = $0.05
    assert cap.limit_usd == pytest.approx(0.05)
    assert _turn(cfg, cap).capped


def test_unpriced_model_cannot_be_capped():
    cfg = Config.load()
    with pytest.raises(engine.ProviderError) as exc:
        _turn(cfg, RunCap(cfg, 1.0), n=1)
    assert "gpt-x" in exc.value.message


@pytest.mark.parametrize(
    "name, key",
    [("openrouter_prices.json", "openai/gpt-x"), ("kunji_prices.json", "openai:gpt-x")],
)
def test_prices_from_the_catalog_and_openrouter_are_used(name, key):
    cache_dir().mkdir(parents=True, exist_ok=True)
    (cache_dir() / name).write_text(
        json.dumps({"fetched_at": time.time(), "prices": {key: [1.0, 1000.0]}})
    )
    cfg = Config(path=cache_dir() / "c.toml", data={"network": {"catalog": True}})
    assert Catalog(cfg).price_for("openai", "gpt-x", "openai") is not None
    assert _turn(cfg, RunCap(cfg, 0.05)).capped


def test_provider_cost_over_the_limit_sets_the_cap_flag():
    cfg = _cfg()
    usage = {"usage": {"prompt_tokens": 1, "completion_tokens": 500}}
    body = _sse(2).replace(b"data: [DONE]", f"data: {json.dumps(usage)}\n\ndata: [DONE]".encode())
    cap = RunCap(cfg, 0.10)
    result = stream_turn(
        cfg,
        SPEC,
        "gpt-x",
        [Message("user", "hi")],
        catalog=Catalog(cfg),
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=body)),
        cap=cap,
    )
    assert not result.capped
    assert cap.spent_usd > cap.limit_usd
    assert cap.hit
    assert "partial" not in cap.stopped_message()


def test_request_rejected_before_generation_releases_the_reservation():
    cfg = _cfg()
    cap = RunCap(cfg, 1.0)
    with pytest.raises(engine.ProviderError):
        stream_turn(
            cfg,
            SPEC,
            "gpt-x",
            [Message("user", "a" * 400)],
            catalog=Catalog(cfg),
            transport=httpx.MockTransport(lambda r: httpx.Response(429, json={"error": "slow"})),
            cap=cap,
        )
    assert cap.spent_usd == 0
    assert not cap.hit


def test_failure_after_streaming_started_keeps_the_running_estimate():
    cap = RunCap(_cfg(), 1.0)
    cap.admit(1, 0.01)
    cap.update(1, 0.2)
    cap.abort(1)
    assert cap.spent_usd == pytest.approx(0.2)


def test_chat_ends_after_the_cap_is_hit(monkeypatch):
    from kunji import chat as chat_module

    prompts = []

    class FakeSession:
        def prompt(self, message):
            prompts.append(message)
            if len(prompts) > 3:
                raise EOFError
            return "hello"

    monkeypatch.setattr(chat_module, "chat_prompt", lambda *a, **k: FakeSession())
    cfg = _cfg(default_model="ollama:llama")
    cap = RunCap(cfg, 1.0)
    session = chat_module.ChatSession(cfg, cap=cap)

    def send(text):
        cap.hit = True
        return True

    monkeypatch.setattr(session, "send", send)
    session.run()
    assert len(prompts) == 1


# CLI ------------------------------------------------------------------------------------


@pytest.fixture
def fake_turn(monkeypatch):
    """Replace the network call: report a capped turn when a cap is passed."""

    def fake(cfg, spec, model_id, messages, system, **kwargs):
        cap = kwargs.get("cap")
        cap.hit = True
        return engine.TurnResult(
            spec,
            model_id,
            "partial",
            engine.Usage(1, 1, estimated=True),
            0.01,
            0.1,
            capped=True,
        )

    monkeypatch.setattr(engine, "stream_turn", fake)


def test_ask_exits_3_when_capped_and_keeps_the_partial_answer(fake_turn):
    result = runner.invoke(
        cli.app, ["ask", "-m", "ollama:llama", "--raw", "--max-cost", "0.5", "hello"]
    )
    assert result.exit_code == 3
    assert "partial" in result.output
    assert "--max-cost" in result.output


def test_ask_refusal_exits_3(monkeypatch):
    def refuse(*a, **k):
        raise CostCapError("Not sent: --max-cost", hint="Raise it")

    monkeypatch.setattr(engine, "stream_turn", refuse)
    result = runner.invoke(
        cli.app, ["ask", "-m", "ollama:llama", "--raw", "--max-cost", "0.5", "hello"]
    )
    assert result.exit_code == 3


@pytest.mark.parametrize("value", ["0", "-1", "abc", "nan", "inf"])
def test_invalid_limit_is_a_usage_error(value, fake_turn):
    result = runner.invoke(
        app, ["ask", "-m", "ollama:llama", "--raw", "--max-cost", value, "hello"]
    )
    assert result.exit_code == 2


def test_without_the_flag_exit_code_is_unchanged(monkeypatch):
    seen = {}

    def fake(cfg, spec, model_id, messages, system, **kwargs):
        seen["cap"] = kwargs.get("cap", "missing")
        return engine.TurnResult(spec, model_id, "ok", engine.Usage(1, 1), 0.0, 0.1)

    monkeypatch.setattr(engine, "stream_turn", fake)
    result = runner.invoke(app, ["ask", "-m", "ollama:llama", "--raw", "hello"])
    assert result.exit_code == 0
    assert seen["cap"] is None


def test_i18n_strings_exist_in_english_and_hindi():
    from kunji.locales import en, hi

    keys = {k for k in en.MESSAGES if k.startswith("cap.")}
    assert keys and keys == {k for k in hi.MESSAGES if k.startswith("cap.")}
