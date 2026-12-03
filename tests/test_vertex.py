import base64
import json
import subprocess
import urllib.parse

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from typer.testing import CliRunner

from kunji.cli import app
from kunji.config import Config
from kunji.providers import BUILTIN, Message, ProviderError, make_provider
from kunji.providers import vertex as vx
from kunji.providers.registry import all_specs

runner = CliRunner()


def sse(*events: dict | str) -> bytes:
    lines = []
    for e in events:
        lines.append("data: " + (e if isinstance(e, str) else json.dumps(e)))
        lines.append("")
    return ("\n".join(lines) + "\n").encode()


OK_STREAM = sse({"choices": [{"delta": {"content": "hi"}}]}, "[DONE]")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    vx._TOKEN_CACHE.clear()
    for var in ("GOOGLE_APPLICATION_CREDENTIALS", "GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_LOCATION"):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def private_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def sa_file(tmp_path, private_key):
    pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    path = tmp_path / "sa.json"
    path.write_text(
        json.dumps(
            {
                "type": "service_account",
                "project_id": "sa-project",
                "client_email": "bot@sa-project.iam.gserviceaccount.com",
                "private_key": pem,
                "token_uri": "https://oauth2.example/token",
            }
        )
    )
    return path


def cfg_with(**entry) -> Config:
    cfg = Config.load()
    cfg.set("providers.vertex", {"project": "my-proj", **entry})
    return cfg


def fake_gcloud(monkeypatch, token=None, calls=None, returncode=0):
    token = token or "ya29.gcloud-token-123456"
    monkeypatch.setattr(vx.shutil, "which", lambda name: "/usr/bin/gcloud")

    def run(cmd, **kwargs):
        if calls is not None:
            calls.append(cmd)
        return subprocess.CompletedProcess(
            cmd, returncode, stdout=token + "\n" if returncode == 0 else "", stderr="not logged in"
        )

    monkeypatch.setattr(vx.subprocess, "run", run)


def test_vertex_is_a_builtin_provider_without_a_key():
    spec = BUILTIN["vertex"]
    assert spec.name == "Google Vertex AI"
    assert spec.needs_key is False


def test_stream_with_gcloud_token_builds_endpoint_and_model(monkeypatch):
    fake_gcloud(monkeypatch)
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, content=OK_STREAM)

    p = make_provider(
        BUILTIN["vertex"],
        transport=httpx.MockTransport(handler),
        cfg=cfg_with(location="europe-west4"),
    )
    events = list(p.stream("gemini-2.0-flash", [Message("user", "hi")]))
    assert "".join(e.text for e in events if e.text) == "hi"
    assert seen["url"] == (
        "https://europe-west4-aiplatform.googleapis.com/v1/projects/my-proj/locations/"
        "europe-west4/endpoints/openapi/chat/completions"
    )
    assert seen["auth"] == "Bearer ya29.gcloud-token-123456"
    assert seen["body"]["model"] == "google/gemini-2.0-flash"


def test_partner_model_keeps_its_publisher_and_global_location(monkeypatch):
    fake_gcloud(monkeypatch)
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["model"] = json.loads(request.content)["model"]
        return httpx.Response(200, content=OK_STREAM)

    p = make_provider(
        BUILTIN["vertex"],
        transport=httpx.MockTransport(handler),
        cfg=cfg_with(location="global"),
    )
    list(p.stream("meta/llama-3.3-70b-instruct-maas", [Message("user", "hi")]))
    assert seen["url"].startswith("https://aiplatform.googleapis.com/v1/projects/my-proj/")
    assert seen["model"] == "meta/llama-3.3-70b-instruct-maas"


def test_project_and_location_fall_back_to_environment(monkeypatch):
    fake_gcloud(monkeypatch)
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "env-proj")
    monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "asia-east1")
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        return httpx.Response(200, content=OK_STREAM)

    p = make_provider(BUILTIN["vertex"], transport=httpx.MockTransport(handler), cfg=Config.load())
    list(p.stream("gemini-2.5-pro", [Message("user", "hi")]))
    assert "/projects/env-proj/locations/asia-east1/" in seen["url"]


