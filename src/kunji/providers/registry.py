"""Built-in providers plus user-defined OpenAI-compatible servers."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from typing import Any

import httpx

from kunji.config import Config
from kunji.keystore import get_key, redact
from kunji.providers import plugins
from kunji.providers.anthropic import AnthropicProvider
from kunji.providers.base import (
    Provider,
    ProviderError,
    ProviderSpec,
    timeout_from_config,
)
from kunji.providers.openai_compat import OpenAICompatProvider

BUILTIN: dict[str, ProviderSpec] = {
    spec.id: spec
    for spec in (
        ProviderSpec(
            "openai",
            "OpenAI",
            "openai",
            "https://api.openai.com/v1",
            env_vars=("OPENAI_API_KEY",),
            key_url="https://platform.openai.com/api-keys",
            openrouter_prefix="openai",
        ),
        ProviderSpec(
            "anthropic",
            "Anthropic",
            "anthropic",
            "https://api.anthropic.com",
            env_vars=("ANTHROPIC_API_KEY",),
            key_url="https://console.anthropic.com/settings/keys",
            openrouter_prefix="anthropic",
        ),
        ProviderSpec(
            "gemini",
            "Google Gemini",
            "openai",
            "https://generativelanguage.googleapis.com/v1beta/openai",
            env_vars=("GEMINI_API_KEY", "GOOGLE_API_KEY"),
            key_url="https://aistudio.google.com/apikey",
            openrouter_prefix="google",
        ),
        ProviderSpec(
            "groq",
            "Groq",
            "openai",
            "https://api.groq.com/openai/v1",
            env_vars=("GROQ_API_KEY",),
            key_url="https://console.groq.com/keys",
        ),
        ProviderSpec(
            "openrouter",
            "OpenRouter",
            "openai",
            "https://openrouter.ai/api/v1",
            env_vars=("OPENROUTER_API_KEY",),
            key_url="https://openrouter.ai/keys",
            openrouter_prefix="",
        ),
        ProviderSpec(
            "deepseek",
            "DeepSeek",
            "openai",
            "https://api.deepseek.com/v1",
            env_vars=("DEEPSEEK_API_KEY",),
            key_url="https://platform.deepseek.com/api_keys",
            openrouter_prefix="deepseek",
        ),
        ProviderSpec(
            "mistral",
            "Mistral",
            "openai",
            "https://api.mistral.ai/v1",
            env_vars=("MISTRAL_API_KEY",),
            key_url="https://console.mistral.ai/api-keys",
            openrouter_prefix="mistralai",
        ),
        ProviderSpec(
            "xai",
            "xAI",
            "openai",
            "https://api.x.ai/v1",
            env_vars=("XAI_API_KEY",),
            key_url="https://console.x.ai",
            openrouter_prefix="x-ai",
        ),
        ProviderSpec(
            "together",
            "Together AI",
            "openai",
            "https://api.together.xyz/v1",
            env_vars=("TOGETHER_API_KEY",),
            key_url="https://api.together.ai/settings/api-keys",
        ),
        ProviderSpec(
            "deepinfra",
            "DeepInfra",
            "openai",
            "https://api.deepinfra.com/v1/openai",
            env_vars=("DEEPINFRA_API_KEY",),
            key_url="https://deepinfra.com/dash/keys",
        ),
        ProviderSpec(
            "perplexity",
            "Perplexity",
            "openai",
            "https://api.perplexity.ai/orchestrator/v1",
            env_vars=("PERPLEXITY_API_KEY",),
            key_url="https://console.perplexity.ai/project/keys",
        ),
        ProviderSpec(
            "cerebras",
            "Cerebras",
            "openai",
            "https://api.cerebras.ai/v1",
            env_vars=("CEREBRAS_API_KEY",),
            key_url="https://cloud.cerebras.ai",
        ),
        ProviderSpec(
            "fireworks",
            "Fireworks AI",
            "openai",
            "https://api.fireworks.ai/inference/v1",
            env_vars=("FIREWORKS_API_KEY",),
            key_url="https://app.fireworks.ai/settings/users/api-keys",
        ),
        ProviderSpec(
            "huggingface",
            "Hugging Face",
            "openai",
            "https://router.huggingface.co/v1",
            env_vars=("HF_TOKEN",),
            key_url="https://huggingface.co/settings/tokens",
        ),
        ProviderSpec(
            "moonshot",
            "Moonshot AI (Kimi)",
            "openai",
            "https://api.moonshot.ai/v1",
            env_vars=("MOONSHOT_API_KEY",),
            key_url="https://platform.moonshot.ai/",
        ),
        ProviderSpec(
            "qwen",
            "Alibaba Qwen",
            "openai",
            "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
            env_vars=("DASHSCOPE_API_KEY",),
            key_url="https://modelstudio.console.alibabacloud.com/ap-southeast-1/settings/api-key",
        ),
        ProviderSpec(
            "zai",
            "Z.ai (GLM)",
            "openai",
            "https://api.z.ai/api/paas/v4",
            env_vars=("ZAI_API_KEY",),
            key_url="https://z.ai/manage-apikey/apikey-list",
        ),
        ProviderSpec(
            "minimax",
            "MiniMax",
            "openai",
            "https://api.minimax.io/v1",
            env_vars=("MINIMAX_API_KEY",),
            key_url="https://platform.minimax.io/",
        ),
        ProviderSpec(
            "cohere",
            "Cohere",
            "openai",
            "https://api.cohere.ai/compatibility/v1",
            env_vars=("COHERE_API_KEY",),
            key_url="https://dashboard.cohere.com/",
        ),
        ProviderSpec(
            "nvidia",
            "NVIDIA NIM",
            "openai",
            "https://integrate.api.nvidia.com/v1",
            env_vars=("NVIDIA_API_KEY",),
            key_url="https://build.nvidia.com/",
        ),
        ProviderSpec(
            "nebius",
            "Nebius Token Factory",
            "openai",
            "https://api.tokenfactory.nebius.com/v1",
            env_vars=("NEBIUS_API_KEY",),
            key_url="https://tokenfactory.nebius.com/",
        ),
        ProviderSpec(
            "vercel",
            "Vercel AI Gateway",
            "openai",
            "https://ai-gateway.vercel.sh/v1",
            env_vars=("AI_GATEWAY_API_KEY",),
            key_url="https://vercel.com/ai-gateway",
        ),
        ProviderSpec(
            "ollama",
            "Ollama (local)",
            "openai",
            "http://localhost:11434/v1",
            needs_key=False,
            key_url="https://ollama.com/download",
        ),
    )
}

_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
_ALIAS_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")


def valid_provider_id(value: str) -> bool:
    return bool(_ID_RE.fullmatch(value))


def _builtin_and_custom(cfg: Config) -> dict[str, ProviderSpec]:
    specs = dict(BUILTIN)
    for pid, entry in (cfg.get("custom_providers") or {}).items():
        if not isinstance(entry, dict) or not entry.get("base_url") or not valid_provider_id(pid):
            continue
        specs[pid] = ProviderSpec(
            pid,
            str(entry.get("name") or pid),
            "openai",
            str(entry["base_url"]),
            needs_key=bool(entry.get("needs_key", True)),
            custom=True,
        )
    return specs


def plugin_infos(cfg: Config) -> list[plugins.PluginInfo]:
    """Installed provider plugins and their state. A plugin can never replace a built-in or
    custom provider, or another plugin, and its id must be a valid provider id."""
    taken = set(_builtin_and_custom(cfg))
    out: list[plugins.PluginInfo] = []
    for info in plugins.discover(cfg):
        if info.status == plugins.LOADED and info.spec is not None:
            pid = info.spec.id
            if not isinstance(pid, str) or not valid_provider_id(pid):
                info = plugins.skip(info, f"'{pid}' is not a valid provider id")
            elif pid in taken:
                info = plugins.skip(info, f"the id '{pid}' is already used by another provider")
            else:
                taken.add(pid)
                plugins.register(info)
        out.append(info)
    return out


def all_specs(cfg: Config) -> dict[str, ProviderSpec]:
    specs = _builtin_and_custom(cfg)
    for info in plugins.iter_loaded(plugin_infos(cfg)):
        if info.spec is not None:
            specs[info.spec.id] = info.spec
    # Allow overriding the base URL of built-ins (e.g. remote Ollama, proxies).
    for pid, entry in (cfg.get("providers") or {}).items():
        if pid in specs and isinstance(entry, dict) and entry.get("base_url"):
            s = specs[pid]
            specs[pid] = ProviderSpec(
                s.id,
                s.name,
                s.kind,
                str(entry["base_url"]),
                s.env_vars,
                s.needs_key,
                s.key_url,
                s.openrouter_prefix,
                s.custom,
            )
    return specs


def get_spec(cfg: Config, provider_id: str) -> ProviderSpec:
    specs = all_specs(cfg)
    if provider_id not in specs:
        known = ", ".join(sorted(specs))
        aliases = cfg.get("aliases")
        if isinstance(aliases, dict) and aliases:
            known += f". Aliases: {', '.join(sorted(map(str, aliases)))}"
        raise ProviderError(f"Unknown provider '{provider_id}'.", hint=f"Known providers: {known}")
    return specs[provider_id]


def parse_ref(ref: str) -> tuple[str, str]:
    """'anthropic:claude-x' -> ('anthropic', 'claude-x'). Model ids may contain ':'."""
    if ":" not in ref:
        return ref.strip(), ""
    provider, model = ref.split(":", 1)
    return provider.strip(), model.strip()


def valid_alias_name(value: str) -> bool:
    return bool(_ALIAS_RE.fullmatch(value))


def valid_alias_target(value: object) -> bool:
    """An alias points at a full provider:model; never at another alias."""
    if not isinstance(value, str):
        return False
    provider, model = parse_ref(value)
    return bool(provider and model and ":" in value)


def expand_alias(cfg: Config, ref: str) -> str:
    """Turn an alias from [aliases] into its provider:model; anything else comes back as given.

    A ref with ':' is never an alias, and a provider id always beats an alias of the same name.
    Aliases are one level deep: a target must be a full provider:model.
    """
    ref = ref.strip()
    if not ref or ":" in ref:
        return ref
    aliases = cfg.get("aliases")
    if not isinstance(aliases, dict) or ref not in aliases or ref in all_specs(cfg):
        return ref
    target = aliases[ref]
    if not valid_alias_target(target):
        raise ProviderError(
            f"Alias '{ref}' must point to a provider:model (got {target!r}).",
            hint=f"Fix it: kunji config set aliases.{ref} provider:model",
        )
    return str(target).strip()


def resolve_ref(cfg: Config, ref: str | None) -> tuple[ProviderSpec, str]:
    ref = (ref or "").strip() or str(cfg.get("default_model") or "").strip()
    if not ref:
        raise ProviderError(
            "No model selected yet.",
            hint="Add a provider first: kunji keys add",
        )
    ref = expand_alias(cfg, ref)
    provider_id, model = parse_ref(ref)
    spec = get_spec(cfg, provider_id)
    if not model:
        model = cfg.provider_entry(provider_id).get("default_model", "")
    if not model:
        raise ProviderError(
            f"No model chosen for {spec.name}.",
            hint=f"Pick one: kunji use {provider_id}:<model>   (list: kunji models {provider_id})",
        )
    return spec, model


def key_for(spec: ProviderSpec) -> tuple[str | None, str]:
    if not spec.needs_key:
        return None, "not needed"
    return get_key(spec.id, spec.env_vars)


def make_provider(
    spec: ProviderSpec,
    api_key: str | None = None,
    transport: httpx.BaseTransport | None = None,
    cfg: Config | None = None,
) -> Provider:
    if api_key is None and spec.needs_key:
        api_key, _ = key_for(spec)
        if not api_key:
            raise ProviderError(
                f"No API key found for {spec.name}.",
                hint=f"Add one with: kunji keys add {spec.id}",
            )
    timeout = timeout_from_config(cfg) if cfg is not None else None
    proxy = cfg.proxy if cfg is not None else None
    if spec.kind == plugins.PLUGIN_KIND:
        return _make_plugin_provider(spec, api_key, transport, timeout, proxy)
    cls = AnthropicProvider if spec.kind == "anthropic" else OpenAICompatProvider
    return cls(spec, api_key, transport=transport, timeout=timeout, proxy=proxy)


def _make_plugin_provider(
    spec: ProviderSpec,
    api_key: str | None,
    transport: httpx.BaseTransport | None,
    timeout: httpx.Timeout | None,
    proxy: str | None,
) -> Provider:
    cls = plugins.loaded_class(spec.id)
    if cls is None:
        raise ProviderError(
            f"The plugin for {spec.name} is not loaded.",
            hint="See which plugins are loaded with: kunji doctor",
        )
    try:
        provider = cls(spec, api_key, transport=transport, timeout=timeout, proxy=proxy)
    except ProviderError:
        raise
    except Exception as exc:  # noqa: BLE001 - plugin code
        raise _crashed(spec, exc, api_key) from exc
    # Whatever a plugin raises besides ProviderError becomes a ProviderError, so retry,
    # fallback and the chat screen handle it like any other provider failure.
    guarded = (("list_models", _guard_call), ("stream", _guard_stream))
    for name, wrap in guarded:
        setattr(provider, name, wrap(spec, api_key, getattr(provider, name)))
    return provider


def _crashed(spec: ProviderSpec, exc: Exception, api_key: str | None) -> ProviderError:
    # Redact before truncating, so a key cut by the limit cannot leave a partial copy behind.
    detail = redact(" ".join(str(exc).split()), api_key)[:300] or type(exc).__name__
    return ProviderError(
        f"{spec.name} plugin crashed: {detail}",
        hint="Update or remove the plugin, or stop loading it: kunji config unset plugins.allow",
    )


def _guard_call(spec: ProviderSpec, api_key: str | None, fn: Callable[..., Any]) -> Any:
    def run(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except ProviderError:
            raise
        except Exception as exc:  # noqa: BLE001 - plugin code
            raise _crashed(spec, exc, api_key) from exc

    return run


def _guard_stream(spec: ProviderSpec, api_key: str | None, fn: Callable[..., Any]) -> Any:
    def run(*args: Any, **kwargs: Any) -> Iterator[Any]:
        try:
            yield from fn(*args, **kwargs)
        except ProviderError:
            raise
        except Exception as exc:  # noqa: BLE001 - plugin code
            raise _crashed(spec, exc, api_key) from exc

    return run
