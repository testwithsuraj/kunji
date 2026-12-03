"""Azure OpenAI: OpenAI-compatible, but with per-deployment URLs and an `api-key` header.

The "model" is the deployment name. Two URL styles are supported:
  - classic: https://<resource>.openai.azure.com/openai/deployments/<deployment>/chat/completions
             ?api-version=<version>
  - v1:      https://<resource>.openai.azure.com/openai/v1/chat/completions
Set `providers.azure.base_url` to a URL ending in `/openai/v1` to use the v1 style.
"""

from __future__ import annotations

import re
from urllib.parse import quote

import httpx

from kunji.providers.openai_compat import OpenAICompatProvider

DEFAULT_AZURE_API_VERSION = "2024-10-21"

_RESOURCE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,62}")


def valid_resource(value: object) -> bool:
    """A resource name is one DNS label, so the key can only go to <name>.openai.azure.com."""
    return isinstance(value, str) and bool(_RESOURCE_RE.fullmatch(value))


def azure_base_url(base_url: object, resource: object) -> str:
    """The endpoint from `providers.azure.base_url`, else built from `providers.azure.resource`."""
    if isinstance(base_url, str) and base_url.strip():
        return base_url.strip().rstrip("/")
    if valid_resource(resource):
        return f"https://{resource}.openai.azure.com"
    return ""


class AzureOpenAIProvider(OpenAICompatProvider):
    def _headers(self) -> dict[str, str]:
        headers = {"content-type": "application/json"}
        if self.api_key:
            headers["api-key"] = self.api_key
        return headers

    def _is_v1(self) -> bool:
        return self.spec.base_url.rstrip("/").endswith("/openai/v1")

    def _version(self) -> str:
        return quote(self.spec.api_version or DEFAULT_AZURE_API_VERSION, safe="")

    def _chat_url(self, model: str) -> str:
        if self._is_v1():
            return self._url("/chat/completions")
        deployment = quote(model, safe="")
        base = self.spec.base_url.rstrip("/")
        return (
            f"{base}/openai/deployments/{deployment}/chat/completions?api-version={self._version()}"
        )

    def list_models(self) -> list[str]:
        """Check the key. Azure cannot list deployments with an API key, so no names come back."""
        base = self.spec.base_url.rstrip("/")
        url = (
            f"{base}/models"
            if self._is_v1()
            else f"{base}/openai/models?api-version={self._version()}"
        )
        try:
            response = self.client.get(url, headers=self._headers())
        except httpx.HTTPError as exc:
            raise self._network_error(exc) from exc
        if response.status_code != 200:
            raise self._error_from_response(response)
        return []
