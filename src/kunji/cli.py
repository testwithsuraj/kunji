"""kunji command-line interface."""

from __future__ import annotations

import contextlib
import copy
import csv
import io
import json
import math
import os
import platform
import re
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated

import typer
from rich.padding import Padding
from rich.syntax import Syntax
from rich.text import Text

from kunji import __version__, attachments, checkin, keystore, project
from kunji import usage as ledger
from kunji.catalog import Catalog, fmt_money, refresh, to_display
from kunji.config import (
    DEFAULTS,
    Config,
    ConfigError,
    atomic_write,
    coerce,
    config_path,
    data_dir,
    validate_setting,
)
from kunji.engine import CAP_EXIT_CODE, CostCapError
from kunji.errors import show_provider_error
from kunji.i18n import set_language, t
from kunji.keystore import KeyStoreError, mask
from kunji.network import proxy_status, redact_value
from kunji.providers import (
    ImagePart,
    Message,
    ProviderError,
    expand_alias,
    make_provider,
    plugins,
    resolve_ref,
)
from kunji.providers.plugins import FAILED, LOADED, NOT_ALLOWED, SKIPPED
from kunji.providers.registry import (
    ProviderSpec,
    all_specs,
    get_spec,
    key_for,
    plugin_infos,
    valid_provider_id,
)
from kunji.providers.vertex import credentials_source
from kunji.providers.vertex import describe_source as describe_vertex_source
from kunji.providers.vertex import env_configured as vertex_env_set
from kunji.ui import (
    Capped,
    Card,
    Column,
    Frame,
    ResponsiveTable,
    Steps,
    StreamView,
    Strip,
    answer,
    chip,
    error,
    get_console,
    hint,
    set_max_width,
    set_plain_flag,
    set_plain_setting,
    status_text,
    stream_live,
    success,
    warn,
)
from kunji.ui.components import _short
from kunji.ui.theme import apply_theme, get_err_console, palette

app = typer.Typer(
    name="kunji",
    help="Bring your own key. Every AI model in one clean terminal.",
    add_completion=True,
    no_args_is_help=False,
    rich_markup_mode="rich",
    pretty_exceptions_enable=False,  # never print local variables (could contain keys)
    context_settings={"help_option_names": ["-h", "--help"]},
)
keys_app = typer.Typer(help="Add, list, test and remove provider API keys.", no_args_is_help=True)
budget_app = typer.Typer(help="Daily spending limits.", no_args_is_help=True)
config_app = typer.Typer(help="View and change settings.", no_args_is_help=True)
providers_app = typer.Typer(
    help="Supported providers and custom servers.", invoke_without_command=True
)
app.add_typer(keys_app, name="keys")
app.add_typer(budget_app, name="budget")
app.add_typer(config_app, name="config")
app.add_typer(providers_app, name="providers")
prompts_app = typer.Typer(
    help="Saved prompts you run with kunji @name.", invoke_without_command=True
)
history_app = typer.Typer(
    help="Saved chats: list, search, show, export, delete.", invoke_without_command=True
)
app.add_typer(prompts_app, name="prompts")
app.add_typer(history_app, name="history")

console = get_console()


def load_config() -> Config:
    cfg = Config.load()
    set_max_width(cfg.max_width)
    apply_theme(str(cfg.get("display.theme", "dark")))
    set_language(cfg.get("display.language", "en"))
    set_plain_setting(cfg.get("display.plain", False))
    return cfg


def apply_saved_theme() -> None:
    """Apply display.theme without failing: a broken config falls back to the dark palette."""
    try:
        cfg = Config.load()
        theme, language = str(cfg.get("display.theme", "dark")), cfg.get("display.language", "en")
        set_plain_setting(cfg.get("display.plain", False))
    except Exception:  # noqa: BLE001
        theme, language = "dark", "en"
    apply_theme(theme)
    set_language(language)


def require_interactive(what: str, alternative: str) -> None:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        error(f"{what} needs an interactive terminal.", alternative)
        raise typer.Exit(2)


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()  # noqa: UP017


def ago(iso: str | None) -> str:
    if not iso:
        return "—"
    try:
        then = datetime.fromisoformat(iso)
    except ValueError:
        return "—"
    if then.tzinfo is None:
        # kunji always writes timezone-aware stamps; a naive one was edited by hand.
        return "—"
    seconds = (datetime.now(timezone.utc) - then).total_seconds()  # noqa: UP017
    for unit, size in (("week", 604800), ("day", 86400), ("h", 3600), ("min", 60)):
        if seconds >= size:
            n = int(seconds // size)
            return f"{n} {unit}{'s' if n > 1 and unit in ('week', 'day') else ''} ago"
    return "just now"


# Root ---------------------------------------------------------------------------


def system_summary() -> str:
    """Python and OS line for bug reports. Never includes user or host names."""
    system = platform.system()
    release = platform.release()
    if system == "Windows":
        try:
            edition = platform.win32_edition() or ""
        except Exception:  # noqa: BLE001
            edition = ""
        if "server" in f"{release} {edition}".lower():
            # Server builds (2022: 20348, 2025: 26100) are not Windows 11; keep what Python reports.
            os_name = f"Windows {release}"
            if release == "10":
                os_name = "Windows Server"
        else:
            try:
                # Windows 11 reports release "10"; the build number tells them apart.
                release = "11" if int(platform.version().split(".")[2]) >= 22000 else release
            except (IndexError, ValueError):
                pass
            os_name = f"Windows {release}"
    elif system == "Darwin":
        os_name = f"macOS {platform.mac_ver()[0] or release}"
    else:
        os_name = f"{system or 'Unknown'} {release}".strip()
    return f"Python {platform.python_version()} · {os_name} ({platform.machine()})"


def print_version(verbose: bool) -> None:
    console.print(f"kunji {__version__}")
    if verbose:
        console.print(system_summary(), highlight=False)


@app.callback(invoke_without_command=True)
def root(
    ctx: typer.Context,
    model: str = typer.Option(None, "--model", "-m", help="provider:model to chat with."),
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        is_eager=True,
        help="Show the version and exit.",
    ),
    verbose: bool = typer.Option(
        False, "--verbose", help="With --version, also show the Python version and OS."
    ),
    plain: bool = typer.Option(
        False,
        "--plain",
        help="Screen-reader friendly output: no boxes or live views, tables as label: value lines.",
    ),
) -> None:
    """Run [bold]kunji[/] with no command to open the interactive menu."""
    apply_saved_theme()  # every command, including ones that never call load_config()
    if plain:
        set_plain_flag()
    if version:  # handled here so --verbose works in either order
        print_version(verbose)
        raise typer.Exit()
    if ctx.invoked_subcommand is None:
        if model:
            chat(model=model, system=None, resume=None, last=False, no_history=False)
        elif sys.stdin.isatty() and sys.stdout.isatty():
            from kunji.home import run_home

            run_home()
        else:
            welcome(load_config())


def welcome(cfg: Config) -> None:
    console.print(
        Capped(
            Text.assemble(
                chip("kunji"), ("  bring your own key · every model, one terminal", "k.dim")
            )
        )
    )
    console.print()
    console.print(
        Card(
            [
                ("1", Text.assemble("Add a provider   ", ("kunji keys add", "k.accent"))),
                ("2", Text.assemble("Start chatting   ", ("kunji chat", "k.accent"))),
                (
                    "3",
                    Text.assemble("Compare models   ", ('kunji compare "your prompt"', "k.accent")),
                ),
            ],
            title="Get started",
            footer=Text(
                "Your keys stay in your OS keychain. You are billed directly by each provider.",
                style="k.dim",
            ),
        )
    )


# Annotated keeps a plain None default, so code that calls chat() or ask() directly (like the
# menu) doesn't have to pass --system-file.
SystemFileOption = Annotated[
    str | None,
    typer.Option("--system-file", help="Read the system prompt from a text file (not with -s)."),
]


NoProjectOption = Annotated[
    bool,
    typer.Option(
        "--no-project",
        help="Don't add KUNJI.md / AGENTS.md from this folder (overrides chat.project_file).",
    ),
]


def resolve_system(system: str | None, system_file: str | None) -> str | None:
    """The system prompt from -s (text or a saved `@name`), or --system-file; both is an error."""
    from kunji import prompts

    if system_file is None:
        if system is not None and prompts.preset_ref(system):
            try:
                return prompts.system_from_preset(system)[1]
            except prompts.PromptError as exc:
                error(str(exc), exc.hint)
                raise typer.Exit(2) from exc
        return system
    if system is not None:
        error("Use either --system or --system-file, not both.")
        raise typer.Exit(2)
    try:
        loaded = attachments.load(system_file)
        if loaded.image is not None:
            raise attachments.AttachmentError(f"{system_file} is an image; use a text file.")
        text = loaded.text.replace("\r\n", "\n").strip()
    except (attachments.AttachmentError, OSError) as exc:
        raise attachments.AttachmentError(f"--system-file: {exc}") from exc
    if not text:
        raise attachments.AttachmentError(f"--system-file: {system_file} is empty.")
    return text


MaxCostOption = Annotated[
    str | None,
    typer.Option(
        "--max-cost",
        help="Stop this run once it has cost this much (in your display currency). Exit code 3.",
    ),
]


def make_cap(cfg: Config, value: str | None):
    """The per-run cap for `--max-cost`, or None when the flag is not used."""
    if value is None:
        return None
    from kunji.engine import RunCap
    from kunji.i18n import t

    try:
        limit = float(value)
    except ValueError:
        limit = math.nan
    if not math.isfinite(limit) or limit <= 0:
        error(t("cap.invalid"))
        raise typer.Exit(2)
    return RunCap(cfg, limit)


def finish_capped(cap) -> None:
    """Exit 3 when the cap stopped or refused something in this run."""
    if cap is not None and cap.hit:
        raise typer.Exit(CAP_EXIT_CODE)


@app.command()
def chat(
    model: str = typer.Option(None, "--model", "-m", help="provider:model, e.g. openai:gpt-4o"),
    system: str = typer.Option(None, "--system", "-s", help="System prompt for this session."),
    resume: str = typer.Option(None, "--resume", "-r", help="Continue a saved chat by its id."),
    last: bool = typer.Option(False, "--continue", "-c", help="Continue your most recent chat."),
    no_history: bool = typer.Option(
        False, "--no-history", help="Don't save this chat (overrides chat.history)."
    ),
    system_file: SystemFileOption = None,
    max_cost: MaxCostOption = None,
    no_project: NoProjectOption = False,
) -> None:
    """Interactive chat with streaming answers, /commands and a live cost meter."""
    from kunji import history, prompts
    from kunji.chat import ChatSession

    source = prompts.preset_ref(system) if system_file is None else None
    system = resolve_system(system, system_file)
    cfg = load_config()
    cap = make_cap(cfg, max_cost)
    record = None
    if resume:
        record = history.find(resume)
    elif last:
        record = history.latest()
        if record is None:
            if locked := history.locked_count():
                warn(history.locked_note(locked), _KEY_HINT)
            hint("No saved chats yet — starting a new one.")
    if not model and not cfg.get("default_model") and record is None:
        welcome(cfg)
        raise typer.Exit()
    require_interactive("Chat", 'For scripts use: kunji ask "your question"')
    _auto_prune(cfg, keep=[record.id] if record else [])
    found = None
    if record is None:  # a resumed chat keeps the system prompt it was saved with
        system, found = project.apply(cfg, system, no_project)
    ChatSession(
        cfg,
        model,
        system,
        resume=record,
        no_history=no_history,
        cap=cap,
        system_source=source,
        project=found,
    ).run()
    finish_capped(cap)


def _auto_prune(cfg: Config, keep: list[str] | None = None) -> None:
    """Apply chat.keep_days at startup: quiet, never asks, never stops kunji from starting."""
    from kunji import history

    removed = history.auto_prune(cfg.keep_days, keep or [])
    if removed:
        hint(
            f"  Removed {removed} saved chat{'s' if removed != 1 else ''} older than "
            f"{cfg.keep_days} days (chat.keep_days)."
        )


