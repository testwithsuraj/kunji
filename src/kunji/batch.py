"""Run one prompt over files or CSV rows, concurrently and resumably."""

from __future__ import annotations

import csv
import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rich.console import Console, ConsoleOptions, RenderResult

from kunji import keystore, prompts, usage
from kunji.catalog import Catalog, fmt_money
from kunji.config import Config, atomic_write
from kunji.engine import RunCap, TurnResult, fallback_chain, stream_turn
from kunji.i18n import t
from kunji.providers import Message, ProviderError, ProviderSpec
from kunji.providers.base import estimate_tokens
from kunji.providers.registry import key_for
from kunji.ui import Column, ResponsiveTable, fmt_elapsed


@dataclass(frozen=True)
class BatchItem:
    """One independent request and the information needed to write its result."""

    key: str
    label: str
    prompt: str
    output: Path | None = None
    row: dict[str, str] | None = None
    index: int = 0


@dataclass
class ItemResult:
    item: BatchItem
    result: TurnResult | None = None
    error: str = ""
    skipped: bool = False

    @property
    def ok(self) -> bool:
        return self.result is not None or self.skipped


@dataclass
class BatchStats:
    total: int
    started: float = field(default_factory=time.monotonic)
    done: int = 0
    failed: int = 0
    skipped: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    unknown_cost: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def finished(self) -> int:
        return self.done + self.failed + self.skipped

    def add(self, result: ItemResult) -> None:
        with self._lock:
            if result.skipped:
                self.skipped += 1
            elif result.result is None:
                self.failed += 1
            else:
                self.done += 1
                self.input_tokens += result.result.usage.input_tokens
                self.output_tokens += result.result.usage.output_tokens
                if result.result.cost_usd is None:
                    self.unknown_cost += 1
                else:
                    self.cost_usd += result.result.cost_usd

    def snapshot(self) -> tuple[int, int, int, int, int, int, float, int, float]:
        with self._lock:
            return (
                self.total,
                self.done,
                self.failed,
                self.skipped,
                self.input_tokens,
                self.output_tokens,
                self.cost_usd,
                self.unknown_cost,
                time.monotonic() - self.started,
            )


class BatchProgress:
    """Responsive one-row summary suitable for a Rich Live view."""

    def __init__(self, cfg: Config, stats: BatchStats):
        self.cfg = cfg
        self.stats = stats

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        total, done, failed, skipped, in_tok, out_tok, cost, unknown, elapsed = (
            self.stats.snapshot()
        )
        finished = done + failed + skipped
        remaining = total - finished
        eta = "—"
        if finished and remaining:
            eta = fmt_elapsed(elapsed / finished * remaining)
        money = fmt_money(self.cfg, cost)
        if unknown:
            money += "+?"
        table = ResponsiveTable(
            [
                Column(t("batch.col.done"), min_width=6),
                Column(t("batch.col.failed"), min_width=6, priority=2),
                Column(t("batch.col.remaining"), min_width=9),
                Column(t("batch.col.tokens"), min_width=8, priority=1),
                Column(t("batch.col.cost"), min_width=6, priority=1),
                Column(t("batch.col.eta"), min_width=5, priority=3),
            ],
            [
                [
                    str(done + skipped),
                    str(failed),
                    str(remaining),
                    f"{in_tok + out_tok:,}",
                    money,
                    eta,
                ]
            ],
            title=t("batch.progress.title"),
            compact=True,
        )
        yield table


def _key(kind: str, value: str) -> str:
    return hashlib.sha256(f"{kind}\0{value}".encode()).hexdigest()[:24]


def _render(template: str, value: str, fields: dict[str, str] | None = None) -> str:
    """Fill batch placeholders by plain replacement so braces in input stay untouched."""
    text = template.replace("{text}", value).replace("{input}", value)
    for name, field_value in (fields or {}).items():
        text = text.replace("{" + name + "}", field_value)
    if "{text}" not in template and "{input}" not in template and value:
        text = f"{text}\n\n{value}"
    return text.strip()


