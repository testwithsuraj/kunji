import csv
import threading

import httpx
from rich.console import Console
from typer.testing import CliRunner

from kunji import batch, engine
from kunji.cli import app
from kunji.config import Config
from kunji.engine import TurnResult
from kunji.providers import BUILTIN, Usage
from kunji.ui.theme import THEME

runner = CliRunner()


def test_file_items_render_saved_prompt_placeholders_and_avoid_name_collisions(tmp_path):
    first = tmp_path / "a" / "note.md"
    second = tmp_path / "b" / "note.md"
    first.parent.mkdir()
    second.parent.mkdir()
    first.write_text("alpha", encoding="utf-8")
    second.write_text("beta", encoding="utf-8")

    items = batch.file_items([first, second], "Summarize {name}: {input}", tmp_path / "out")

    assert [item.prompt for item in items] == [
        "Summarize note.md: alpha",
        "Summarize note.md: beta",
    ]
    assert [item.output.name for item in items] == ["note.md", "note-2.md"]


def test_csv_items_support_text_and_named_column_placeholders(tmp_path):
    source = tmp_path / "reviews.csv"
    source.write_text("text,lang\ngreat,en\nbueno,es\n", encoding="utf-8")

    items, fields = batch.csv_items(source, "text", "Classify {text} in {lang}")

    assert fields == ["text", "lang"]
    assert [item.prompt for item in items] == ["Classify great in en", "Classify bueno in es"]
    assert len({item.key for item in items}) == 2


def test_run_items_uses_mock_transport_records_usage_and_resumes(tmp_path, monkeypatch):
    calls = []
    lock = threading.Lock()

    def handler(request):
        with lock:
            calls.append(request)
        body = b'data: {"choices":[{"delta":{"content":"done"}}]}\n\ndata: [DONE]\n\n'
        return httpx.Response(200, content=body)

    transport = httpx.MockTransport(handler)
    real_stream = engine.stream_turn

    def mocked_stream(*args, **kwargs):
        return real_stream(*args, **kwargs, transport=transport)

    monkeypatch.setattr(batch, "stream_turn", mocked_stream)
    items = [
        batch.BatchItem(str(index), f"item {index}", f"prompt {index}", index=index)
        for index in range(3)
    ]
    cfg = Config.load()

    results, stats = batch.run_items(
        cfg, items, BUILTIN["ollama"], "llama", jobs=2, completed={"0"}
    )

    assert len(calls) == 2
    assert [result.ok for result in results] == [True, True, True]
    assert stats.done == 2 and stats.skipped == 1 and stats.failed == 0
    from kunji import usage

    assert usage.summary(1)[0].requests == 2


def test_csv_output_and_state_are_atomic_and_resumable(tmp_path):
    source = tmp_path / "in.csv"
    source.write_text("text\nfirst\nsecond\n", encoding="utf-8")
    items, fields = batch.csv_items(source, "text", "{text}")
    output = tmp_path / "out.csv"
    state_file = batch.state_path(output)
    state = {
        items[0].key: {
            "ok": True,
            "result": "positive",
            "error": "",
            "model": "ollama:llama",
        }
    }

    batch.write_csv(output, fields, items, state)
    batch.save_state(state_file, state)

    with output.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert rows == [
        {"text": "first", "result": "positive", "error": "", "model": "ollama:llama"}
    ]
    assert batch.load_state(state_file) == state


def test_progress_renders_from_40_to_200_columns():
    cfg = Config.load()
    stats = batch.BatchStats(10)
    for width in (40, 80, 200):
        console = Console(
            theme=THEME, width=width, record=True, force_terminal=True, color_system=None
        )
        console.print(batch.BatchProgress(cfg, stats))
        assert all(len(line) <= width for line in console.export_text().splitlines())


def test_file_batch_cli_writes_results_and_skips_them_on_resume(tmp_path, monkeypatch):
    source = tmp_path / "note.txt"
    source.write_text("hello", encoding="utf-8")
    output = tmp_path / "results"
    calls = []

    def fake_turn(cfg, spec, model, messages, **kwargs):
        calls.append(messages[0].content)
        return TurnResult(spec, model, "summary", Usage(2, 1), 0.001, 0.1)

    monkeypatch.setattr(batch, "stream_turn", fake_turn)
    args = [
        "batch",
        "Summarize {text}",
        str(source),
        "--out",
        str(output),
        "--model",
        "ollama:llama",
        "--yes",
    ]

    first = runner.invoke(app, args)
    second = runner.invoke(app, args)

    assert first.exit_code == 0, first.output
    assert second.exit_code == 0, second.output
    assert calls == ["Summarize hello"]
    assert (output / "note.txt").read_text(encoding="utf-8") == "summary\n"
    assert "already complete" in second.output
