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
    kind: str  # "openai" (OpenAI-compatible), "anthropic", "azure" or "bedrock"
    base_url: str
    env_vars: tuple[str, ...] = ()
    needs_key: bool = True
    key_url: str = ""
    openrouter_prefix: str | None = None  # used to look up prices
    custom: bool = False
    api_version: str = ""  # Azure OpenAI only: the ?api-version= of per-deployment URLs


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
class ToolSpec:
    """A tool the model may call. `schema` is a JSON Schema object for the arguments."""

    name: str
    description: str
    schema: dict[str, Any]


@dataclass
class ToolCall:
    """One tool call from the model, with its arguments fully received and parsed.

    `error` is set when the provider could not parse the arguments (invalid JSON). `arguments`
    is then empty, and the caller should answer with `ToolResult(is_error=True)` carrying
    `error` instead of running the tool.
    """

    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


@dataclass
class ToolResult:
    """The outcome of a tool call, sent back to the model."""

    call_id: str
    content: str
    is_error: bool = False


def parse_tool_arguments(raw: str) -> tuple[dict[str, Any], str | None]:
    """Parse a tool call's argument string. Returns (arguments, error); error is None on success.

    An empty string means "no arguments" (some servers send nothing for a tool without any).
    """
    if not raw.strip():
        return {}, None
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        return {}, f"The tool arguments were not valid JSON ({exc.msg}). Send a JSON object."
    if not isinstance(value, dict):
        return {}, "The tool arguments must be a JSON object."
    return value, None


@dataclass
class Message:
    role: str  # "user" | "assistant"
    content: str
    # Saved with the chat but never sent: which model wrote this answer, tokens, cost, time.
    meta: dict[str, Any] | None = field(default=None, compare=False, repr=False)
    # Images sent with this message. `content` stays the plain text, so code and saved chats
    # that only know about text keep working.
    images: list[ImagePart] = field(default_factory=list)
    # The model's reasoning for this answer. Kept in memory for /thoughts, never sent back, and
    # only saved with the chat when chat.save_thinking is on.
    thinking: str = field(default="", compare=False, repr=False)
    # Tool use. `calls` is set on an assistant message that asked for tools; `results` on the
    # following user-role message that answers them. Plain chats leave both None.
    calls: list[ToolCall] | None = None
    results: list[ToolResult] | None = None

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


@dataclass(frozen=True)
class StructuredOutput:
    """Ask the model for JSON. `schema` is a JSON Schema, or None for any JSON object."""

    schema: dict[str, Any] | None = None


@dataclass
class StreamEvent:
    text: str | None = None
    usage: Usage | None = None
    thinking: str | None = None  # a piece of the model's reasoning, not part of the answer
    # Emitted once per call, only after its arguments are complete.
    tool_call: ToolCall | None = None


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


# Character costs used by estimate_tokens, measured against OpenAI's cl100k_base tokenizer
# (tiktoken 0.14.0) on prose, code, JSON, Markdown, Hindi, Chinese, emoji and number samples.
# A space is usually merged into the next word's token, so spaces are nearly free; `":{` is a
# single token, so a short punctuation run costs about one; and digits are tokenized in groups
# of three, so a ten-digit number is four tokens rather than two.
_TOKEN_WORD_CHAR = 0.22
_TOKEN_DIGIT_GROUP = 0.9
_TOKEN_PUNCT_RUN = 1.05
_TOKEN_PUNCT_EXTRA = 0.15
_TOKEN_PUNCT_REPEAT = 0.03
# A rule or banner (`-----`, `=====`) is one or two tokens however long it is: after this many
# repeats the rest are free, so 100 dashes do not cost 16 tokens.
_TOKEN_PUNCT_REPEAT_CAP = 20
_TOKEN_SPACE = 0.04
_TOKEN_NEWLINE = 0.35
_TOKEN_INDIC_CHAR = 1.25
_TOKEN_CJK_CHAR = 1.0
_TOKEN_OTHER_CHAR = 0.8
_TOKEN_ASTRAL_CHAR = 2.0  # emoji and other characters above U+FFFF

