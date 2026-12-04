"""Command palette (Ctrl+K) for the chat prompt.

The matcher and item collection are plain functions so they can be tested without a terminal.
`open_palette` shows the fuzzy-search overlay (prompt_toolkit) and returns the chosen item.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from prompt_toolkit.application import Application, get_app
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.layout import HSplit, Layout, Window
from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl
from prompt_toolkit.layout.dimension import Dimension
from prompt_toolkit.styles import Style
from rich.cells import cell_len, set_cell_size

from kunji.i18n import t
from kunji.ui.theme import palette

Kind = Literal["command", "prompt", "model", "alias", "chat"]

MAX_ROWS = 8
SEPARATORS = "/:-_. @"

# Keys that do the same thing as a command, shown next to it.
SHORTCUTS: dict[str, str] = {
    "/exit": "ctrl+d",
}
# Commands that need something typed after them, so the palette inserts them instead of running.
NEEDS_ARGUMENT = {"/model", "/file"}


@dataclass(frozen=True)
class Item:
    kind: Kind
    label: str
    description: str
    text: str  # what is run or put in the input
    run: bool  # True: send `text` as if typed. False: put it in the input for editing
    shortcut: str = ""


def palette_available() -> bool:
    """False when there is no real terminal to draw on (pipes, `TERM=dumb`)."""
    if os.environ.get("TERM", "") == "dumb":
        return False
    return sys.stdin.isatty() and sys.stdout.isatty()


def fuzzy_score(query: str, text: str) -> int | None:
    """How well `query` matches `text` as a subsequence, or None when it does not match.

    Higher is better. Runs of consecutive letters and letters at the start of a word score more,
    gaps and late starts score less.
    """
    q = query.lower()
    s = text.lower()
    if not q:
        return 0
    score = 0
    pos = 0
    prev = -2
    for ch in q:
        found = s.find(ch, pos)
        if found < 0:
            return None
        if found == prev + 1:
            score += 6
        if found == 0 or s[found - 1] in SEPARATORS:
            score += 8
        score -= min(found - pos, 6) if prev >= 0 else min(found, 6)
        prev = found
        pos = found + 1
    if s.startswith(q):
        score += 20
    elif q in s:
        score += 10
    return score - len(s) // 20


def _item_score(query: str, item: Item) -> int | None:
    best = fuzzy_score(query, item.label)
    if best is not None:
        return best + 10
    return fuzzy_score(query, item.description)


def filter_items(items: Iterable[Item], query: str, limit: int | None = None) -> list[Item]:
    """Items that match `query`, best first. An empty query keeps the original order."""
    query = query.strip()
    if not query:
        out = list(items)
        return out if limit is None else out[:limit]
    scored: list[tuple[int, int, Item]] = []
    for index, item in enumerate(items):
        score = _item_score(query, item)
        if score is not None:
            scored.append((-score, index, item))
    scored.sort(key=lambda row: (row[0], row[1]))
    out = [row[2] for row in scored]
    return out if limit is None else out[:limit]


def collect_items(
    commands: Mapping[str, str],
    prompts: Mapping[str, str],
    model_refs: Iterable[str],
    aliases: Mapping[str, str] | None = None,
    chats: Iterable[tuple[str, str, str]] = (),
) -> list[Item]:
    """Everything the palette can list.

    `prompts` maps name to description. `aliases` maps alias to model. `chats` holds
    (id, title, model) of recent chats.
    """
    items: list[Item] = []
    for cmd, desc in commands.items():
        items.append(
            Item("command", cmd, desc, cmd, cmd not in NEEDS_ARGUMENT, SHORTCUTS.get(cmd, ""))
        )
    for name, desc in prompts.items():
        items.append(Item("prompt", f"@{name}", desc, f"@{name} ", False))
    alias_map = aliases or {}
    for name, target in alias_map.items():
        items.append(Item("alias", name, target, f"/model {name}", True))
    for ref in model_refs:
        if ref not in alias_map:
            items.append(Item("model", ref, t("palette.desc.model"), f"/model {ref}", True))
    for chat_id, title, model in chats:
        desc = t("palette.desc.chat", model=model.split(":", 1)[-1], id=chat_id)
        items.append(Item("chat", title or chat_id, desc, f"/history {title or chat_id}", True))
    return items


def _fit(text: str, width: int) -> str:
    if width <= 0:
        return ""
    if cell_len(text) <= width:
        return text
    return set_cell_size(text, max(width - 1, 0)) + "…" if width > 1 else "…"


def _pad(text: str, width: int) -> str:
    return text + " " * max(width - cell_len(text), 0)


def kind_label(kind: Kind) -> str:
    return {
        "command": t("palette.kind.command"),
        "prompt": t("palette.kind.prompt"),
        "model": t("palette.kind.model"),
        "alias": t("palette.kind.alias"),
        "chat": t("palette.kind.chat"),
    }[kind]


def render_rows(
    items: list[Item], selected: int, width: int, rows: int = MAX_ROWS
) -> StyleAndTextTuples:
    """The result list as styled fragments, `width` cells wide (works from 40 to 200)."""
    width = max(width, 20)
    if not items:
        return [("class:palette.empty", "  " + _fit(t("palette.empty"), width - 2))]
    start = max(0, min(selected - rows + 1 if selected >= rows else 0, len(items) - rows))
    shown = items[start : start + rows]
    show_kind = width >= 60
    label_w = min(max(cell_len(i.label) for i in shown), max(width // 2, 12))
    out: StyleAndTextTuples = []
    for offset, item in enumerate(shown):
        current = start + offset == selected
        base = "class:palette.current" if current else "class:palette.row"
        meta = "class:palette.current-meta" if current else "class:palette.meta"
        room = width - 2
        label = _fit(item.label, min(label_w, room))
        room -= max(label_w, cell_len(label))
        kind = ""
        if show_kind:
            kind = "  " + _pad(kind_label(item.kind), 7)
            room -= cell_len(kind)
        shortcut = ""
        if item.shortcut and room > 24:
            shortcut = item.shortcut
            room -= cell_len(shortcut) + 2
        desc = "  " + _fit(item.description, room - 2) if room > 8 else ""
        used = cell_len(desc)
        gap = " " * max(room - used, 0)
        out.append((base, ("❯ " if current else "  ") + _pad(label, label_w)))
        if kind:
            out.append((meta, kind))
        out.append((meta, desc))
        out.append((base, gap))
        if shortcut:
            out.append((meta, "  " + shortcut))
        out.append(("", "\n" if offset < len(shown) - 1 else ""))
    return out


def palette_style() -> Style:
    p = palette()
    return Style.from_dict(
        {
            "palette.title": f"{p.accent} bold",
            "palette.query": "",
            "palette.row": f"bg:{p.menu_bg} {p.menu_fg}",
            "palette.meta": f"bg:{p.menu_bg} {p.dim}",
            "palette.current": f"bg:{p.chip_bg} {p.chip_fg} bold",
            "palette.current-meta": f"bg:{p.menu_current_meta_bg} {p.chip_fg}",
            "palette.empty": p.dim,
            "palette.hint": p.dim,
        }
    )


def build_palette(items: list[Item], initial: str = "") -> Application[Item | None]:
    """The overlay as a prompt_toolkit Application. Enter returns the item, Esc returns None."""
    state = {"selected": 0}
    buf = Buffer(multiline=False)
    if initial:
        buf.text = initial
        buf.cursor_position = len(initial)

    def matches() -> list[Item]:
        return filter_items(items, buf.text)

    def on_change(_: Buffer) -> None:
        state["selected"] = 0

    buf.on_text_changed += on_change

    def width() -> int:
        try:
            return int(get_app().output.get_size().columns)
        except Exception:
            return 80

    def rows() -> StyleAndTextTuples:
        return render_rows(matches(), state["selected"], width())

    def hint_line() -> StyleAndTextTuples:
        return [("class:palette.hint", _fit(t("palette.hint"), width() - 1))]

    kb = KeyBindings()

    def move(step: int) -> None:
        found = matches()
        if found:
            state["selected"] = (state["selected"] + step) % len(found)

    @kb.add("up")
    @kb.add("c-p")
    def _up(event: KeyPressEvent) -> None:
        move(-1)

    @kb.add("down")
    @kb.add("c-n")
    @kb.add("tab")
    def _down(event: KeyPressEvent) -> None:
        move(1)

    @kb.add("enter")
    def _choose(event: KeyPressEvent) -> None:
        found = matches()
        event.app.exit(result=found[state["selected"]] if found else None)

    @kb.add("escape", eager=True)
    @kb.add("c-c")
    @kb.add("c-k")
    def _close(event: KeyPressEvent) -> None:
        event.app.exit(result=None)

    def prefix(line: int, wrap: int) -> StyleAndTextTuples:
        return [("class:palette.title", "❯ ")]

    layout = Layout(
        HSplit(
            [
                Window(
                    BufferControl(buf, focusable=True),
                    height=1,
                    get_line_prefix=prefix,
                ),
                Window(FormattedTextControl(rows), height=Dimension(min=1, max=MAX_ROWS)),
                Window(FormattedTextControl(hint_line), height=1),
            ]
        ),
        focused_element=buf,
    )
    return Application(
        layout=layout,
        key_bindings=kb,
        style=palette_style(),
        full_screen=False,
        erase_when_done=True,
    )


def open_palette(items: list[Item], initial: str = "") -> Item | None:
    return build_palette(items, initial).run()