def test_missing_project_is_a_clear_error(monkeypatch):
    fake_gcloud(monkeypatch)
    p = make_provider(
        BUILTIN["vertex"],
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=OK_STREAM)),
        cfg=Config.load(),
    )
    with pytest.raises(ProviderError) as exc:
        list(p.stream("gemini-2.5-pro", [Message("user", "hi")]))
    assert "project" in exc.value.message
    assert "providers.vertex.project" in exc.value.hint


def test_gcloud_token_is_cached_then_refreshed_after_it_ages(monkeypatch):
    calls: list = []
    fake_gcloud(monkeypatch, calls=calls)
    now = [1000.0]
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    src = vx.TokenSource(Config.load(), client, clock=lambda: now[0])
    first = src.token()
    now[0] += 600
    assert src.token() == first
    assert len(calls) == 1
    assert calls[0][1:] == ["auth", "print-access-token"]
    now[0] += vx.GCLOUD_TOKEN_LIFETIME
    src.token()
    assert len(calls) == 2


def test_gcloud_failure_is_reported_without_a_traceback(monkeypatch):
    fake_gcloud(monkeypatch, returncode=1)
    p = make_provider(
        BUILTIN["vertex"],
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=OK_STREAM)),
        cfg=cfg_with(),
    )
    with pytest.raises(ProviderError) as exc:
        list(p.stream("gemini-2.5-pro", [Message("user", "hi")]))
    assert "gcloud" in exc.value.message
    assert "gcloud auth login" in exc.value.hint


def test_no_gcloud_and_no_file_explains_both_options(monkeypatch):
    monkeypatch.setattr(vx.shutil, "which", lambda name: None)
    p = make_provider(
        BUILTIN["vertex"],
        transport=httpx.MockTransport(lambda r: httpx.Response(200)),
        cfg=cfg_with(),
    )
    with pytest.raises(ProviderError) as exc:
        p.list_models()
    assert "GOOGLE_APPLICATION_CREDENTIALS" in exc.value.hint


def test_service_account_signs_a_jwt_and_uses_the_returned_token(monkeypatch, sa_file, private_key):
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(sa_file))
    # gcloud must not be consulted when a service account file is set
    monkeypatch.setattr(
        vx.subprocess, "run", lambda *a, **k: pytest.fail("gcloud should not be used")
    )
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.example":
            seen["token_request"] = dict(urllib.parse.parse_qsl(request.content.decode()))
            return httpx.Response(
                200, json={"access_token": "ya29.sa-token-abcdef", "expires_in": 3599}
            )
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        return httpx.Response(200, content=OK_STREAM)

    # no providers.vertex.project: it comes from the service account file
    p = make_provider(BUILTIN["vertex"], transport=httpx.MockTransport(handler), cfg=Config.load())
    list(p.stream("gemini-2.5-flash", [Message("user", "hi")]))

    form = seen["token_request"]
    assert form["grant_type"] == "urn:ietf:params:oauth:grant-type:jwt-bearer"
    header_b64, claims_b64, sig_b64 = form["assertion"].split(".")

    def unb64(text: str) -> bytes:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))

    assert json.loads(unb64(header_b64)) == {"alg": "RS256", "typ": "JWT"}
    claims = json.loads(unb64(claims_b64))
    assert claims["iss"] == "bot@sa-project.iam.gserviceaccount.com"
    assert claims["aud"] == "https://oauth2.example/token"
    assert claims["scope"] == vx.SCOPE
    assert claims["exp"] - claims["iat"] == 3600
    private_key.public_key().verify(
        unb64(sig_b64),
        f"{header_b64}.{claims_b64}".encode(),
        padding.PKCS1v15(),
        hashes.SHA256(),
    )
    assert seen["auth"] == "Bearer ya29.sa-token-abcdef"
    assert "/projects/sa-project/" in seen["url"]


def test_service_account_token_is_reused_until_close_to_expiry(sa_file):
    posts = []

    def handler(request):
        posts.append(request)
        return httpx.Response(
            200, json={"access_token": f"tok-{len(posts)}-xxxxxxx", "expires_in": 3600}
        )

    now = [0.0]
    cfg = cfg_with(credentials=str(sa_file))
    src = vx.TokenSource(cfg, httpx.Client(transport=httpx.MockTransport(handler)), lambda: now[0])
    assert src.source == vx.SRC_CONFIG_FILE
    assert src.token() == "tok-1-xxxxxxx"
    now[0] = 3000
    assert src.token() == "tok-1-xxxxxxx"
    now[0] = 3600 - vx.REFRESH_MARGIN + 1
    assert src.token() == "tok-2-xxxxxxx"


