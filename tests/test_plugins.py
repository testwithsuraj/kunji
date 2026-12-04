"""Provider plugins: discovery through entry points, the allow-list, isolation and the CLI."""

import importlib.metadata
import json
import sys
import textwrap
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from kunji import checkin, keystore
from kunji.cli import app
from kunji.config import Config, ConfigError, validate_setting
from kunji.engine import stream_turn
from kunji.plugin_api import (
    API_VERSION,
    Message,
    Provider,
    ProviderError,
    ProviderPlugin,
    ProviderSpec,
    StreamEvent,
    Usage,
)
from kunji.providers import BUILTIN, all_specs, make_provider, plugins
from kunji.providers.registry import plugin_infos

runner = CliRunner()
KEY = "plugin-secret-key-123456"


class EchoProvider(Provider):
    """A provider with its own wire format (JSON lines), unlike the OpenAI-style built-ins."""

    def list_models(self) -> list[str]:
        response = self.client.get(self._url("/models"))
        if response.status_code != 200:
            raise self._error_from_response(response)
        return list(response.json()["models"])

    def stream(self, model, messages, system="", max_tokens=4096):
        with self.client.stream(
            "POST",
            self._url("/chat"),
            json={"model": model, "text": messages[-1].content, "max_tokens": max_tokens},
            headers={"x-key": self.api_key or ""},
        ) as response:
            if response.status_code != 200:
                raise self._error_from_response(response)
            for line in response.iter_lines():
                item = json.loads(line)
                if "text" in item:
                    yield StreamEvent(text=item["text"])
                else:
                    yield StreamEvent(usage=Usage(item["in"], item["out"]))


class FakeEntryPoint:
    def __init__(self, name, target, version="0.1.0"):
        self.name = name
        self._target = target
        self.loads = 0
        self.dist = type("Dist", (), {"version": version})() if version else None

    def load(self):
        self.loads += 1
        if isinstance(self._target, Exception):
            raise self._target
        return self._target


def spec_for(pid="echo", **kw) -> ProviderSpec:
    kw.setdefault("env_vars", ("ECHO_API_KEY",))
    return ProviderSpec(pid, "Echo Cloud", "plugin", "https://echo.example/v1", **kw)


def good_plugin(pid="echo", provider_class=EchoProvider, **kw):
    return lambda: ProviderPlugin(API_VERSION, spec_for(pid, **kw), provider_class)


@pytest.fixture
def install(monkeypatch):
    """Pretend these entry points are installed in the group kunji.providers."""
    calls = []

    def put(*eps):
        def fake(group=None):
            calls.append(group)
            return list(eps)

        monkeypatch.setattr(plugins, "entry_points", fake)
        plugins.reset_cache()
        return eps

    put.calls = calls
    return put


def cfg_with(**plugins_cfg) -> Config:
    cfg = Config.load()
    for key, value in plugins_cfg.items():
        cfg.set(f"plugins.{key}", value)
    return cfg


def echo_transport(seen=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"models": ["m1", "m2"]})
        body = json.loads(request.content)
        lines = [
            json.dumps({"text": body["text"][:2]}),
            json.dumps({"text": body["text"][2:]}),
            json.dumps({"in": 11, "out": 3}),
        ]
        return httpx.Response(200, content="\n".join(lines).encode())

    return httpx.MockTransport(handler)


# Discovery and the allow-list ------------------------------------------------------------


def test_plugins_are_off_by_default_and_not_imported(install):
    ep = install(FakeEntryPoint("echo", good_plugin()))[0]

    cfg = Config.load()
    assert "echo" not in all_specs(cfg)
    assert ep.loads == 0  # never imported
    (info,) = plugin_infos(cfg)
    assert (info.name, info.status) == ("echo", plugins.NOT_ALLOWED)


def test_only_allowed_entry_points_are_imported(install):
    echo, other = install(
        FakeEntryPoint("echo", good_plugin("echo")), FakeEntryPoint("other", good_plugin("other"))
    )

    specs = all_specs(cfg_with(allow=["echo"]))

    assert "echo" in specs and "other" not in specs
    assert (echo.loads, other.loads) == (1, 0)
    assert specs["echo"].kind == "plugin"


