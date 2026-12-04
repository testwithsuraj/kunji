"""One request/answer turn: stream, measure, price and record usage."""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from kunji import usage as ledger
from kunji.catalog import Catalog
from kunji.config import Config
from kunji.providers import Message, ProviderError, ProviderSpec, Usage, make_provider
from kunji.providers.base import estimate_tokens
from kunji.providers.registry import expand_alias, get_spec, key_for, parse_ref


@dataclass
class TurnResult:
    spec: ProviderSpec
    model: str
    text: str
    usage: Usage
    cost_usd: float | None
    elapsed: float
    interrupted: bool = False
    thinking: str = ""
    thinking_seconds: float = 0.0

    @property
    def ref(self) -> str:
        return f"{self.spec.id}:{self.model}"


def stream_turn(
    cfg: Config,
    spec: ProviderSpec,
    model: str,
    messages: list[Message],
    system: str = "",
    on_text: Callable[[str], None] | None = None,
    catalog: Catalog | None = None,
    transport: httpx.BaseTransport | None = None,
    record: bool = True,
    on_wait: Callable[[int], None] | None = None,
    on_thinking: Callable[[str], None] | None = None,
    reasoning: str | None = None,
) -> TurnResult:
    """Run one turn. With `on_wait`, a 429 that carries a short Retry-After is waited out
    (calling `on_wait(seconds_left)` every second) and the same request is retried once."""
    catalog = catalog or Catalog(cfg)
    sends_images = any(m.sent_images() for m in messages)
    if sends_images and catalog.supports_images(spec.id, model, spec.openrouter_prefix) is False:
        raise _no_vision(spec, model)
    max_tokens = int(cfg.get("chat.max_tokens", 4096) or 4096)
    started = time.monotonic()
    parts: list[str] = []
    thoughts: list[str] = []
    think_start: float | None = None
    think_end: float | None = None
    level = reasoning if reasoning is not None else cfg.get("chat.reasoning", "off")
    level = level if level in ("low", "medium", "high") else "off"
    usage: Usage | None = None
    interrupted = False
    max_wait = _max_retry_wait(cfg) if on_wait else 0.0
    retried = False
    with make_provider(spec, transport=transport, cfg=cfg) as provider:
        while True:
            try:
                for event in provider.stream(
                    model, messages, system=system, max_tokens=max_tokens, reasoning=level
                ):
                    if event.thinking:
                        if think_start is None:
                            think_start = time.monotonic()
                        thoughts.append(event.thinking)
                        if on_thinking:
                            on_thinking(event.thinking)
                    if event.text:
                        if think_start is not None and think_end is None:
                            think_end = time.monotonic()
                        parts.append(event.text)
                        if on_text:
                            on_text(event.text)
                    if event.usage:
                        usage = event.usage
            except ProviderError as exc:
                if sends_images and exc.status in (400, 413, 415, 422) and not parts:
                    raise _image_refused(spec, model, exc) from exc
                wait = exc.retry_after
                if (
                    on_wait is None
                    or retried
                    or parts
                    or exc.status != 429
                    or wait is None
                    or max_wait <= 0
                    or not 0 <= wait <= max_wait
                ):
                    raise
                retried = True
                if _countdown(wait, on_wait):
                    continue
                raise
            except KeyboardInterrupt:
                interrupted = True
            break
    text = "".join(parts)
    thinking = "".join(thoughts)
    thinking_seconds = 0.0
    if think_start is not None:
        thinking_seconds = (think_end or time.monotonic()) - think_start
    if usage is None or usage.total == 0:
        guess = estimate_tokens(system) + sum(m.estimated_tokens() for m in messages)
        thought_tokens = estimate_tokens(thinking)
        usage = Usage(
            guess,
            estimate_tokens(text) + thought_tokens,
            estimated=True,
            reasoning_tokens=thought_tokens,
        )
    cost = catalog.cost(
        spec.id,
        model,
        spec.openrouter_prefix,
        usage.input_tokens,
        usage.output_tokens,
        usage.cached_tokens,
        usage.cache_write_tokens,
    )
    if record and (text or usage.input_tokens):
        ledger.record(
            spec.id,
            model,
            usage.input_tokens,
            usage.output_tokens,
            cost,
            usage.estimated,
            cached_tokens=usage.cached_tokens,
            cache_write_tokens=usage.cache_write_tokens,
            reasoning_tokens=usage.reasoning_tokens,
        )
    return TurnResult(
        spec,
        model,
        text,
        usage,
        cost,
        time.monotonic() - started,
        interrupted,
        thinking,
        thinking_seconds,
    )


def _no_vision(spec: ProviderSpec, model: str) -> ProviderError:
    return ProviderError(
        f"{spec.id}:{model} cannot read images.",
        hint="Switch to a model with vision (/model provider:model), or remove the image "
        "(/file clear).",
    )


def _image_refused(spec: ProviderSpec, model: str, exc: ProviderError) -> ProviderError:
    """The provider answered 4xx to a request with images. That is usually 'no vision' (or an
    image the provider dislikes), so say so and keep the provider's own words."""
    return ProviderError(
        f"{spec.id}:{model} did not accept this image. It may not support vision. "
        f"Provider said: {exc.message}",
        status=exc.status,
        hint="Try a model with vision (/model provider:model), or send without the image.",
    )


def _max_retry_wait(cfg: Config) -> float:
    try:
        return max(0.0, float(cfg.get("network.max_retry_wait", 10)))
    except (TypeError, ValueError):
        return 10.0


def _countdown(seconds: float, on_wait: Callable[[int], None]) -> bool:
    """Sleep `seconds`, reporting whole seconds left. False if ctrl+c skipped the wait."""
    left = seconds
    try:
        while left > 0:
            on_wait(math.ceil(left))
            step = min(1.0, left)
            time.sleep(step)
            left -= step
        on_wait(0)
    except KeyboardInterrupt:
        return False
    return True


def fallback_chain(cfg: Config, spec: ProviderSpec, model: str) -> list[tuple[ProviderSpec, str]]:
    chain = [(spec, model)]
    seen = {f"{spec.id}:{model}"}
    for ref in cfg.get("fallback") or []:
        try:
            pid, m = parse_ref(expand_alias(cfg, str(ref)))
            fspec = get_spec(cfg, pid)
        except ProviderError:
            continue
        m = m or cfg.provider_entry(pid).get("default_model", "")
        if not m or f"{pid}:{m}" in seen:
            continue
        if fspec.needs_key and not key_for(fspec)[0]:
            continue
        seen.add(f"{pid}:{m}")
        chain.append((fspec, m))
    return chain