def test_service_account_rejection_is_reported_without_the_assertion(sa_file):
    def handler(request):
        return httpx.Response(400, json={"error": "invalid_grant", "error_description": "Bad key"})

    src = vx.TokenSource(
        cfg_with(credentials=str(sa_file)), httpx.Client(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(ProviderError) as exc:
        src.token()
    assert "Bad key" in exc.value.message
    assert exc.value.status == 400


def test_bad_service_account_files(tmp_path):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    missing = vx.TokenSource(cfg_with(credentials=str(tmp_path / "nope.json")), client)
    with pytest.raises(ProviderError, match="Could not read"):
        missing.token()
    junk = tmp_path / "junk.json"
    junk.write_text("not json")
    with pytest.raises(ProviderError, match="not valid JSON"):
        vx.TokenSource(cfg_with(credentials=str(junk)), client).token()
    wrong = tmp_path / "wrong.json"
    wrong.write_text(json.dumps({"type": "authorized_user"}))
    with pytest.raises(ProviderError, match="not a Google service account"):
        vx.TokenSource(cfg_with(credentials=str(wrong)), client).token()


def test_a_401_refreshes_the_token_and_retries_once(monkeypatch):
    tokens = iter(["ya29.first-token-1111", "ya29.second-token-2222"])
    monkeypatch.setattr(vx.shutil, "which", lambda name: "/usr/bin/gcloud")
    monkeypatch.setattr(
        vx.subprocess,
        "run",
        lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, stdout=next(tokens) + "\n", stderr=""),
    )
    auths = []

    def handler(request):
        auths.append(request.headers["authorization"])
        if len(auths) == 1:
            return httpx.Response(401, json={"error": {"message": "expired"}})
        return httpx.Response(200, content=OK_STREAM)

    p = make_provider(BUILTIN["vertex"], transport=httpx.MockTransport(handler), cfg=cfg_with())
    events = list(p.stream("gemini-2.5-flash", [Message("user", "hi")]))
    assert "".join(e.text for e in events if e.text) == "hi"
    assert auths == ["Bearer ya29.first-token-1111", "Bearer ya29.second-token-2222"]


def test_error_text_never_contains_the_token(monkeypatch):
    fake_gcloud(monkeypatch, token="ya29.secret-token-987654")

    def handler(request):
        return httpx.Response(
            403, json={"error": {"message": "denied for ya29.secret-token-987654"}}
        )

    p = make_provider(BUILTIN["vertex"], transport=httpx.MockTransport(handler), cfg=cfg_with())
    with pytest.raises(ProviderError) as exc:
        list(p.stream("gemini-2.5-flash", [Message("user", "hi")]))
    assert "ya29.secret-token-987654" not in str(exc.value) + exc.value.hint
    assert exc.value.status == 403
    assert "Vertex AI User" in exc.value.hint


def test_list_models_checks_credentials_and_returns_known_models(monkeypatch):
    calls: list = []
    fake_gcloud(monkeypatch, calls=calls)
    p = make_provider(
        BUILTIN["vertex"],
        transport=httpx.MockTransport(lambda r: httpx.Response(500)),
        cfg=cfg_with(),
    )
    assert "gemini-2.5-flash" in p.list_models()
    assert len(calls) == 1


# kunji doctor ----------------------------------------------------------------------------


def _doctor(monkeypatch):
    from kunji import checkin

    monkeypatch.setattr(checkin, "check_updates", lambda cfg, force=False: None)
    result = runner.invoke(app, ["doctor", "--json"])
    return {c["name"]: c for c in json.loads(result.stdout)}


def test_doctor_skips_vertex_when_not_configured(monkeypatch):
    assert "vertex_credentials" not in _doctor(monkeypatch)


def test_doctor_names_the_gcloud_source_without_running_it(monkeypatch):
    monkeypatch.setattr(vx.shutil, "which", lambda name: "/usr/bin/gcloud")
    monkeypatch.setattr(
        vx.subprocess, "run", lambda *a, **k: pytest.fail("doctor must not run gcloud")
    )
    cfg = cfg_with()
    cfg.save()
    check = _doctor(monkeypatch)["vertex_credentials"]
    assert check["status"] == "ok"
    assert "gcloud" in check["detail"]


def test_doctor_names_the_service_account_source_but_not_its_path(monkeypatch, sa_file):
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(sa_file))
    cfg = cfg_with()
    cfg.save()
    check = _doctor(monkeypatch)["vertex_credentials"]
    assert check["status"] == "ok"
    assert "GOOGLE_APPLICATION_CREDENTIALS" in check["detail"]
    assert str(sa_file) not in json.dumps(check)
    assert "bot@" not in json.dumps(check)


