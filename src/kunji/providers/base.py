"""Provider interface shared by every AI backend."""

from __future__ import annotations

import base64
import json
import math
import re
from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from kunji import __version__
from kunji.config import Config
from kunji.keystore import redact
from kunji.network import client_options, redact_proxy


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    name: str
    kind: str  # "openai" (OpenAI-compatible) or "anthropic"
    base_url: str
    env_vars: tuple[str, ...] = ()
    needs_key: bool = True
    key_url: str = ""
    openrouter_prefix: str | None = None  # used to look up prices
    custom: bool = False


IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp", "image/gif")
# Providers bill an image by its size in pixels. This flat guess is only used when a provider
# reports no usage (see estimate_tokens); real usage from the provider is always preferred.
IMAGE_TOKEN_ESTIMATE = 1000


@dataclass
class ImagePart:
    """An image attached to a message.

    `data` holds the bytes while the chat is running. A chat saved to history stores only the
    reference (`to_ref()`), so an image read back from history has `data=None` and is not
    sent again.
    """

    name: str
    media_type: str
    size: int
    sha256: str
    data: bytes | None = field(default=None, compare=False, repr=False)

    @property
    def sendable(self) -> bool:
        return self.data is not None

    def data_b64(self) -> str:
        return base64.b64encode(self.data or b"").decode("ascii")

    def data_url(self) -> str:
        return f"data:{self.media_type};base64,{self.data_b64()}"

    def to_ref(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "media_type": self.media_type,
            "size": self.size,
            "sha256": self.sha256,
        }

    @classmethod
    def from_ref(cls, ref: object) -> ImagePart | None:
        """Read a saved reference. None if it is not a well-formed one."""
        if not isinstance(ref, dict):
            return None
        name, media, size, digest = (
            ref.get("name"),
            ref.get("media_type"),
            ref.get("size"),
            ref.get("sha256"),
        )
        if not (isinstance(name, str) and isinstance(digest, str)):
            return None
        if media not in IMAGE_TYPES or isinstance(size, bool) or not isinstance(size, int):
            return None
        return cls(name, media, size, digest)


@dataclass
class Message:
    role: str  # "user" | "assistant"
    content: str
    # Saved with the chat but never sent: which model wrote this answer, tokens, cost, time.
    meta: dict[str, Any] | None = field(default=None, compare=False, repr=False)
    # Images sent with this message. `content` stays the plain text, so code and saved chats
    # that only know about text keep working.
    images: list[ImagePart] = field(default_factory=list)

    def sent_images(self) -> list[ImagePart]:
        return [i for i in self.images if i.sendable]

    def wire_text(self) -> str:
        """The text a provider receives: `content`, plus a note for each image that is only a
        saved reference (e.g. after resuming a chat) so the model knows it was there."""
        notes = [f"[Image attachment not re-sent: {i.name}]" for i in self.images if not i.sendable]
        if not notes:
            return self.content
        return "\n".join([self.content, *notes]) if self.content else "\n".join(notes)

    def estimated_tokens(self) -> int:
        return estimate_tokens(self.wire_text()) + IMAGE_TOKEN_ESTIMATE * len(self.sent_images())


@dataclass
class Usage:
    """Token counts for one answer.

    `input_tokens` is the TOTAL input, including cached and cache-write tokens, and
    `output_tokens` is the total output, including reasoning tokens. The three breakdown
    fields are subsets of those totals.
    """

    input_tokens: int = 0
    output_tokens: int = 0
    estimated: bool = False
    # Breakdown, each already counted inside the totals above (never added on top):
    cached_tokens: int = 0  # input tokens read from the provider's prompt cache
    cache_write_tokens: int = 0  # input tokens written to the prompt cache
    reasoning_tokens: int = 0  # output tokens spent on reasoning

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass
class StreamEvent:
    text: str | None = None
    usage: Usage | None = None


@dataclass
class ProviderError(Exception):
    message: str
    status: int | None = None
    retryable: bool = False
    hint: str = ""
    extra: dict[str, Any] = field(default_factory=dict)
    retry_after: float | None = None  # seconds the server asked us to wait (429)

    def __str__(self) -> str:
        return self.message


