"""Responsive building blocks.

Every component measures the terminal at render time (`options.max_width`), so
anything inside a Live view re-flows instantly when the window is resized, and
static output always fits the width the terminal had when it was printed.
Content is capped at `display.max_width` columns so it stays readable on very
wide screens.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from types import TracebackType
from typing import Any

from rich import box
from rich.cells import cell_len
from rich.console import (
    Console,
    ConsoleOptions,
    Group,
    JustifyMethod,
    RenderableType,
    RenderResult,
)
from rich.live import Live
from rich.markdown import Markdown
from rich.padding import Padding
from rich.panel import Panel
from rich.segment import Segment
from rich.spinner import Spinner
from rich.table import Table
from rich.text import Text

from kunji.i18n import t
from kunji.ui.theme import get_console, get_err_console, is_plain, palette

DEFAULT_MAX_WIDTH = 100
NARROW = 56

_max_width = DEFAULT_MAX_WIDTH


def set_max_width(value: int) -> None:
    global _max_width
    _max_width = max(40, int(value))


def fit(options: ConsoleOptions, cap: int | None = None) -> int:
    return max(20, min(options.max_width, cap or _max_width))


class Capped:
    """Render a child no wider than the cap (but never wider than the terminal)."""

    def __init__(self, renderable: RenderableType, cap: int | None = None):
        self.renderable = renderable
        self.cap = cap

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        yield from console.render(self.renderable, options.update(width=fit(options, self.cap)))


def chip(label: str) -> Text:
    return Text(f" {label} ", style="k.chip")


_STATUS_STYLES = {
    "k.ok": {"ACTIVE", "RUNNING", "OK", "READY", "KEY SET", "LOCAL", "ENV", "PASS", "DONE"},
    "k.warn": {"WARN", "RATE LIMITED", "NEAR LIMIT", "UPDATE", "SKIPPED", "UNVERIFIED"},
    "k.err": {"ERROR", "FAILED", "MISSING", "BLOCKED", "INVALID", "FAIL", "OFFLINE"},
}


def status_text(value: str) -> Text:
    upper = value.upper()
    for style, words in _STATUS_STYLES.items():
        if upper in words:
            return Text(value, style=style)
    return Text(value)


def _as_text(value: Any) -> Text:
    if isinstance(value, Text):
        return value
    return Text(str(value))


def _sentence(text: str) -> str:
    """`text` with a full stop added when it does not already end like a sentence."""
    text = text.strip()
    return text if not text or text[-1] in ".!?…:" else text + "."


def _labelled(label: str, value: Any) -> Text:
    """One `label: value` line, the plain-mode form of a table cell or card row."""
    return Text.assemble(f"{label}: ", _as_text(value))


class Card:
    """Key/value card. Two columns when wide, stacked label/value when narrow."""

    def __init__(
        self,
        rows: Sequence[tuple[str, Any]],
        title: str | None = None,
        footer: RenderableType | None = None,
        cap: int | None = None,
    ):
        self.rows = rows
        self.title = title
        self.footer = footer
        self.cap = cap

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        if is_plain():
            if self.title:
                yield Text(self.title)
            for label, value in self.rows:
                yield _labelled(label, value)
            if self.footer is not None:
                yield self.footer
            return
        width = fit(options, self.cap)
        narrow = width < NARROW
        parts: list[RenderableType] = []
        if self.title:
            parts += [chip(self.title), Text("")]
        if narrow:
            for i, (label, value) in enumerate(self.rows):
                if i:
                    parts.append(Text(""))
                parts.append(Text(label, style="k.label"))
                parts.append(_as_text(value))
        else:
            label_w = min(18, max((cell_len(k) for k, _ in self.rows), default=8) + 2)
            grid = Table.grid(padding=(0, 2))
            grid.add_column(style="k.label", width=label_w, no_wrap=True)
            grid.add_column(overflow="fold")
            for label, value in self.rows:
                grid.add_row(label, _as_text(value))
            parts.append(grid)
        if self.footer is not None:
            parts += [Text(""), self.footer]
        yield Panel(
            Group(*parts),
            box=box.SQUARE,
            border_style="k.border",
            padding=(0, 1) if narrow else (1, 2),
            width=width,
        )


class Frame:
    """A thin square border around anything, with an optional chip title."""

    def __init__(
        self,
        renderable: RenderableType,
        title: str | None = None,
        cap: int | None = None,
        width: int | None = None,
        height: int | None = None,
        padding: tuple[int, int] | None = None,
    ):
        self.renderable = renderable
        self.title = title
        self.cap = cap
        self.width = width  # exact width, for frames laid out in a grid (skips the cap)
        self.height = height  # exact height, so frames in a row can match
        self.padding = padding  # overrides the width-based default

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        if is_plain():
            if self.title:
                yield Text(self.title)
            yield self.renderable
            return
        width = self.width or fit(options, self.cap)
        narrow = width < NARROW
        body: RenderableType = self.renderable
        if self.title:
            body = Group(chip(self.title), Text(""), self.renderable)
        yield Panel(
            body,
            box=box.SQUARE,
            border_style="k.border",
            padding=self.padding or ((0, 1) if narrow else (1, 2)),
            width=width,
            height=self.height,
        )


@dataclass
class Column:
    header: str
    priority: int = 0  # 0 = always shown; higher numbers are hidden first on narrow screens
    min_width: int = 6
    justify: JustifyMethod = "left"
    ratio: int | None = None
    style: str | None = None


class ResponsiveTable:
    """Daytona-style list: header rule, no grid lines, optional highlighted row."""

    def __init__(
        self,
        columns: Sequence[Column],
        rows: Sequence[Sequence[Any]],
        selected: int | None = None,
        title: str | None = None,
        empty: str = "Nothing here yet.",
        cap: int | None = None,
        compact: bool = False,
    ):
        self.columns = list(columns)
        self.rows = rows
        self.selected = selected
        self.title = title
        self.empty = empty
        self.cap = cap
        self.compact = compact  # title in the border, no blank padding lines

    def natural_widths(self) -> list[int]:
        widths = []
        for i, col in enumerate(self.columns):
            longest = max((_as_text(r[i]).cell_len for r in self.rows if i < len(r)), default=0)
            widths.append(min(max(cell_len(col.header), longest, 1), 48))
        return widths

    def visible_columns(self, width: int) -> list[int]:
        pad = 2 if width >= NARROW else 1
        budget = width - 4
        natural = self.natural_widths()
        need = [
            (min(self.columns[i].min_width, natural[i]) if self.columns[i].ratio else natural[i])
            + pad * 2
            for i in range(len(self.columns))
        ]
        order = sorted(range(len(self.columns)), key=lambda i: (self.columns[i].priority, i))
        chosen: list[int] = []
        used = 0
        for i in order:
            if chosen and used + need[i] > budget:
                continue
            chosen.append(i)
            used += need[i]
        return sorted(chosen)

    def _plain_lines(self) -> RenderResult:
        """Every row as `Header: value` lines, a blank line between rows, nothing hidden."""
        if self.title:
            yield Text(self.title)
        if not self.rows:
            yield Text(self.empty)
            return
        for r, row in enumerate(self.rows):
            if r:
                yield Text("")
            for i, column in enumerate(self.columns):
                value = _as_text(row[i] if i < len(row) else "")
                if not value.plain:
                    continue
                yield _labelled(column.header, value) if column.header else value
            if r == self.selected:
                yield Text(t("plain.row.selected"))

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        if is_plain():
            yield from self._plain_lines()
            return
        width = fit(options, self.cap)
        narrow = width < NARROW
        if not self.rows:
            yield Frame(Text(self.empty, style="k.dim"), title=self.title, cap=self.cap)
            return
        cols = self.visible_columns(width)
        natural = self.natural_widths()
        table = Table(
            box=box.SIMPLE_HEAD,
            show_edge=False,
            header_style="k.dim",
            border_style="k.border",
            padding=(0, 1 if narrow else 2),
            expand=True,
        )
        for i in cols:
            c = self.columns[i]
            min_w = min(c.min_width, natural[i]) if c.ratio else natural[i]
            table.add_column(
                c.header,
                justify=c.justify,
                no_wrap=True,
                overflow="ellipsis",
                min_width=min(min_w, width // 2),
                ratio=c.ratio,
                style=c.style,
            )
        for r, row in enumerate(self.rows):
            cells = [row[i] if i < len(row) else "" for i in cols]
            if r == self.selected:
                table.add_row(
                    *[c.plain if isinstance(c, Text) else str(c) for c in cells], style="k.selected"
                )
            else:
                table.add_row(*[_as_text(c) for c in cells])
        if self.compact:
            yield Panel(
                table,
                box=box.SQUARE,
                border_style="k.border",
                padding=(0, 0),
                width=width,
                title=chip(self.title) if self.title else None,
                title_align="left",
            )
            return
        body: RenderableType = table
        if self.title:
            body = Group(chip(self.title), Text(""), table)
        yield Panel(
            body,
            box=box.SQUARE,
            border_style="k.border",
            padding=(0, 0) if narrow else (1, 1),
            width=width,
        )


class Strip:
    """One-row summary: labels as column headers, values underneath.

    Takes 5 lines instead of a tall card. On narrow terminals the lowest-priority
    columns are hidden first (priority 0 = always shown).

        Strip([("Provider", "Anthropic"), ("Model", "claude-sonnet"), ("State", ok, 0)],
              title="kunji chat")
    """

    def __init__(
        self, items: Sequence[tuple[Any, ...]], title: str | None = None, cap: int | None = None
    ):
        self.items = list(items)
        self.title = title
        self.cap = cap

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        columns, values = [], []
        for index, item in enumerate(self.items):
            label, value = item[0], item[1]
            priority = item[2] if len(item) > 2 else index
            columns.append(Column(label, priority=priority, min_width=4))
            values.append(value)
        yield ResponsiveTable(columns, [values], title=self.title, cap=self.cap, compact=True)


def fmt_elapsed(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes}m {secs:02d}s"


class Steps:
    """Live step list: a spinner while a step runs, then ✓ or ✗ with its duration.

    with Steps() as steps:
        models = steps.run("Verifying key", provider.list_models)
    """

    def __init__(self, console: Console | None = None):
        self.console = console or get_console()
        self.lines: list[Text] = []
        self.current: str | None = None
        self.started = 0.0
        self.spinner = Spinner("dots", style="k.accent")
        self.live: Live | None = None

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        yield from self.lines
        if self.current:
            grid = Table.grid(padding=(0, 1))
            grid.add_column(width=1, no_wrap=True)
            grid.add_column()
            grid.add_row(
                self.spinner,
                Text.assemble(
                    self.current, ("  " + fmt_elapsed(time.monotonic() - self.started), "k.dim")
                ),
            )
            yield grid

    def __enter__(self) -> Steps:
        if is_plain():  # no redrawing: each step prints one sentence when it starts and ends
            return self
        self.live = Live(self, console=self.console, refresh_per_second=12, transient=False)
        self.live.__enter__()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.current = None
        if self.live:
            self.live.refresh()
            self.live.__exit__(exc_type, exc, tb)
            if not self.console.is_terminal and self.lines:
                self.console.print()  # non-terminal Live output ends without a newline

    def _finish(self, label: str, ok: bool, note: str = "", style: str | None = None) -> None:
        elapsed = time.monotonic() - self.started
        if is_plain():
            name, took = label.rstrip(".…: "), fmt_elapsed(elapsed)
            if style:
                text = t("plain.step.warned", label=name, elapsed=took)
            elif ok:
                text = t("plain.step.done", label=name, elapsed=took)
            else:
                text = t("plain.step.failed", label=name, elapsed=took)
            if note:
                text += " " + _sentence(note)
            self.lines.append(Text(text))
            self.console.print(self.lines[-1])
            self.current = None
            return
        mark, mark_style = ("✓", "k.ok") if ok else ("✗", "k.err")
        if style:
            mark_style = style
            mark = "!"
        line = Text.assemble(
            (f"{mark} ", mark_style), label, ("  " + fmt_elapsed(elapsed), "k.dim")
        )
        if note:
            line.append(f"  {note}", style="k.dim" if ok else mark_style)
        self.lines.append(line)
        self.current = None
        if self.live:
            self.live.refresh()

    def run(
        self, label: str, fn: Callable[..., Any], *args: Any, done: str = "", **kwargs: Any
    ) -> Any:
        self.current = label
        self.started = time.monotonic()
        if is_plain():
            self.console.print(Text(t("plain.step.started", label=label.rstrip(".…: "))))
        try:
            result = fn(*args, **kwargs)
        except Exception as exc:
            self._finish(label, ok=False, note=_short(exc))
            raise
        note = done(result) if callable(done) else done
        self._finish(label, ok=True, note=note)
        return result

    def warn(self, label: str, note: str = "") -> None:
        if self.current is None:  # keep the timer of a step that is already running
            self.started = time.monotonic()
        self._finish(label, ok=False, note=note, style="k.warn")

    def ok(self, label: str, note: str = "") -> None:
        if self.current is None:  # keep the timer of a step that is already running
            self.started = time.monotonic()
        self._finish(label, ok=True, note=note)

    def fail(self, label: str, note: str = "") -> None:
        if self.current is None:  # keep the timer of a step that is already running
            self.started = time.monotonic()
        self._finish(label, ok=False, note=note)


def _short(exc: Exception, limit: int = 90) -> str:
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
    return text if len(text) <= limit else text[: limit - 1] + "…"


class Tail:
    """Render only the last lines that fit on screen (keeps live streaming smooth)."""

    def __init__(self, renderable: RenderableType, reserve: int = 2):
        self.renderable = renderable
        self.reserve = reserve

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        height = max(3, console.size.height - self.reserve)
        lines = console.render_lines(self.renderable, options.update(height=None), pad=False)
        for line in lines[-height:]:
            yield from line
            yield Segment.line()


SHIMMER_PERIOD = 1.8  # seconds for the light band to cross the word and come back around


def shimmer_text(text: str, now: float, period: float = SHIMMER_PERIOD) -> Text:
    """`text` with a soft light band (about 3 letters wide) sliding left to right.

    A pure function of `now`: the same time always gives the same styles, and the characters
    never change. The band starts and ends just outside the word so it glides in and out.
    """
    out = Text()
    shades = palette().shimmer  # read now so a theme switch is picked up
    reach = len(text) + 4  # 2 cells of lead-in and 2 of lead-out
    centre = (now % period) / period * reach - 2
    for i, char in enumerate(text):
        distance = abs(i - centre)
        grey = shades[2] if distance < 0.75 else shades[1] if distance < 1.75 else shades[0]
        out.append(char, style=grey)
    return out


class StreamView:
    """What you see while a model is answering."""

    def __init__(
        self,
        label: str = "Thinking",
        motion: bool = True,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.motion = motion  # display.motion; False keeps the label still
        self.clock = clock
        self.text = ""
        self.label = label
        self._countdown: int | None = None
        self.announce: Callable[[str], None] | None = None  # plain mode: say it, don't redraw
        self.started = clock()
        self.spinner = Spinner("dots", style="k.accent")
        self._answer = _LiveAnswer()

    @property
    def countdown(self) -> int | None:
        """Seconds left while waiting out a rate limit."""
        return self._countdown

    @countdown.setter
    def countdown(self, value: int | None) -> None:
        if value is not None and self._countdown is None and self.announce:
            self.announce(t("plain.rate_limited", seconds=value))
        self._countdown = value

    def _shimmers(self, console: Console) -> bool:
        """Off for display.motion = false, NO_COLOR, pipes and terminals without colour."""
        return (
            self.motion
            and console.is_terminal
            and not console.no_color
            and console.color_system is not None
        )

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        if not self.text:
            grid = Table.grid(padding=(0, 1))
            grid.add_column(width=1, no_wrap=True)
            grid.add_column()
            if self.countdown is not None:
                line = Text(
                    f"Rate limited, retrying in {self.countdown} s… (ctrl+c to skip)",
                    style="k.warn",
                )
            else:
                now = self.clock()
                elapsed = f" {fmt_elapsed(now - self.started)}"
                if self._shimmers(console):
                    word: Text = shimmer_text(f"{self.label}…", now)
                    word.append(elapsed, style="k.dim")
                else:
                    word = Text(f"{self.label}…{elapsed}", style="k.dim")
                line = Text.assemble(word, ("   ctrl+c to stop", "k.dim"))
            grid.add_row(self.spinner, line)
            yield grid
            return
        yield Tail(Capped(self._answer.update(self.text)))


@contextmanager
def _plain_wait(view: StreamView, console: Console) -> Iterator[None]:
    console.print(Text(t("plain.waiting")))
    view.announce = lambda message: console.print(Text(message))
    yield


def stream_live(view: StreamView, console: Console) -> AbstractContextManager[Any]:
    """The live "Thinking…" view, or in plain mode one sentence and no redrawing.

    Either way the finished answer is printed by the caller afterwards."""
    if is_plain():
        return _plain_wait(view, console)
    return Live(view, console=console, refresh_per_second=12, transient=True)


class _LiveAnswer:
    """The Markdown answer as it streams in, without re-rendering text that is already settled.

    The text is cut at blank lines outside code fences, where the next line starts a new top-level
    paragraph, heading, quote or fence. The blocks before the last cut are rendered once and
    their lines kept. Only the open block after it is rendered on each frame. If that block is a
    long unfinished code fence, only its last lines are drawn, which is all that is on screen.

    This is for the live view only. The final answer is printed with `answer()` on the full text.
    """

    def __init__(self) -> None:
        self.text = ""
        self._done = ""  # text[: len(_done)] is rendered into _lines
        self._lines: list[list[Segment]] = []
        self._width = 0
        self._defs = False  # a reference definition showed up: links in any block may need it

    def update(self, text: str) -> _LiveAnswer:
        self.text = text
        return self

    def _cut(self) -> int:
        """Index just after the last blank line that safely ends a block, at or past `_done`."""
        text = self.text
        pos = len(self._done)
        cut = pos
        fence: tuple[str, int] | None = None
        blank = False  # the previous line was blank, outside a fence
        head: str | None = None  # first line of the block being scanned
        while pos < len(text):
            end = text.find("\n", pos)
            if end < 0:
                break  # the last line may still grow, so it decides nothing
            line = text[pos:end]
            stripped = line.strip()
            if fence:
                if _closes_fence(line, fence):
                    fence = None
            elif not stripped:
                blank = True
            else:
                if blank and head is not None and _can_cut(head, line):
                    cut = pos
                if blank or head is None:
                    head = line
                blank = False
                fence = _opens_fence(line)
            pos = end + 1
        return cut

    def _tail_text(self, start: int, height: int) -> str:
        """Text from `start`; an unfinished code fence is trimmed to its last `height` lines."""
        rest = self.text[start:]
        lines = rest.split("\n")
        if len(lines) <= 3 * height:
            return rest
        fence = _opens_fence(lines[0])
        if not fence:
            return rest
        if any(_closes_fence(line, fence) for line in lines[1:-1]):
            return rest  # the fence closes inside this block
        return "\n".join([lines[0], *lines[-height:]])

    @staticmethod
    def _render(
        console: Console, options: ConsoleOptions, markdown_text: str, gap: bool
    ) -> list[list[Segment]]:
        """Render one block; `gap` puts the blank line Markdown leaves between two blocks first
        (unless the block, like a table, already starts with a blank line)."""
        lines = console.render_lines(answer(markdown_text), options, pad=False)
        if gap and not (lines and all(_is_blank(seg) for seg in lines[0])):
            lines = [
                *console.render_lines(Padding(Text(""), (0, 0, 0, 2)), options, pad=False),
                *lines,
            ]
        return lines

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        width = options.max_width
        height = max(3, console.size.height)
        if width != self._width or not self.text.startswith(self._done):
            self._done, self._lines, self._width, self._defs = "", [], width, False
        if not self._defs and _has_ref_def(self.text, len(self._done)):
            self._defs = True
            self._done, self._lines = "", []
        cut = 0 if self._defs else self._cut()
        if cut > len(self._done):
            block = self.text[len(self._done) : cut]
            self._lines += self._render(console, options, block, gap=bool(self._lines))
            self._done = self.text[:cut]
        start = len(self._done)
        tail = self._tail_text(start, height) if start < len(self.text) else ""
        lines = self._lines[-height:]
        if tail.strip():
            rendered = self._render(console, options, tail, gap=bool(self._lines))
            lines = [*lines, *rendered][-height:]
        for line in lines:
            yield from line
            yield Segment.line()


def _is_blank(segment: Segment) -> bool:
    return not segment.text.strip() and not (segment.style and segment.style.bgcolor)


_REF_DEF = re.compile(r" {0,3}\[[^\]]+\]:")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def _opens_fence(line: str) -> tuple[str, int] | None:
    """(character, length) of the code fence that `line` opens, if any."""
    match = _FENCE.match(line)
    if not match or (match[1][0] == "`" and "`" in match[2]):
        return None
    return match[1][0], len(match[1])


def _has_ref_def(text: str, start: int) -> bool:
    """True if a reference definition appears from `start` on, outside fenced code.

    `start` is a block boundary, so it is outside any fence."""
    fence: tuple[str, int] | None = None
    for line in text[start:].split("\n"):
        if fence:
            if _closes_fence(line, fence):
                fence = None
        elif _REF_DEF.match(line):
            return True
        else:
            fence = _opens_fence(line)
    return False


def _closes_fence(line: str, fence: tuple[str, int]) -> bool:
    """A closing fence repeats the opening character at least as many times, then only spaces."""
    match = _FENCE.match(line)
    return bool(
        match and match[1][0] == fence[0] and len(match[1]) >= fence[1] and not match[2].strip()
    )


_RULE = re.compile(r"^ {0,3}([-*_])( *\1){2,} *$")


def _can_cut(before: str, after: str) -> bool:
    """True if a block starting with `before` and a following one starting with `after` render
    the same apart from a blank line, whether the two are drawn together or on their own."""
    for line in (before, after):
        if line[0] in " \t\u3000><[=" or _RULE.match(line):
            return False  # indented, quote, html, reference, setext underline, rule
    return not after[0].isdigit() and after[0] not in "-*+"  # a list continues the one before


def answer(markdown_text: str) -> RenderableType:
    if is_plain():  # the raw Markdown reads fine aloud; rendered headings and rules do not
        return Text(markdown_text)
    return Padding(Markdown(markdown_text, code_theme=palette().code_theme), (0, 0, 0, 2))


# One-line messages ------------------------------------------------------------


def success(message: str, note: str = "") -> None:
    if is_plain():
        text = t("plain.success", message=_sentence(message))
        get_console().print(Text(text + (" " + _sentence(note) if note else "")))
        return
    line = Text.assemble(("✓ ", "k.ok"), message)
    if note:
        line.append(f"  {note}", style="k.dim")
    get_console().print(line)


def warn(message: str, hint: str = "") -> None:
    if is_plain():
        get_err_console().print(Text(t("plain.warning", message=_sentence(message)), "k.warn"))
        if hint:
            get_err_console().print(Text(_sentence(hint.strip())))
        return
    get_err_console().print(Text.assemble(("! ", "k.warn"), (message, "k.warn")))
    if hint:
        get_err_console().print(Text("  " + hint, style="k.dim"))


def error(message: str, hint: str = "") -> None:
    if is_plain():
        get_err_console().print(Text(t("plain.error", message=_sentence(message)), "k.err"))
        if hint:
            get_err_console().print(Text(_sentence(hint.strip())))
        return
    get_err_console().print(Text.assemble(("✗ ", "k.err"), (message, "k.err")))
    if hint:
        get_err_console().print(Text("  " + hint, style="k.dim"))


def hint(message: str) -> None:
    """Dim helper line; leading spaces become a hanging indent so wrapping stays aligned."""
    stripped = message.lstrip(" ")
    indent = len(message) - len(stripped)
    get_console().print(Capped(Padding(Text(stripped, style="k.dim"), (0, 0, 0, indent))))


def keys_line(pairs: Sequence[tuple[str, str]]) -> Text:
    """e.g.  enter send · alt+enter newline · ctrl+c stop"""
    text = Text()
    for i, (key, label) in enumerate(pairs):
        if i:
            text.append("  ·  ", style="k.dim")
        text.append(key)
        text.append(f" {label}", style="k.dim")
    return text


def form(
    title: str, fields: Sequence[tuple[str, str]], subtitle: str = "", active: int | None = 0
) -> Frame:
    """Read-only form view (used to review values before saving)."""
    if is_plain():
        lines: list[RenderableType] = [Text(subtitle)] if subtitle else []
        lines += [Text(f"{label}: {value}") for label, value in fields]
        return Frame(Group(*lines), title=title)
    parts: list[RenderableType] = []
    if subtitle:
        parts += [Text(subtitle, style="k.dim"), Text("═══", style="k.dim"), Text("")]
    for i, (label, value) in enumerate(fields):
        bar = Text("│ ", style="k.accent" if i == active else "k.border")
        parts.append(Text.assemble(bar, label))
        parts.append(Text.assemble(bar.copy(), ("> ", "k.accent"), value))
        parts.append(Text(""))
    if parts and isinstance(parts[-1], Text) and parts[-1].plain == "":
        parts.pop()
    return Frame(Group(*parts), title=title)