def resolve_template(value: str) -> tuple[str, str]:
    """Return (display name, template) for literal text or an @saved-prompt reference."""
    name = prompts.preset_ref(value)
    if name is None:
        return value, value
    found = prompts.get(name)
    if found.needs_git:
        raise prompts.PromptError(
            t("batch.prompt.git", name=name), hint=t("batch.prompt.git_hint")
        )
    return f"@{found.name}", found.template


def file_items(paths: list[Path], template: str, out_dir: Path) -> list[BatchItem]:
    """Load text files and map each one to a collision-safe output path."""
    items: list[BatchItem] = []
    names: dict[str, int] = {}
    for index, path in enumerate(paths):
        resolved = path.expanduser()
        if not resolved.is_file():
            raise ValueError(t("batch.file.missing", path=str(path)))
        try:
            value = resolved.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(t("batch.file.binary", path=str(path))) from exc
        base = resolved.name
        count = names.get(base, 0)
        names[base] = count + 1
        output_name = base if count == 0 else f"{resolved.stem}-{count + 1}{resolved.suffix}"
        fields = {"path": str(resolved), "name": resolved.name, "stem": resolved.stem}
        items.append(
            BatchItem(
                _key("file", str(resolved.resolve())),
                str(path),
                _render(template, value, fields),
                out_dir / output_name,
                index=index,
            )
        )
    return items


