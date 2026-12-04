import httpx
from typer.testing import CliRunner

from kunji import scan
from kunji.cli import app
from kunji.config import Config

runner = CliRunner()


def _transport(live: dict[int, int], seen: list[str] | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(str(request.url))
        count = live.get(request.url.port)
        if count is None:
            raise httpx.ConnectError("refused")
        return httpx.Response(200, json={"data": [{"id": f"m{i}"} for i in range(count)]})

    return httpx.MockTransport(handler)


def test_scan_finds_servers_with_model_counts_on_loopback_only():
    seen: list[str] = []
    found = scan.scan(_transport({11434: 3, 1234: 1}, seen))
    assert [(f.server.id, f.models) for f in found] == [("ollama", 3), ("lmstudio", 1)]
    assert len(seen) == 5
    assert all(u.startswith("http://127.0.0.1:") and u.endswith("/v1/models") for u in seen)


def test_scan_ignores_bad_answers():
    def handler(request):
        return httpx.Response(200, text="<html>not json</html>")

    assert scan.scan(httpx.MockTransport(handler)) == []


def test_command_lists_and_saves_with_yes(monkeypatch):
    real = scan.scan
    monkeypatch.setattr(scan, "scan", lambda: real(_transport({11434: 2, 1234: 4, 8000: 0})))
    result = runner.invoke(app, ["providers", "scan", "--yes"])
    assert result.exit_code == 0, result.output
    assert "LM Studio" in result.output and "vLLM" in result.output
    cfg = Config.load()
    assert cfg.get("custom_providers.lmstudio")["base_url"] == "http://127.0.0.1:1234/v1"
    assert cfg.get("custom_providers.vllm")["needs_key"] is False
    assert cfg.get("custom_providers.ollama") is None  # built in already
    assert "already added as ollama" in " ".join(result.output.split())


def test_command_saves_nothing_without_yes_when_not_interactive(monkeypatch):
    real = scan.scan
    monkeypatch.setattr(scan, "scan", lambda: real(_transport({1234: 1})))
    result = runner.invoke(app, ["providers", "scan"])
    assert result.exit_code == 0
    assert Config.load().get("custom_providers.lmstudio") is None


def test_command_when_nothing_found(monkeypatch):
    monkeypatch.setattr(scan, "scan", lambda: [])
    result = runner.invoke(app, ["providers", "scan"])
    assert result.exit_code == 0
    assert "No local model servers found" in result.output


def test_no_probe_unless_command_runs(monkeypatch):
    calls = []
    monkeypatch.setattr(scan, "probe", lambda *a, **k: calls.append(a))
    runner.invoke(app, ["providers"])
    assert calls == []


def test_scan_table_fits_40_to_200_columns(monkeypatch, console_at):
    real = scan.scan
    monkeypatch.setattr(scan, "scan", lambda: real(_transport({11434: 2, 1234: 4, 1337: 9})))
    for width in (40, 60, 100, 200):
        console = console_at(width)
        runner.invoke(app, ["providers", "scan"])
        text = console.export_text()
        assert "LM Studio" in text
        assert all(len(line) <= width for line in text.splitlines())


def test_first_run_asks_before_scanning(monkeypatch):
    from kunji import home as home_mod
    from kunji.ui import input as ui_input

    calls = []
    monkeypatch.setattr(home_mod.checkin, "check_updates_in_background", lambda cfg: None)
    monkeypatch.setattr(scan, "scan", lambda: calls.append(1) or [])
    monkeypatch.setattr(home_mod, "interactive", lambda: True)
    monkeypatch.setattr(ui_input, "confirm", lambda *a, **k: False)
    home_mod.Home()._scan_local()
    assert calls == []  # declined: nothing probed
    monkeypatch.setattr(ui_input, "confirm", lambda *a, **k: True)
    home_mod.Home()._scan_local()
    assert calls == [1]


def test_first_run_never_scans_without_a_terminal(monkeypatch):
    from kunji import home as home_mod

    calls = []
    monkeypatch.setattr(home_mod.checkin, "check_updates_in_background", lambda cfg: None)
    monkeypatch.setattr(scan, "scan", lambda: calls.append(1) or [])
    monkeypatch.setattr(home_mod, "interactive", lambda: False)
    home_mod.Home()._scan_local()
    assert calls == []


def test_scan_saves_under_a_free_id_when_the_id_is_taken(monkeypatch):
    cfg = Config.load()
    cfg.set("providers.ollama", {"base_url": "http://remote.example:11434/v1"})
    cfg.set(
        "custom_providers.lmstudio",
        {"name": "Mine", "base_url": "http://10.0.0.5:1234/v1", "needs_key": False},
    )
    cfg.save()
    real = scan.scan
    monkeypatch.setattr(scan, "scan", lambda: real(_transport({11434: 1, 1234: 1})))
    result = runner.invoke(app, ["providers", "scan", "--yes"])
    assert result.exit_code == 0, result.output
    cfg = Config.load()
    assert cfg.get("custom_providers.ollama-2")["base_url"] == "http://127.0.0.1:11434/v1"
    assert cfg.get("custom_providers.lmstudio-2")["base_url"] == "http://127.0.0.1:1234/v1"
    assert cfg.get("custom_providers.lmstudio")["base_url"] == "http://10.0.0.5:1234/v1"


def test_a_saved_keyless_server_counts_as_configured(monkeypatch):
    from kunji import home as home_mod

    monkeypatch.setattr(home_mod.checkin, "check_updates_in_background", lambda cfg: None)
    cfg = Config.load()
    cfg.set(
        "custom_providers.lmstudio",
        {"name": "LM Studio", "base_url": "http://127.0.0.1:1234/v1", "needs_key": False},
    )
    cfg.save()
    assert home_mod.Home().configured() == ["lmstudio"]
