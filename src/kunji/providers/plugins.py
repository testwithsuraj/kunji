"""Provider plugins: other packages add providers through the `kunji.providers` entry point.

Plugins are arbitrary code, so nothing is imported unless the user lists the entry point name
in `plugins.allow`, and `plugins.enabled = false` turns the whole thing off. Discovery reads
installed package metadata only. A plugin that fails is recorded for `kunji doctor` and skipped.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from importlib.metadata import entry_points
from typing import Any

from kunji.config import Config
from kunji.keystore import mask, redact
from kunji.providers.base import Provider, ProviderSpec

GROUP = "kunji.providers"
API_VERSION = 1  # bumped only for a breaking change to the plugin interface
PLUGIN_KIND = "plugin"

LOADED = "loaded"
NOT_ALLOWED = "not allowed"
FAILED = "failed"
SKIPPED = "skipped"


@dataclass(frozen=True)
class ProviderPlugin:
    """What a plugin's entry point function returns."""

    api_version: int
    spec: ProviderSpec
    provider_class: type[Provider]


@dataclass(frozen=True)
class PluginInfo:
    name: str  # the entry point name, which is what `plugins.allow` lists
    version: str  # the version of the package that provides it, "" if unknown
    status: str  # LOADED, NOT_ALLOWED, FAILED or SKIPPED
    reason: str = ""
    spec: ProviderSpec | None = None  # set when the plugin loaded
    provider_class: type[Provider] | None = None

    @property
    def label(self) -> str:
        return f"{self.name} {self.version}".strip()


_discovered: list[Any] | None = None
_loaded: dict[str, PluginInfo] = {}  # entry point name -> result of importing it
_classes: dict[str, type[Provider]] = {}  # provider id -> class, filled by registry


def reset_cache() -> None:
    """Forget discovered and imported plugins (tests, and after installing one in-process)."""
    global _discovered
    _discovered = None
    _loaded.clear()
    _classes.clear()


def enabled(cfg: Config) -> bool:
    return cfg.get("plugins.enabled", True) is not False


def allowed(cfg: Config) -> list[str]:
    value = cfg.get("plugins.allow")
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _discover() -> list[Any]:
    global _discovered
    if _discovered is None:
        try:
            found = list(entry_points(group=GROUP))
        except Exception:  # noqa: BLE001 - broken metadata must not stop kunji
            found = []
        _discovered = sorted(found, key=lambda ep: ep.name)
    return _discovered


def _version(ep: Any) -> str:
    dist = getattr(ep, "dist", None)
    version = getattr(dist, "version", None) if dist is not None else None
    return version if isinstance(version, str) else ""


_KEY_ENV = re.compile(r"(^KUNJI_.+_API_KEY$)|(_(API_?KEY|KEY|TOKEN|SECRET|PASSWORD)$)", re.I)
_KEY_LIKE = re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_\-]{8,}|\bBearer\s+[A-Za-z0-9._~+/\-]{8,}")


def _scrub(text: str) -> str:
    """Remove credentials from a plugin's error text: configured keys, then key-shaped strings."""
    secrets = [v.strip() for k, v in os.environ.items() if _KEY_ENV.search(k) and v.strip()]
    for secret in sorted(set(secrets), key=len, reverse=True):
        text = redact(text, secret)
    return _KEY_LIKE.sub(lambda m: mask(m.group(0)), text)


def _problem(exc: BaseException) -> str:
    # Redact before truncating, so a key cut by the limit cannot leave a partial copy behind.
    text = _scrub(" ".join(str(exc).split()))[:200]
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


def _spec_problem(spec: ProviderSpec) -> str:
    """Dataclasses do not check types, so make sure a plugin's spec holds what kunji expects."""
    for field in ("id", "name", "base_url", "key_url"):
        if not isinstance(getattr(spec, field), str):
            return f"{field} must be a string"
    env_vars = spec.env_vars
    if not isinstance(env_vars, tuple) or not all(isinstance(v, str) for v in env_vars):
        return "env_vars must be a tuple of strings"
    if not isinstance(spec.needs_key, bool):
        return "needs_key must be true or false"
    if spec.openrouter_prefix is not None and not isinstance(spec.openrouter_prefix, str):
        return "openrouter_prefix must be a string or None"
    return ""


def _load(ep: Any) -> PluginInfo:
    name, version = ep.name, _version(ep)
    try:
        factory = ep.load()
        plugin = factory()
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - any failure in plugin code
        return PluginInfo(name, version, FAILED, _problem(exc))
    if not isinstance(plugin, ProviderPlugin):
        return PluginInfo(name, version, FAILED, "the entry point did not return a ProviderPlugin")
    if plugin.api_version != API_VERSION:
        return PluginInfo(
            name,
            version,
            SKIPPED,
            f"needs plugin API {plugin.api_version}, this kunji supports {API_VERSION}",
        )
    cls = plugin.provider_class
    if not isinstance(plugin.spec, ProviderSpec) or not (
        isinstance(cls, type) and issubclass(cls, Provider)
    ):
        return PluginInfo(name, version, FAILED, "needs a ProviderSpec and a Provider subclass")
    problem = _spec_problem(plugin.spec)
    if problem:
        return PluginInfo(name, version, SKIPPED, f"its provider spec is malformed: {problem}")
    # The spec is always a plugin spec, whatever the plugin wrote in `kind` or `custom`.
    spec = replace(plugin.spec, kind=PLUGIN_KIND, custom=False)
    return PluginInfo(name, version, LOADED, "", spec, cls)


def discover(cfg: Config) -> list[PluginInfo]:
    """Every installed plugin and what became of it. Imports only the ones in plugins.allow."""
    if not enabled(cfg):
        return []
    allow = set(allowed(cfg))
    infos: list[PluginInfo] = []
    for ep in _discover():
        if ep.name not in allow:
            infos.append(PluginInfo(ep.name, _version(ep), NOT_ALLOWED))
            continue
        if ep.name not in _loaded:
            _loaded[ep.name] = _load(ep)
        infos.append(_loaded[ep.name])
    return infos


def loaded_class(provider_id: str) -> type[Provider] | None:
    return _classes.get(provider_id)


def register(info: PluginInfo) -> None:
    if info.spec is not None and info.provider_class is not None:
        _classes[info.spec.id] = info.provider_class


def skip(info: PluginInfo, reason: str) -> PluginInfo:
    return replace(info, status=SKIPPED, reason=reason, spec=None, provider_class=None)


def iter_loaded(infos: list[PluginInfo]) -> Iterator[PluginInfo]:
    return (i for i in infos if i.status == LOADED and i.spec is not None)