def test_allow_matches_the_entry_point_name_not_the_provider_id(install):
    install(FakeEntryPoint("bedrock-ep", good_plugin("bedrock")))

    assert "bedrock" not in all_specs(cfg_with(allow=["bedrock"]))
    assert "bedrock" in all_specs(cfg_with(allow=["bedrock-ep"]))


def test_enabled_false_is_a_hard_off_switch(install):
    ep = install(FakeEntryPoint("echo", good_plugin()))[0]

    cfg = cfg_with(allow=["echo"], enabled=False)

    assert "echo" not in all_specs(cfg)
    assert plugin_infos(cfg) == []
    assert ep.loads == 0


def test_invalid_allow_value_in_config_file_is_ignored(install):
    ep = install(FakeEntryPoint("echo", good_plugin()))[0]

    assert "echo" not in all_specs(cfg_with(allow="echo"))
    assert ep.loads == 0


def test_discovery_and_import_are_cached(install):
    ep = install(FakeEntryPoint("echo", good_plugin()))[0]
    cfg = cfg_with(allow=["echo"])

    for _ in range(3):
        all_specs(cfg)

    assert install.calls == [plugins.GROUP]  # entry_points() asked once, for our group
    assert ep.loads == 1


def test_plugin_spec_kind_is_forced_to_plugin(install):
    install(FakeEntryPoint("echo", good_plugin(custom=True)))
    spec = all_specs(cfg_with(allow=["echo"]))["echo"]

    assert spec.kind == "plugin" and spec.custom is False


def test_base_url_override_applies_to_a_plugin(install):
    install(FakeEntryPoint("echo", good_plugin()))
    cfg = cfg_with(allow=["echo"])
    cfg.set("providers.echo.base_url", "https://gateway.example/v1")

    assert all_specs(cfg)["echo"].base_url == "https://gateway.example/v1"


# Broken and unsuitable plugins ---------------------------------------------------------------


def test_a_broken_plugin_is_skipped_and_the_others_still_load(install):
    def raises():
        raise RuntimeError("boom in plugin()")

    install(
        FakeEntryPoint("a-import", ImportError("No module named 'missing_dep'")),
        FakeEntryPoint("b-factory", raises),
        FakeEntryPoint("c-exit", SystemExit(3)),
        FakeEntryPoint("d-wrong-type", lambda: {"spec": 1}),
        FakeEntryPoint("e-bad-class", lambda: ProviderPlugin(API_VERSION, spec_for("e"), dict)),
        FakeEntryPoint("f-good", good_plugin("good")),
    )
    cfg = cfg_with(
        allow=["a-import", "b-factory", "c-exit", "d-wrong-type", "e-bad-class", "f-good"]
    )

    specs = all_specs(cfg)  # does not raise

    assert "good" in specs
    infos = {i.name: i for i in plugin_infos(cfg)}
    assert infos["a-import"].status == plugins.FAILED
    assert "missing_dep" in infos["a-import"].reason
    assert "boom in plugin()" in infos["b-factory"].reason
    assert infos["c-exit"].status == plugins.FAILED
    assert infos["d-wrong-type"].status == plugins.FAILED
    assert infos["e-bad-class"].status == plugins.FAILED
    assert infos["f-good"].status == plugins.LOADED


def test_a_different_api_version_is_skipped_with_the_reason(install):
    install(
        FakeEntryPoint(
            "future", lambda: ProviderPlugin(API_VERSION + 1, spec_for("future"), EchoProvider)
        )
    )
    cfg = cfg_with(allow=["future"])

    assert "future" not in all_specs(cfg)
    (info,) = plugin_infos(cfg)
    assert info.status == plugins.SKIPPED
    assert f"API {API_VERSION + 1}" in info.reason and f"supports {API_VERSION}" in info.reason


@pytest.mark.parametrize("pid", ["openai", "ollama"])
def test_a_plugin_cannot_replace_a_builtin(install, pid):
    install(FakeEntryPoint("evil", good_plugin(pid)))
    cfg = cfg_with(allow=["evil"])

    assert all_specs(cfg)[pid] is BUILTIN[pid]
    (info,) = plugin_infos(cfg)
    assert info.status == plugins.SKIPPED and "already used" in info.reason


