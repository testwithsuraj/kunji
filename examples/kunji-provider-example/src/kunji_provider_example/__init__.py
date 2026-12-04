"""Example kunji provider plugin.

The service it talks to is made up: POST {base_url}/chat with a JSON body answers with one JSON
object per line, `{"text": "..."}` pieces and a final `{"usage": {"input": N, "output": N}}`.
A real plugin would point `base_url` at the real service and parse its real format. Here a local
`httpx.MockTransport` plays the service so the example runs offline.
"""

from __future__ import annotations

import json
from collections.abc import Iterator

import httpx

from kunji.plugin_api import (
    API_VERSION,
    Message,
    Provider,
    ProviderError,
    ProviderPlugin,
    ProviderSpec,
    StreamEvent,
    Usage,
    token_count,
)

SPEC = ProviderSpec(
    id="example",
    name="Example plugin",
    kind="plugin",
    base_url="https://example.invalid/v1",
    env_vars=("KUNJI_EXAMPLE_KEY",),  # `kunji keys add example` and this variable both work
    key_url="https://example.invalid/keys",
)


def _fake_service(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/models"):
        return httpx.Response(200, json={"models": ["echo", "shout"]})
    body = json.loads(request.content)
    last = body["messages"][-1]["content"]
    text = last.upper() if body["model"] == "shout" else last
    lines = [json.dumps({"text": word + " "}) for word in text.split()]
    lines.append(json.dumps({"usage": {"input": len(last.split()), "output": len(lines)}}))
    return httpx.Response(200, content="\n".join(lines).encode())


class ExampleProvider(Provider):
    def __init__(
        self,
        spec: ProviderSpec,
        api_key: str | None,
        transport: httpx.BaseTransport | None = None,
        timeout: httpx.Timeout | None = None,
        proxy: str | None = None,
    ):
        # With no transport given (normal use) answer from the fake service above.
        super().__init__(
            spec, api_key, transport or httpx.MockTransport(_fake_service), timeout, proxy
        )

    def list_models(self) -> list[str]:
        try:
            response = self.client.get(self._url("/models"), headers=self._headers())
        except httpx.HTTPError as exc:
            raise self._network_error(exc) from exc
        if response.status_code != 200:
            raise self._error_from_response(response)  # maps 401, 404, 429, 5xx for you
        return [str(m) for m in response.json().get("models", [])]

    def stream(
        self,
        model: str,
        messages: list[Message],
        system: str = "",
        max_tokens: int = 4096,
    ) -> Iterator[StreamEvent]:
        payload = {
            "model": model,
            "system": system,
            "max_tokens": max_tokens,
            "messages": [{"role": m.role, "content": m.wire_text()} for m in messages],
        }
        try:
            with self.client.stream(
                "POST", self._url("/chat"), json=payload, headers=self._headers()
            ) as response:
                if response.status_code != 200:
                    raise self._error_from_response(response)
                for line in response.iter_lines():
                    if not line.strip():
                        continue
                    item = json.loads(line)
                    if "text" in item:
                        yield StreamEvent(text=item["text"])
                    if "usage" in item:
                        # Totals for the whole answer. Report estimated=True if the service
                        # gives no numbers.
                        yield StreamEvent(
                            usage=Usage(
                                input_tokens=token_count(item["usage"].get("input")),
                                output_tokens=token_count(item["usage"].get("output")),
                            )
                        )
        except httpx.HTTPError as exc:
            raise self._network_error(exc) from exc
        except json.JSONDecodeError as exc:
            raise ProviderError(f"{self.spec.name} sent a reply kunji could not read") from exc

    def _headers(self) -> dict[str, str]:
        # api_key comes from the keychain or env var. Never print or log it; put it in headers only.
        return {"authorization": f"Bearer {self.api_key}"}


def plugin() -> ProviderPlugin:
    return ProviderPlugin(api_version=API_VERSION, spec=SPEC, provider_class=ExampleProvider)
