"""Send one prompt to several models at once and compare speed, cost and answers."""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from rich.console import Console, ConsoleOptions, Group, RenderableType, RenderResult
from rich.live import Live
from rich.markdown import Markdown
from rich.padding import Padding
from rich.spinner import Spinner
from rich.table import Table
from rich.text import Text

from kunji import keystore
from kunji.catalog import Catalog, fmt_money, refresh_in_background
from kunji.config import Config
from kunji.engine import TurnResult, stream_turn
from kunji.i18n import t
from kunji.providers import Message, ProviderError, resolve_ref
from kunji.providers.registry import all_specs, expand_alias, key_for
from kunji.ui import (
    Column,
    Frame,
    ResponsiveTable,
    answer,
    fmt_elapsed,
    get_console,
    hint,
    is_plain,
)


@dataclass
class Lane:
    ref: str
    started: float = field(default_factory=time.monotonic)
    chars: int = 0
    result: TurnResult | None = None
    error: str | None = None
    error_hint: str = ""

    @property
    def done(self) -> bool:
        return self.result is not None or self.error is not None


BAR_CELLS = 10
NARROW_BAR_CELLS = 8
WIDE_FROM = 64  # below this many columns each lane takes two lines
STATUS_MIN = 24
CHARS_PER_TOKEN = 4  # rough, only used for the count shown while streaming
REASON_MAX = 60


def _short_reason(text: str) -> str:
    """One short line from an already redacted error message."""
    line = " ".join(text.split())
    return line if len(line) <= REASON_MAX else line[: REASON_MAX - 1] + "…"


def _elapsed(lane: Lane) -> float:
    return lane.result.elapsed if lane.result else math.inf


def _bar(filled: int, cells: int) -> Text:
    filled = max(0, min(cells, filled))
    return Text.assemble(("▰" * filled, "k.accent"), ("▱" * (cells - filled), "k.border"))


