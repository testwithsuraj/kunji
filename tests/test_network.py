"""network.proxy and the HTTPS_PROXY / NO_PROXY environment variables. No real network."""

import json
from dataclasses import replace

import httpcore
import httpx
import pytest
from typer.testing import CliRunner

from kunji import catalog, checkin
from kunji.cli import app
from kunji.config import Config, ConfigError, validate_setting
from kunji.network import (
    ProxyRouter,
    client_options,
    proxy_status,
    redact_proxy,
    redact_url,
    redact_value,
)
from kunji.providers import BUILTIN, make_provider

runner = CliRunner()
AZURE_URL = "https://acme.openai.azure.com"  # the azure built-in has no address until configured
PROXY = "http://proxy.example.com:8080"
SECRET = "s3cr3t-pa55"
PROXY_WITH_PASSWORD = f"http://alice:{SECRET}@proxy.example.com:8080"


def route(client: httpx.Client, url: str) -> str | None:
    """The proxy URL this client would use for `url`, or None for a direct connection."""
    transport = client._transport_for_url(httpx.URL(url))
    if isinstance(transport, ProxyRouter):
        transport = transport.select(httpx.URL(url))
    pool = transport._pool
    if isinstance(pool, httpcore.HTTPProxy):
        url = pool._proxy_url
        return f"{url.scheme.decode()}://{url.host.decode()}:{url.port}"
    assert isinstance(pool, httpcore.ConnectionPool)
    return None


def config_with_proxy(value: str | None = PROXY) -> Config:
    cfg = Config.load()
    if value:
        cfg.set("network.proxy", value)
    return cfg


class SpyClient(httpx.Client):
    """Records every client kunji creates and fails requests instead of sending them."""

    created: list = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        SpyClient.created.append(self)

    def send(self, request, **kwargs):
        raise httpx.ConnectError("no network in tests")


@pytest.fixture
def spy(monkeypatch):
    SpyClient.created = []
    monkeypatch.setattr(httpx, "Client", SpyClient)
    return SpyClient.created


# Setting passed to every kind of client -------------------------------------------------


@pytest.mark.parametrize("spec", [s for s in BUILTIN.values() if s.id != "ollama"])
def test_setting_is_used_by_every_provider(spec):
    spec = replace(spec, base_url=spec.base_url or AZURE_URL)
    with make_provider(spec, api_key="k", cfg=config_with_proxy()) as provider:
        assert route(provider.client, spec.base_url) == "http://proxy.example.com:8080"


def test_provider_without_setting_does_not_force_a_proxy():
    with make_provider(BUILTIN["openai"], api_key="k", cfg=config_with_proxy(None)) as provider:
        assert route(provider.client, BUILTIN["openai"].base_url) is None


def test_price_list_fetch_uses_setting(spy, real_fetch_json):
    with pytest.raises(httpx.ConnectError):
        real_fetch_json("https://example.com/prices.json", proxy=PROXY)
    assert route(spy[0], "https://example.com/prices.json") == "http://proxy.example.com:8080"


def test_catalog_refresh_passes_setting(monkeypatch):
    seen = []
    monkeypatch.setattr(
        catalog, "_fetch_json", lambda url, timeout=6.0, proxy=None: seen.append(proxy) or {}
    )
    catalog.refresh(config_with_proxy(), force=True)
    assert seen == [PROXY, PROXY]


def test_update_check_uses_setting(spy):
    assert checkin.check_updates(config_with_proxy(), force=True) is None
    assert route(spy[0], checkin.PYPI_JSON_URL) == "http://proxy.example.com:8080"


def test_checkin_uses_setting(spy):
    cfg = config_with_proxy()
    cfg.set("cloud.url", "https://cloud.example.com")
    checkin.checkin(cfg)
    assert route(spy[0], "https://cloud.example.com/v1/checkin") == "http://proxy.example.com:8080"


# Environment variables keep working ----------------------------------------------------------


@pytest.mark.parametrize("name", ["HTTPS_PROXY", "ALL_PROXY"])
def test_env_proxy_is_honoured_by_every_provider(monkeypatch, name):
    monkeypatch.setenv(name, "http://envproxy.example.com:3128")
    for spec in BUILTIN.values():
        if spec.id == "ollama":
            continue
        spec = replace(spec, base_url=spec.base_url or AZURE_URL)
        with make_provider(spec, api_key="k", cfg=Config.load()) as provider:
            assert route(provider.client, spec.base_url) == "http://envproxy.example.com:3128"