def read_piped() -> str:
    if sys.stdin.isatty():
        return ""
    piped = sys.stdin.read()
    if len(piped) > 200_000:
        warn("Input is large; only the last 200k characters were sent.")
        piped = piped[-200_000:]
    return piped


def combine_parts(
    question: str,
    piped: str,
    files: list[str] | None,
    items: list[attachments.Attachment] | None = None,
) -> tuple[str, list[ImagePart]]:
    """The message text, plus the images among `files` (text files are added to the text).

    Pass `items` (already loaded from `files`) to avoid reading the files a second time.
    """
    content = question
    if piped.strip():
        content = f"{question}\n\n```\n{piped.rstrip()}\n```" if question else piped
    images: list[ImagePart] = []
    if files:
        items = items if items is not None else attachments.load_many(files)
        content = attachments.with_files(content, items)
        images = attachments.images_of(items)
    return content, images


def refuse_secrets(
    cfg: Config, question: str, piped: str, items: list[attachments.Attachment] | None
) -> None:
    """Exit with code 2 (nothing sent) if the question, piped text or files hold a likely secret.

    `items` are the attachments that will be sent, so the check sees what the request carries.
    """
    from kunji import secret_scan

    if not secret_scan.enabled(cfg):
        return
    known = secret_scan.known_keys(cfg)
    findings = secret_scan.scan(question, "message", known) + secret_scan.scan(
        piped, "stdin", known
    )
    findings += secret_scan.scan_message("", items or [], known)
    if not findings:
        return
    get_err_console().print(secret_scan.card(findings))
    error(t("secrets.refused"), t("secrets.refused_hint"))
    raise typer.Exit(2)


def combine(question: str, piped: str, files: list[str] | None) -> str:
    return combine_parts(question, piped, files)[0]


def one_shot(
    cfg: Config,
    content: str,
    model: str | None,
    system: str | None,
    raw: bool,
    images: list[ImagePart] | None = None,
    cap=None,
) -> None:
    from kunji.engine import stream_turn

    spec, model_id = resolve_ref(cfg, model)
    sys_prompt = system if system is not None else str(cfg.get("chat.system_prompt") or "")
    messages = [Message("user", content, images=list(images or []))]
    if raw or not sys.stdout.isatty():
        try:
            stream_turn(
                cfg,
                spec,
                model_id,
                messages,
                sys_prompt,
                on_text=lambda t: (sys.stdout.write(t), sys.stdout.flush()),
                cap=cap,
            )
        except CostCapError as exc:
            error(exc.message, exc.hint)
            raise typer.Exit(CAP_EXIT_CODE) from exc
        sys.stdout.write("\n")
        if cap is not None and cap.hit:
            warn(cap.stopped_message())
        finish_capped(cap)
        return
    from kunji.chat import meta_line

    view = StreamView(motion=cfg.motion)
    try:
        with stream_live(view, console):
            result = stream_turn(
                cfg,
                spec,
                model_id,
                messages,
                sys_prompt,
                on_text=lambda t: setattr(view, "text", view.text + t),
                cap=cap,
            )
    except CostCapError as exc:
        error(exc.message, exc.hint)
        raise typer.Exit(CAP_EXIT_CODE) from exc
    console.print(Capped(answer(result.text)))
    console.print(meta_line(result, cfg))
    if cap is not None and cap.hit:
        warn(cap.stopped_message())
    finish_capped(cap)


FILE_OPTION = typer.Option(
    None,
    "--file",
    "-f",
    help="Attach a text file or a PNG/JPEG/WebP/GIF image (repeat for more).",
)


@app.command()
def ask(
    prompt: list[str] = typer.Argument(None, help="Your question. Piped input is added below it."),
    model: str = typer.Option(None, "--model", "-m", help="provider:model"),
    system: str = typer.Option(None, "--system", "-s", help="System prompt."),
    file: list[str] = FILE_OPTION,
    raw: bool = typer.Option(False, "--raw", help="Plain text output (default when piped)."),
    system_file: SystemFileOption = None,
    max_cost: MaxCostOption = None,
    json_schema: str = typer.Option(
        None,
        "--json-schema",
        help="Answer with JSON that matches this JSON Schema file. Only the JSON is printed.",
    ),
    as_json: bool = typer.Option(
        False, "--json", help="Answer with any JSON object. Only the JSON is printed."
    ),
    allow_secrets: bool = typer.Option(
        False, "--allow-secrets", help="Send even if the input looks like it holds a secret."
    ),
    no_project: NoProjectOption = False,
) -> None:
    """One question, one answer. Works with pipes: [dim]npm test 2>&1 | kunji ask "fix this"[/]"""
    if json_schema and as_json:
        error(t("ask.json.both"))
        raise typer.Exit(2)
    system = resolve_system(system, system_file)
    cfg = load_config()
    cap = make_cap(cfg, max_cost)
    question = " ".join(prompt or []).strip()
    piped = read_piped()
    if not question and not piped.strip() and not file:
        error("Nothing to ask.", 'Usage: kunji ask "your question"')
        raise typer.Exit(2)
    items = attachments.load_many(file) if file else None
    content, images = combine_parts(question, piped, file, items)
    if not allow_secrets:
        refuse_secrets(cfg, question, piped, items)
    system, found = project.apply(cfg, system, no_project)
    if found and sys.stdout.isatty() and not raw:
        hint("  " + project.describe(found))
    if json_schema or as_json:
        _ask_json(cfg, content, model, system, images, json_schema)
        return
    one_shot(cfg, content, model, system, raw, images, cap)


@app.command()
def batch(
    prompt: str = typer.Argument(..., help="Prompt text or @saved-prompt."),
    files: list[Path] = typer.Argument(None, help="Text files to process."),
    csv_file: Path = typer.Option(None, "--csv", help="Read items from this CSV file."),
    column: str = typer.Option(None, "--column", help="CSV column used as {text}."),
    out: Path = typer.Option(..., "--out", help="Output directory, or output CSV with --csv."),
    model: str = typer.Option(None, "--model", "-m", help="provider:model"),
    jobs: int = typer.Option(4, "--jobs", "-j", min=1, max=64, help="Concurrent requests."),
    retries: int = typer.Option(1, "--retries", min=0, max=10, help="Retries per model."),
    max_cost: MaxCostOption = None,
    yes: bool = typer.Option(False, "--yes", "-y", help="Start without confirmation."),
) -> None:
    """Run one prompt over many text files or CSV rows, with resume and cost tracking."""
    from rich.live import Live

    from kunji import batch as batch_mode
    from kunji import prompts
    from kunji.ui import Card, is_plain

    cfg = load_config()
    cap = make_cap(cfg, max_cost)
    if jobs < 1 or retries < 0:
        error(t("batch.invalid_numbers"))
        raise typer.Exit(2)
    if csv_file is not None:
        if files or not column:
            error(t("batch.csv.usage"), t("batch.csv.usage_hint"))
            raise typer.Exit(2)
    elif not files or column:
        error(t("batch.file.usage"), t("batch.file.usage_hint"))
        raise typer.Exit(2)
    try:
        _prompt_name, template = batch_mode.resolve_template(prompt)
        if csv_file is not None:
            items, fields = batch_mode.csv_items(csv_file, column, template)
            if out.exists() and out.is_dir():
                raise ValueError(t("batch.out.csv_is_dir", path=str(out)))
            out.parent.mkdir(parents=True, exist_ok=True)
            state_file = batch_mode.state_path(out)
            state = batch_mode.load_state(state_file)
            completed = {key for key, value in state.items() if value.get("ok") is True}
        else:
            if out.exists() and not out.is_dir():
                raise ValueError(t("batch.out.files_is_file", path=str(out)))
            out.mkdir(parents=True, exist_ok=True)
            items = batch_mode.file_items(files, template, out)
            fields, state_file, state, completed = [], None, {}, set()
    except (ValueError, prompts.PromptError) as exc:
        error(str(exc), getattr(exc, "hint", ""))
        raise typer.Exit(2) from exc
    if not items:
        error(t("batch.empty"))
        raise typer.Exit(2)
    pending_items = [
        item
        for item in items
        if item.key not in completed and not (item.output is not None and item.output.exists())
    ]
    if not pending_items:
        if csv_file is not None:
            batch_mode.write_csv(out, fields, items, state)
        success(t("batch.already_done"))
        return
    try:
        spec, model_id = resolve_ref(cfg, model)
    except ProviderError as exc:
        show_provider_error(exc)
        raise typer.Exit(2) from exc
    estimate = batch_mode.estimate_cost(cfg, spec, model_id, pending_items)
    pending = len(pending_items)
    estimate_text = t("batch.estimate.unknown") if estimate is None else fmt_money(cfg, estimate)
    console.print(
        Card(
            [
                (t("batch.plan.items"), str(len(items))),
                (t("batch.plan.pending"), str(pending)),
                (t("batch.plan.model"), f"{spec.id}:{model_id}"),
                (t("batch.plan.concurrency"), str(jobs)),
                (t("batch.plan.max_cost"), estimate_text),
            ],
            title=t("batch.plan.title"),
        )
    )
    if not yes:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            error(t("batch.confirm.noninteractive"), t("batch.confirm.noninteractive_hint"))
            raise typer.Exit(2)
        if not typer.confirm(t("batch.confirm.question"), default=False):
            hint(t("batch.cancelled"))
            return
    keystore.unlock()
    write_lock = threading.Lock()

    def persist(result: batch_mode.ItemResult) -> None:
        if result.result is not None and result.item.output is not None:
            atomic_write(
                result.item.output,
                (result.result.text + "\n").encode("utf-8"),
                create_dir=False,
            )
        if state_file is not None:
            with write_lock:
                state[result.item.key] = batch_mode.result_state(result)
                batch_mode.save_state(state_file, state)
                batch_mode.write_csv(out, fields, items, state)

    stats = batch_mode.BatchStats(len(items))
    progress = batch_mode.BatchProgress(cfg, stats)
    if is_plain():
        results, stats = batch_mode.run_items(
            cfg,
            items,
            spec,
            model_id,
            jobs=jobs,
            retries=retries,
            cap=cap,
            completed=completed,
            on_result=persist,
            stats=stats,
        )
    else:
        with Live(progress, console=console, refresh_per_second=8, transient=False):
            results, stats = batch_mode.run_items(
                cfg,
                items,
                spec,
                model_id,
                jobs=jobs,
                retries=retries,
                cap=cap,
                completed=completed,
                on_result=persist,
                stats=stats,
            )
    console.print(Card(batch_mode.summary_rows(cfg, stats), title=t("batch.summary.title")))
    failures = [result for result in results if not result.ok]
    for result in failures[:5]:
        warn(t("batch.item.failed", label=result.item.label, error=result.error))
    if len(failures) > 5:
        warn(t("batch.item.more_failed", count=len(failures) - 5))
    if cap is not None and cap.hit:
        warn(cap.stopped_message())
        finish_capped(cap)
    if failures:
        raise typer.Exit(1)


