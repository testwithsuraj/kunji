import json

import httpx
import pytest
from typer.testing import CliRunner

from kunji import structured
from kunji.cli import app
from kunji.config import Config
from kunji.engine import stream_turn
from kunji.providers import BUILTIN, Message, ProviderError, StructuredOutput, make_provider

SCHEMA = {
    "type": "object",
    "properties": {"total": {"type": "number"}},
    "required": ["total"],
}


def sse(*events: dict | str) -> bytes:
    lines = []
    for e in events:
        lines += ["data: " + (e if isinstance(e, str) else json.dumps(e)), ""]
    return ("\n".join(lines) + "\n").encode()


def openai_reply(text: str) -> httpx.Response:
    body = sse({"choices": [{"delta": {"content": text}}]}, "[DONE]")
    return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})


def test_check_answer_valid_fenced_and_invalid():
    assert structured.check_answer('{"total": 3}', SCHEMA) == ({"total": 3}, "")
    assert structured.check_answer('```json\n{"total": 3}\n```', SCHEMA)[1] == ""
    assert "schema" in structured.check_answer('{"total": "x"}', SCHEMA)[1]
    assert "not valid JSON" in structured.check_answer("nope", None)[1]
    assert structured.check_answer("[1]", None)[1]


def test_load_schema_errors(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{nope")
    with pytest.raises(structured.SchemaError):
        structured.load_schema(str(bad))
    with pytest.raises(structured.SchemaError):
        structured.load_schema(str(tmp_path / "missing.json"))
    bad.write_text('{"type": "nonsense"}')
    with pytest.raises(structured.SchemaError):
        structured.load_schema(str(bad))


def test_ask_structured_retries_once_with_error_then_succeeds():
    seen = []

    def run(messages, wanted):
        seen.append([m.content for m in messages])
        return "oops" if len(seen) == 1 else '{"total": 5}'

    assert structured.ask_structured(run, Message("user", "q"), SCHEMA) == {"total": 5}
    assert len(seen) == 2 and "not valid JSON" in seen[1][-1]


def test_ask_structured_gives_up_after_one_retry():
    calls = []

    def run(messages, wanted):
        calls.append(1)
        return "oops"

    with pytest.raises(structured.InvalidAnswer):
        structured.ask_structured(run, Message("user", "q"), SCHEMA)
    assert len(calls) == 2


def test_openai_sends_json_schema_response_format():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return openai_reply('{"total": 1}')

    p = make_provider(
        BUILTIN["openai"], api_key="sk-test-123456789", transport=httpx.MockTransport(handler)
    )
    list(p.stream("m", [Message("user", "hi")], structured=StructuredOutput(SCHEMA)))
    rf = seen["body"]["response_format"]
    assert rf["type"] == "json_schema" and rf["json_schema"]["schema"] == SCHEMA
    list(p.stream("m", [Message("user", "hi")], structured=StructuredOutput()))
    assert seen["body"]["response_format"] == {"type": "json_object"}


def test_gemini_uses_response_format_too():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return openai_reply("{}")

    p = make_provider(
        BUILTIN["gemini"], api_key="AIza-test-123456789", transport=httpx.MockTransport(handler)
    )
    list(p.stream("m", [Message("user", "hi")], structured=StructuredOutput(SCHEMA)))
    assert seen["body"]["response_format"]["type"] == "json_schema"


def test_anthropic_forces_tool_and_reads_input_json():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        body = sse(
            {"type": "message_start", "message": {"usage": {"input_tokens": 1}}},
            {
                "type": "content_block_delta",
                "delta": {"type": "input_json_delta", "partial_json": '{"total"'},
            },
            {
                "type": "content_block_delta",
                "delta": {"type": "input_json_delta", "partial_json": ": 2}"},
            },
            {"type": "message_stop"},
        )
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    p = make_provider(
        BUILTIN["anthropic"],
        api_key="sk-ant-test-123456789",
        transport=httpx.MockTransport(handler),
    )
    events = list(p.stream("m", [Message("user", "hi")], structured=StructuredOutput(SCHEMA)))
    assert "".join(e.text or "" for e in events) == '{"total": 2}'
    assert seen["body"]["tool_choice"]["type"] == "tool"
    assert seen["body"]["tools"][0]["input_schema"] == SCHEMA


def test_anthropic_rejects_non_object_schema():
    p = make_provider(
        BUILTIN["anthropic"],
        api_key="sk-ant-test-123456789",
        transport=httpx.MockTransport(lambda r: openai_reply("")),
    )
    with pytest.raises(ProviderError):
        list(p.stream("m", [Message("user", "hi")], structured=StructuredOutput({"type": "array"})))


def test_deepseek_schema_unsupported_but_json_object_allowed():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return openai_reply("{}")

    p = make_provider(
        BUILTIN["deepseek"], api_key="sk-test-123456789", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(ProviderError, match="cannot enforce"):
        list(p.stream("m", [Message("user", "hi")], structured=StructuredOutput(SCHEMA)))
    assert not sent
    list(p.stream("m", [Message("user", "hi")], structured=StructuredOutput()))
    assert sent[0]["response_format"] == {"type": "json_object"}


def test_rejected_response_format_gives_clear_error():
    def handler(request):
        return httpx.Response(400, json={"error": {"message": "response_format is not supported"}})

    p = make_provider(
        BUILTIN["openai"], api_key="sk-test-123456789", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(ProviderError, match="does not support structured JSON"):
        list(p.stream("m", [Message("user", "hi")], structured=StructuredOutput(SCHEMA)))


def test_stream_turn_passes_structured(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-123456789")
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return openai_reply('{"total": 1}')

    cfg = Config(path=tmp_path / "config.toml", data={})
    res = stream_turn(
        cfg,
        BUILTIN["openai"],
        "m",
        [Message("user", "x")],
        "",
        structured=StructuredOutput(SCHEMA),
        transport=httpx.MockTransport(handler),
        record=False,
    )
    assert res.text == '{"total": 1}' and "response_format" in seen["body"]


@pytest.fixture
def cli(monkeypatch, tmp_path):
    import kunji.engine as engine

    replies = []
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return openai_reply(replies.pop(0))

    real = engine.stream_turn

    def fake(*a, **kw):
        kw["transport"] = httpx.MockTransport(handler)
        kw["record"] = False
        return real(*a, **kw)

    monkeypatch.setattr(engine, "stream_turn", fake)
    monkeypatch.setenv("KUNJI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-123456789")
    return replies, bodies


def run_ask(args, tmp_path):
    return CliRunner().invoke(app, ["ask", *args, "-m", "openai:gpt-test", "give me data"])


def test_cli_json_schema_prints_only_json(cli, tmp_path):
    replies, bodies = cli
    schema = tmp_path / "s.json"
    schema.write_text(json.dumps(SCHEMA))
    replies.append('{"total": 9}')
    result = run_ask(["--json-schema", str(schema)], tmp_path)
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {"total": 9}
    assert bodies[0]["response_format"]["type"] == "json_schema"


def test_cli_invalid_twice_exits_4(cli, tmp_path):
    replies, bodies = cli
    schema = tmp_path / "s.json"
    schema.write_text(json.dumps(SCHEMA))
    replies += ['{"total": "x"}', '{"total": "y"}']
    result = run_ask(["--json-schema", str(schema)], tmp_path)
    assert result.exit_code == 4
    assert len(bodies) == 2
    assert result.stdout.strip() == ""


def test_cli_json_flag_and_conflict(cli, tmp_path):
    replies, bodies = cli
    replies.append('{"a": 1}')
    result = run_ask(["--json"], tmp_path)
    assert result.exit_code == 0 and json.loads(result.stdout) == {"a": 1}
    assert bodies[0]["response_format"] == {"type": "json_object"}
    schema = tmp_path / "s.json"
    schema.write_text("{}")
    assert run_ask(["--json", "--json-schema", str(schema)], tmp_path).exit_code == 2
    assert run_ask(["--json-schema", str(tmp_path / "nope.json")], tmp_path).exit_code == 2


@pytest.mark.parametrize("text", ['{"total": NaN}', '{"total": Infinity}', '{"total": 1e999}'])
def test_check_answer_rejects_non_finite_numbers(text):
    value, problem = structured.check_answer(text, SCHEMA)
    assert value is None
    assert problem


def test_check_answer_rejects_non_finite_numbers_without_schema():
    assert structured.check_answer('{"a": NaN}', None)[1]


@pytest.mark.parametrize("text", ['{"total": 4.35}', '{"total": 19.99}'])
def test_check_answer_multiple_of_is_decimal_exact(text):
    schema = {"type": "object", "properties": {"total": {"type": "number", "multipleOf": 0.01}}}
    assert structured.check_answer(text, schema)[1] == ""
    assert structured.check_answer('{"total": 4.355}', schema)[1]


def test_cli_interrupt_does_not_start_a_retry(monkeypatch, tmp_path):
    import kunji.engine as engine
    from kunji.providers import Usage

    calls = []

    def fake(*a, **kw):
        calls.append(1)
        return engine.TurnResult(
            BUILTIN["openai"], "gpt-test", "", Usage(), None, 0.1, interrupted=True
        )

    monkeypatch.setattr(engine, "stream_turn", fake)
    monkeypatch.setenv("KUNJI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-123456789")
    result = run_ask(["--json"], tmp_path)
    assert len(calls) == 1
    assert result.exit_code != 4


def test_anthropic_forces_a_single_tool_call():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        body = sse({"type": "message_stop"})
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    p = make_provider(
        BUILTIN["anthropic"],
        api_key="sk-ant-test-123456789",
        transport=httpx.MockTransport(handler),
    )
    list(p.stream("m", [Message("user", "hi")], structured=StructuredOutput(SCHEMA)))
    assert seen["body"]["tool_choice"]["disable_parallel_tool_use"] is True