def test_env_proxy_is_honoured_for_prices_and_update_check(monkeypatch, spy, real_fetch_json):
    monkeypatch.setenv("HTTPS_PROXY", "http://envproxy.example.com:3128")
    with pytest.raises(httpx.ConnectError):
        real_fetch_json("https://example.com/prices.json")
    checkin.check_updates(Config.load(), force=True)
    cfg = Config.load()
    cfg.set("cloud.url", "https://cloud.example.com")
    checkin.checkin(cfg)
    assert len(spy) == 3
    for client in spy:
        assert route(client, "https://example.com/") == "http://envproxy.example.com:3128"


def test_env_no_proxy_is_honoured_without_setting(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://envproxy.example.com:3128")
    monkeypatch.setenv("NO_PROXY", "internal.example.com")
    with make_provider(BUILTIN["openai"], api_key="k", cfg=Config.load()) as provider:
        assert route(provider.client, "https://internal.example.com/v1") is None
        assert route(provider.client, "https://api.openai.com/v1") is not None


def test_setting_overrides_env_proxy(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://envproxy.example.com:3128")
    with make_provider(BUILTIN["openai"], api_key="k", cfg=config_with_proxy()) as provider:
        assert route(provider.client, "https://api.openai.com/v1") == (
            "http://proxy.example.com:8080"
        )


# Localhost and NO_PROXY bypass the setting ------------------------------------------------


def test_loopback_never_uses_the_proxy():
    with make_provider(BUILTIN["ollama"], cfg=config_with_proxy()) as provider:
        for url in (
            BUILTIN["ollama"].base_url,
            "http://localhost:11434/v1",
            "http://127.0.0.1:1234/v1",
            "http://[::1]:8000/v1",
            "http://127.0.0.2:1234/v1",
            "http://127.255.255.254/v1",
            "http://0.0.0.0:8080/v1",
            "http://[::]:8080/v1",
            "http://[::ffff:127.0.0.1]:8080/v1",
            "http://LOCALHOST:8080/v1",
        ):
            assert route(provider.client, url) is None, url
        assert route(provider.client, "http://models.example.com/v1") is not None
        assert route(provider.client, "http://128.0.0.1/v1") is not None
        assert route(provider.client, "http://foo.localhost/v1") is not None


def test_no_proxy_env_bypasses_the_setting(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "internal.example.com, .corp.test,10.1.2.3")
    with make_provider(BUILTIN["openai"], api_key="k", cfg=config_with_proxy()) as provider:
        for url in (
            "https://internal.example.com/v1",
            "https://llm.internal.example.com/v1",
            "https://gpu.corp.test/v1",
            "http://10.1.2.3:8000/v1",
        ):
            assert route(provider.client, url) is None, url
        assert route(provider.client, "https://api.openai.com/v1") is not None
        assert (
            route(provider.client, "https://corp.test/v1") is not None
        )  # ".corp.test" is subdomains


@pytest.mark.parametrize(
    "no_proxy",
    [
        "localhost,127.0.0.1,::1",
        "::1",
        "[::1]",
        "fd00::/8,::1",
        "::1,,  ,",
        "10.0.0.0/8,::/zz,a:b:c:d,[bad",
    ],
)
def test_odd_no_proxy_values_never_crash(monkeypatch, no_proxy):
    monkeypatch.setenv("NO_PROXY", no_proxy)
    with make_provider(BUILTIN["openai"], api_key="k", cfg=config_with_proxy()) as provider:
        assert route(provider.client, "https://api.openai.com/v1") is not None
        assert route(provider.client, "http://[::1]:8000/v1") is None


def test_no_proxy_ipv6_and_cidr(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "fd00::/8,2001:db8::5,10.0.0.0/8,192.168.1.0/24,172.16.0.9:8443")
    with make_provider(BUILTIN["openai"], api_key="k", cfg=config_with_proxy()) as provider:
        for url in (
            "http://[fd12::1]/v1",
            "http://[2001:db8::5]:9000/v1",
            "http://10.200.3.4/v1",
            "https://192.168.1.77/v1",
            "https://172.16.0.9:8443/v1",
        ):
            assert route(provider.client, url) is None, url
        for url in (
            "http://[2001:db8::6]/v1",
            "http://11.0.0.1/v1",
            "https://192.168.2.1/v1",
            "https://172.16.0.9/v1",  # other port
        ):
            assert route(provider.client, url) is not None, url


def test_no_proxy_localhost_is_an_exact_match(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "localhost")
    with make_provider(BUILTIN["openai"], api_key="k", cfg=config_with_proxy()) as provider:
        assert route(provider.client, "http://localhost:1/v1") is None
        assert route(provider.client, "http://foo.localhost:1/v1") is not None
        assert route(provider.client, "http://notlocalhost:1/v1") is not None


def test_no_proxy_star_disables_the_setting(monkeypatch):
    monkeypatch.setenv("no_proxy", "*")
    with make_provider(BUILTIN["openai"], api_key="k", cfg=config_with_proxy()) as provider:
        assert route(provider.client, "https://api.openai.com/v1") is None


def test_test_transport_is_not_replaced_by_the_proxy():
    transport = httpx.MockTransport(lambda request: httpx.Response(200))
    with make_provider(
        BUILTIN["openai"], api_key="k", transport=transport, cfg=config_with_proxy()
    ) as provider:
        assert provider.client._transport_for_url(httpx.URL("https://x.test/")) is transport


def test_client_options_empty_without_proxy():
    assert client_options(None) == {}
    assert client_options("") == {}


# Validation ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "proxy.example.com:8080",
        "socks5://proxy.example.com:1080",
        "ftp://proxy.example.com",
        "http://",
        "http://proxy.example.com:99999",
        "http://proxy.example.com:abc",
        "http://proxy.example.com/path",
        5,
        True,
    ],
)
def test_validate_rejects_bad_proxy(value):
    with pytest.raises(ConfigError, match="network.proxy"):
        validate_setting("network.proxy", value)