DEFAULT_TIMEOUT = httpx.Timeout(connect=10.0, read=180.0, write=30.0, pool=10.0)


def timeout_from_config(cfg: Config) -> httpx.Timeout:
    """DEFAULT_TIMEOUT with network.timeout (read) and network.connect_timeout applied."""
    return httpx.Timeout(
        connect=cfg.timeout_seconds("network.connect_timeout"),
        read=cfg.timeout_seconds("network.timeout"),
        write=DEFAULT_TIMEOUT.write,
        pool=DEFAULT_TIMEOUT.pool,
    )


def token_count(value: object) -> int:
    """A non-negative token count from a provider-controlled value; 0 if it isn't a clean number."""
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return max(0, value)
    if isinstance(value, float):
        return int(value) if math.isfinite(value) and value >= 0 and value == int(value) else 0
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)
    return 0


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4) if text else 0


class Provider(ABC):
    def __init__(
        self,
        spec: ProviderSpec,
        api_key: str | None,
        transport: httpx.BaseTransport | None = None,
        timeout: httpx.Timeout | None = None,
        proxy: str | None = None,
    ):
        self.spec = spec
        self.api_key = api_key
        self.client = httpx.Client(
            timeout=timeout or DEFAULT_TIMEOUT,
            headers={"user-agent": f"kunji/{__version__}"},
            follow_redirects=False,
            # a test transport replaces the network, so a proxy would only get in its way
            **({"transport": transport} if transport is not None else client_options(proxy)),
        )
        self.proxy = proxy

    def close(self) -> None:
        self.client.close()

    def __enter__(self) -> Provider:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @abstractmethod
    def list_models(self) -> list[str]: ...

    @abstractmethod
    def stream(
        self,
        model: str,
        messages: list[Message],
        system: str = "",
        max_tokens: int = 4096,
    ) -> Iterator[StreamEvent]: ...

    # Helpers -----------------------------------------------------------------
    def _url(self, path: str) -> str:
        return self.spec.base_url.rstrip("/") + path

    def _error_from_response(self, response: httpx.Response) -> ProviderError:
        exc = self._tag(self._build_response_error(response))
        try:
            code = _extract_error_code(response.text)
        except (httpx.HTTPError, httpx.StreamError):  # the body may have failed to download
            code = ""
        if code:
            exc.extra.setdefault("code", code)
        return exc

    def _tag(self, exc: ProviderError) -> ProviderError:
        exc.extra.setdefault("provider_id", self.spec.id)
        exc.extra.setdefault("provider_name", self.spec.name)
        return exc

    def _build_response_error(self, response: httpx.Response) -> ProviderError:
        try:
            response.read()
            body_text = response.text
        except httpx.HTTPError:
            body_text = ""
        detail = _extract_error_message(body_text) or response.reason_phrase or "Request failed"
        detail = redact(detail, self.api_key)
        status = response.status_code
        name = self.spec.name
        if status in (401, 403):
            return ProviderError(
                f"{name} rejected the API key ({status}): {detail}",
                status=status,
                hint=f"Update it with: kunji keys add {self.spec.id}",
            )
        if status == 404:
            return ProviderError(
                f"{name}: not found ({detail})",
                status=status,
                hint=f"Check the model name with: kunji models {self.spec.id}",
            )
        if status == 429:
            return ProviderError(
                f"{name} rate limit or quota reached: {detail}",
                status=status,
                retryable=True,
                retry_after=parse_retry_after(response.headers.get("retry-after")),
                hint="Wait a moment, or set a fallback: kunji config set fallback '[\"groq:...\"]'",
            )
        if status >= 500:
            return ProviderError(
                f"{name} server error ({status}): {detail}", status=status, retryable=True
            )
        return ProviderError(f"{name} error ({status}): {detail}", status=status)

    def _network_error(self, exc: Exception) -> ProviderError:
        return self._tag(self._build_network_error(exc))

    def _build_network_error(self, exc: Exception) -> ProviderError:
        hint = ""
        if self.spec.id == "ollama" and not isinstance(exc, httpx.ReadTimeout):
            hint = "Is Ollama running? Start it with: ollama serve"
        detail = redact_proxy(redact(str(exc), self.api_key), self.proxy) or type(exc).__name__
        key: str | None
        seconds: float | None
        if isinstance(exc, httpx.ConnectTimeout):
            key, seconds = "network.connect_timeout", self.client.timeout.connect
        elif isinstance(exc, httpx.ReadTimeout):
            key, seconds = "network.timeout", self.client.timeout.read
        else:
            key = seconds = None
        if key is not None and seconds is not None:
            return ProviderError(
                f"{self.spec.name} did not answer within {seconds:g} s ({detail})",
                retryable=True,
                hint=f"Wait longer with: kunji config set {key} {max(60, int(seconds * 2))}"
                + (f"   ({hint})" if hint else ""),
                extra={"kind": "timeout", "config_key": key, "seconds": seconds},
            )
        return ProviderError(
            f"Could not reach {self.spec.name}: {detail}",
            retryable=True,
            hint=hint,
            extra={"kind": "network"},
        )