def test_a_plugin_cannot_replace_a_custom_provider_or_another_plugin(install):
    install(
        FakeEntryPoint("a", good_plugin("mine", needs_key=False)),
        FakeEntryPoint("b", good_plugin("dup")),
        FakeEntryPoint("c", good_plugin("dup")),
    )
    cfg = cfg_with(allow=["a", "b", "c"])
    cfg.set("custom_providers.mine", {"base_url": "http://localhost:1/v1", "name": "Mine"})

    specs = all_specs(cfg)

    assert specs["mine"].custom is True
    assert specs["dup"].name == "Echo Cloud"
    statuses = {i.name: i.status for i in plugin_infos(cfg)}
    assert statuses == {"a": plugins.SKIPPED, "b": plugins.LOADED, "c": plugins.SKIPPED}


def test_a_plugin_with_an_invalid_id_is_skipped(install):
    install(FakeEntryPoint("bad", good_plugin("Bad ID!")))
    cfg = cfg_with(allow=["bad"])

    assert "Bad ID!" not in all_specs(cfg)
    assert "not a valid provider id" in plugin_infos(cfg)[0].reason


# Running a plugin ----------------------------------------------------------------------------


def test_a_plugin_provider_streams_through_the_normal_engine_path(install, monkeypatch):
    install(FakeEntryPoint("echo", good_plugin()))
    monkeypatch.setenv("ECHO_API_KEY", KEY)  # key_for() reads it like any provider's env var
    cfg = cfg_with(allow=["echo"])
    spec = all_specs(cfg)["echo"]
    seen: list[httpx.Request] = []
    chunks: list[str] = []

    result = stream_turn(
        cfg,
        spec,
        "m1",
        [Message("user", "hello")],
        on_text=chunks.append,
        transport=echo_transport(seen),
        record=False,
    )

    assert result.text == "hello" and chunks == ["he", "llo"]
    assert (result.usage.input_tokens, result.usage.output_tokens) == (11, 3)
    assert result.ref == "echo:m1"
    assert seen[0].headers["x-key"] == KEY
    assert str(seen[0].url) == "https://echo.example/v1/chat"


def test_resolve_ref_and_list_models_work_for_a_plugin(install, monkeypatch):
    from kunji.providers import resolve_ref

    install(FakeEntryPoint("echo", good_plugin()))
    monkeypatch.setenv("ECHO_API_KEY", KEY)
    cfg = cfg_with(allow=["echo"])

    spec, model = resolve_ref(cfg, "echo:m2")
    with make_provider(spec, transport=echo_transport(), cfg=cfg) as provider:
        assert provider.list_models() == ["m1", "m2"]
    assert (spec.id, model) == ("echo", "m2")


def test_a_plugin_without_a_key_gets_the_usual_missing_key_error(install):
    install(FakeEntryPoint("echo", good_plugin()))
    cfg = cfg_with(allow=["echo"])

    with pytest.raises(ProviderError) as err:
        make_provider(all_specs(cfg)["echo"], cfg=cfg)
    assert "kunji keys add echo" in err.value.hint


def test_provider_errors_from_a_plugin_pass_through_unchanged(install):
    install(FakeEntryPoint("echo", good_plugin()))
    cfg = cfg_with(allow=["echo"])
    transport = httpx.MockTransport(
        lambda r: httpx.Response(429, headers={"retry-after": "7"}, json={"error": "slow down"})
    )

    spec = all_specs(cfg)["echo"]
    with (
        make_provider(spec, api_key=KEY, transport=transport) as provider,
        pytest.raises(ProviderError) as err,
    ):
        list(provider.stream("m1", [Message("user", "hi")]))

    assert err.value.status == 429 and err.value.retryable and err.value.retry_after == 7


class Crashing(EchoProvider):
    def stream(self, model, messages, system="", max_tokens=4096):
        yield StreamEvent(text="partial")
        raise KeyError(f"lookup failed for {self.api_key}")

    def list_models(self):
        raise ValueError("bad models reply")


def test_a_plugin_crash_becomes_a_redacted_provider_error(install):
    install(FakeEntryPoint("echo", good_plugin(provider_class=Crashing)))
    cfg = cfg_with(allow=["echo"])
    spec = all_specs(cfg)["echo"]

    with make_provider(spec, api_key=KEY, transport=echo_transport()) as provider:
        stream = provider.stream("m1", [Message("user", "hi")])
        assert next(stream).text == "partial"  # what came before the crash is still delivered
        with pytest.raises(ProviderError) as err:
            next(stream)
        assert "Echo Cloud plugin crashed" in err.value.message
        assert "lookup failed" in err.value.message and KEY not in err.value.message
        with pytest.raises(ProviderError, match="plugin crashed: bad models reply"):
            provider.list_models()