@pytest.mark.parametrize(
    "value", [PROXY, "https://proxy.example.com", "http://alice@proxy:8080", ""]
)
def test_validate_accepts_good_proxy(value):
    validate_setting("network.proxy", value)


def test_config_set_proxy_validates():
    ok = runner.invoke(app, ["config", "set", "network.proxy", PROXY])
    assert ok.exit_code == 0
    assert Config.load().get("network.proxy") == PROXY
    for bad in (f"socks5://u:{SECRET}@h:1080", f"http//alice:{SECRET}@host:8080"):
        result = runner.invoke(app, ["config", "set", "network.proxy", bad])
        assert result.exit_code == 2
        assert "network.proxy" in result.output and SECRET not in result.output
    assert Config.load().get("network.proxy") == PROXY


@pytest.mark.parametrize("value", [PROXY_WITH_PASSWORD, f"https://:{SECRET}@proxy.example.com"])
def test_config_set_rejects_a_password_and_points_to_the_environment(value):
    result = runner.invoke(app, ["config", "set", "network.proxy", value])
    assert result.exit_code == 2
    text = " ".join(result.output.split())
    assert "must not contain a password" in text and "HTTPS_PROXY" in text
    assert SECRET not in result.output
    assert Config.load().get("network.proxy") is None


def test_hand_edited_proxy_with_password_is_ignored():
    cfg = Config.load()
    cfg.set("network.proxy", PROXY_WITH_PASSWORD)
    assert cfg.proxy is None
    assert "password" in cfg.proxy_problem()
    assert SECRET not in cfg.proxy_problem()
    with make_provider(BUILTIN["openai"], api_key="k", cfg=cfg) as provider:
        assert route(provider.client, "https://api.openai.com/v1") is None


def write_config(text: str) -> None:
    path = Config.load().path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_config_commands_hide_password_in_hand_edited_file():
    write_config(f'[network]\nproxy = "{PROXY_WITH_PASSWORD}"\ntimeout = 5\n')
    for args in (["get", "network.proxy"], ["get", "network"], ["show"]):
        out = runner.invoke(app, ["config", *args])
        assert out.exit_code == 0 and SECRET not in out.output, args
        assert "alice:****@proxy.example.com" in " ".join(out.output.split()), args


def test_config_get_and_show_survive_odd_types():
    write_config("[network]\nproxy = 123\n")
    get = runner.invoke(app, ["config", "get", "network.proxy"])
    assert get.exit_code == 0 and "123" in get.output
    write_config('network = "oops"\n')
    assert runner.invoke(app, ["config", "show"]).exit_code == 0
    assert runner.invoke(app, ["config", "get", "network.proxy"]).exit_code == 1


@pytest.mark.parametrize("value", ["false", "0", "[]"])
def test_falsy_invalid_proxy_values_are_not_treated_as_unset(value, offline):
    write_config(f"[network]\nproxy = {value}\n")
    cfg = Config.load()
    assert cfg.proxy is None
    assert cfg.proxy_problem()
    assert doctor_json()["checks"]["proxy_setting"]["status"] == "warn"


