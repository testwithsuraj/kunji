"""Amazon Bedrock, through the Converse / ConverseStream API (Bedrock API key as a bearer token)."""

from __future__ import annotations

import json
import os
import struct
import zlib
from collections.abc import Iterator
from typing import Any
from urllib.parse import quote

import httpx

from kunji.i18n import t
from kunji.keystore import redact
from kunji.providers.base import (
    Message,
    Provider,
    ProviderError,
    ProviderSpec,
    StreamEvent,
    Usage,
    token_count,
)

DEFAULT_REGION = "us-east-1"
_RETRYABLE_EXCEPTIONS = {
    "throttlingException",
    "serviceUnavailableException",
    "modelStreamErrorException",
    "internalServerException",
    "modelTimeoutException",
}
_IMAGE_FORMATS = {
    "image/png": "png",
    "image/jpeg": "jpeg",
    "image/webp": "webp",
    "image/gif": "gif",
}
# Fixed size of the value that follows the type byte of an event-stream header. Types 6 and 7
# (bytes, string) carry a 2-byte length instead.
_HEADER_FIXED_SIZE = {0: 0, 1: 0, 2: 1, 3: 2, 4: 4, 5: 8, 8: 8, 9: 16}


def resolve_region(configured: object = None) -> str:
    """providers.bedrock.region wins, then AWS_REGION, then AWS_DEFAULT_REGION."""
    for value in (configured, os.environ.get("AWS_REGION"), os.environ.get("AWS_DEFAULT_REGION")):
        if isinstance(value, str) and value.strip():
            return value.strip()
    return DEFAULT_REGION


def _parse_headers(block: bytes) -> dict[str, Any]:
    headers: dict[str, Any] = {}
    pos = 0
    while pos < len(block):
        name_len = block[pos]
        name = block[pos + 1 : pos + 1 + name_len].decode("utf-8", "replace")
        pos += 1 + name_len
        kind = block[pos]
        pos += 1
        if kind in (6, 7):
            (size,) = struct.unpack(">H", block[pos : pos + 2])
            pos += 2
            raw = block[pos : pos + size]
            pos += size
            headers[name] = raw.decode("utf-8", "replace") if kind == 7 else raw
        elif kind in _HEADER_FIXED_SIZE:
            pos += _HEADER_FIXED_SIZE[kind]
        else:
            raise ValueError("unknown event-stream header type")
    return headers


def iter_event_stream(chunks: Iterator[bytes]) -> Iterator[tuple[dict[str, Any], bytes]]:
    """Yield (headers, payload) for each message in an AWS event-stream body.

    Each message is: total length, headers length, CRC of those 8 bytes, headers, payload and a
    CRC of everything before it. Raises ValueError on a corrupt or truncated stream.
    """
    buf = bytearray()
    for chunk in chunks:
        buf.extend(chunk)
        while len(buf) >= 12:
            total, header_len, prelude_crc = struct.unpack(">III", bytes(buf[:12]))
            if zlib.crc32(bytes(buf[:8])) != prelude_crc or total < 16 + header_len:
                raise ValueError("corrupt event-stream prelude")
            if len(buf) < total:
                break
            message = bytes(buf[:total])
            del buf[:total]
            if zlib.crc32(message[:-4]) != struct.unpack(">I", message[-4:])[0]:
                raise ValueError("corrupt event-stream message")
            headers = _parse_headers(message[12 : 12 + header_len])
            yield headers, message[12 + header_len : -4]
    if buf:
        raise ValueError("truncated event-stream")


