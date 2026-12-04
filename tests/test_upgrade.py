import json
import subprocess
import sys
import time

import pytest
from typer.testing import CliRunner

from kunji import checkin, upgrade
from kunji.cli import app
from kunji.config import Config, cache_dir

runner = CliRunner()


def _cache_latest(version: str) -> None:
    path = cache_dir() / "update.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"fetched_at": time.time(), "latest": version}))


def test_notice_only_when_newer():
    cfg = Config.load()
    assert upgrade.notice(cfg) is None
    _cache_latest("99.0.0")
    line = upgrade.notice(cfg)
    assert line is not None and "99.0.0" in line.plain and "kunji upgrade" in line.plain
    cfg.set("updates.check", False)
    assert upgrade.notice(cfg) is None


def test_upgrade_says_up_to_date(monkeypatch):
    monkeypatch.setattr(checkin, "check_updates", lambda cfg, force=False: None)
    result = runner.invoke(app, ["upgrade"])
    assert result.exit_code == 0 and "latest version" in result.output


def test_upgrade_check_only(monkeypatch):
    monkeypatch.setattr(checkin, "check_updates", lambda cfg, force=False: "99.0.0")
    result = runner.invoke(app, ["upgrade", "--check"])
    assert result.exit_code == 0 and "kunji upgrade" in result.output


def test_upgrade_runs_pip_with_same_python(monkeypatch):
    calls = {}
    monkeypatch.setattr(checkin, "check_updates", lambda cfg, force=False: "99.0.0")
    monkeypatch.setattr(upgrade, "on_windows", lambda: False)
    monkeypatch.setattr(subprocess, "call", lambda cmd: calls.setdefault("cmd", cmd) and 0)
    result = runner.invoke(app, ["upgrade"])
    assert calls["cmd"][:3] == [sys.executable, "-m", "pip"]
    assert "--upgrade" in calls["cmd"] and "kunji" in calls["cmd"]
    assert result.exit_code == 0


def test_windows_upgrade_script_is_valid_python(monkeypatch):
    launched = {}

    class FakePopen:
        def __init__(self, args, **kwargs):
            launched["args"] = args

    monkeypatch.setattr(upgrade, "on_windows", lambda: True)
    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    from io import StringIO

    from rich.console import Console

    assert upgrade.start_upgrade(Console(file=StringIO())) == 0
    script = launched["args"][2]
    compile(script, "<upgrade>", "exec")  # must not be a syntax error
    assert "pip" in script and "--upgrade" in script


def test_standalone_points_to_download(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    from io import StringIO

    from rich.console import Console

    out = StringIO()
    assert upgrade.start_upgrade(Console(file=out, width=200)) == 0
    assert "kunji-windows-x64.exe" in out.getvalue()


def _fake_uv_install(monkeypatch, tmp_path, uv: str | None):
    (tmp_path / "uv-receipt.toml").write_text("[tool]\n")
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    monkeypatch.setattr(upgrade, "find_uv", lambda: uv)
    monkeypatch.setattr(upgrade, "on_windows", lambda: False)
    monkeypatch.setattr(checkin, "check_updates", lambda cfg, force=False: "99.0.0")


def test_pip_install_is_not_a_uv_install():
    assert not upgrade.installed_with_uv()
    assert upgrade.upgrade_command() == upgrade.pip_command()


def test_uv_install_upgrades_with_uv(monkeypatch, tmp_path):
    calls = {}
    _fake_uv_install(monkeypatch, tmp_path, "/fake/bin/uv")
    monkeypatch.setattr(subprocess, "call", lambda cmd: calls.setdefault("cmd", cmd) and 0)
    result = runner.invoke(app, ["upgrade"])
    assert calls["cmd"] == ["/fake/bin/uv", "tool", "upgrade", "kunji"]
    assert result.exit_code == 0 and "uv tool upgrade kunji" in result.output


def test_uv_install_without_uv_points_to_installer(monkeypatch, tmp_path):
    _fake_uv_install(monkeypatch, tmp_path, None)
    monkeypatch.setattr(subprocess, "call", lambda cmd: pytest.fail("must not run anything"))
    result = runner.invoke(app, ["upgrade"])
    assert result.exit_code == 1 and "install.sh" in result.output


def test_windows_uv_upgrade_runs_in_new_window(monkeypatch, tmp_path):
    launched = {}

    class FakePopen:
        def __init__(self, args, **kwargs):
            launched["args"] = args

    _fake_uv_install(monkeypatch, tmp_path, r"C:\Users\me\.local\bin\uv.exe")
    monkeypatch.setattr(upgrade, "on_windows", lambda: True)
    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    from io import StringIO

    from rich.console import Console

    assert upgrade.start_upgrade(Console(file=StringIO())) == 0
    script = launched["args"][2]
    compile(script, "<upgrade>", "exec")
    assert "uv.exe" in script and "'tool', 'upgrade', 'kunji'" in script
    assert "install.ps1" in upgrade.installer_command()


def _fake_pypi(monkeypatch, latest: str) -> list:
    import httpx

    requests: list = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"info": {"version": latest}})

    real = httpx.Client
    monkeypatch.setattr(
        checkin.httpx, "Client", lambda **kw: real(**kw, transport=httpx.MockTransport(handler))
    )
    return requests