class LanesView:
    """One live row per model: waiting (spinner), streaming (growing bar), done or failed.

    The bar of a streaming lane is relative to the longest answer so far. It never fills
    completely until the lane is done. `clock` is injectable so tests can fix the time."""

    def __init__(self, lanes: list[Lane], clock: Callable[[], float] = time.monotonic):
        self.lanes = lanes
        self.clock = clock
        self.spinner = Spinner("dots", style="k.accent")

    def _fastest(self) -> Lane | None:
        if len(self.lanes) < 2:
            return None
        finished = [lane for lane in self.lanes if lane.result]
        return min(finished, key=_elapsed, default=None)

    def _mark(self, lane: Lane) -> RenderableType:
        if lane.result:
            return Text("✓", style="k.ok")
        if lane.error:
            return Text("✗", style="k.err")
        return self.spinner.render(self.clock())

    def _fill(self, lane: Lane, cells: int, longest: int) -> int:
        if lane.result:
            return cells
        if lane.chars <= 0 or longest <= 0:
            return 0
        return max(1, min(cells - 1, round(lane.chars / longest * cells)))

    def _status(self, lane: Lane, fastest: Lane | None) -> Text:
        if lane.result:
            text = Text(f"done {fmt_elapsed(lane.result.elapsed)}")
            if lane is fastest:
                text.append("  ⚡ fastest", style="bold k.ok")
            return text
        if lane.error:
            return Text(f"failed: {_short_reason(lane.error)}", style="k.err")
        if lane.chars > 0:
            tokens = max(1, lane.chars // CHARS_PER_TOKEN)
            return Text(f"streaming…  {tokens:,} tok", style="k.dim")
        return Text(f"waiting {fmt_elapsed(self.clock() - lane.started)}", style="k.dim")

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        width = options.max_width
        longest = max((lane.chars for lane in self.lanes), default=0)
        fastest = self._fastest()
        wide = width >= WIDE_FROM
        cells = BAR_CELLS if wide else NARROW_BAR_CELLS
        grid = Table.grid(padding=(0, 1))
        grid.add_column(width=1, no_wrap=True)
        if wide:
            ref_width = min(
                max(len(lane.ref) for lane in self.lanes), width - BAR_CELLS - 3 - 1 - STATUS_MIN
            )
            grid.add_column(width=ref_width, no_wrap=True, overflow="ellipsis")
            grid.add_column(width=BAR_CELLS, no_wrap=True)
            status_width = width - 1 - ref_width - BAR_CELLS - 3
        else:
            status_width = width - 2
        # Fixed widths: a long reason is cut with "…" instead of squeezing the other columns.
        grid.add_column(width=status_width, no_wrap=True, overflow="ellipsis")
        for lane in self.lanes:
            bar = _bar(self._fill(lane, cells, longest), cells)
            status = self._status(lane, fastest)
            if wide:
                grid.add_row(self._mark(lane), Text(lane.ref), bar, status)
            else:
                grid.add_row(self._mark(lane), Text(lane.ref))
                grid.add_row("", Text.assemble(bar, " ", status))
        yield grid


WIDE_MIN = 140  # terminal columns needed to put answers side by side
MAX_ACROSS = 3  # answers per row in the wide layout


def meta_line(cfg: Config, r: TurnResult) -> Text:
    approx = "~" if r.usage.estimated else ""
    return Text(
        f"{fmt_elapsed(r.elapsed)} · {approx}{r.usage.input_tokens:,} in · "
        f"{approx}{r.usage.output_tokens:,} out · {fmt_money(cfg, r.cost_usd)}",
        style="k.dim",
    )


def answer_rows(count: int) -> list[int]:
    """How many answers go in each row: up to 3, split evenly (4 becomes 2 + 2)."""
    rows = -(-count // MAX_ACROSS)
    base, extra = divmod(count, rows)
    return [base + (1 if i < extra else 0) for i in range(rows)]


class AnswerColumns:
    """Answers side by side on wide terminals, stacked frames otherwise.

    The wide layout follows the terminal width, not ``display.max_width`` (whose default of
    100 would otherwise make it unreachable). The stacked layout keeps honouring the cap.
    """

    def __init__(self, cfg: Config, results: list[TurnResult]):
        self.cfg = cfg
        self.results = results

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        if is_plain() or options.max_width < WIDE_MIN or len(self.results) < 2:
            for r in self.results:
                yield Frame(answer(r.text), title=r.ref)
                yield Padding(meta_line(self.cfg, r), (0, 0, 1, 2))
            return
        start = 0
        for n in answer_rows(len(self.results)):
            row = self.results[start : start + n]
            start += n
            yield self._row(console, options, row)

    def _row(
        self, console: Console, options: ConsoleOptions, row: list[TurnResult]
    ) -> RenderableType:
        gap = 1
        width = (options.max_width - gap * (len(row) - 1)) // len(row)

        def frame(r: TurnResult, height: int | None = None) -> Frame:
            body = Group(Markdown(r.text, code_theme="monokai"), Text(""), meta_line(self.cfg, r))
            return Frame(body, title=r.ref, width=width, height=height, padding=(0, 1))

        tallest = max(len(console.render_lines(frame(r), options, pad=False)) for r in row)
        grid = Table.grid(padding=(0, gap, 1, 0))
        for _ in row:
            grid.add_column(width=width)
        grid.add_row(*[frame(r, tallest) for r in row])
        return grid


def default_refs(cfg: Config, limit: int = 3) -> list[str]:
    refs = []
    default = str(cfg.get("default_model") or "").strip()
    if default:
        try:
            default = expand_alias(cfg, default)
        except ProviderError:
            pass  # keep the raw text so the lane reports the broken alias
        refs.append(default)
    for pid, spec in all_specs(cfg).items():
        model = cfg.provider_entry(pid).get("default_model")
        if not model or (spec.needs_key and not key_for(spec)[0]):
            continue
        refs.append(f"{pid}:{model}")
    return list(dict.fromkeys(refs))[:limit]


def _lane_sentence(lane: Lane) -> str:
    if lane.result:
        return t("plain.lane.done", ref=lane.ref, elapsed=fmt_elapsed(lane.result.elapsed))
    return t("plain.lane.failed", ref=lane.ref, reason=_short_reason(lane.error or ""))


def collect_lanes(cfg: Config, prompt: str, refs: list[str], *, live: bool = True) -> list[Lane]:
    """Send the prompt to every model at once and wait for all of them.

    With `live=False` nothing is printed. Both the table output and --json use this."""
    refresh_in_background(cfg)
    catalog = Catalog(cfg)
    lanes = [Lane(ref) for ref in refs]
    messages = [Message("user", prompt)]

    def work(lane: Lane) -> None:
        secret: str | None = None
        try:
            spec, model = resolve_ref(cfg, lane.ref)
            secret = key_for(spec)[0]
            lane.result = stream_turn(
                cfg,
                spec,
                model,
                messages,
                catalog=catalog,
                on_text=lambda t: setattr(lane, "chars", lane.chars + len(t)),
            )
        except ProviderError as exc:
            lane.error = keystore.redact(exc.message, secret)
            lane.error_hint = exc.hint
        except Exception as exc:  # noqa: BLE001 - one lane failing must not break the others
            lane.error = keystore.redact(str(exc), secret) or type(exc).__name__

    threads = [threading.Thread(target=work, args=(lane,), daemon=True) for lane in lanes]
    if live and is_plain():
        console = get_console()
        console.print(Text(t("plain.compare.start", count=len(lanes))))
        for th in threads:
            th.start()
        announced: set[int] = set()
        while len(announced) < len(lanes):
            for n, lane in enumerate(lanes):
                if lane.done and n not in announced:
                    announced.add(n)
                    console.print(Text(_lane_sentence(lane)))
            time.sleep(0.05)
    elif live:
        with Live(LanesView(lanes), console=get_console(), refresh_per_second=12, transient=False):
            for th in threads:
                th.start()
            while not all(lane.done for lane in lanes):
                time.sleep(0.05)
    else:
        for th in threads:
            th.start()
        for th in threads:
            th.join()
    return lanes


def _json_number(value: float | None) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return round(value, 8)


def compare_json(prompt: str, lanes: list[Lane]) -> dict:
    """The --json payload: one entry per model, in the order they were asked for.

    `model` is the `provider:model` that answered (a bare provider name resolves to its
    saved default model); `requested` is what was asked for. If the model could not be
    resolved or failed, `model` repeats `requested`.

    Costs are numeric USD (`null` when the price is unknown). A model that failed has
    `"ok": false`, an `error` (keys already removed), and `null` for the rest."""
    models = []
    for lane in lanes:
        r = lane.result
        models.append(
            {
                "model": lane.ref if r is None else r.ref,
                "requested": lane.ref,
                "ok": r is not None,
                "answer": None if r is None else r.text,
                "error": lane.error,
                "elapsed_seconds": None if r is None else round(r.elapsed, 3),
                "input_tokens": None if r is None else r.usage.input_tokens,
                "output_tokens": None if r is None else r.usage.output_tokens,
                "tokens_estimated": None if r is None else r.usage.estimated,
                "cost_usd": None if r is None else _json_number(r.cost_usd),
                "interrupted": None if r is None else r.interrupted,
            }
        )
    return {"prompt": prompt, "models": models}


def run_compare(cfg: Config, prompt: str, refs: list[str]) -> list[Lane]:
    console = get_console()
    lanes = collect_lanes(cfg, prompt, refs)
    console.print()

    for lane in lanes:
        if lane.error_hint:
            hint(f"  {lane.ref}: {lane.error_hint}")
    if any(lane.error_hint for lane in lanes):
        console.print()

    answered = [lane.result for lane in lanes if lane.result and lane.result.text]
    if answered:
        console.print(AnswerColumns(cfg, answered))

    ok = [lane.result for lane in lanes if lane.result]
    if len(ok) >= 2:
        fastest = min(ok, key=lambda r: r.elapsed)
        priced = [r for r in ok if r.cost_usd is not None]
        rows = []
        for r in sorted(ok, key=lambda r: r.elapsed):
            badges = []
            if r is fastest:
                badges.append("fastest")
            if priced and r is min(priced, key=lambda x: x.cost_usd or 0):
                badges.append("cheapest")
            rows.append(
                [
                    r.ref,
                    fmt_elapsed(r.elapsed),
                    f"{r.usage.output_tokens:,}",
                    fmt_money(cfg, r.cost_usd),
                    Text(" ".join(badges), style="k.ok"),
                ]
            )
        console.print(
            ResponsiveTable(
                [
                    Column("Model", min_width=12, ratio=1),
                    Column("Time", min_width=5, justify="right"),
                    Column("Tokens", priority=2, min_width=6, justify="right"),
                    Column("Cost", priority=1, min_width=6, justify="right"),
                    Column("", priority=3, min_width=8),
                ],
                rows,
                title="Compare",
                compact=True,
            )
        )
    elif not ok:
        hint("  No model answered. Check keys with: kunji keys test")
    return lanes