def test_empty_proxy_means_unset(offline):
    write_config('[network]\nproxy = ""\n')
    assert Config.load().proxy_problem() is None
    assert "proxy_setting" not in doctor_json()["checks"]


def test_invalid_proxy_in_config_toml_is_ignored():
    cfg = Config.load()
    cfg.set("network.proxy", "not a url")
    assert cfg.proxy is None
    with make_provider(BUILTIN["openai"], api_key="k", cfg=cfg) as provider:
        assert route(provider.client, "https://api.openai.com/v1") is None


# Redaction ------------------------------------------------------------------------------------


def test_redact_url():
    assert redact_url(PROXY_WITH_PASSWORD) == "http://alice:****@proxy.example.com:8080"
    assert redact_url(PROXY) == PROXY
    assert redact_url("http://alice@proxy.example.com") == "http://alice@proxy.example.com"
    assert SECRET not in redact_url(f"http://:{SECRET}@proxy.example.com")
    mistyped = redact_url(f"http//alice:{SECRET}@proxy.example.com:8080")
    assert SECRET not in mistyped and "alice:****@" in mistyped
    assert SECRET not in redact_url("http://alice:p@ss@proxy.example.com")


def test_redact_value_goes_inside_containers():
    value = {"proxy": PROXY_WITH_PASSWORD, "list": [PROXY_WITH_PASSWORD, 3], "n": 5, "ok": True}
    out = redact_value(value)
    assert SECRET not in json.dumps(out)
    assert out["n"] == 5 and out["ok"] is True and out["list"][1] == 3


def test_redact_proxy_in_text():
    text = f"cannot connect to {PROXY_WITH_PASSWORD} (password {SECRET})"
    out = redact_proxy(text, PROXY_WITH_PASSWORD)
    assert SECRET not in out and "alice:****@proxy.example.com" in out


def test_network_errors_do_not_leak_proxy_password():
    def handler(request):
        raise httpx.ConnectError(f"tunnel to {PROXY_WITH_PASSWORD} failed")

    provider = make_provider(
        BUILTIN["openai"],
        api_key="k",
        transport=httpx.MockTransport(handler),
        cfg=config_with_proxy(),
    )
    provider.proxy = PROXY_WITH_PASSWORD
    err = provider._network_error(httpx.ConnectError(f"tunnel to {PROXY_WITH_PASSWORD} failed"))
    assert SECRET not in err.message and "alice:****@" in err.message


# kunji doctor -------------------------------------------------------------------------------


@pytest.fixture
def offline(monkeypatch):
    monkeypatch.setattr(checkin, "check_updates", lambda cfg, force=False: None)


def doctor_json() -> dict:
    result = runner.invoke(app, ["doctor", "--json"])
    assert result.exit_code == 0
    return {"checks": {c["name"]: c for c in json.loads(result.stdout)}, "raw": result.output}


def test_doctor_proxy_none(offline):
    out = doctor_json()
    assert out["checks"]["proxy"]["detail"] == "none"
    assert "Proxy: none" in runner.invoke(app, ["doctor"]).output


def test_doctor_shows_setting(offline):
    cfg = Config.load()
    cfg.set("network.proxy", "http://alice@proxy.example.com:8080")
    cfg.save()
    text = " ".join(runner.invoke(app, ["doctor"]).output.split())
    assert "alice@proxy.example.com:8080" in text and "network.proxy setting" in text
    assert "network.proxy setting" in doctor_json()["checks"]["proxy"]["detail"]