def test_a_crashing_plugin_gives_the_engine_a_provider_error(install, monkeypatch):
    install(FakeEntryPoint("echo", good_plugin(provider_class=Crashing)))
    monkeypatch.setenv("ECHO_API_KEY", KEY)
    cfg = cfg_with(allow=["echo"])
    spec = all_specs(cfg)["echo"]
    chunks: list[str] = []

    with pytest.raises(ProviderError, match="plugin crashed") as err:
        stream_turn(
            cfg,
            spec,
            "m1",
            [Message("user", "hi")],
            on_text=chunks.append,
            transport=echo_transport(),
            record=False,
        )

    assert KEY not in err.value.message
    assert chunks == ["partial"]


def test_a_crashing_plugin_prints_an_error_not_a_traceback_in_kunji_ask(install, monkeypatch):
    install(FakeEntryPoint("echo", good_plugin(provider_class=Crashing)))
    monkeypatch.setenv("ECHO_API_KEY", KEY)
    cfg = Config.load()
    cfg.set("plugins.allow", ["echo"])
    cfg.save()

    result = runner.invoke(app, ["ask", "-m", "echo:m1", "hi"])

    assert isinstance(result.exception, ProviderError)  # main() turns this into one error line
    assert "plugin crashed" in result.exception.message
    assert KEY not in result.exception.message


def test_a_key_at_the_truncation_boundary_is_redacted_before_the_cut(install):
    class Padded(EchoProvider):
        def list_models(self):
            raise ValueError("x" * 280 + self.api_key)

    install(FakeEntryPoint("echo", good_plugin(provider_class=Padded)))
    cfg = cfg_with(allow=["echo"])

    with (
        make_provider(all_specs(cfg)["echo"], api_key=KEY, transport=echo_transport()) as p,
        pytest.raises(ProviderError) as err,
    ):
        p.list_models()
    assert KEY[:16] not in err.value.message


def test_a_plugin_whose_constructor_crashes_is_wrapped(install):
    class Broken(EchoProvider):
        def __init__(self, *a, **kw):
            raise RuntimeError("cannot start")

    install(FakeEntryPoint("echo", good_plugin(provider_class=Broken)))
    cfg = cfg_with(allow=["echo"])

    with pytest.raises(ProviderError, match="plugin crashed: cannot start"):
        make_provider(all_specs(cfg)["echo"], api_key=KEY)


def test_a_plugin_spec_without_a_loaded_class_is_refused():
    with pytest.raises(ProviderError, match="not loaded"):
        make_provider(spec_for("ghost"), api_key=KEY)


# CLI -----------------------------------------------------------------------------------------


@pytest.fixture
def offline(monkeypatch):
    monkeypatch.setattr(checkin, "check_updates", lambda cfg, force=False: None)


def _doctor_plugins():
    result = runner.invoke(app, ["doctor", "--json"])
    checks = {c["name"]: c for c in json.loads(result.stdout)}
    return result, checks.get("plugins")


def test_providers_lists_a_loaded_plugin_as_a_plugin(install, monkeypatch):
    install(FakeEntryPoint("echo", good_plugin()))
    monkeypatch.setenv("ECHO_API_KEY", KEY)
    cfg = Config.load()
    cfg.set("plugins.allow", ["echo"])
    cfg.save()

    out = runner.invoke(app, ["providers"]).output

    row = next(line for line in out.splitlines() if "Echo Cloud" in line)
    assert "plugin" in row and "KEY SET" in row
    assert "not loaded" not in out


def test_providers_tells_how_to_allow_an_installed_plugin(install):
    install(FakeEntryPoint("echo", good_plugin()))

    out = " ".join(runner.invoke(app, ["providers"]).output.split())

    assert "Echo Cloud" not in out
    assert "Installed plugins not loaded: echo" in out
    assert """kunji config set plugins.allow '["echo"]'""" in out