MAX_RETRY_AFTER = 86400.0


def parse_retry_after(value: str | None) -> float | None:
    """Parse a Retry-After header (seconds or HTTP date). None if missing or invalid."""
    if not value or not value.strip():
        return None
    value = value.strip()
    if value.isascii() and value.isdigit():
        seconds = float(value)
        return seconds if seconds <= MAX_RETRY_AFTER else None
    try:
        when = parsedate_to_datetime(value)
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        seconds = (when - datetime.now(UTC)).total_seconds()
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    return max(0.0, seconds) if seconds <= MAX_RETRY_AFTER else None


def _extract_error_message(body: str) -> str:
    if not body:
        return ""
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return body.strip()[:300]
    if isinstance(data, list) and data:
        data = data[0]
    if isinstance(data, dict):
        err = data.get("error", data)
        if isinstance(err, dict):
            msg = err.get("message") or err.get("msg") or err.get("type")
            if msg:
                return str(msg)[:300]
        if isinstance(err, str):
            return err[:300]
        if "message" in data:
            return str(data["message"])[:300]
    return body.strip()[:300]


def _extract_error_code(body: str) -> str:
    """The machine-readable error code or type (e.g. insufficient_quota), if the body has one."""
    try:
        data = json.loads(body) if body else None
    except json.JSONDecodeError:
        return ""
    if isinstance(data, list) and data:
        data = data[0]
    err = data.get("error", data) if isinstance(data, dict) else None
    if not isinstance(err, dict):
        return ""
    for name in ("code", "type", "status"):
        value = err.get(name)
        if isinstance(value, str) and value:
            return value[:100]
    return ""


_SSE_LINE_BREAK = re.compile(r"\r\n|\r|\n")


def _iter_sse_lines(response: httpx.Response) -> Iterator[str]:
    """Split a stream into lines on CRLF, LF or a bare CR only, as the SSE spec requires.

    `httpx.Response.iter_lines()` also splits on U+2028, U+0085, form feed and similar
    characters, which can legally appear inside a JSON payload and would cut it in two.
    """
    parts: list[str] = []  # pieces of the unfinished line, joined only once it ends
    skip_lf = False  # the previous chunk ended in "\r", so a leading "\n" belongs to it
    for text in response.iter_text():
        if skip_lf and text.startswith("\n"):
            text = text[1:]
        if not text:
            continue
        skip_lf = text.endswith("\r")
        *lines, rest = _SSE_LINE_BREAK.split(text)
        for k, piece in enumerate(lines):
            if k == 0:
                parts.append(piece)
                piece = "".join(parts)
                parts = []
            yield piece
        if rest:
            parts.append(rest)
    if parts:
        yield "".join(parts)


def iter_sse_data(response: httpx.Response) -> Iterator[str]:
    """Yield the payload of each `data:` line in a server-sent-events stream."""
    for raw in _iter_sse_lines(response):
        line = raw.strip()
        if not line or line.startswith(":"):
            continue
        if line.startswith("data:"):
            yield line[5:].strip()