def csv_items(path: Path, column: str, template: str) -> tuple[list[BatchItem], list[str]]:
    """Load CSV rows. Every column can be used as a ``{column-name}`` placeholder."""
    try:
        with path.open(encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            fields = list(reader.fieldnames or [])
            if column not in fields:
                raise ValueError(t("batch.csv.column", column=column, fields=", ".join(fields)))
            rows = [dict(row) for row in reader]
    except OSError as exc:
        raise ValueError(t("batch.csv.read", path=str(path), error=str(exc))) from exc
    items = []
    for index, row in enumerate(rows):
        value = row.get(column, "")
        fingerprint = json.dumps(row, sort_keys=True, ensure_ascii=False)
        items.append(
            BatchItem(
                _key("csv", f"{index}\0{fingerprint}"),
                t("batch.csv.row", row=index + 2),
                _render(template, value, row),
                row=row,
                index=index,
            )
        )
    return items, fields


def load_state(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(path: Path, state: dict[str, dict[str, Any]]) -> None:
    atomic_write(
        path,
        (json.dumps(state, ensure_ascii=False, sort_keys=True) + "\n").encode(),
        create_dir=False,
    )


def state_path(output: Path) -> Path:
    return output.with_name(output.name + ".kunji-batch.json")


def estimate_cost(
    cfg: Config, spec: ProviderSpec, model: str, items: list[BatchItem]
) -> float | None:
    price = Catalog(cfg).price_for(spec.id, model, spec.openrouter_prefix)
    if price is None:
        return None
    maximum = int(cfg.get("chat.max_tokens", 4096) or 4096)
    return sum(price.cost(estimate_tokens(item.prompt), maximum) for item in items)


def _run_one(
    cfg: Config,
    item: BatchItem,
    chain: list[tuple[ProviderSpec, str]],
    cap: RunCap | None,
    retries: int,
) -> ItemResult:
    errors: list[str] = []
    for spec, model in chain:
        secret = key_for(spec)[0]
        status = usage.check_budget(cfg, spec.id)
        if status.state == "block":
            errors.append(t("batch.error.budget", provider=spec.id))
            continue
        for attempt in range(retries + 1):
            try:
                result = stream_turn(
                    cfg,
                    spec,
                    model,
                    [Message("user", item.prompt)],
                    on_wait=lambda _seconds: None,
                    cap=cap,
                )
                if result.capped:
                    return ItemResult(item, result=result)
                return ItemResult(item, result=result)
            except ProviderError as exc:
                errors.append(keystore.redact(exc.message, secret))
                if cap is not None and cap.hit:
                    return ItemResult(item, error=errors[-1])
                if attempt < retries:
                    continue
                break
            except Exception as exc:  # noqa: BLE001 - one item cannot stop the batch
                errors.append(keystore.redact(str(exc), secret) or type(exc).__name__)
                break
    return ItemResult(item, error=errors[-1] if errors else t("batch.error.no_model"))


def run_items(
    cfg: Config,
    items: list[BatchItem],
    spec: ProviderSpec,
    model: str,
    *,
    jobs: int = 4,
    retries: int = 1,
    cap: RunCap | None = None,
    completed: set[str] | None = None,
    on_result: Any = None,
    stats: BatchStats | None = None,
) -> tuple[list[ItemResult], BatchStats]:
    """Run pending items and call ``on_result`` after every durable result write."""
    completed = completed or set()
    chain = fallback_chain(cfg, spec, model)
    stats = stats or BatchStats(len(items))
    results: list[ItemResult] = []
    pending: list[BatchItem] = []
    for item in items:
        if item.key in completed or (item.output is not None and item.output.exists()):
            result = ItemResult(item, skipped=True)
            stats.add(result)
            results.append(result)
        else:
            pending.append(item)
    if not pending:
        return results, stats
    with ThreadPoolExecutor(max_workers=max(1, jobs), thread_name_prefix="kunji-batch") as pool:
        futures = {pool.submit(_run_one, cfg, item, chain, cap, retries): item for item in pending}
        for future in as_completed(futures):
            result = future.result()
            stats.add(result)
            results.append(result)
            if on_result is not None:
                on_result(result)
            if cap is not None and cap.hit:
                for waiting in futures:
                    waiting.cancel()
    return sorted(results, key=lambda result: result.item.index), stats


def write_csv(
    output: Path,
    fields: list[str],
    items: list[BatchItem],
    state: dict[str, dict[str, Any]],
) -> None:
    result_field = "result" if "result" not in fields else "kunji_result"
    error_field = "error" if "error" not in fields else "kunji_error"
    model_field = "model" if "model" not in fields else "kunji_model"
    all_fields = [*fields, result_field, error_field, model_field]
    lines: list[str] = []
    from io import StringIO

    buffer = StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=all_fields, extrasaction="ignore")
    writer.writeheader()
    for item in items:
        saved = state.get(item.key)
        if saved is None:
            continue
        row = dict(item.row or {})
        row[result_field] = saved.get("result", "")
        row[error_field] = saved.get("error", "")
        row[model_field] = saved.get("model", "")
        writer.writerow(row)
    lines.append(buffer.getvalue())
    atomic_write(output, "".join(lines).encode("utf-8"), create_dir=False)


def result_state(result: ItemResult) -> dict[str, Any]:
    turn = result.result
    return {
        "ok": turn is not None,
        "result": turn.text if turn else "",
        "error": result.error,
        "model": turn.ref if turn else "",
        "input_tokens": turn.usage.input_tokens if turn else 0,
        "output_tokens": turn.usage.output_tokens if turn else 0,
        "cost_usd": turn.cost_usd if turn else None,
    }


def summary_rows(cfg: Config, stats: BatchStats) -> list[tuple[str, str]]:
    total, done, failed, skipped, in_tok, out_tok, cost, unknown, elapsed = stats.snapshot()
    money = fmt_money(cfg, cost) + ("+?" if unknown else "")
    return [
        (t("batch.summary.completed"), f"{done + skipped}/{total}"),
        (t("batch.summary.failed"), str(failed)),
        (t("batch.summary.tokens"), f"{in_tok + out_tok:,}"),
        (t("batch.summary.cost"), money),
        (t("batch.summary.time"), fmt_elapsed(elapsed)),
    ]
