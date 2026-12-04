"""Check every configured provider in parallel: does its key work, and how fast does it answer."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

import httpx

from kunji.config import Config
from kunji.keystore import redact
from kunji.providers.base import ProviderError, ProviderSpec
from kunji.providers.registry import all_specs, key_for, make_provider

CHECK_TIMEOUT = 5.0  # seconds, for each provider
TEST_TRANSPORT: httpx.BaseTransport | None = None  # tests put an httpx.MockTransport here


@dataclass
class ProviderStatus:
    id: str
    name: str
    ok: bool
    # ok, no_key, key_rejected, rate_limited, server_error, timeout, http_error, unreachable
    code: str
    status: int | None = None  # HTTP status, when the provider answered
    latency_ms: int | None = None
    detail: str = ""  # short provider text, already passed through redact()

    def as_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "name": self.name,
            "ok": self.ok,
            "reason": self.code,
            "http_status": self.status,
            "latency_ms": self.latency_ms,
            "detail": self.detail,
        }


def _scrub(text: str, key: str | None) -> str:
    """redact() skips keys under 8 characters; a status line must never show any key."""
    text = redact(text, key)
    return text.replace(key, "•" * 8) if key else text


def _short(text: str, limit: int = 80) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _classify(exc: ProviderError, key: str | None) -> tuple[str, int | None, str]:
    detail = _short(_scrub(exc.message, key))
    status = exc.status
    if isinstance(exc.__cause__, httpx.TimeoutException):
        return "timeout", None, detail
    if status in (401, 403):
        return "key_rejected", status, detail
    if status == 429:
        return "rate_limited", status, detail
    if status is not None and status >= 500:
        return "server_error", status, detail
    if status is not None:
        return "http_error", status, detail
    return "unreachable", None, detail


def check_provider(spec: ProviderSpec, cfg: Config) -> ProviderStatus:
    key, _ = key_for(spec)
    if spec.needs_key and not key:
        return ProviderStatus(spec.id, spec.name, False, "no_key")
    started = time.monotonic()
    try:
        provider = make_provider(spec, transport=TEST_TRANSPORT, cfg=cfg)
    except ProviderError as exc:
        return ProviderStatus(spec.id, spec.name, False, "no_key", detail=_short(exc.message))
    try:
        provider.client.timeout = httpx.Timeout(CHECK_TIMEOUT)
        provider.verify_key()
    except ProviderError as exc:
        code, status, detail = _classify(exc, key)
        return ProviderStatus(spec.id, spec.name, False, code, status, detail=detail)
    except (httpx.HTTPError, ValueError) as exc:  # a reply that is not the expected JSON
        detail = _short(_scrub(str(exc) or type(exc).__name__, key))
        return ProviderStatus(spec.id, spec.name, False, "unreachable", detail=detail)
    finally:
        provider.close()
    latency = int((time.monotonic() - started) * 1000)
    return ProviderStatus(spec.id, spec.name, True, "ok", 200, latency)


def configured(cfg: Config) -> list[ProviderSpec]:
    """Providers that have a key, a `providers.<id>` entry, or are custom (`providers add`)."""
    entries = cfg.get("providers") or {}
    return [
        spec
        for pid, spec in all_specs(cfg).items()
        if spec.custom or pid in entries or (spec.needs_key and key_for(spec)[0])
    ]


def check_all(cfg: Config) -> list[ProviderStatus]:
    """Check every configured provider at once. Each gets CHECK_TIMEOUT seconds in total."""
    specs = configured(cfg)
    results: dict[str, ProviderStatus] = {}

    def run(spec: ProviderSpec) -> None:
        try:
            results[spec.id] = check_provider(spec, cfg)
        except Exception as exc:  # one broken provider must not hide the others
            results[spec.id] = ProviderStatus(
                spec.id, spec.name, False, "unreachable", detail=type(exc).__name__
            )

    threads = [threading.Thread(target=run, args=(s,), daemon=True) for s in specs]
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + CHECK_TIMEOUT + 0.5
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    return [results.get(s.id) or ProviderStatus(s.id, s.name, False, "timeout") for s in specs]
