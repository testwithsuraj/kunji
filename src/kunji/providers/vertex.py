"""Google Vertex AI through its OpenAI-compatible chat endpoint.

Vertex does not use API keys. It takes a short-lived OAuth access token, which kunji gets from
one of two places, tried in this order:

1. a service-account JSON file (`providers.vertex.credentials` or the
   `GOOGLE_APPLICATION_CREDENTIALS` variable). kunji signs a JWT with the key in the file
   and trades it for a token at Google's token URL.
2. the `gcloud` CLI (`gcloud auth print-access-token`), i.e. whoever ran `gcloud auth login`.

Tokens last about an hour. They are kept in memory only, refreshed shortly before they expire,
and never written to disk, printed or logged.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from kunji.config import Config
from kunji.i18n import t
from kunji.keystore import redact
from kunji.providers.base import (
    Message,
    ProviderError,
    ProviderSpec,
    StreamEvent,
    parse_retry_after,
)
from kunji.providers.openai_compat import OpenAICompatProvider

SCOPE = "https://www.googleapis.com/auth/cloud-platform"
DEFAULT_TOKEN_URI = "https://oauth2.googleapis.com/token"  # noqa: S105 (a URL, not a secret)
DEFAULT_LOCATION = "us-central1"
# Refresh this long before a token expires.
REFRESH_MARGIN = 120.0
# gcloud does not say when its token expires. They last an hour, so ask again before that.
GCLOUD_TOKEN_LIFETIME = 45 * 60.0
GCLOUD_TIMEOUT = 30.0

# Source ids, also shown by `kunji doctor`.
SRC_CONFIG_FILE = "config"
SRC_ENV_FILE = "env"
SRC_GCLOUD = "gcloud"
SRC_NONE = "none"

# The OpenAI-compatible endpoint has no model list, so `kunji models vertex` shows these.
KNOWN_MODELS = (
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.5-pro",
    "gemini-2.0-flash",
    "gemini-2.0-flash-lite",
)


# Tokens by credential source. Providers are built per answer, so this keeps a token from being
# fetched again every turn. In memory only, and never holds an HTTP client.
_TOKEN_CACHE: dict[tuple[str, str | None], tuple[str, float]] = {}


def _entry(cfg: Config | None) -> dict[str, Any]:
    return cfg.provider_entry("vertex") if cfg is not None else {}


def credentials_source(cfg: Config | None) -> tuple[str, str | None]:
    """Where credentials will come from: (source id, service-account file path or None).

    Looks only at settings and environment variables. It does not read the file, run gcloud
    or use the network.
    """
    path = str(_entry(cfg).get("credentials") or "").strip()
    if path:
        return SRC_CONFIG_FILE, path
    path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
    if path:
        return SRC_ENV_FILE, path
    return SRC_GCLOUD, None


def env_configured() -> bool:
    """True when Vertex is set up through environment variables alone."""
    return any(
        os.environ.get(var, "").strip()
        for var in ("GOOGLE_APPLICATION_CREDENTIALS", "GOOGLE_CLOUD_PROJECT")
    )


def describe_source(cfg: Config | None) -> tuple[bool, str]:
    """(usable, one line saying which credential source is used). Never includes a secret."""
    source, path = credentials_source(cfg)
    if path is not None:
        where = (
            "providers.vertex.credentials"
            if source == SRC_CONFIG_FILE
            else "GOOGLE_APPLICATION_CREDENTIALS"
        )
        if not Path(path).expanduser().is_file():
            return False, t("vertex.src.file_missing", where=where)
        return True, t("vertex.src.file", where=where)
    if shutil.which("gcloud") is None:
        return False, t("vertex.src.none")
    return True, t("vertex.src.gcloud")


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _load_service_account(path: str) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    except OSError as exc:
        raise ProviderError(
            t("vertex.sa.read"),
            hint=t("vertex.sa.read_hint", error=type(exc).__name__),
        ) from exc
    except ValueError as exc:
        raise ProviderError(
            t("vertex.sa.json"),
            hint=t("vertex.sa.fresh_key"),
        ) from exc
    if (
        not isinstance(data, dict)
        or data.get("type") != "service_account"
        or not data.get("client_email")
        or not data.get("private_key")
    ):
        raise ProviderError(
            t("vertex.sa.not_key"),
            hint=t("vertex.sa.not_key_hint"),
        )
    return data


def service_account_project(path: str) -> str:
    """The project id stored in a service account file, or '' when it can't be read."""
    try:
        return str(_load_service_account(path).get("project_id") or "")
    except ProviderError:
        return ""