# Scripts that cl100k_base barely covers: it splits these characters into 2-3 byte tokens, so a
# character costs about one token instead of the quarter of a token ASCII text costs.
_INDIC_RANGES = ((0x0900, 0x0DFF),)  # Devanagari, Bengali, Tamil, Telugu, ... Sinhala
_CJK_RANGES = (
    (0x1100, 0x11FF),  # Hangul Jamo
    (0x2E80, 0x303F),  # CJK radicals and punctuation
    (0x3040, 0x30FF),  # Hiragana and Katakana
    (0x3400, 0x4DBF),  # CJK unified ideographs extension A
    (0x4E00, 0x9FFF),  # CJK unified ideographs
    (0xAC00, 0xD7AF),  # Hangul syllables
    (0xF900, 0xFAFF),  # CJK compatibility ideographs
    (0xFF00, 0xFFEF),  # Halfwidth and fullwidth forms
)


def _in_ranges(code: int, ranges: tuple[tuple[int, int], ...]) -> bool:
    return any(start <= code <= end for start, end in ranges)


class _Run:
    """Where the current character sits in a run of punctuation or digits."""

    __slots__ = ("digits", "previous", "punct", "repeats")

    def __init__(self) -> None:
        self.punct = 0  # marks in the current punctuation run
        self.repeats = 0  # how many of those repeat the mark before them
        self.previous = ""  # the last mark, only read while punct > 0
        self.digits = 0  # digits in the current number

    def reset(self) -> None:
        self.punct = self.repeats = self.digits = 0
        self.previous = ""


def _cost(char: str, run: _Run) -> float:
    """What one character adds to the estimate, updating the run it belongs to."""
    code = ord(char)
    if code >= 128:
        run.reset()
        if _in_ranges(code, _INDIC_RANGES):
            return _TOKEN_INDIC_CHAR
        if _in_ranges(code, _CJK_RANGES):
            return _TOKEN_CJK_CHAR
        return _TOKEN_ASTRAL_CHAR if code > 0xFFFF else _TOKEN_OTHER_CHAR
    if char == "\n":
        run.reset()
        return _TOKEN_NEWLINE
    if char.isspace():
        run.reset()
        return _TOKEN_SPACE
    if "0" <= char <= "9":
        run.punct = run.repeats = 0
        run.digits += 1
        # one token per group of three digits
        return _TOKEN_DIGIT_GROUP if run.digits % 3 == 1 else 0.0
    if char.isalnum():
        run.reset()
        return _TOKEN_WORD_CHAR
    run.digits = 0
    if run.punct == 0:
        cost, run.repeats = _TOKEN_PUNCT_RUN, 0
    elif char == run.previous:
        run.repeats += 1
        cost = _TOKEN_PUNCT_REPEAT if run.repeats <= _TOKEN_PUNCT_REPEAT_CAP else 0.0
    else:
        cost, run.repeats = _TOKEN_PUNCT_EXTRA, 0
    run.punct += 1
    run.previous = char
    return cost


def estimate_tokens(text: str) -> int:
    """Approximate how many tokens a model will see when a provider reports no usage.

    Not exact: tokenizers differ per model family, so this is a calibrated guess (shown with a
    `~`), built from character classes instead of a flat four characters per token. Text, code,
    JSON, Markdown, emoji and non-Latin scripts cost very different amounts per character, and
    this tracks that within 12% of OpenAI's cl100k_base counts on the samples in
    `tests/test_token_estimates.py`, where the old `len(text) // 4` was 30-75% off for JSON,
    Hindi and Chinese.

    The calibration is cl100k_base only. o200k_base (gpt-4o and the o-series) splits Devanagari
    about three times finer — the Hindi sample is ~151 tokens there against 480 here — so for
    those models non-Latin text is deliberately over-estimated rather than under-estimated.
    """
    if not text:
        return 0
    total = 0.0
    run = _Run()
    for char in text:
        total += _cost(char, run)
    return max(1, round(total))


REASONING_LEVELS = ("off", "low", "medium", "high")
# Tokens the model may spend thinking, per level, for providers that take a budget (Anthropic).
THINKING_BUDGETS = {"low": 2048, "medium": 8192, "high": 16384}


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

    def verify_key(self) -> None:
        """Raise ProviderError if the key is not accepted. Providers whose model list is public
        override this with a call that needs the key."""
        self.list_models()

    @abstractmethod
    def stream(
        self,
        model: str,
        messages: list[Message],
        system: str = "",
        max_tokens: int = 4096,
        structured: StructuredOutput | None = None,
        reasoning: str = "off",
        tools: list[ToolSpec] | None = None,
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