def _ask_json(
    cfg: Config,
    content: str,
    model: str | None,
    system: str | None,
    images: list[ImagePart],
    schema_path: str | None,
) -> None:
    """Print only a JSON answer that passed local validation; exit 4 if it never does."""
    from kunji import structured
    from kunji.engine import stream_turn
    from kunji.providers.base import StructuredOutput

    try:
        schema = structured.load_schema(schema_path) if schema_path else None
    except structured.SchemaError as exc:
        error(str(exc))
        raise typer.Exit(2) from exc
    spec, model_id = resolve_ref(cfg, model)
    base = system if system is not None else str(cfg.get("chat.system_prompt") or "")
    sys_prompt = f"{base}\n\n{structured.JSON_RULE}".strip()

    def run(messages: list[Message], wanted: StructuredOutput) -> str:
        result = stream_turn(cfg, spec, model_id, messages, sys_prompt, structured=wanted)
        if result.interrupted:
            raise KeyboardInterrupt  # cancelled: do not validate or retry a partial answer
        return result.text

    try:
        value = structured.ask_structured(
            run, Message("user", content, images=list(images)), schema
        )
    except structured.InvalidAnswer as exc:
        error(t("ask.json.invalid", model=f"{spec.id}:{model_id}"), str(exc))
        raise typer.Exit(structured.EXIT_INVALID) from exc
    sys.stdout.write(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


@app.command("do")
def do_cmd(
    request: list[str] = typer.Argument(None, help="What you want to do, in plain words."),
    model: str = typer.Option(None, "--model", "-m", help="provider:model"),
    shell: str = typer.Option(None, "--shell", help="bash, zsh, fish, sh, pwsh, powershell, cmd."),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Show the command; never offer to run it."
    ),
    no_history: bool = typer.Option(False, "--no-history", help="Don't save this to history."),
) -> None:
    """Describe a command, review it, then run it. [dim]kunji do "find files over 100 MB"[/]

    The command is shown with its risks and runs only if you choose Run.
    """
    from kunji import shell as shell_mode

    text = " ".join(request or []).strip()
    if not text:
        error("Nothing to do.", 'Usage: kunji do "what you want to do"')
        raise typer.Exit(2)
    require_interactive("kunji do", "It never runs a command without you choosing Run.")
    cfg = load_config()
    try:
        code = shell_mode.run_do(
            cfg, text, model=model, shell_name=shell, dry_run=dry_run, no_history=no_history
        )
    except shell_mode.ShellError as exc:
        error(str(exc), exc.hint)
        raise typer.Exit(2) from exc
    raise typer.Exit(code)


@app.command("run-prompt", hidden=True)
def run_prompt(
    name: str = typer.Argument(..., help="Prompt name, e.g. commit"),
    text: list[str] = typer.Argument(None),
    model: str = typer.Option(None, "--model", "-m", help="provider:model"),
    file: list[str] = FILE_OPTION,
    raw: bool = typer.Option(False, "--raw", help="Plain text output."),
) -> None:
    """Run a saved prompt. Normally called as: kunji @name [text]"""
    from kunji import prompts

    cfg = load_config()
    prompt = prompts.get(name)
    user_input, images = combine_parts(" ".join(text or []).strip(), read_piped(), file)
    content = prompts.render(prompt, user_input, has_images=bool(images))
    if sys.stdout.isatty() and not raw:
        hint(f"  @{prompt.name}: {prompt.description}")
    one_shot(cfg, content, model, None, raw, images)


@app.command()
def compare(
    prompt: list[str] = typer.Argument(..., help="Prompt to send to every model."),
    model: list[str] = typer.Option(
        None, "--model", "-m", help="Repeat for each model. Default: your configured ones."
    ),
    as_json: bool = typer.Option(
        False, "--json", help="Print one JSON object for scripts (costs in USD), no live screen."
    ),
    max_cost: MaxCostOption = None,
) -> None:
    """Same prompt, several models, side by side — with speed and cost."""
    from kunji.compare import collect_lanes, compare_json, default_refs, run_compare

    cfg = load_config()
    cap = make_cap(cfg, max_cost)
    try:
        refs = list(dict.fromkeys(expand_alias(cfg, m) for m in model or [])) or default_refs(cfg)
    except ProviderError as exc:
        show_provider_error(exc)
        raise typer.Exit(2) from exc
    if len(refs) < 1:
        error("No models to compare.", "Add providers with: kunji keys add   or pass -m a -m b")
        raise typer.Exit(2)
    keystore.unlock()  # one passphrase prompt, before the lane threads start
    text = " ".join(prompt)
    if as_json:
        lanes = collect_lanes(cfg, text, refs, live=False, cap=cap)
        print(json.dumps(compare_json(text, lanes), indent=2, allow_nan=False))
        if cap is not None and cap.hit:
            warn(cap.stopped_message())
        finish_capped(cap)
        return
    if len(refs) == 1:
        hint("  Tip: add more models with -m provider:model")
    run_compare(cfg, text, refs, **({} if cap is None else {"cap": cap}))
    if cap is not None and cap.hit:
        warn(cap.stopped_message())
    finish_capped(cap)


@app.command()
def use(
    ref: str = typer.Argument(
        None, help="provider:model to use by default. Leave out to show the current default."
    ),
) -> None:
    """Set your default model, or show it when no model is given."""
    cfg = load_config()
    if not ref:
        raw = cfg.get("default_model")
        if not raw:
            warn("No default model yet.", "Set one: kunji use provider:model")
            return
        if not isinstance(raw, str) or not raw.strip() or not raw.isprintable():
            warn("Saved default model is invalid.", "Set one again: kunji use provider:model")
            return
        current = raw.strip()
        try:
            resolve_ref(cfg, current)
        except ProviderError as exc:
            warn(exc.message, exc.hint)
            return
        get_console().print(
            Capped(Text.assemble(("Default model: ", "k.dim"), (current, "k.accent")))
        )
        expanded = expand_alias(cfg, current)
        if expanded != current:
            hint(f"  Alias {current} is {expanded}")
        hint("  Change it: kunji use provider:model")
        return
    spec, model = resolve_ref(cfg, ref)
    if spec.needs_key and not key_for(spec)[0]:
        warn(f"No API key for {spec.name} yet.", f"Add one: kunji keys add {spec.id}")
    cfg.set("default_model", f"{spec.id}:{model}")
    entry = cfg.provider_entry(spec.id) or {"added": now_iso()}
    entry["default_model"] = model
    cfg.set(f"providers.{spec.id}", entry)
    cfg.save()
    success(f"Default model is now {spec.id}:{model}")


def _default_ref(cfg: Config) -> str:
    """default_model with an alias expanded (a broken alias counts as the raw text)."""
    raw = str(cfg.get("default_model") or "")
    try:
        return expand_alias(cfg, raw)
    except ProviderError:
        return raw


def _json_number(value: float) -> float | None:
    return value if math.isfinite(value) else None


def _model_json(catalog: Catalog, spec: ProviderSpec, model: str) -> dict:
    price = catalog.price_for(spec.id, model, spec.openrouter_prefix)
    return {
        "id": model,
        "input_usd_per_1m": None if price is None else _json_number(price.input),
        "output_usd_per_1m": None if price is None else _json_number(price.output),
        "price_source": None if price is None else price.source,
    }