def test_upgrade_check_ignores_updates_check_setting(monkeypatch):
    requests = _fake_pypi(monkeypatch, "99.0.0")
    cfg = Config.load()
    cfg.set("updates.check", False)
    cfg.save()
    result = runner.invoke(app, ["upgrade", "--check"])
    assert len(requests) == 1
    assert "99.0.0 available" in result.output and "latest version" not in result.output
    assert result.exit_code == 0


def test_background_check_respects_updates_check_setting(monkeypatch):
    requests = _fake_pypi(monkeypatch, "99.0.0")
    cfg = Config.load()
    cfg.set("updates.check", False)
    assert checkin.check_updates(cfg) is None
    assert requests == []
    assert upgrade.available(cfg) is None


def test_goodbye_notice_respects_updates_check_setting(console_at):
    from kunji.chat import ChatSession

    console = console_at(120)
    _cache_latest("99.0.0")
    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    ChatSession(cfg).goodbye()
    assert "99.0.0" in console.export_text(styles=False, clear=True)
    cfg.set("updates.check", False)
    ChatSession(cfg).goodbye()
    assert "99.0.0" not in console.export_text(styles=False, clear=True)


def _fake_brew_install(monkeypatch, tmp_path, root: str = "opt/homebrew"):
    prefix = tmp_path / root / "Cellar" / "kunji" / "0.1.4" / "libexec"
    prefix.mkdir(parents=True)
    monkeypatch.setattr(sys, "prefix", str(prefix))
    monkeypatch.setattr(upgrade, "on_windows", lambda: False)
    monkeypatch.setattr(checkin, "check_updates", lambda cfg, force=False: "99.0.0")


def test_pip_install_is_not_a_homebrew_install():
    assert not upgrade.installed_with_homebrew()


@pytest.mark.parametrize("root", ["opt/homebrew", "usr/local", "home/linuxbrew/.linuxbrew"])
def test_homebrew_upgrade_points_to_brew_not_pip(monkeypatch, tmp_path, root):
    calls = []
    _fake_brew_install(monkeypatch, tmp_path, root)
    monkeypatch.setattr(subprocess, "call", lambda cmd: calls.append(cmd) or 0)
    result = runner.invoke(app, ["upgrade"])
    assert upgrade.installed_with_homebrew()
    assert calls == []
    assert result.exit_code == 0 and "brew upgrade kunji" in result.output


def test_other_cellar_package_is_not_kunji(monkeypatch, tmp_path):
    prefix = tmp_path / "opt/homebrew/Cellar/other/1.0/libexec"
    prefix.mkdir(parents=True)
    monkeypatch.setattr(sys, "prefix", str(prefix))
    assert not upgrade.installed_with_homebrew()


def test_homebrew_notice_suggests_brew(monkeypatch, tmp_path):
    _fake_brew_install(monkeypatch, tmp_path)
    _cache_latest("99.0.0")
    line = upgrade.notice(Config.load())
    assert line is not None and "brew upgrade kunji" in line.plain
    assert "kunji upgrade" not in line.plain.replace("brew upgrade kunji", "")


def test_changelog_url_anchors_on_the_version():
    assert upgrade.changelog_url("0.1.5") == "https://kunji.iamsuraj.me/changelog/#0.1.5"
    assert upgrade.changelog_url() == "https://kunji.iamsuraj.me/changelog/"


def test_notice_links_to_the_new_version():
    _cache_latest("99.0.0")
    line = upgrade.notice(Config.load())
    links = {span.style.link for span in line.spans if getattr(span.style, "link", None)}
    assert links == {"https://kunji.iamsuraj.me/changelog/#99.0.0"}


def test_upgrade_prints_the_changelog_link(monkeypatch):
    monkeypatch.setattr(checkin, "check_updates", lambda cfg, force=False: "99.0.0")
    result = runner.invoke(app, ["upgrade", "--check"])
    assert "https://kunji.iamsuraj.me/changelog/#99.0.0" in result.output.replace("\n", "")


def test_goodbye_links_to_the_new_version(console_at):
    from kunji.chat import ChatSession

    console = console_at(160)
    _cache_latest("99.0.0")
    cfg = Config.load()
    cfg.set("default_model", "ollama:llama")
    ChatSession(cfg).goodbye()
    assert "/changelog/#99.0.0" in console.export_text(styles=False, clear=True)


def test_changelog_link_is_translated(monkeypatch):
    monkeypatch.setattr(checkin, "check_updates", lambda cfg, force=False: "99.0.0")
    cfg = Config.load()
    cfg.set("display.language", "hi")
    cfg.save()
    result = runner.invoke(app, ["upgrade", "--check"])
    assert "99.0.0 में नया क्या है" in result.output