def test_doctor_shows_env_proxy_and_hides_password(offline, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", PROXY_WITH_PASSWORD)
    live = runner.invoke(app, ["doctor"])
    text = " ".join(live.output.split())
    assert "alice:****@proxy.example.com:8080" in text
    assert "HTTPS_PROXY environment variable" in text
    out = doctor_json()
    assert "HTTPS_PROXY environment variable" in out["checks"]["proxy"]["detail"]
    assert SECRET not in live.output + out["raw"]


def test_doctor_json_scrubs_ip_proxy_hosts(offline):
    cfg = Config.load()
    cfg.set("network.proxy", "http://10.9.8.7:3128")
    cfg.save()
    assert "10.9.8.7" not in doctor_json()["checks"]["proxy"]["detail"]


def test_doctor_warns_about_invalid_proxy_setting(offline):
    write_config(f'[network]\nproxy = "http//alice:{SECRET}@h:1080"\n')
    out = doctor_json()
    assert out["checks"]["proxy_setting"]["status"] == "warn"
    assert SECRET not in out["raw"] + runner.invoke(app, ["doctor"]).output


def test_doctor_warns_about_password_in_setting(offline):
    write_config(f'[network]\nproxy = "{PROXY_WITH_PASSWORD}"\n')
    live = " ".join(runner.invoke(app, ["doctor"]).output.split())
    assert "network.proxy is not valid" in live and "HTTPS_PROXY" in live
    assert SECRET not in live + doctor_json()["raw"]


def test_doctor_invalid_setting_still_shows_env_proxy(offline, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://envproxy.example.com:3128")
    write_config('[network]\nproxy = "not a url"\n')
    checks = doctor_json()["checks"]
    assert checks["proxy_setting"]["status"] == "warn"
    assert "HTTPS_PROXY environment variable" in checks["proxy"]["detail"]


def test_doctor_reports_no_proxy_star(offline, monkeypatch):
    monkeypatch.setenv("NO_PROXY", "*")
    cfg = Config.load()
    cfg.set("network.proxy", PROXY)
    cfg.save()
    detail = doctor_json()["checks"]["proxy"]["detail"]
    assert detail.startswith("none") and "NO_PROXY=*" in detail
    assert "proxy.example.com" not in detail
    monkeypatch.setenv("HTTPS_PROXY", PROXY)
    assert proxy_status(None)[0] == "none"


def test_doctor_reports_the_proxy_used_for_https(offline, monkeypatch):
    monkeypatch.setenv("ALL_PROXY", "http://allproxy.example.com:1")
    monkeypatch.setenv("HTTPS_PROXY", "http://httpsproxy.example.com:2")
    assert proxy_status(None) == (
        "http://httpsproxy.example.com:2",
        "HTTPS_PROXY environment variable",
    )
    monkeypatch.delenv("HTTPS_PROXY")
    assert proxy_status(None) == ("http://allproxy.example.com:1", "ALL_PROXY environment variable")
    monkeypatch.delenv("ALL_PROXY")
    monkeypatch.setenv("HTTP_PROXY", "http://httpproxy.example.com:3")
    label, source = proxy_status(None)
    assert label == "none" and "HTTP_PROXY" in source


def test_https_proxy_scheme_is_kept_for_the_proxied_transport():
    """An https:// proxy reaches httpcore as https, which makes it do TLS to the proxy."""
    with httpx.Client(**client_options("https://proxy.example.com:8443")) as client:
        assert route(client, "https://api.openai.com/v1") == "https://proxy.example.com:8443"
        assert route(client, "http://127.0.0.1:11434/") is None


def test_falsey_custom_transport_is_still_used():
    class FalseyTransport(httpx.MockTransport):
        def __bool__(self):
            return False

    transport = FalseyTransport(lambda request: httpx.Response(200))
    with make_provider(
        BUILTIN["openai"], api_key="k", transport=transport, cfg=config_with_proxy()
    ) as provider:
        assert provider.client._transport_for_url(httpx.URL("https://x.test/")) is transport


def test_redact_url_hides_a_password_with_spaces():
    out = redact_url("http://alice:two words@proxy.example.com:8080")
    assert out == "http://alice:****@proxy.example.com:8080"
    assert "words" not in redact_url("http://alice:two words@proxy.example.com:8080/x?y=1")


def test_doctor_hides_a_proxy_password_with_spaces(offline, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://alice:two words@proxy.example.com:8080")
    assert proxy_status(None)[0] == "http://alice:****@proxy.example.com:8080"


@pytest.fixture
def fresh_warning(monkeypatch):
    from kunji import config

    monkeypatch.setattr(config, "_proxy_warned", [])


def test_unusable_proxy_setting_warns_once_on_stderr(fresh_warning, capsys):
    cfg = Config.load()
    cfg.set("network.proxy", PROXY_WITH_PASSWORD)
    assert cfg.proxy is None and cfg.proxy is None
    err = capsys.readouterr().err
    assert err.count("network.proxy is ignored") == 1
    assert "HTTPS_PROXY" in err and SECRET not in err


def test_valid_or_unset_proxy_does_not_warn(fresh_warning, capsys):
    assert Config.load().proxy is None
    assert config_with_proxy().proxy == PROXY
    assert capsys.readouterr().err == ""


def test_doctor_check_does_not_add_a_second_warning(fresh_warning, capsys):
    cfg = Config.load()
    cfg.set("network.proxy", "socks5://proxy.example.com:1080")
    assert cfg.usable_proxy() is None
    assert capsys.readouterr().err == ""