def test_doctor_reports_a_missing_service_account_file(monkeypatch, tmp_path):
    cfg = cfg_with(credentials=str(tmp_path / "gone.json"))
    cfg.save()
    check = _doctor(monkeypatch)["vertex_credentials"]
    assert check["status"] == "fail"
    assert "providers.vertex.credentials" in check["detail"]


def test_doctor_reports_no_credentials_when_gcloud_is_absent(monkeypatch):
    monkeypatch.setattr(vx.shutil, "which", lambda name: None)
    cfg = cfg_with()
    cfg.save()
    check = _doctor(monkeypatch)["vertex_credentials"]
    assert check["status"] == "fail"
    assert check["hint"] == "run: gcloud auth login"


def test_token_endpoint_outage_is_retryable_but_rejection_is_not(sa_file):
    def src_for(status):
        return vx.TokenSource(
            cfg_with(credentials=str(sa_file)),
            httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(status))),
        )

    for status in (429, 503):
        with pytest.raises(ProviderError) as exc:
            src_for(status).token()
        assert exc.value.retryable
    with pytest.raises(ProviderError) as exc:
        src_for(400).token()
    assert not exc.value.retryable


def test_cleartext_base_url_never_gets_the_token(monkeypatch):
    fake_gcloud(monkeypatch)
    seen = []
    cfg = cfg_with(base_url="http://gateway.example/v1")
    p = make_provider(
        all_specs(cfg)["vertex"],
        transport=httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(200)),
        cfg=cfg,
    )
    with pytest.raises(ProviderError, match="https"):
        list(p.stream("gemini-2.5-pro", [Message("user", "hi")]))
    assert not seen


def test_https_base_url_is_still_allowed(monkeypatch):
    fake_gcloud(monkeypatch)
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, content=OK_STREAM)

    cfg = cfg_with(base_url="https://gateway.example/v1")
    p = make_provider(all_specs(cfg)["vertex"], transport=httpx.MockTransport(handler), cfg=cfg)
    list(p.stream("gemini-2.5-pro", [Message("user", "hi")]))
    assert seen == ["https://gateway.example/v1/chat/completions"]


def test_gcloud_in_the_working_directory_is_not_run(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(vx.shutil, "which", lambda name: str(tmp_path / "gcloud"))
    monkeypatch.setattr(vx.subprocess, "run", lambda *a, **k: pytest.fail("ran a local gcloud"))
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    with pytest.raises(ProviderError):
        vx.TokenSource(cfg_with(), client).token()


def test_token_is_reused_by_the_next_provider(monkeypatch):
    """engine.stream_turn builds a new provider per answer; gcloud must not run every time."""
    calls: list = []
    fake_gcloud(monkeypatch, calls=calls)
    for _ in range(2):
        p = make_provider(
            BUILTIN["vertex"],
            transport=httpx.MockTransport(lambda r: httpx.Response(200, content=OK_STREAM)),
            cfg=cfg_with(),
        )
        list(p.stream("gemini-2.5-pro", [Message("user", "hi")]))
        p.close()
    assert len(calls) == 1


def test_doctor_hint_for_a_missing_file_is_not_gcloud_login(monkeypatch, tmp_path):
    cfg = cfg_with(credentials=str(tmp_path / "gone.json"))
    cfg.save()
    check = _doctor(monkeypatch)["vertex_credentials"]
    assert "gcloud" not in check["hint"]


def test_doctor_checks_vertex_set_up_only_through_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(tmp_path / "gone.json"))
    check = _doctor(monkeypatch)["vertex_credentials"]
    assert check["status"] == "fail"
