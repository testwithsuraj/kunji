"""One request/answer turn: stream, measure, price and record usage."""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from kunji import usage as ledger
from kunji.catalog import Catalog, fmt_money, to_display
from kunji.config import Config
from kunji.i18n import t
from kunji.providers import Message, ProviderError, ProviderSpec, Usage, make_provider
from kunji.providers.base import estimate_tokens
from kunji.providers.registry import expand_alias, get_spec, key_for, parse_ref

CAP_EXIT_CODE = 3


@dataclass
class TurnResult:
    spec: ProviderSpec
    model: str
    text: str
    usage: Usage
    cost_usd: float | None
    elapsed: float
    interrupted: bool = False
    capped: bool = False  # stopped early because the --max-cost cap was reached

    @property
    def ref(self) -> str:
        return f"{self.spec.id}:{self.model}"


class RunCap:
    """A per-run spending cap (`--max-cost`), shared by every turn of one command.

    The limit is given in the display currency and kept in USD, like prices and the ledger.
    Safe to share between the threads of `kunji compare`."""

    def __init__(self, cfg: Config, limit: float):
        self.cfg = cfg
        self.limit_display = limit
        rate = to_display(cfg, 1.0)
        self.limit_usd = limit / rate
        self.spent_usd = 0.0
        self.hit = False
        self.overrun = False  # the final cost went over the limit of a turn that was not stopped
        self._live: dict[int, float] = {}
        self._streamed: set[int] = set()
        self._lock = threading.Lock()

    def _total(self) -> float:
        return self.spent_usd + sum(self._live.values())

    def admit(self, key: int, input_cost: float) -> None:
        """Refuse a turn whose input alone would take the run past the cap."""
        with self._lock:
            total = self._total()
            if total + input_cost > self.limit_usd:
                self.hit = True
                raise CostCapError(
                    t(
                        "cap.refused",
                        limit=self.money(self.limit_usd),
                        spent=self.money(total),
                        estimate=self.money(input_cost),
                    ),
                    hint=t("cap.refused_hint"),
                )
            self._live[key] = input_cost

    def update(self, key: int, running: float) -> bool:
        """Record a turn's running cost. True once the run is over the cap."""
        with self._lock:
            self._live[key] = running
            self._streamed.add(key)
            over = self._total() > self.limit_usd
            if over:
                self.hit = True
            return over

    def finish(self, key: int, cost: float | None) -> None:
        with self._lock:
            live = self._live.pop(key, 0.0)
            self.spent_usd += live if cost is None else cost
            self._streamed.discard(key)
            if self.spent_usd > self.limit_usd and not self.hit:
                self.hit = True
                self.overrun = True

    def abort(self, key: int) -> None:
        """End a turn that failed. Nothing was billed if it failed before any text arrived,
        so its reserved input estimate is released instead of counted as spent."""
        with self._lock:
            streamed = key in self._streamed
            if not streamed:
                self._live.pop(key, None)
        if streamed:
            self.finish(key, None)

    def money(self, usd: float) -> str:
        return fmt_money(self.cfg, usd)

    def stopped_message(self) -> str:
        if self.overrun:
            return t(
                "cap.exceeded", limit=self.money(self.limit_usd), spent=self.money(self.spent_usd)
            )
        return t("cap.stopped", limit=self.money(self.limit_usd), spent=self.money(self.spent_usd))


class CostCapError(ProviderError):
    """A turn was not sent because it would go past `--max-cost`."""


def _unpriced(spec: ProviderSpec, model: str) -> ProviderError:
    return ProviderError(t("cap.unpriced", model=f"{spec.id}:{model}"), hint=t("cap.unpriced_hint"))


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
    cap: RunCap | None = None,
) -> TurnResult:
    """Run one turn. With `on_wait`, a 429 that carries a short Retry-After is waited out
    (calling `on_wait(seconds_left)` every second) and the same request is retried once."""
    catalog = catalog or Catalog(cfg)
    sends_images = any(m.sent_images() for m in messages)
    if sends_images and catalog.supports_images(spec.id, model, spec.openrouter_prefix) is False:
        raise _no_vision(spec, model)
    max_tokens = int(cfg.get("chat.max_tokens", 4096) or 4096)
    price = None
    cap_key = threading.get_ident()
    if cap is not None:
        price = catalog.price_for(spec.id, model, spec.openrouter_prefix)
        if price is None:
            raise _unpriced(spec, model)
        guess_in = estimate_tokens(system) + sum(m.estimated_tokens() for m in messages)
        in_cost = price.cost(guess_in, 0)
        cap.admit(cap_key, in_cost)
    try:
        return _run_turn(
            cfg,
            spec,
            model,
            messages,
            system,
            on_text,
            catalog,
            transport,
            record,
            on_wait,
            cap,
            cap_key,
            price,
            max_tokens,
            sends_images,
        )
    except BaseException:
        if cap is not None:
            cap.abort(cap_key)
        raise


def _run_turn(
    cfg,
    spec,
    model,
    messages,
    system,
    on_text,
    catalog,
    transport,
    record,
    on_wait,
    cap,
    cap_key,
    price,
    max_tokens,
    sends_images,
) -> TurnResult:
    started = time.monotonic()
    parts: list[str] = []
    usage: Usage | None = None
    interrupted = False
    capped = False
    chars = 0
    guess_in = estimate_tokens(system) + sum(m.estimated_tokens() for m in messages)
    max_wait = _max_retry_wait(cfg) if on_wait else 0.0
    retried = False
    with make_provider(spec, transport=transport, cfg=cfg) as provider:
        while True:
            try:
                for event in provider.stream(model, messages, system=system, max_tokens=max_tokens):
                    if event.text:
                        parts.append(event.text)
                        if on_text:
                            on_text(event.text)
                        if cap is not None and price is not None:
                            chars += len(event.text)
                            running = price.cost(guess_in, max(1, chars // 4))
                            if cap.update(cap_key, running):
                                capped = True
                                break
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
    if capped or usage is None or usage.total == 0:
        guess = estimate_tokens(system) + sum(m.estimated_tokens() for m in messages)
        usage = Usage(guess, estimate_tokens(text), estimated=True)
    cost = catalog.cost(
        spec.id,
        model,
        spec.openrouter_prefix,
        usage.input_tokens,
        usage.output_tokens,
        usage.cached_tokens,
        usage.cache_write_tokens,
    )
    if cap is not None:
        cap.finish(cap_key, cost)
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
        spec, model, text, usage, cost, time.monotonic() - started, interrupted, capped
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
