"""The stable interface for provider plugins. Import from here, not from `kunji.providers`.

A plugin is a package with an entry point in the `kunji.providers` group that points at a
function returning a `ProviderPlugin`. See docs/WRITING_PLUGINS.md. Everything not listed in
`__all__` is private and can change in any release; `API_VERSION` changes only when this
interface breaks.
"""

from __future__ import annotations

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
from kunji.providers.plugins import API_VERSION, ProviderPlugin

__all__ = [
    "API_VERSION",
    "Message",
    "Provider",
    "ProviderError",
    "ProviderPlugin",
    "ProviderSpec",
    "StreamEvent",
    "Usage",
    "redact",
    "token_count",
]
