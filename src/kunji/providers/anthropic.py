"""Anthropic Messages API (native format)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import httpx

from kunji.i18n import t
from kunji.providers.base import (
    Message,
    Provider,
    ProviderError,
    StreamEvent,
    StructuredOutput,
    Usage,
    iter_sse_data,
    token_count,
)

ANTHROPIC_VERSION = "2023-06-01"
STRUCTURED_TOOL = "kunji_output"


def _count(usage: dict[str, Any], start: dict[str, Any], name: str) -> int:
    return token_count(usage.get(name) or start.get(name))


class AnthropicProvider(Provider):
    def _headers(self) -> dict[str, str]:
        return {
            "x-api-key": self.api_key or "",
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        }

    def list_models(self) -> list[str]:
        try:
            response = self.client.get(
                self._url("/v1/models"), params={"limit": 1000}, headers=self._headers()
            )
        except httpx.HTTPError as exc:
            raise self._network_error(exc) from exc
        if response.status_code != 200:
            raise self._error_from_response(response)
        return sorted({item["id"] for item in response.json().get("data", []) if "id" in item})

    @staticmethod
    def _content(m: Message) -> str | list[dict[str, Any]]:
        """Plain text, or `image` blocks (base64 source) followed by a text block."""
        images = m.sent_images()
        text = m.wire_text()
        if not images:
            return text
        blocks: list[dict[str, Any]] = [
            {
                "type": "image",
                "source": {"type": "base64", "media_type": i.media_type, "data": i.data_b64()},
            }
            for i in images
        ]
        if text:
            blocks.append({"type": "text", "text": text})
        return blocks

    def stream(
        self,
        model: str,
        messages: list[Message],
        system: str = "",
        max_tokens: int = 4096,
        structured: StructuredOutput | None = None,
    ) -> Iterator[StreamEvent]:
        body: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": [{"role": m.role, "content": self._content(m)} for m in messages],
            "stream": True,
        }
        if system:
            body["system"] = system
        if structured is not None:
            schema = structured.schema if structured.schema is not None else {"type": "object"}
            if schema.get("type") != "object":
                raise ProviderError(
                    t("ask.json.anthropic_object"),
                    hint=t("ask.json.anthropic_object_hint"),
                )
            # Tool-forced output: the model must "call" this tool, and its input is the answer.
            body["tools"] = [
                {
                    "name": STRUCTURED_TOOL,
                    "description": "Return the answer as JSON.",
                    "input_schema": schema,
                }
            ]
            body["tool_choice"] = {
                "type": "tool",
                "name": STRUCTURED_TOOL,
                "disable_parallel_tool_use": True,
            }
        try:
            with self.client.stream(
                "POST", self._url("/v1/messages"), json=body, headers=self._headers()
            ) as response:
                if response.status_code != 200:
                    raise self._error_from_response(response)
                yield from self._parse(response)
        except httpx.HTTPError as exc:
            raise self._network_error(exc) from exc

    def _parse(self, response: httpx.Response) -> Iterator[StreamEvent]:
        start: dict[str, Any] = {}
        for data in iter_sse_data(response):
            try:
                obj = json.loads(data)
            except json.JSONDecodeError:
                continue
            kind = obj.get("type")
            if kind == "message_start":
                start = (obj.get("message") or {}).get("usage") or {}
            elif kind == "content_block_delta":
                delta = obj.get("delta") or {}
                if delta.get("type") == "text_delta" and delta.get("text"):
                    yield StreamEvent(text=delta["text"])
                elif delta.get("type") == "input_json_delta" and delta.get("partial_json"):
                    yield StreamEvent(text=delta["partial_json"])
            elif kind == "message_delta":
                # message_start carries the input counts; message_delta usage is cumulative
                # and may repeat them, so prefer its values when present.
                usage = obj.get("usage") or {}

                # Anthropic's input_tokens EXCLUDES cache reads and writes, so add them back
                # to get the total input (the breakdown fields are subsets of it).
                cached = _count(usage, start, "cache_read_input_tokens")
                written = _count(usage, start, "cache_creation_input_tokens")
                yield StreamEvent(
                    usage=Usage(
                        input_tokens=_count(usage, start, "input_tokens") + cached + written,
                        output_tokens=int(usage.get("output_tokens") or 0),
                        cached_tokens=cached,
                        cache_write_tokens=written,
                    )
                )
            elif kind == "error":
                err = obj.get("error") or {}
                retryable = err.get("type") in {"overloaded_error", "rate_limit_error"}
                raise ProviderError(
                    f"{self.spec.name}: {err.get('message', 'stream error')}", retryable=retryable
                )
            elif kind == "message_stop":
                break