@app.command()
def models(
    provider: str = typer.Argument(None, help="Provider id (default: your current provider)."),
    search: str = typer.Option("", "--search", "-q", help="Filter by text."),
    limit: int = typer.Option(50, "--limit", "-n", help="Max rows to show."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON for scripts (prices in USD)."),
) -> None:
    """List models a provider offers (fetched live with your key)."""
    if limit <= 0:
        error("The limit must be greater than 0.")
        raise typer.Exit(2)

    from kunji.chat import save_models_cache
    from kunji.providers.registry import parse_ref

    cfg = load_config()
    pid = provider or parse_ref(_default_ref(cfg))[0]
    if not pid:
        error("Which provider?", "Usage: kunji models openai")
        raise typer.Exit(2)
    spec = get_spec(cfg, pid)
    provider_obj = make_provider(spec, cfg=cfg)
    try:
        if as_json:
            found = provider_obj.list_models()
        else:
            with Steps() as steps:
                found = steps.run(
                    f"Fetching models from {spec.name}",
                    provider_obj.list_models,
                    done=lambda m: f"{len(m)} models",
                )
    finally:
        provider_obj.close()
    save_models_cache(spec.id, found)
    refresh(cfg)
    catalog = Catalog(cfg)
    shown = [m for m in found if search.lower() in m.lower()]
    if as_json:
        payload = [_model_json(catalog, spec, m) for m in shown[:limit]]
        print(json.dumps(payload, indent=2, allow_nan=False))
        return
    current = cfg.provider_entry(spec.id).get("default_model")
    rows = []
    for m in shown[:limit]:
        price = catalog.price_for(spec.id, m, spec.openrouter_prefix)
        rows.append(
            [
                m,
                "—" if price is None else fmt_money(cfg, price.input),
                "—" if price is None else fmt_money(cfg, price.output),
                "default" if m == current else "",
            ]
        )
    selected = next((i for i, r in enumerate(rows) if r[3]), None)
    console.print(
        ResponsiveTable(
            [
                Column("Model", min_width=14, ratio=1),
                Column("In / 1M", priority=2, min_width=8, justify="right"),
                Column("Out / 1M", priority=2, min_width=8, justify="right"),
                Column("", priority=1, min_width=7),
            ],
            rows,
            selected=selected,
            title=f"{spec.name} models",
            empty="No models matched.",
        )
    )
    if len(shown) > limit:
        hint(f"  …{len(shown) - limit} more. Use --search or --limit.")
    hint(f"  Set default: kunji use {spec.id}:<model>")


# Keys ---------------------------------------------------------------------------


def _choose_provider(cfg: Config) -> str:
    require_interactive("Choosing a provider", "Pass it directly: kunji keys add openai")
    from kunji.ui.input import pick

    specs = all_specs(cfg)
    choices = []
    import questionary

    for pid, spec in specs.items():
        configured = bool(cfg.provider_entry(pid))
        suffix = "  ✓ added" if configured else ""
        choices.append(questionary.Choice(f"{spec.name:<18} {pid}{suffix}", value=pid))
    choice = pick("Which provider?", choices)
    if not choice:
        raise typer.Exit(1)
    return choice


def _ask_azure_resource(cfg: Config, spec: ProviderSpec, resource: str | None) -> ProviderSpec:
    """Azure URLs contain the resource name, so `keys add azure` needs it too."""
    from kunji.providers.azure import valid_resource

    current = str(cfg.provider_entry(spec.id).get("resource", ""))
    name = (resource or "").strip()
    if not name and not current and spec.base_url:
        return spec  # a full providers.azure.base_url is already set
    if not name:
        if sys.stdin.isatty() and sys.stdout.isatty():
            from kunji.ui.input import pick_or_type

            asked = pick_or_type(t("azure.resource.prompt"), [], current)
            name = (asked or "").strip()
        else:
            name = current
    if not valid_resource(name):
        error(t("azure.resource.missing"))
        raise typer.Exit(1)
    entry = cfg.provider_entry(spec.id) or {}
    entry["resource"] = name
    cfg.set(f"providers.{spec.id}", entry)  # saved by keys_add once the key is stored
    return get_spec(cfg, spec.id)


@keys_app.command("add")
def keys_add(
    provider: str = typer.Argument(None, help="Provider id, e.g. openai, anthropic, gemini."),
    model: str = typer.Option(None, "--model", "-m", help="Default model for this provider."),
    key_stdin: bool = typer.Option(
        False, "--key-stdin", help="Read the key from stdin (for scripts)."
    ),
    no_verify: bool = typer.Option(False, "--no-verify", help="Skip the online key check."),
    resource: str = typer.Option(None, "--resource", help=t("azure.resource.help")),
) -> None:
    """Add or replace a provider's API key (stored in your OS keychain)."""
    from kunji.chat import save_models_cache
    from kunji.ui.input import pick_or_type, secret

    cfg = load_config()
    pid = provider or _choose_provider(cfg)
    spec = get_spec(cfg, pid)
    if spec.kind == "azure":
        spec = _ask_azure_resource(cfg, spec, resource)

    key: str | None = None
    if spec.needs_key and not key_stdin:
        keystore.unlock()  # ask for the file passphrase before any spinner starts
    if spec.needs_key:
        if key_stdin:
            key = sys.stdin.readline().strip()
        else:
            require_interactive(
                "Entering a key", f"Use: echo $KEY | kunji keys add {pid} --key-stdin"
            )
            if spec.key_url:
                hint(f"  Get a key: {spec.key_url}")
            key = secret(f"{spec.name} API key")
        if not key:
            error("No key entered.")
            raise typer.Exit(1)

    found: list[str] = []
    with Steps() as steps:
        if not no_verify:
            provider_obj = make_provider(spec, api_key=key, cfg=cfg)
            try:
                found = steps.run(
                    f"Verifying with {spec.name}",
                    provider_obj.list_models,
                    done=lambda m: f"{len(m)} models available",
                )
            except ProviderError as exc:
                if exc.status in (401, 403):
                    steps.current = None
                    raise
                steps.warn("Could not verify right now", "saving anyway")
            finally:
                provider_obj.close()
        if spec.needs_key and key:
            steps.run(f"Saving key to {keystore.backend_name()}", keystore.set_key, spec.id, key)
    if found:
        save_models_cache(spec.id, found)

    current = cfg.provider_entry(spec.id).get("default_model", "")
    chosen = model
    if not chosen:
        if sys.stdin.isatty() and sys.stdout.isatty():
            chosen = pick_or_type("Default model (type to search)", found, default=current)
        else:
            chosen = current or (found[0] if found else "")
    chosen = (chosen or "").strip()

    entry = cfg.provider_entry(spec.id) or {}
    entry.setdefault("added", now_iso())
    if chosen:
        entry["default_model"] = chosen
    cfg.set(f"providers.{spec.id}", entry)
    if chosen and not cfg.get("default_model"):
        cfg.set("default_model", f"{spec.id}:{chosen}")
    cfg.save()

    console.print()
    console.print(
        Strip(
            [
                ("Provider", spec.name, 1),
                ("Key", mask(key) if spec.needs_key else "not needed", 3),
                ("Stored in", keystore.backend_name() if spec.needs_key else "—", 4),
                ("Default model", chosen or "—", 0),
                ("State", status_text("ACTIVE" if found else "UNVERIFIED"), 2),
            ],
            title="Provider added",
        )
    )
    hint(
        "  Start chatting: kunji chat"
        + (
            ""
            if str(cfg.get("default_model") or "").startswith(spec.id)
            else f" -m {spec.id}:{chosen}"
        )
    )


@keys_app.command("list")
def keys_list(
    show_all: bool = typer.Option(False, "--all", "-a", help="Include providers without keys."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON for scripts (keys masked)."),
) -> None:
    """Show which providers have keys (keys are masked)."""
    cfg = load_config()
    rows = []
    providers = []
    default_pid = _default_ref(cfg).split(":", 1)[0]
    selected = None
    for pid, spec in all_specs(cfg).items():
        entry = cfg.provider_entry(pid)
        key, source = key_for(spec)
        if not (show_all or entry or key):
            continue
        if not spec.needs_key:
            state, where = "LOCAL", "—"
        elif key:
            state = "ENV" if source.startswith("env:") else "KEY SET"
            where = (
                source.replace("env:", "")
                if source.startswith("env:")
                else (t("keys.where.file") if source == "file" else "keychain")
            )
        else:
            state, where = "MISSING", "—"
        if as_json:
            providers.append(
                {
                    "id": pid,
                    "name": spec.name,
                    "key_source": source if key and spec.needs_key else "none",
                    "default_model": entry.get("default_model"),
                    "key": mask(key) if key and spec.needs_key else None,
                }
            )
            continue
        if pid == default_pid:
            selected = len(rows)
        rows.append(
            [
                pid,
                mask(key) if spec.needs_key else "—",
                where,
                entry.get("default_model", "—"),
                ago(entry.get("added")),
                status_text(state),
            ]
        )
    if as_json:
        print(json.dumps({"providers": providers}, indent=2, allow_nan=False))
        return
    console.print(
        ResponsiveTable(
            [
                Column("Provider", min_width=9),
                Column("Key", priority=3, min_width=12),
                Column("Source", priority=4, min_width=8),
                Column("Default model", priority=1, min_width=12, ratio=1),
                Column("Added", priority=5, min_width=9),
                Column("Status", priority=0, min_width=7),
            ],
            rows,
            selected=selected,
            empty="No providers yet. Add one: kunji keys add",
        )
    )
    if selected is not None:
        hint("  Highlighted = your default provider")


@keys_app.command("remove")
def keys_remove(
    provider: str = typer.Argument(..., help="Provider id"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Don't ask for confirmation."),
) -> None:
    """Delete a provider's key from the keychain and forget its settings."""
    cfg = load_config()
    spec = get_spec(cfg, provider)
    if not yes:
        require_interactive("Confirmation", f"Use: kunji keys remove {provider} --yes")
        from kunji.ui.input import confirm

        if not confirm(f"Remove {spec.name} key and settings?", default=False):
            raise typer.Exit(1)
    removed = keystore.delete_key(spec.id)
    cfg.unset(f"providers.{spec.id}")
    if _default_ref(cfg).startswith(f"{spec.id}:"):
        cfg.set("default_model", "")
    cfg.save()
    success(
        f"Removed {spec.name}",
        t("keys.remove.deleted", store=keystore.backend_name())
        if removed
        else t("keys.remove.none"),
    )
    _, source = key_for(spec)
    if source.startswith("env:"):
        warn(f"A key is still set in the environment ({source[4:]}).")


@keys_app.command("migrate")
def keys_migrate(
    to: str = typer.Option(..., "--to", help=t("keys.migrate.opt_to")),
) -> None:
    """Move your stored keys between the OS keychain and the encrypted file (data/keys.enc)."""
    to = to.strip().lower()
    if to not in keystore.BACKENDS:
        error(t("keys.migrate.unknown", to=to), t("keys.migrate.unknown_hint"))
        raise typer.Exit(1)
    cfg = load_config()
    if keystore.configured_backend() == to:
        hint(t("keys.migrate.already", store=keystore.backend_name()))
        return
    if to == "file":
        require_interactive_or_env()
    moved, missing = keystore.migrate(list(all_specs(cfg)), to)
    cfg.set("keys.backend", to)
    cfg.save()  # the old copies stay until the new backend is saved
    kept = keystore.remove_old_copies(moved, to) if moved else []
    keystore.forget_passphrase()
    if not moved:
        detail = t("keys.migrate.none_found")
    elif kept:
        detail = t("keys.migrate.kept_old", names=", ".join(kept))
    else:
        detail = t("keys.migrate.removed_old")
    success(
        t("keys.migrate.moved_one", count=1, store=keystore.backend_name())
        if len(moved) == 1
        else t("keys.migrate.moved", count=len(moved), store=keystore.backend_name()),
        detail,
    )
    if missing and moved:
        hint("  " + t("keys.migrate.missing", names=", ".join(missing)))


def require_interactive_or_env() -> None:
    if not os.environ.get(keystore.PASSPHRASE_ENV):
        require_interactive(
            t("keys.migrate.choose_passphrase"),
            t("keys.migrate.or_set_env", env=keystore.PASSPHRASE_ENV),
        )


@keys_app.command("test")
def keys_test(provider: str = typer.Argument(None, help="Only test this provider.")) -> None:
    """Check every configured key against its provider."""
    cfg = load_config()
    targets = (
        [provider]
        if provider
        else [
            pid
            for pid, spec in all_specs(cfg).items()
            if cfg.provider_entry(pid) or key_for(spec)[0]
        ]
    )
    if not targets:
        hint("No providers to test. Add one: kunji keys add")
        return
    failures = 0
    failed: list[tuple[ProviderSpec, ProviderError]] = []
    with Steps() as steps:
        for pid in targets:
            spec = get_spec(cfg, pid)
            try:
                prov = make_provider(spec, cfg=cfg)
            except ProviderError as exc:
                steps.warn(spec.name, exc.message)
                failures += 1
                continue
            try:
                steps.run(spec.name, prov.verify_key, done=lambda _: "key works")
            except ProviderError as exc:
                failures += 1
                failed.append((spec, exc))
            finally:
                prov.close()
    for spec, exc in failed:
        show_provider_error(exc, spec=spec)
    if failures:
        raise typer.Exit(1)


# Providers ----------------------------------------------------------------------


@providers_app.callback()
def providers_list(ctx: typer.Context) -> None:
    """List supported providers."""
    if ctx.invoked_subcommand:
        return
    cfg = load_config()
    rows = []
    for pid, spec in all_specs(cfg).items():
        kind = (
            t("vertex.login")
            if spec.kind == "vertex"
            else "local"
            if not spec.needs_key
            else {"anthropic": "Anthropic API", "bedrock": "AWS Bedrock"}.get(
                spec.kind, "OpenAI-compatible"
            )
        )
        if spec.custom:
            kind = "custom"
        elif spec.kind == "plugin":
            kind = "plugin"
        key, _ = key_for(spec)
        state = "LOCAL" if not spec.needs_key else ("KEY SET" if key else "—")
        if spec.kind == "vertex":
            state = t("vertex.state.login")
        rows.append(
            [pid, spec.name, kind, spec.env_vars[0] if spec.env_vars else "—", status_text(state)]
        )
    console.print(
        ResponsiveTable(
            [
                Column("ID", min_width=8),
                Column("Name", priority=1, min_width=10),
                Column("Type", priority=3, min_width=10),
                Column("Env variable", priority=4, min_width=12),
                Column("Status", min_width=7),
            ],
            rows,
            title="Providers",
        )
    )
    waiting = [i.name for i in plugin_infos(cfg) if i.status == NOT_ALLOWED]
    if waiting:
        names = json.dumps(sorted(set(waiting) | set(plugins.allowed(cfg))))
        hint(f"  Installed plugins not loaded: {', '.join(waiting)}. Plugins are code from other")
        hint(f"  packages, so you choose which run: kunji config set plugins.allow '{names}'")
    hint("  Add a custom OpenAI-compatible server: kunji providers add <id> --base-url <url>")


@providers_app.command("status")
def providers_status(
    as_json: bool = typer.Option(False, "--json", help="Print JSON for scripts."),
) -> None:
    """Check every configured provider and key at once. Exit code 1 if any fails."""
    from kunji.providers.status import check_all

    results = check_all(load_config())
    failed = any(not r.ok for r in results)
    if as_json:
        print(json.dumps({"providers": [r.as_dict() for r in results]}, indent=2))
        raise typer.Exit(1 if failed else 0)
    if not results:
        hint(t("providers.status.none"))
        return
    reasons = {
        "no_key": t("providers.status.no_key"),
        "key_rejected": t("providers.status.key_rejected"),
        "rate_limited": t("providers.status.rate_limited"),
        "server_error": t("providers.status.server_error"),
        "timeout": t("providers.status.timeout"),
        "http_error": t("providers.status.http_error"),
        "unreachable": t("providers.status.unreachable"),
    }
    rows = []
    for r in results:
        if r.ok:
            mark, note = "OK", ""
        else:
            reason = reasons[r.code]
            if r.status is not None and r.code != "http_error":
                reason = f"{r.status} {reason}"
            elif r.status is not None:
                reason = f"{reason} {r.status}"
            mark, note = "FAIL", reason
        latency = "" if r.latency_ms is None else f"{r.latency_ms} ms"
        rows.append([r.name, status_text(("✓ " if r.ok else "✗ ") + mark), latency, note])
    console.print(
        ResponsiveTable(
            [
                Column(t("providers.status.col.provider"), min_width=8),
                Column(t("providers.status.col.status"), min_width=6),
                Column(t("providers.status.col.latency"), priority=1, min_width=6),
                Column(t("providers.status.col.reason"), min_width=10, ratio=1),
            ],
            rows,
            title=t("providers.status.title"),
        )
    )
    if failed:
        raise typer.Exit(1)


@providers_app.command("add")
def providers_add(
    provider_id: str = typer.Argument(..., help="Short id, e.g. lmstudio"),
    base_url: str = typer.Option(..., "--base-url", help="e.g. http://localhost:1234/v1"),
    name: str = typer.Option(None, "--name", help="Display name"),
    no_key: bool = typer.Option(False, "--no-key", help="Server does not need an API key."),
) -> None:
    """Add a custom OpenAI-compatible server (LM Studio, vLLM, a proxy…)."""
    cfg = load_config()
    if not valid_provider_id(provider_id) or provider_id in all_specs(Config({}, cfg.path)):
        error("Choose a new id using lowercase letters, numbers and dashes.")
        raise typer.Exit(2)
    if not base_url.startswith(("https://", "http://")):
        error("The base URL must start with https:// (or http:// for local servers).")
        raise typer.Exit(2)
    if base_url.startswith("http://") and not any(
        h in base_url
        for h in ("localhost", "127.0.0.1", "0.0.0.0", "192.168.", "10.")  # noqa: S104
    ):
        warn("This server uses plain http — your key would be sent unencrypted.")
    cfg.set(
        f"custom_providers.{provider_id}",
        {"name": name or provider_id, "base_url": base_url, "needs_key": not no_key},
    )
    cfg.save()
    success(f"Added {name or provider_id}", "next: kunji keys add " + provider_id)


@providers_app.command("scan")
def providers_scan(
    yes: bool = typer.Option(False, "--yes", "-y", help="Save every server found, without asking."),
) -> None:
    """Look for local model servers (Ollama, LM Studio, llama.cpp, vLLM, Jan) on this computer."""
    from kunji import scan as scanner

    cfg = load_config()
    hint(t("scan.start"))
    found = scanner.scan()
    if not found:
        warn(t("scan.none"), t("scan.none_hint"))
        return
    specs = all_specs(cfg)
    known_urls = {
        s.base_url.rstrip("/").replace("//localhost", "//127.0.0.1"): s for s in specs.values()
    }
    rows = []
    for item in found:
        existing = known_urls.get(item.base_url)
        state = t("scan.state.saved", id=existing.id) if existing else t("scan.state.new")
        rows.append([item.server.name, str(item.server.port), str(item.models), state])
    get_console().print(
        ResponsiveTable(
            [
                Column(t("scan.col.server"), min_width=8),
                Column(t("scan.col.port"), priority=2, min_width=5),
                Column(t("scan.col.models"), min_width=6),
                Column(t("scan.col.status"), priority=1, min_width=8),
            ],
            rows,
            title=t("scan.title"),
        )
    )
    todo = [f for f in found if f.base_url not in known_urls]
    if not todo:
        return
    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if not yes and not interactive:
        hint(t("scan.save_hint"))
        return
    _save_scanned(cfg, todo, set(specs), yes)


def _save_scanned(cfg: Config, todo: list, taken: set[str], yes: bool) -> None:
    """Save each found server as a custom provider, asking first unless --yes."""
    from kunji.ui.input import confirm

    saved = 0
    for item in todo:
        pid = item.server.id
        n = 2
        while pid in taken:  # the id is used by another endpoint: keep that one, pick a free id
            pid = f"{item.server.id}-{n}"
            n += 1
        if not valid_provider_id(pid):
            continue
        if not yes and not confirm(t("scan.ask", name=item.server.name), default=True):
            continue
        cfg.set(
            f"custom_providers.{pid}",
            {"name": item.server.name, "base_url": item.base_url, "needs_key": False},
        )
        taken.add(pid)
        saved += 1
        success(t("scan.saved", name=item.server.name), t("scan.next", id=pid))
    if saved:
        cfg.save()


@providers_app.command("remove")
def providers_remove(provider_id: str = typer.Argument(...)) -> None:
    """Remove a custom server."""
    cfg = load_config()
    if not cfg.unset(f"custom_providers.{provider_id}"):
        error(f"No custom provider named {provider_id}.")
        raise typer.Exit(1)
    cfg.unset(f"providers.{provider_id}")
    keystore.delete_key(provider_id)
    cfg.save()
    success(f"Removed {provider_id}")


# Saved prompts ------------------------------------------------------------------


@prompts_app.callback()
def prompts_list(ctx: typer.Context) -> None:
    """List saved prompts. Run one with: kunji @name [text]"""
    if ctx.invoked_subcommand:
        return
    from kunji import prompts

    rows = [
        [f"@{p.name}", p.description, "built-in" if p.builtin else "yours"]
        for p in prompts.all_prompts().values()
    ]
    console.print(
        ResponsiveTable(
            [
                Column("Prompt", min_width=8),
                Column("What it does", min_width=12, ratio=1),
                Column("Source", priority=2, min_width=8),
            ],
            rows,
            title="Saved prompts",
            compact=True,
        )
    )
    hint(
        '  Run: kunji @explain "text"   Pipe: git diff | kunji @review   '
        "New: kunji prompts add <name>"
    )


@prompts_app.command("show")
def prompts_show(name: str = typer.Argument(..., help="Prompt name")) -> None:
    """Print a prompt's template."""
    from kunji import prompts

    prompt = prompts.get(name)
    console.print(Frame(Text(prompt.template), title=f"@{prompt.name}"))
    hint(f"  {prompt.description}")


def _edit_text(initial: str) -> str | None:
    require_interactive("Editing a prompt", 'Use: kunji prompts add <name> --text "..."')
    return typer.edit(initial, extension=".md")


@prompts_app.command("add")
def prompts_add(
    name: str = typer.Argument(..., help="Short name, e.g. standup"),
    text: str = typer.Option(None, "--text", "-t", help="The prompt. Use {input} for your text."),
    description: str = typer.Option("", "--description", "-d", help="One line shown in lists."),
) -> None:
    """Create your own prompt (opens your editor if --text is not given)."""
    from kunji import prompts

    name = name.lstrip("@").lower()
    if prompts.path_for(name).exists():
        error(f"@{name} already exists.", f"Change it with: kunji prompts edit {name}")
        raise typer.Exit(1)
    template = text
    if template is None:
        starter = (
            "---\ndescription: What this prompt does\n---\n\n"
            "Write your instructions here. {input} is replaced by the text you give.\n\n"
            "{input}\n"
        )
        edited = _edit_text(starter)
        if not edited:
            error("Nothing saved.")
            raise typer.Exit(1)
        parsed = prompts._parse_file(name, edited)
        template, description = parsed.template, description or parsed.description
    path = prompts.save(name, template, description)
    success(f"Saved @{name}", str(path))
    hint(f'  Try it: kunji @{name} "some text"')


@prompts_app.command("edit")
def prompts_edit(name: str = typer.Argument(..., help="Prompt name")) -> None:
    """Edit a prompt in your editor (editing a built-in saves your own copy)."""
    from kunji import prompts

    prompt = prompts.get(name)
    edited = _edit_text(prompts.template_file(prompt))
    if not edited:
        hint("No changes.")
        return
    parsed = prompts._parse_file(prompt.name, edited)
    path = prompts.save(prompt.name, parsed.template, parsed.description)
    success(f"Saved @{prompt.name}", str(path))


@prompts_app.command("remove")
def prompts_remove(name: str = typer.Argument(..., help="Prompt name")) -> None:
    """Delete one of your prompts (built-ins come back if you remove your copy)."""
    from kunji import prompts

    name = name.lstrip("@").lower()
    if prompts.remove(name):
        success(f"Removed @{name}")
    elif name in prompts.BUILTIN:
        hint(
            f"@{name} is built in and can't be removed. Edit it instead: kunji prompts edit {name}"
        )
    else:
        error(f"No prompt named @{name}.")
        raise typer.Exit(1)


@prompts_app.command("export")
def prompts_export(
    names: list[str] = typer.Argument(None, help="Prompts to export (default: all of yours)."),
    output: str = typer.Option(None, "--output", "-o", help="Write to this file, not the screen."),
) -> None:
    """Print your prompts as TOML to share them. Redirect it: > my-prompts.toml"""
    import tempfile

    from kunji import prompts

    try:
        text = prompts.export_toml(names or [])
    except prompts.PromptError as exc:
        error(str(exc), exc.hint)
        raise typer.Exit(1) from exc
    if len(text.encode("utf-8")) > prompts.MAX_IMPORT_BYTES:
        warn(
            "That export is over 1 MB, so `kunji prompts import` will refuse it.",
            "Export fewer prompts at a time: kunji prompts export <name> ...",
        )
    if output:
        # Private (0600) like your prompt files, but leave the folder's permissions alone:
        # it may be a shared project folder. Only a missing folder is created.
        target = Path(output)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".tmp-", suffix=target.suffix)
        try:
            with os.fdopen(fd, "wb") as fh:  # mkstemp creates the file as 0600
                fh.write(text.encode("utf-8"))
            os.replace(tmp, target)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        success(f"Exported to {output}")
    else:
        print(text, end="")


@prompts_app.command("import")
def prompts_import(
    file: str = typer.Argument(..., help="A TOML file made by: kunji prompts export"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Don't ask before replacing."),
) -> None:
    """Add prompts from a file. Nothing is imported unless every prompt is valid."""
    from kunji import prompts

    path = Path(file)
    try:
        incoming = prompts.parse_bundle(prompts.read_bundle_file(path))
    except prompts.PromptError as exc:
        error(str(exc), exc.hint)
        raise typer.Exit(1) from exc
    plan = prompts.plan_import(incoming)
    labels = [
        ("new", "Add"),
        ("replace", "Replace (yours)"),
        ("builtin", "Replace built-in"),
        ("same", "Unchanged"),
    ]
    for key, label in labels:
        if plan[key]:
            console.print(f"{label}: " + ", ".join(f"@{n}" for n in plan[key]), markup=False)
    if not (plan["new"] or plan["replace"] or plan["builtin"]):
        hint("Nothing to import.")
        return
    if (plan["replace"] or plan["builtin"]) and not yes:
        require_interactive("Confirmation", f"Use: kunji prompts import {file} --yes")
        from kunji.ui.input import confirm

        if not confirm("Replace the prompts above?", default=False):
            raise typer.Exit(1)
    count = 0
    for key in ("new", "replace", "builtin"):
        for name in plan[key]:
            prompts.save(name, incoming[name].template, incoming[name].description)
            count += 1
    success(f"Imported {count} prompt{'s' if count != 1 else ''}")


@prompts_app.command("path")
def prompts_path() -> None:
    """Show the folder where your prompts are stored."""
    from kunji import prompts

    console.print(str(prompts.prompts_dir()))


# Chat history -------------------------------------------------------------------


_KEY_HINT = "Restore the key with: kunji history key import   (or set KUNJI_CHAT_KEY)"


def _warn_locked() -> None:
    """Say so when encrypted chats exist that can't be opened, so they don't just vanish."""
    from kunji import history

    if locked := history.locked_count():
        warn(history.locked_note(locked), _KEY_HINT)


def _history_table(records, title: str, empty: str, snippets: dict | None = None) -> None:
    rows = []
    for r in records:
        rows.append(
            [
                r.id,
                (snippets or {}).get(r.id, r.title),
                r.model.split(":", 1)[-1],
                str(r.turns),
                time.strftime("%d %b %H:%M", time.localtime(r.updated)),
            ]
        )
    console.print(
        ResponsiveTable(
            [
                Column("ID", min_width=6),
                Column("Title" if not snippets else "Match", min_width=12, ratio=1),
                Column("Model", priority=2, min_width=8),
                Column("Msgs", priority=3, min_width=4, justify="right"),
                Column("Updated", priority=1, min_width=12),
            ],
            rows,
            title=title,
            compact=True,
            empty=empty,
        )
    )


@history_app.callback()
def history_list(
    ctx: typer.Context,
    limit: int = typer.Option(20, "--limit", "-n", help="How many chats to show."),
) -> None:
    """Your saved chats, newest first. Continue one with: kunji chat --resume <id>"""
    if ctx.invoked_subcommand:
        return
    if limit <= 0:
        error("--limit must be greater than 0.", "Usage: kunji history --limit 20")
        raise typer.Exit(2)
    from kunji import history

    cfg = load_config()
    records = history.list_all()
    _history_table(records[:limit], "Saved chats", "No saved chats yet. Start one: kunji chat")
    _warn_locked()
    if len(records) > limit:
        hint(f"  …and {len(records) - limit} older. Show more with --limit {len(records)}")
    if not cfg.get("chat.history", True):
        warn("Saving new chats is turned off.", "Turn on: kunji config set chat.history true")
    elif records:
        hint("  Continue: kunji chat --resume <id>   or the latest: kunji chat -c")


@history_app.command("search")
def history_search(text: list[str] = typer.Argument(..., help="Words to look for.")) -> None:
    """Search titles and messages of saved chats."""
    from kunji import history

    query = " ".join(text)
    hits = history.search(query)
    _history_table(
        [h.record for h in hits],
        f"Chats matching “{query}”",
        "Nothing matched.",
        snippets={h.record.id: _highlight(h) for h in hits},
    )
    _warn_locked()


def _highlight(hit) -> Text:
    """The matching snippet, with the searched text in bold accent colour."""
    text = Text(hit.snippet)
    if hit.match:
        text.stylize("bold k.accent", *hit.match)
    return text


@history_app.command("reindex")
def history_reindex() -> None:
    """Rebuild the search index from your saved chats (it is only a cache, safe to delete)."""
    from kunji import history

    try:
        count = history.reindex()
    except history.HistoryError as exc:
        error(str(exc), exc.hint)
        raise typer.Exit(1) from exc
    success(f"Search index rebuilt for {count} chat{'s' if count != 1 else ''}")


@history_app.command("show")
def history_show(
    chat_id: str = typer.Argument(..., help="Chat id (first characters are enough)."),
) -> None:
    """Print a saved chat."""
    from kunji import history

    record = history.find(chat_id)
    cfg = load_config()
    console.print(
        Strip(
            [
                ("Chat", record.id, 0),
                ("Model", record.model, 1),
                ("Messages", str(len(record.messages)), 2),
            ],
            title=record.title,
        )
    )
    if record.parent_id:
        try:
            history.find(record.parent_id)
            parent_note = ""
        except history.HistoryError:
            parent_note = " (that chat has been deleted)"
        at = record.branch_at
        after = f" after message {at}" if isinstance(at, int) and not isinstance(at, bool) else ""
        console.print(
            Padding(
                Text(f"Branched from chat {record.parent_id}{after}{parent_note}", style="k.dim"),
                (0, 0, 1, 0),
            )
        )
    for m in record.messages:
        if m.get("role") == "user":
            console.print(Capped(Text.assemble(("› ", "k.accent"), str(m.get("content", "")))))
            if note := history.image_note(m):
                console.print(Capped(Text(f"  {note}", style="k.dim")))
        else:
            console.print(Capped(answer(str(m.get("content", "")))))
            if line := history.answer_meta_text(m.get("meta"), cfg):
                # Keep each detail whole when the line wraps, and indent every wrapped row.
                parts = [part.replace(" ", "\u00a0") for part in line.split(" · ")]
                console.print(Padding(Text("\u00a0· ".join(parts), style="k.dim"), (0, 0, 0, 2)))
        console.print()


@history_app.command("export")
def history_export(
    chat_id: str = typer.Argument(..., help="Chat id"),
    output: str = typer.Option(
        None, "--output", "-o", help="File to write (default: kunji-chat-<id>.md or .json)"
    ),
    fmt: str = typer.Option("md", "--format", "-f", help="File format: 'md' or 'json'."),
) -> None:
    """Save a chat as a markdown or JSON file."""
    from pathlib import Path

    from kunji import history

    fmt = fmt.strip().lower()
    if fmt not in ("md", "json"):
        error(f"Unknown --format value '{fmt}'.", "Use --format md or --format json.")
        raise typer.Exit(2)
    record = history.find(chat_id)
    path = Path(output or f"kunji-chat-{record.id}.{fmt}")
    text = history.to_json(record) if fmt == "json" else history.to_markdown(record, load_config())
    atomic_write(path, text.encode("utf-8"), create_dir=False)
    success(f"Exported to {path}")
    if history.encrypt_enabled():
        hint("  Note: the exported file is not encrypted.")


def _warn_index_dirty() -> None:
    from kunji import history_index

    warn(
        "The search index could not be cleaned, so it may still hold the deleted text.",
        f"Close other kunji processes and delete {history_index.index_path()}"
        " (or run: kunji history reindex).",
    )


@history_app.command("encrypt")
def history_encrypt() -> None:
    """Encrypt your existing saved chats (needs a chat key; see: kunji history key)."""
    _convert_history(True)


@history_app.command("decrypt")
def history_decrypt() -> None:
    """Turn your encrypted chats back into plain files."""
    _convert_history(False)


def _convert_history(to_encrypted: bool) -> None:
    from kunji import history

    try:
        result = history.convert(to_encrypted)
    except history.HistoryError as exc:
        error(str(exc), exc.hint)
        raise typer.Exit(1) from exc
    word = "Encrypted" if to_encrypted else "Decrypted"
    success(f"{word} {result.converted} chat{'s' if result.converted != 1 else ''}")
    if result.skipped:
        form = "encrypted" if to_encrypted else "plain"
        hint(f"  {result.skipped} already {form}, left as they are.")
    if result.failed:
        error(
            f"Couldn't convert {len(result.failed)} chat{'s' if len(result.failed) != 1 else ''}; "
            "they were left unchanged.",
            "; ".join(f"{name}: {why}" for name, why in result.failed[:5]),
        )
        raise typer.Exit(1)


key_app = typer.Typer(
    help="Back up or restore the key that protects encrypted chats.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
history_app.add_typer(key_app, name="key")


@key_app.command("export")
def history_key_export(
    source: str = typer.Option(
        "auto",
        "--from",
        help="auto: the key in use (KUNJI_CHAT_KEY wins). keychain: the stored key.",
    ),
) -> None:
    """Print the chat key so you can back it up. Anyone with it can read your encrypted chats."""
    if source not in ("auto", "keychain"):
        error(f"Unknown source '{source}'.", "Use --from keychain, or leave it out.")
        raise typer.Exit(1)
    try:
        text = keystore.export_chat_key(from_keychain=source == "keychain")
    except KeyStoreError as exc:
        error(str(exc), exc.hint)
        raise typer.Exit(1) from exc
    warn(
        "Anyone with this key can read your encrypted chats. Keep it somewhere safe and private.",
        "Without it your encrypted chats can't be opened.",
    )
    print(text)


@key_app.command("import")
def history_key_import(
    key: str = typer.Argument(None, help="The key (leave out to type or pipe it in)."),
    force: bool = typer.Option(
        False, "--force", help="Replace a different key already in the keychain."
    ),
) -> None:
    """Restore the chat key from a backup."""
    if key is None:
        key = typer.prompt("Chat key", hide_input=True)
    try:
        keystore.import_chat_key(key, replace=force)
    except KeyStoreError as exc:
        error(str(exc), exc.hint)
        raise typer.Exit(1) from exc
    success("Chat key saved to the keychain")


@key_app.command("delete")
def history_key_delete(
    yes: bool = typer.Option(False, "--yes", "-y", help="Don't ask for confirmation."),
) -> None:
    """Remove the chat key from the keychain. Encrypted chats can't be opened without it."""
    try:
        stored = keystore.chat_key_in_keychain()  # the env override doesn't hide it
    except KeyStoreError as exc:
        error(str(exc), exc.hint)
        raise typer.Exit(1) from exc
    if not stored:
        hint("There is no chat key in the keychain.")
        return
    warn(
        "Without the key, encrypted chats can't be opened. Back it up first: "
        "kunji history key export",
        "Or turn them back into plain files first: kunji history decrypt",
    )
    if not yes:
        require_interactive("Confirmation", "Use: kunji history key delete --yes")
        from kunji.ui.input import confirm

        if not confirm("Delete the chat key?", default=False):
            raise typer.Exit(1)
    try:
        keystore.delete_chat_key()
    except KeyStoreError as exc:
        error(str(exc), exc.hint)
        raise typer.Exit(1) from exc
    success("Chat key deleted")
    _warn_locked()


@history_app.command("delete")
def history_delete(
    chat_id: str = typer.Argument(None, help="Chat id to delete."),
    everything: bool = typer.Option(False, "--all", help="Delete every saved chat."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Don't ask for confirmation."),
) -> None:
    """Delete one saved chat, or all of them."""
    from kunji import history

    if everything:
        if not yes:
            require_interactive("Confirmation", "Use: kunji history delete --all --yes")
            from kunji.ui.input import confirm

            if not confirm("Delete ALL saved chats? This can't be undone.", default=False):
                raise typer.Exit(1)
        all_dirty: list[bool] = []
        success(f"Deleted {history.delete_all(all_dirty)} chats")
        if all_dirty:
            _warn_index_dirty()
        return
    if not chat_id:
        error("Which chat?", "Usage: kunji history delete <id>   or   --all")
        raise typer.Exit(2)
    dirty: list[bool] = []
    record = history.delete(chat_id, dirty)
    success(f"Deleted chat {record.id}", record.title)
    if dirty:
        _warn_index_dirty()


@history_app.command("prune")
def history_prune(
    older_than: str = typer.Option(
        ..., "--older-than", help="Delete chats not used for this long: 7d, 4w, 6m (30 days), 1y."
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Don't ask for confirmation."),
) -> None:
    """Delete saved chats that have had no new messages for a while."""
    from kunji import history

    try:
        seconds = history.parse_duration(older_than)
    except history.HistoryError as exc:
        error(str(exc), exc.hint)
        raise typer.Exit(2) from exc
    old = history.older_than(seconds)  # only these are deleted, even if asked later
    if not old:
        console.print(f"No chats older than {older_than}.")
        return
    count = f"{len(old)} saved chat{'s' if len(old) != 1 else ''}"
    first = time.strftime("%d %b %Y", time.localtime(old[0].record.updated))
    last = time.strftime("%d %b %Y", time.localtime(old[-1].record.updated))
    span = first if first == last else f"{first} to {last}"
    console.print(f"{count} with no activity for {older_than} (last used {span}).")
    if not yes:
        require_interactive(
            "Confirmation", f"Use: kunji history prune --older-than {older_than} --yes"
        )
        from kunji.ui.input import confirm

        if not confirm(f"Delete {count}? This can't be undone.", default=False):
            raise typer.Exit(1)
    result = history.prune(old)
    success(f"Deleted {result.deleted} chat{'s' if result.deleted != 1 else ''}")
    if not result.index_clean:
        _warn_index_dirty()
    if result.skipped:
        hint(f"  Kept {result.skipped} that changed while pruning.")
    if result.failed:
        why = "; ".join(sorted({reason for _, reason in result.failed}))
        error(
            f"Couldn't delete {len(result.failed)} chat{'s' if len(result.failed) != 1 else ''}.",
            why,
        )
        raise typer.Exit(1)


# Usage & budget -----------------------------------------------------------------


def _json_number(value: float) -> float | None:
    return round(value, 8) if math.isfinite(value) else None


def _usage_json(days: int, rows: list[ledger.Row], today_usd: float) -> dict:
    return {
        "days": days,
        "totals": {
            "requests": sum(r.requests for r in rows),
            "input_tokens": sum(r.input_tokens for r in rows),
            "output_tokens": sum(r.output_tokens for r in rows),
            "cost_usd": _json_number(sum(r.cost_usd for r in rows)),
            "today_usd": _json_number(today_usd),
            "unknown_cost_requests": sum(r.unknown_cost for r in rows),
        },
        "models": [
            {
                "provider": r.provider,
                "model": r.model,
                "requests": r.requests,
                "input_tokens": r.input_tokens,
                "output_tokens": r.output_tokens,
                "cost_usd": _json_number(r.cost_usd),
                "unknown_cost_requests": r.unknown_cost,
            }
            for r in rows
        ],
    }


def _csv_text(value: object) -> str:
    """Stop spreadsheets from running a cell as a formula.

    Guards values starting with =, +, - or @, a tab or carriage return, or
    leading whitespace followed by one of those (some importers trim first).
    """
    text = str(value)
    if text[:1] in ("\t", "\r") or text.lstrip()[:1] in ("=", "+", "-", "@"):
        return "'" + text
    return text


def _usage_csv(
    days: int, cfg: Config, provider: str | None = None, model: str | None = None
) -> bytes:
    currency = str(cfg.get("display.currency", "USD")).upper()
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(
        [
            "time",
            "provider",
            "model",
            "input_tokens",
            "output_tokens",
            "cost_usd",
            f"cost_{currency}",
            "estimated",
        ]
    )
    for item in sorted(
        ledger.entries(ledger.window_start(days), provider, model),
        key=lambda i: float(i.get("ts", 0)),
    ):
        ts = datetime.fromtimestamp(float(item.get("ts", 0))).astimezone()
        cost = item.get("cost")
        usd = None if cost is None or not math.isfinite(float(cost)) else float(cost)
        writer.writerow(
            [
                ts.isoformat(timespec="seconds"),
                _csv_text(item.get("provider", "")),
                _csv_text(item.get("model", "")),
                int(item.get("in") or 0),
                int(item.get("out") or 0),
                "" if usd is None else f"{usd:.8f}".rstrip("0").rstrip("."),
                "" if usd is None else f"{to_display(cfg, usd):.6f}".rstrip("0").rstrip("."),
                "true" if item.get("est") else "false",
            ]
        )
    return buf.getvalue().encode("utf-8")


BAR_WIDTH = 20


def _usage_bar(value: float, peak: float) -> str:
    """Bar of ▇ blocks scaled to the busiest day; any non-zero day gets at least one block."""
    if value <= 0 or peak <= 0:
        return ""
    return "▇" * max(1, round(BAR_WIDTH * value / peak))


def _usage_filters(provider: str | None, model: str | None) -> tuple[str | None, str | None]:
    """Clean up --provider and --model; an unknown provider id is an error."""
    provider = (provider or "").strip().lower() or None
    model = (model or "").strip() or None
    if provider:
        get_spec(load_config(), provider)
    return provider, model


def _usage_empty(provider: str | None, model: str | None) -> str:
    return "No usage matches those filters." if provider or model else "No usage yet."


def _usage_filter_text(provider: str | None, model: str | None) -> str:
    parts = ([f"provider {provider}"] if provider else []) + ([f"model {model}"] if model else [])
    return "".join(f" · {part}" for part in parts)


def _usage_by_day(days: int, provider: str | None = None, model: str | None = None) -> None:
    cfg = load_config()
    rows_data = ledger.daily(days, provider, model)
    costs = [r.cost_usd for r in rows_data]
    # With no known prices at all, scale the bar by request count instead.
    by_cost = any(c > 0 for c in costs)
    peak = max(costs) if by_cost else max((r.requests for r in rows_data), default=0)

    def bar(r) -> str:
        if not by_cost:
            return _usage_bar(r.requests, peak)
        # Free or unpriced days still show one block so they differ from empty days.
        return _usage_bar(r.cost_usd, peak) or ("▇" if r.requests > 0 else "")

    # A filter that matches nothing shows the "no usage" notice, not a table of empty days.
    no_match = bool(provider or model) and not any(r.requests for r in rows_data)
    shown = [] if no_match else rows_data
    rows = [
        [
            r.day.isoformat(),
            f"{r.requests:,}",
            f"{r.input_tokens + r.output_tokens:,}",
            fmt_money(cfg, r.cost_usd) + (" +?" if r.unknown_cost else ""),
            Text(bar(r), style="k.accent"),
        ]
        for r in shown
    ]
    get_console().print(
        ResponsiveTable(
            [
                Column("Date", min_width=10),
                Column("Requests", priority=2, min_width=8, justify="right"),
                Column("Tokens", priority=3, min_width=8, justify="right"),
                Column("Cost", min_width=8, justify="right"),
                Column("Trend", priority=5, min_width=BAR_WIDTH),
            ],
            rows,
            title=f"Usage by day · last {days} day{'s' if days != 1 else ''}"
            + _usage_filter_text(provider, model),
            empty=_usage_empty(provider, model),
        )
    )
    total = sum(costs)
    get_console().print(
        Strip(
            [
                ("Total", fmt_money(cfg, total), 0),
                ("Today", fmt_money(cfg, ledger.spent_today_usd(provider, model)), 1),
                ("Requests", f"{sum(r.requests for r in rows_data):,}", 2),
            ],
            title="Totals",
        )
    )
    if any(r.unknown_cost for r in rows_data):
        hint(
            "  +? = some requests had no known price. Set one: "
            'kunji config set pricing."provider:model" ... (see docs/CONFIG.md)'
        )


@app.command("usage")
def usage_cmd(
    days: int = typer.Option(7, "--days", "-d", help="How many days to include."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON for scripts (costs in USD)."),
    as_csv: bool = typer.Option(
        False, "--csv", help="Print one CSV row per request for spreadsheets."
    ),
    by: str = typer.Option("model", "--by", help="Group rows by 'model' or by 'day'."),
    provider: str = typer.Option(None, "--provider", help="Only this provider, e.g. groq."),
    model: str = typer.Option(None, "--model", help="Only this model id, e.g. gpt-4o-mini."),
) -> None:
    """Tokens and cost per model or per day (tracked locally, never uploaded)."""
    days = max(days, 1)
    provider, model = _usage_filters(provider, model)
    by = by.strip().lower()
    if by not in ("model", "day"):
        error(f"Unknown --by value '{by}'.", "Use --by model or --by day.")
        raise typer.Exit(2)
    if by == "day" and (as_json or as_csv):
        error("--by day works with the table only, not --json or --csv.")
        raise typer.Exit(2)
    if as_csv and as_json:
        error("Use either --csv or --json, not both.")
        raise typer.Exit(2)
    if as_csv:
        sys.stdout.flush()
        sys.stdout.buffer.write(_usage_csv(days, load_config(), provider, model))
        sys.stdout.buffer.flush()
        return
    if by == "day":
        _usage_by_day(days, provider, model)
        return
    rows_data = ledger.summary(days, provider, model)
    if as_json:
        payload = _usage_json(days, rows_data, ledger.spent_today_usd(provider, model))
        print(json.dumps(payload, indent=2, allow_nan=False))
        return
    cfg = load_config()
    rows = [
        [
            r.provider,
            r.model,
            f"{r.requests:,}",
            f"{r.input_tokens:,}",
            f"{r.output_tokens:,}",
            fmt_money(cfg, r.cost_usd) + (" +?" if r.unknown_cost else ""),
        ]
        for r in rows_data
    ]
    console.print(
        ResponsiveTable(
            [
                Column("Provider", priority=1, min_width=8),
                Column("Model", min_width=12, ratio=1),
                Column("Requests", priority=3, min_width=8, justify="right"),
                Column("In tok", priority=4, min_width=8, justify="right"),
                Column("Out tok", priority=4, min_width=8, justify="right"),
                Column("Cost", min_width=8, justify="right"),
            ],
            rows,
            title=f"Usage · last {days} day{'s' if days != 1 else ''}"
            + _usage_filter_text(provider, model),
            empty=_usage_empty(provider, model),
        )
    )
    total = sum(r.cost_usd for r in rows_data)
    console.print(
        Strip(
            [
                ("Total", fmt_money(cfg, total), 0),
                ("Today", fmt_money(cfg, ledger.spent_today_usd(provider, model)), 1),
                ("Requests", f"{sum(r.requests for r in rows_data):,}", 2),
            ],
            title="Totals",
        )
    )
    if any(r.unknown_cost for r in rows_data):
        hint(
            "  +? = some requests had no known price. Set one: "
            'kunji config set pricing."provider:model" ... (see docs/CONFIG.md)'
        )


@budget_app.command("set")
def budget_set(
    scope: str = typer.Argument(..., help="Provider id, or 'all' for every provider combined."),
    amount: float = typer.Argument(..., help="Daily limit in your display currency."),
) -> None:
    """Set a daily limit. Kunji warns at 80% and blocks at 100%."""
    cfg = load_config()
    if scope != "all":
        get_spec(cfg, scope)
    if amount <= 0:
        error("The amount must be greater than 0.")
        raise typer.Exit(2)
    cfg.set(f"budget.daily.{scope}", amount)
    cfg.save()
    success(f"Daily budget for {scope}: {fmt_money(cfg, None, display_amount=amount)}")


@budget_app.command("show")
def budget_show(
    as_json: bool = typer.Option(False, "--json", help="Print JSON for scripts."),
) -> None:
    """Show today's spend against each limit."""
    from kunji.catalog import to_display

    cfg = load_config()
    rows = []
    budgets = []
    for scope, limit in (cfg.get("budget.daily") or {}).items():
        spent = to_display(cfg, ledger.spent_today_usd(None if scope == "all" else scope))
        limit = float(limit)
        state = "block" if spent >= limit else "warn" if spent >= limit * ledger.WARN_AT else "ok"
        if as_json:
            budgets.append(
                {
                    "scope": scope,
                    "limit": _json_number(limit),
                    "spent": _json_number(spent),
                    "state": state,
                }
            )
            continue
        rows.append(
            [
                scope,
                fmt_money(cfg, None, display_amount=spent),
                fmt_money(cfg, None, display_amount=limit),
                status_text({"block": "BLOCKED", "warn": "NEAR LIMIT", "ok": "OK"}[state]),
            ]
        )
    if as_json:
        currency = str(cfg.get("display.currency", "USD")).upper()
        print(json.dumps({"currency": currency, "budgets": budgets}, indent=2, allow_nan=False))
        return
    console.print(
        ResponsiveTable(
            [
                Column("Scope", min_width=8),
                Column("Spent today", priority=1, min_width=10, justify="right"),
                Column("Limit", min_width=8, justify="right"),
                Column("Status", min_width=7),
            ],
            rows,
            title="Budgets",
            empty="No budgets set. Example: kunji budget set openai 2",
        )
    )


@budget_app.command("clear")
def budget_clear(scope: str = typer.Argument(..., help="Provider id or 'all'.")) -> None:
    """Remove a daily limit."""
    cfg = load_config()
    if cfg.unset(f"budget.daily.{scope}"):
        cfg.save()
        success(f"Removed budget for {scope}")
    else:
        hint(f"No budget set for {scope}.")


# Config -------------------------------------------------------------------------


@config_app.command("path")
def config_path_cmd() -> None:
    """Where kunji keeps its files."""
    from kunji.config import cache_dir

    console.print(
        Card(
            [
                ("Config", str(config_path())),
                ("Data", str(data_dir())),
                ("Cache", str(cache_dir())),
            ],
            title="Paths",
        )
    )


@config_app.command("show")
def config_show() -> None:
    """Print the current settings (contains no API keys)."""
    import tomli_w

    cfg = load_config()
    data = copy.deepcopy(cfg.data)
    data = redact_value(data)  # a hand-edited proxy may hold a password
    console.print(
        Frame(
            Syntax(
                tomli_w.dumps(data),
                "toml",
                theme=palette().syntax_theme,
                background_color="default",
                word_wrap=True,
            ),
            title="config.toml",
        )
    )


@config_app.command("get")
def config_get(key: str = typer.Argument(..., help="Dotted key, e.g. display.currency")) -> None:
    """Read one setting."""
    value = load_config().get(key)
    if value is None:
        error(f"{key} is not set.")
        raise typer.Exit(1)
    console.print(str(redact_value(value)))


@config_app.command("set")
def config_set(key: str = typer.Argument(...), value: str = typer.Argument(...)) -> None:
    """Change a setting, e.g. [dim]kunji config set display.currency INR[/]"""
    root = key.split(".", 1)[0]
    if root not in DEFAULTS:
        error(f"Unknown setting '{root}'.", "Known: " + ", ".join(sorted(DEFAULTS)))
        raise typer.Exit(2)
    cfg = load_config()
    keep_text = root == "default_model" or key.startswith("aliases.") or key == "chat.reasoning"
    parsed = value if keep_text else coerce(value)
    try:
        validate_setting(key, parsed)
    except ConfigError as exc:
        error(str(exc))
        raise typer.Exit(2) from exc
    if key == "chat.encrypt" and parsed is True and not _prepare_encryption():
        raise typer.Exit(1)
    cfg.set(key, parsed)
    cfg.save()
    if key == "chat.encrypt":
        _after_encrypt_setting(parsed)
    if key == "display.theme":
        apply_theme(str(parsed))
    if key == "display.language":
        set_language(parsed)
    if key == "display.plain":
        set_plain_setting(parsed)
    success(f"{key} = {cfg.get(key)!r}")
    if key.startswith("aliases.") and key[len("aliases.") :] in all_specs(cfg):
        warn(
            f"'{key[len('aliases.') :]}' is also a provider id, so the provider wins "
            "and this alias is never used.",
            "Pick another alias name.",
        )


def _prepare_encryption() -> bool:
    """Make sure there is a chat key before chat.encrypt is turned on. False if there can't be."""
    try:
        keystore.create_chat_key()
    except KeyStoreError as exc:
        error(f"Can't turn on chat encryption. {exc}", exc.hint)
        return False
    return True


def _after_encrypt_setting(on: object) -> None:
    from kunji import history

    if on:
        if not history.drop_index():  # chat text in plain SQLite; search reads the chats instead
            _warn_index_dirty()
        hint("  New chats are encrypted. Encrypt the ones you have: kunji history encrypt")
        hint("  Back up the key (without it chats can't be opened): kunji history key export")
    else:
        hint("  Encrypted chats stay encrypted. Turn them back: kunji history decrypt")


@config_app.command("unset")
def config_unset(key: str = typer.Argument(...)) -> None:
    """Remove a setting (falls back to the default)."""
    cfg = load_config()
    if cfg.unset(key):
        cfg.save()
        success(f"Removed {key}")
    else:
        hint(f"{key} was not set.")


# Doctor & version ---------------------------------------------------------------


_IPV4 = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w]|\.\d)")
_IPV6 = re.compile(
    r"(?<![\w:])(?:(?:[0-9a-fA-F]{1,4}:){7}[0-9a-fA-F]{1,4}"
    r"|(?:[0-9a-fA-F]{1,4}:){0,6}[0-9a-fA-F]{0,4}::(?:[0-9a-fA-F]{1,4}:){0,6}[0-9a-fA-F]{0,4})(?![\w:])"
)
# Only at the start of a path (string start or after a non-path character), so
# /srv/data/home/config is left alone.
_USER_DIR = re.compile(
    r"""(?<![^\s"'=(\[<,;:])(?:/home/|/Users/|[A-Za-z]:[\\/]+Users[\\/]+)[^/\\\s"')\]>,;:]+""",
    re.IGNORECASE,
)


def _private(text: str) -> str:
    """Make text safe to paste into a public issue: ~ for home, no user names, no IPs."""
    home = str(Path.home())
    if len(home) > 1:
        text = text.replace(home, "~").replace(home.replace("\\", "/"), "~")
    text = _USER_DIR.sub("~", text)
    text = _IPV4.sub("<ip>", text)
    return _IPV6.sub("<ip>", text)


def add_plugin_check(cfg: Config, add: Callable[[DoctorCheck], None]) -> None:
    """The Plugins row: each installed provider plugin and whether it loaded."""
    if not plugins.enabled(cfg):
        add(DoctorCheck("plugins", "Plugins: off", "ok", "plugins.enabled is false"))
        return
    infos = plugin_infos(cfg)
    if not infos:
        return
    parts = []
    for i in infos:
        if i.status == LOADED:
            parts.append(f"{i.label} loaded")
        elif i.status == NOT_ALLOWED:
            parts.append(f"{i.label} not allowed (kunji config set plugins.allow ...)")
        else:
            parts.append(f"{i.label} {i.status}: {i.reason}")
    text = "; ".join(parts)
    if any(i.status in (FAILED, SKIPPED) for i in infos):
        add(
            DoctorCheck("plugins", "Plugins", "warn", text, mark="warn", json_detail=_private(text))
        )
    else:
        add(DoctorCheck("plugins", "Plugins", "ok", text, json_detail=_private(text)))


@dataclass
class DoctorCheck:
    name: str  # stable id used in JSON
    label: str  # what the live UI shows
    status: str  # "ok", "warn" or "fail"
    detail: str | None = None
    hint: str | None = None
    problem: bool = False  # counts towards a non-zero exit code
    mark: str = "ok"  # how the live UI draws it: "ok", "warn" or "err"
    json_detail: str | None = None  # replaces detail in --json (e.g. versions the label shows)


def _doctor_checks(
    cfg: Config,
    on_start: Callable[[str], None] | None = None,
    on_done: Callable[[DoctorCheck], None] | None = None,
) -> list[DoctorCheck]:
    """Run every doctor check once. Both the live UI and --json use this list.

    on_start(label) is called before a slow check runs; on_done(check) after each check.
    """
    checks: list[DoctorCheck] = []

    def add(check: DoctorCheck) -> None:
        checks.append(check)
        if on_done:
            on_done(check)

    def starting(label: str) -> None:
        if on_start:
            on_start(label)

    py = platform.python_version()
    add(DoctorCheck("python", f"Python {py}", "ok", json_detail=py))
    try:
        cfg.save()
        add(
            DoctorCheck(
                "config",
                "Config is writable",
                "ok",
                str(config_path()),
                json_detail=_private(str(config_path())),
            )
        )
    except OSError as exc:
        add(
            DoctorCheck(
                "config",
                "Config is not writable",
                "fail",
                str(exc),
                None,
                True,
                "warn",
                json_detail=_private(str(exc)),
            )
        )
    if keystore.configured_backend() == "file":
        path = keystore.keys_file()
        problem = None
        if path.exists() and os.name == "posix" and path.stat().st_mode & 0o077:
            problem = t("doctor.keys.file_perms", path=str(path))
        add(
            DoctorCheck(
                "keychain",
                t("doctor.keys.file_label"),
                "fail" if problem else "ok",
                problem,
                None,
                bool(problem),
                "warn",
                json_detail="encrypted file",
            )
        )
    elif keystore.backend_available():
        backend = keystore.backend_name()
        starting(f"Keychain: {backend}")
        try:
            try:
                keystore.set_key("kunji-doctor", "probe-value-123456")
                if keystore.get_key("kunji-doctor")[0] != "probe-value-123456":
                    raise RuntimeError("keychain readback did not match the stored value")
            finally:
                with contextlib.suppress(Exception):
                    keystore.delete_key("kunji-doctor")
            add(DoctorCheck("keychain", f"Keychain: {backend}", "ok", json_detail=backend))
        except Exception as exc:  # noqa: BLE001
            add(
                DoctorCheck(
                    "keychain",
                    f"Keychain: {backend}",
                    "fail",
                    _short(exc),
                    None,
                    True,
                    "err",
                    json_detail=_private(keystore.redact(_short(exc), "probe-value-123456")),
                )
            )
    else:
        add(
            DoctorCheck(
                "keychain",
                "No OS keychain found",
                "fail",
                None,
                t("doctor.keys.recommend_file"),
                True,
                "warn",
            )
        )
    configured = [
        pid
        for pid, spec in all_specs(cfg).items()
        if cfg.provider_entry(pid) or key_for(spec)[0] or (pid == "vertex" and vertex_env_set())
    ]
    if configured:
        add(DoctorCheck("providers", "Providers", "ok", ", ".join(configured)))
    else:
        add(
            DoctorCheck(
                "providers", "No providers yet", "warn", None, "run: kunji keys add", mark="warn"
            )
        )
    add_plugin_check(cfg, add)
    if "vertex" in configured:
        usable, how = describe_vertex_source(cfg)
        uses_file = credentials_source(cfg)[1] is not None
        add(
            DoctorCheck(
                "vertex_credentials",
                t("doctor.vertex.ok") if usable else t("doctor.vertex.fail"),
                "ok" if usable else "fail",
                how,
                None
                if usable
                else t("doctor.vertex.fix_file")
                if uses_file
                else t("doctor.vertex.fix"),
                not usable,
                "ok" if usable else "warn",
            )
        )
    if problem := cfg.proxy_problem():
        add(
            DoctorCheck(
                "proxy_setting",
                "network.proxy is not valid",
                "warn",
                f"it is ignored. {problem}",
                "fix it with: kunji config set network.proxy http://host:port",
                mark="warn",
            )
        )
    proxy_label, proxy_source = proxy_status(cfg.usable_proxy())
    if proxy_source:
        add(
            DoctorCheck(
                "proxy",
                f"Proxy: {proxy_label}",
                "ok",
                proxy_source,
                json_detail=_private(f"{proxy_label} ({proxy_source})"),
            )
        )
    else:
        add(DoctorCheck("proxy", "Proxy: none", "ok", json_detail="none"))
    if cfg.get("updates.check", True):
        starting("Checking for updates")
        latest = checkin.check_updates(cfg, force=True)
    else:
        latest = None
    if latest:
        add(
            DoctorCheck(
                "update",
                f"Update available: {latest}",
                "warn",
                None,
                "run: kunji upgrade",
                mark="warn",
                json_detail=f"{__version__}, latest {latest}",
            )
        )
    else:
        add(
            DoctorCheck(
                "version",
                f"kunji {__version__}",
                "ok",
                "up to date or offline",
                json_detail=f"{__version__}, up to date or offline",
            )
        )
    return checks


def _doctor_json(checks: list[DoctorCheck]) -> list[dict]:
    return [
        {
            "name": c.name,
            "status": c.status,
            "detail": c.json_detail or c.detail,
            "hint": c.hint,
        }
        for c in checks
    ]


@app.command()
def doctor(
    as_json: bool = typer.Option(
        False, "--json", help="Print the checks as JSON (safe to paste into bug reports)."
    ),
) -> None:
    """Check that everything kunji needs is working."""
    cfg = load_config()
    if as_json:
        checks = _doctor_checks(cfg)
        print(json.dumps(_doctor_json(checks), indent=2, allow_nan=False))
    else:
        with Steps() as steps:

            def start(label: str) -> None:
                steps.current = label
                steps.started = time.monotonic()

            def show(c: DoctorCheck) -> None:
                note = c.detail or c.hint or ""
                if c.mark == "ok":
                    steps.ok(c.label, note)
                elif c.mark == "warn":
                    steps.warn(c.label, note)
                else:
                    steps.fail(c.label, note)

            checks = _doctor_checks(cfg, on_start=start, on_done=show)
    if any(c.problem for c in checks):
        raise typer.Exit(1)


@app.command()
def upgrade(
    check: bool = typer.Option(False, "--check", help="Only check, don't install."),
) -> None:
    """Upgrade kunji to the newest version."""
    from kunji import upgrade as up

    cfg = load_config()
    with Steps() as steps:
        latest = steps.run(
            "Checking for a new version",
            checkin.check_updates,
            cfg,
            True,
            done=lambda v: f"{v} available" if v else "",
        )
    if not latest:
        success(f"You're on the latest version ({__version__})")
        return
    hint("  " + t("upgrade.whats_new_in", version=latest, url=up.changelog_url(latest)))
    if check:
        hint("  Upgrade with: kunji upgrade")
        return
    raise typer.Exit(up.start_upgrade(console))


@app.command()
def version() -> None:
    """Show version and update status."""
    cfg = load_config()
    latest = checkin.check_updates(cfg)
    console.print(
        Strip(
            [
                ("Version", __version__, 0),
                ("Latest", latest or "up to date", 1),
                ("Python", platform.python_version(), 2),
                ("System", f"{platform.system()} {platform.release()}", 3),
            ],
            title="kunji",
        )
    )


# Entry point --------------------------------------------------------------------


def _rewrite_prompt_shortcut(argv: list[str]) -> list[str]:
    """`kunji @commit ...` → `kunji run-prompt commit ...`, also after root flags (`--plain`)."""
    i = 1
    while i < len(argv) and argv[i] in ("--plain", "--verbose"):
        i += 1
    if i < len(argv) and argv[i].startswith("@") and len(argv[i]) > 1:
        return [*argv[:i], "run-prompt", argv[i][1:], *argv[i + 1 :]]
    return argv


def main() -> None:
    from kunji.attachments import AttachmentError
    from kunji.history import HistoryError
    from kunji.prompts import PromptError

    started = time.monotonic()
    sys.argv = _rewrite_prompt_shortcut(sys.argv)
    try:
        app()
    except (PromptError, HistoryError) as exc:
        error(str(exc), exc.hint)
        sys.exit(1)
    except AttachmentError as exc:
        error(str(exc))
        sys.exit(1)
    except ProviderError as exc:
        show_provider_error(exc)
        sys.exit(1)
    except KeyStoreError as exc:
        error(str(exc), exc.hint)
        sys.exit(1)
    except ConfigError as exc:
        error(str(exc), f"Fix or delete the file: {config_path()}")
        sys.exit(1)
    except BrokenPipeError:
        # Output was piped into something that closed early (e.g. `| head`).
        try:
            sys.stdout = open(os.devnull, "w")  # noqa: SIM115
        except OSError:
            pass
        sys.exit(0)
    except KeyboardInterrupt:
        if time.monotonic() - started > 0.2:
            get_console().print(Text("  cancelled", style="k.dim"))
        sys.exit(130)


if __name__ == "__main__":
    main()