def _signed_jwt(account: dict[str, Any], now: float) -> str:
    claims = {
        "iss": account["client_email"],
        "scope": SCOPE,
        "aud": account.get("token_uri") or DEFAULT_TOKEN_URI,
        "iat": int(now),
        "exp": int(now) + 3600,
    }
    header = {"alg": "RS256", "typ": "JWT"}
    signing_input = (
        _b64url(json.dumps(header, separators=(",", ":")).encode())
        + "."
        + _b64url(json.dumps(claims, separators=(",", ":")).encode())
    )
    try:
        key = serialization.load_pem_private_key(account["private_key"].encode(), password=None)
    except (ValueError, TypeError) as exc:
        raise ProviderError(
            t("vertex.sa.private_key"),
            hint=t("vertex.sa.fresh_key"),
        ) from exc
    if not isinstance(key, rsa.RSAPrivateKey):
        raise ProviderError(t("vertex.sa.not_rsa"))
    signature = key.sign(signing_input.encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
    return signing_input + "." + _b64url(signature)


class TokenSource:
    """Hands out a current access token, refreshing it when it is about to expire."""

    def __init__(
        self,
        cfg: Config | None,
        client: httpx.Client,
        clock: Callable[[], float] = time.time,
    ):
        self.source, self.path = credentials_source(cfg)
        self.client = client
        self.clock = clock
        self._token: str | None = None
        self._expires = 0.0

    def invalidate(self) -> None:
        self._token = None
        _TOKEN_CACHE.pop((self.source, self.path), None)

    def token(self) -> str:
        if self._token is None and (shared := _TOKEN_CACHE.get((self.source, self.path))):
            self._token, self._expires = shared
        if self._token and self.clock() < self._expires - REFRESH_MARGIN:
            return self._token
        if self.path is not None:
            token, lifetime = self._from_service_account(self.path)
        else:
            token, lifetime = self._from_gcloud()
        self._token = token
        self._expires = self.clock() + lifetime
        _TOKEN_CACHE[(self.source, self.path)] = (token, self._expires)
        return token

    def _from_service_account(self, path: str) -> tuple[str, float]:
        account = _load_service_account(path)
        uri = str(account.get("token_uri") or DEFAULT_TOKEN_URI)
        assertion = _signed_jwt(account, self.clock())
        try:
            response = self.client.post(
                uri,
                data={
                    "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                    "assertion": assertion,
                },
            )
        except httpx.HTTPError as exc:
            raise ProviderError(
                t("vertex.token.unreachable", detail=redact(str(exc), assertion)),
                retryable=True,
            ) from exc
        try:
            body = response.json()
        except ValueError:
            body = {}
        token = body.get("access_token") if isinstance(body, dict) else None
        if response.status_code != 200 or not isinstance(token, str) or not token:
            reason = ""
            if isinstance(body, dict):
                reason = str(body.get("error_description") or body.get("error") or "")
            raise ProviderError(
                t("vertex.token.rejected", status=response.status_code)
                + (f": {redact(reason, assertion)}" if reason else ""),
                status=response.status_code,
                retryable=response.status_code == 429 or response.status_code >= 500,
                retry_after=parse_retry_after(response.headers.get("retry-after")),
                hint=t("vertex.token.rejected_hint"),
            )
        try:
            lifetime = float(body.get("expires_in") or 3600)
        except (TypeError, ValueError):
            lifetime = 3600.0
        return token, lifetime

    @staticmethod
    def _from_gcloud() -> tuple[str, float]:
        exe = shutil.which("gcloud")
        # never run a "gcloud" that sits in the working directory (e.g. a cloned repo)
        if exe is not None and Path(exe).resolve().parent == Path.cwd().resolve():
            exe = None
        if exe is None:
            raise ProviderError(
                t("vertex.gcloud.none"),
                hint=t("vertex.gcloud.none_hint"),
            )
        try:
            done = subprocess.run(
                [exe, "auth", "print-access-token"],
                capture_output=True,
                text=True,
                timeout=GCLOUD_TIMEOUT,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ProviderError(
                t("vertex.gcloud.run", error=type(exc).__name__),
                hint=t("vertex.gcloud.run_hint"),
            ) from exc
        token = done.stdout.strip()
        if done.returncode != 0 or not token:
            detail = redact(
                done.stderr.strip().splitlines()[-1] if done.stderr.strip() else "", token
            )
            raise ProviderError(
                t("vertex.gcloud.token") + (f": {detail}" if detail else "."),
                hint=t("vertex.gcloud.token_hint"),
            )
        return token, GCLOUD_TOKEN_LIFETIME


class VertexProvider(OpenAICompatProvider):
    def __init__(
        self,
        spec: ProviderSpec,
        api_key: str | None,
        transport: httpx.BaseTransport | None = None,
        timeout: httpx.Timeout | None = None,
        proxy: str | None = None,
        cfg: Config | None = None,
    ):
        super().__init__(spec, api_key, transport=transport, timeout=timeout, proxy=proxy)
        self.cfg = cfg
        self.tokens = TokenSource(cfg, self.client)

    # Settings ---------------------------------------------------------------
    def _location(self) -> str:
        value = str(_entry(self.cfg).get("location") or "").strip()
        return value or os.environ.get("GOOGLE_CLOUD_LOCATION", "").strip() or DEFAULT_LOCATION

    def _project(self) -> str:
        value = str(_entry(self.cfg).get("project") or "").strip()
        value = value or os.environ.get("GOOGLE_CLOUD_PROJECT", "").strip()
        if not value and self.tokens.path is not None:
            value = service_account_project(self.tokens.path)
        if not value:
            raise ProviderError(
                t("vertex.project.unset"),
                hint=t("vertex.project.unset_hint"),
            )
        return value

    def _url(self, path: str) -> str:
        location = self._location()
        host = (
            "aiplatform.googleapis.com"
            if location == "global"
            else f"{location}-aiplatform.googleapis.com"
        )
        base = (
            f"https://{host}/v1/projects/{self._project()}/locations/{location}/endpoints/openapi"
        )
        # a base_url set by the user (a proxy or gateway) replaces the Google host
        if self.spec.base_url != BASE_URL_PLACEHOLDER:
            base = self.spec.base_url.rstrip("/")
        if not base.lower().startswith("https://"):
            # the Google access token goes in every request header
            raise ProviderError(
                t("vertex.base_url.insecure"),
                hint=t("vertex.base_url.insecure_hint"),
            )
        return base + path

    # Auth -------------------------------------------------------------------
    def _headers(self) -> dict[str, str]:
        token = self.tokens.token()
        self.api_key = token  # so error text is scrubbed of it
        return {"content-type": "application/json", "authorization": f"Bearer {token}"}

    def _error_from_response(self, response: httpx.Response) -> ProviderError:
        err = super()._error_from_response(response)
        if err.status in (401, 403):
            err.message = t("vertex.refused", name=self.spec.name, status=err.status)
            err.hint = t("vertex.refused_hint")
        return err

    # Requests ---------------------------------------------------------------
    def list_models(self) -> list[str]:
        # The OpenAI-compatible endpoint cannot list models. Getting a token and building the
        # URL still proves the credentials and the project setting work.
        self.tokens.token()
        self._project()
        return list(KNOWN_MODELS)

    def _body(
        self,
        model: str,
        messages: list[Message],
        system: str,
        max_tokens: int,
        include_usage: bool,
    ) -> dict[str, Any]:
        body = super()._body(model, messages, system, max_tokens, include_usage)
        # Vertex names Google models "google/<id>"; other publishers already carry a prefix.
        body["model"] = model if "/" in model else f"google/{model}"
        return body

    def stream(
        self,
        model: str,
        messages: list[Message],
        system: str = "",
        max_tokens: int = 4096,
    ) -> Iterator[StreamEvent]:
        started = False
        try:
            for event in super().stream(model, messages, system, max_tokens):
                started = True
                yield event
        except ProviderError as exc:
            if exc.status != 401 or started:
                raise
            # The token may have been revoked or expired early: get a new one and try once.
            self.tokens.invalidate()
            yield from super().stream(model, messages, system, max_tokens)


BASE_URL_PLACEHOLDER = "https://aiplatform.googleapis.com/v1"