class BedrockProvider(Provider):
    def __init__(
        self,
        spec: ProviderSpec,
        api_key: str | None,
        transport: httpx.BaseTransport | None = None,
        timeout: httpx.Timeout | None = None,
        proxy: str | None = None,
        region: str | None = None,
    ):
        super().__init__(spec, api_key, transport=transport, timeout=timeout, proxy=proxy)
        self.region = resolve_region(region)

    def _host_url(self, path: str, control: bool = False) -> str:
        base = self.spec.base_url.replace("{region}", self.region).rstrip("/")
        if control:
            base = base.replace("bedrock-runtime", "bedrock", 1)
        return base + path

    def _headers(self) -> dict[str, str]:
        return {"authorization": f"Bearer {self.api_key or ''}", "content-type": "application/json"}

    def list_models(self) -> list[str]:
        try:
            response = self.client.get(
                self._host_url("/foundation-models", control=True), headers=self._headers()
            )
        except httpx.HTTPError as exc:
            raise self._network_error(exc) from exc
        if response.status_code != 200:
            raise self._error_from_response(response)
        summaries = response.json().get("modelSummaries", [])
        return sorted(
            {
                item["modelId"]
                for item in summaries
                if "modelId" in item
                and "TEXT" in (item.get("outputModalities") or ["TEXT"])
                and item.get("responseStreamingSupported") is not False
            }
        )

    @staticmethod
    def _content(m: Message) -> list[dict[str, Any]]:
        blocks: list[dict[str, Any]] = [
            {
                "image": {
                    "format": _IMAGE_FORMATS.get(i.media_type, "png"),
                    "source": {"bytes": i.data_b64()},
                }
            }
            for i in m.sent_images()
        ]
        text = m.wire_text()
        if text or not blocks:
            blocks.append({"text": text or " "})
        return blocks

    def stream(
        self,
        model: str,
        messages: list[Message],
        system: str = "",
        max_tokens: int = 4096,
    ) -> Iterator[StreamEvent]:
        body: dict[str, Any] = {
            "messages": [{"role": m.role, "content": self._content(m)} for m in messages],
            "inferenceConfig": {"maxTokens": max_tokens},
        }
        if system:
            body["system"] = [{"text": system}]
        url = self._host_url(f"/model/{quote(model, safe='')}/converse-stream")
        try:
            with self.client.stream("POST", url, json=body, headers=self._headers()) as response:
                if response.status_code != 200:
                    raise self._error_from_response(response)
                yield from self._parse(response)
        except httpx.HTTPError as exc:
            raise self._network_error(exc) from exc

    def _parse(self, response: httpx.Response) -> Iterator[StreamEvent]:
        stopped = False
        try:
            for headers, payload in iter_event_stream(response.iter_bytes()):
                kind = headers.get(":event-type")
                message_type = headers.get(":message-type", "event")
                try:
                    obj = json.loads(payload) if payload else {}
                except json.JSONDecodeError:
                    continue
                if message_type != "event":
                    name = str(headers.get(":exception-type") or headers.get(":error-code") or "")
                    detail = redact(
                        str(obj.get("message") or t("bedrock.stream.error")), self.api_key
                    )
                    raise ProviderError(
                        f"{self.spec.name}: {detail[:300]}",
                        retryable=name in _RETRYABLE_EXCEPTIONS,
                    )
                if kind == "messageStop":
                    stopped = True
                elif kind == "contentBlockDelta":
                    text = (obj.get("delta") or {}).get("text")
                    if text:
                        yield StreamEvent(text=text)
                elif kind == "metadata":
                    usage = obj.get("usage") or {}
                    # Converse inputTokens EXCLUDES cache reads and writes; add them back.
                    cached = token_count(usage.get("cacheReadInputTokens"))
                    written = token_count(usage.get("cacheWriteInputTokens"))
                    yield StreamEvent(
                        usage=Usage(
                            input_tokens=token_count(usage.get("inputTokens")) + cached + written,
                            output_tokens=token_count(usage.get("outputTokens")),
                            cached_tokens=cached,
                            cache_write_tokens=written,
                        )
                    )
        except ValueError as exc:
            raise ProviderError(
                f"{self.spec.name}: " + t("bedrock.stream.damaged", detail=exc), retryable=True
            ) from exc
        if not stopped:
            raise ProviderError(
                f"{self.spec.name}: " + t("bedrock.stream.damaged", detail="no messageStop"),
                retryable=True,
            )
