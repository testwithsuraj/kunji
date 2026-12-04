"""Any API that speaks the OpenAI chat-completions format.

Covers OpenAI, Gemini (OpenAI-compatible endpoint), Groq, OpenRouter, DeepSeek,
Mistral, xAI, Together, Ollama, LM Studio and custom servers.
"""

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

# Providers whose API accepts {"type": "json_object"} but not a JSON Schema.
JSON_OBJECT_ONLY = {"deepseek"}


class OpenAICompatProvider(Provider):
    def _headers(self) -> dict[str, str]:
        headers = {"content-type": "application/json"}
        if self.api_key:
            headers["authorization"] = f"Bearer {self.api_key}"
        if self.spec.id == "openrouter":
            headers["x-title"] = "kunji"
        return headers

    def list_models(self) -> list[str]:
        try:
            response = self.client.get(self._url("/models"), headers=self._headers())
        except httpx.HTTPError as exc:
            raise self._network_error(exc) from exc
        if response.status_code != 200:
            raise self._error_from_response(response)
        data = response.json()
        items = data.get("data", data.get("models", [])) if isinstance(data, dict) else data
        ids: list[str] = []
        for item in items or []:
            model_id = item.get("id") or item.get("name") if isinstance(item, dict) else item
            if model_id:
                ids.append(str(model_id).removeprefix("models/"))
        return sorted(set(ids))

    @staticmethod
    def _content(m: Message) -> str | list[dict[str, Any]]:
        """Plain text, or content parts with base64 `image_url` data URLs when images are sent."""
        images = m.sent_images()
        text = m.wire_text()
        if not images:
            return text
        parts: list[dict[str, Any]] = [
            {"type": "image_url", "image_url": {"url": i.data_url()}} for i in images
        ]
        if text:
            parts.append({"type": "text", "text": text})
        return parts

    def _body(
        self,
        model: str,
        messages: list[Message],
        system: str,
        max_tokens: int,
        include_usage: bool,
        structured: StructuredOutput | None = None,
    ) -> dict[str, Any]:
        msgs: list[dict[str, Any]] = [{"role": "system", "content": system}] if system else []
        msgs += [{"role": m.role, "content": self._content(m)} for m in messages]
        body: dict[str, Any] = {"model": model, "messages": msgs, "stream": True}
        # OpenAI's newer models require max_completion_tokens; others use max_tokens.
        body["max_completion_tokens" if self.spec.id == "openai" else "max_tokens"] = max_tokens
        if structured is not None:
            if structured.schema is None:
                body["response_format"] = {"type": "json_object"}
            else:
                body["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": "kunji_output", "schema": structured.schema},
                }
        if include_usage:
            body["stream_options"] = {"include_usage": True}
        return body

    def stream(
        self,
        model: str,
        messages: list[Message],
        system: str = "",
        max_tokens: int = 4096,
        structured: StructuredOutput | None = None,
    ) -> Iterator[StreamEvent]:
        if (
            structured is not None
            and structured.schema is not None
            and self.spec.id in JSON_OBJECT_ONLY
        ):
            raise ProviderError(
                t("ask.json.no_schema", provider=self.spec.name),
                hint=t("ask.json.no_schema_hint"),
            )
        include_usage = True
        for _attempt in range(2):
            body = self._body(model, messages, system, max_tokens, include_usage, structured)
            try:
                with self.client.stream(
                    "POST", self._url("/chat/completions"), json=body, headers=self._headers()
                ) as response:
                    if response.status_code == 400 and include_usage:
                        response.read()
                        if "stream_options" in response.text or "include_usage" in response.text:
                            include_usage = False  # provider does not support it; retry
                            continue
                        raise self._structured_refusal(response, model, structured)
                    if response.status_code != 200:
                        raise self._structured_refusal(response, model, structured)
                    yield from self._parse(response)
                    return
            except httpx.HTTPError as exc:
                raise self._network_error(exc) from exc

    def _structured_refusal(
        self, response: httpx.Response, model: str, structured: StructuredOutput | None
    ) -> ProviderError:
        """The provider's error; a 400/422 about response_format becomes a clear 'unsupported'."""
        err = self._error_from_response(response)
        if structured is not None and response.status_code in (400, 422):
            mentioned = "response_format" in response.text or "json_schema" in response.text
            if mentioned or "schema" in err.message.lower() or "json" in err.message.lower():
                return ProviderError(
                    t(
                        "ask.json.unsupported",
                        model=f"{self.spec.id}:{model}",
                        message=err.message,
                    ),
                    status=response.status_code,
                    hint=t("ask.json.unsupported_hint"),
                )
        return err

    def _parse(self, response: httpx.Response) -> Iterator[StreamEvent]:
        for data in iter_sse_data(response):
            if data == "[DONE]":
                break
            try:
                obj = json.loads(data)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict) and obj.get("error"):
                err = obj["error"]
                msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
                raise ProviderError(f"{self.spec.name}: {msg}")
            for choice in obj.get("choices") or []:
                delta = choice.get("delta") or {}
                text = delta.get("content")
                if text:
                    yield StreamEvent(text=text)
            usage = obj.get("usage")
            if isinstance(usage, dict):
                # prompt_tokens already includes cached tokens; completion_tokens already
                # includes reasoning tokens. The *_details objects may be missing or null.
                prompt_details = usage.get("prompt_tokens_details")
                completion_details = usage.get("completion_tokens_details")
                prompt_details = prompt_details if isinstance(prompt_details, dict) else {}
                completion_details = (
                    completion_details if isinstance(completion_details, dict) else {}
                )
                yield StreamEvent(
                    usage=Usage(
                        input_tokens=int(usage.get("prompt_tokens") or 0),
                        output_tokens=int(usage.get("completion_tokens") or 0),
                        cached_tokens=token_count(prompt_details.get("cached_tokens")),
                        cache_write_tokens=token_count(prompt_details.get("cache_write_tokens")),
                        reasoning_tokens=token_count(completion_details.get("reasoning_tokens")),
                    )
                )