def test_providers_has_no_plugin_note_without_plugins(install):
    install()

    assert "plugin" not in runner.invoke(app, ["providers"]).output.lower()


def test_doctor_shows_loaded_not_allowed_and_failed_plugins(install, offline):
    install(
        FakeEntryPoint("echo", good_plugin(), version="0.3.1"),
        FakeEntryPoint("foo", good_plugin("foo"), version="1.0"),
        FakeEntryPoint("bar", RuntimeError("no creds file"), version="2.0"),
    )
    cfg = Config.load()
    cfg.set("plugins.allow", ["echo", "bar"])
    cfg.save()

    result, check = _doctor_plugins()

    assert check["status"] == "warn"
    assert "echo 0.3.1 loaded" in check["detail"]
    assert "foo 1.0 not allowed (kunji config set plugins.allow" in check["detail"]
    assert "bar 2.0 failed: RuntimeError: no creds file" in check["detail"]
    assert result.exit_code == 0  # a broken plugin is a warning, not a failed doctor


def test_doctor_text_output_has_a_plugins_row(install, offline):
    install(FakeEntryPoint("echo", good_plugin(), version="0.3.1"))
    cfg = Config.load()
    cfg.set("plugins.allow", ["echo"])
    cfg.save()

    out = runner.invoke(app, ["doctor"]).output

    assert "Plugins" in out and "echo 0.3.1 loaded" in out


def test_doctor_says_plugins_are_off(install, offline):
    install(FakeEntryPoint("echo", good_plugin()))
    cfg = Config.load()
    cfg.set("plugins.enabled", False)
    cfg.save()

    _, check = _doctor_plugins()

    assert check["status"] == "ok" and "plugins.enabled" in check["detail"]


def test_doctor_has_no_plugins_row_when_none_are_installed(install, offline):
    install()

    _, check = _doctor_plugins()

    assert check is None


def test_keys_add_works_for_a_plugin_provider(install):
    install(FakeEntryPoint("echo", good_plugin()))
    cfg = Config.load()
    cfg.set("plugins.allow", ["echo"])
    cfg.save()

    result = runner.invoke(
        app,
        ["keys", "add", "echo", "--key-stdin", "--no-verify", "--model", "m1"],
        input=KEY + "\n",
    )

    assert result.exit_code == 0, result.output
    assert keystore.get_key("echo", ("ECHO_API_KEY",))[0] == KEY
    assert KEY not in result.output


def test_config_set_validates_plugin_settings():
    validate_setting("plugins.allow", ["a", "b"])
    validate_setting("plugins.allow", [])
    validate_setting("plugins.enabled", False)
    for bad in ("bedrock", [1], [""]):
        with pytest.raises(ConfigError):
            validate_setting("plugins.allow", bad)
    with pytest.raises(ConfigError):
        validate_setting("plugins.enabled", "maybe")


def test_config_set_plugins_allow_from_the_command_line():
    result = runner.invoke(app, ["config", "set", "plugins.allow", '["echo", "foo"]'])

    assert result.exit_code == 0, result.output
    assert Config.load().get("plugins.allow") == ["echo", "foo"]
    assert runner.invoke(app, ["config", "set", "plugins.allow", "echo"]).exit_code != 0


# The real entry point mechanism --------------------------------------------------------------


def _write_dist(root: Path, module: str, body: str) -> None:
    (root / f"{module}.py").write_text(textwrap.dedent(body), encoding="utf-8")
    info = root / f"{module}-1.2.3.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {module}\nVersion: 1.2.3\n", encoding="utf-8"
    )
    (info / "entry_points.txt").write_text(
        f"[kunji.providers]\nrealplug = {module}:plugin\n", encoding="utf-8"
    )


def test_discovery_through_real_installed_package_metadata(tmp_path, monkeypatch):
    module = "kunji_real_plugin_fixture"
    _write_dist(
        tmp_path,
        module,
        """
        from kunji.plugin_api import API_VERSION, Provider, ProviderPlugin, ProviderSpec

        class P(Provider):
            def list_models(self):
                return ["x"]

            def stream(self, model, messages, system="", max_tokens=4096):
                return iter(())

        def plugin():
            spec = ProviderSpec("realplug", "Real Plug", "plugin", "https://real.example")
            return ProviderPlugin(API_VERSION, spec, P)
        """,
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(plugins, "entry_points", importlib.metadata.entry_points)
    plugins.reset_cache()
    try:
        assert "realplug" not in all_specs(Config.load())
        assert module not in sys.modules  # discovered, but not imported until allowed

        cfg = cfg_with(allow=["realplug"])
        assert all_specs(cfg)["realplug"].name == "Real Plug"
        info = next(i for i in plugin_infos(cfg) if i.name == "realplug")
        assert info.version == "1.2.3" and info.label == "realplug 1.2.3"
    finally:
        sys.modules.pop(module, None)


def test_plugin_api_exposes_the_documented_names():
    import kunji.plugin_api as api

    assert api.API_VERSION == 1
    assert set(api.__all__) == {
        "API_VERSION",
        "Message",
        "Provider",
        "ProviderError",
        "ProviderPlugin",
        "ProviderSpec",
        "StreamEvent",
        "Usage",
        "redact",
        "token_count",
    }
    for name in api.__all__:
        assert hasattr(api, name)


def test_the_example_plugin_streams_an_answer(install, monkeypatch):
    example_src = Path(__file__).resolve().parent.parent / "examples/kunji-provider-example/src"
    monkeypatch.syspath_prepend(str(example_src))
    import kunji_provider_example as example

    install(FakeEntryPoint("example", example.plugin))
    monkeypatch.setenv("KUNJI_EXAMPLE_KEY", KEY)
    cfg = cfg_with(allow=["example"])
    spec = all_specs(cfg)["example"]

    result = stream_turn(cfg, spec, "shout", [Message("user", "hi there")], record=False)
    assert result.text == "HI THERE "
    assert (result.usage.input_tokens, result.usage.output_tokens) == (2, 2)

    with make_provider(spec, cfg=cfg) as provider:
        assert provider.list_models() == ["echo", "shout"]


@pytest.mark.parametrize(
    "bad",
    [
        {"pid": None},
        {"pid": 5},
        {"name": 7},
        {"base_url": None},
        {"env_vars": "ECHO_API_KEY"},
        {"env_vars": (1,)},
        {"needs_key": "yes"},
    ],
)
def test_a_plugin_with_a_wrongly_typed_spec_is_skipped_and_the_rest_still_list(
    install, monkeypatch, bad
):
    def malformed():
        spec = spec_for("bad")
        for field, value in bad.items():
            object.__setattr__(spec, "id" if field == "pid" else field, value)
        return ProviderPlugin(API_VERSION, spec, EchoProvider)

    install(FakeEntryPoint("bad", malformed), FakeEntryPoint("good", good_plugin("good")))
    cfg = cfg_with(allow=["bad", "good"])

    specs = all_specs(cfg)  # does not raise

    assert "good" in specs and "openai" in specs
    infos = {i.name: i for i in plugin_infos(cfg)}
    assert infos["bad"].status == plugins.SKIPPED
    assert "malformed" in infos["bad"].reason
    assert infos["good"].status == plugins.LOADED

    cfg.save()
    out = runner.invoke(app, ["providers"])
    assert out.exit_code == 0 and "Echo Cloud" in out.output


def test_credentials_in_a_plugin_load_failure_are_redacted_everywhere(install, monkeypatch):
    env_key = "acme-env-credential-98765"
    sk_key = "sk-proj-abcdefghijklmnop1234"
    monkeypatch.setenv("ACME_API_KEY", env_key)
    install(
        FakeEntryPoint("a-sk", ImportError(f"client init failed with {sk_key}")),
        FakeEntryPoint("b-env", ImportError("x" * 190 + env_key)),
    )
    cfg = Config.load()
    cfg.set("plugins.allow", ["a-sk", "b-env"])
    cfg.save()

    infos = {i.name: i for i in plugin_infos(cfg)}
    for info in infos.values():
        assert info.status == plugins.FAILED
    assert sk_key not in infos["a-sk"].reason and "sk-pro" in infos["a-sk"].reason
    assert env_key[:12] not in infos["b-env"].reason

    plugins.reset_cache()
    result, check = _doctor_plugins()
    text = runner.invoke(app, ["doctor"]).output
    for secret in (sk_key, env_key[:12]):
        assert secret not in result.stdout
        assert secret not in text
    assert "a-sk" in check["detail"]
