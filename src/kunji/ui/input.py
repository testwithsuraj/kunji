"""Interactive input: chat prompt (prompt_toolkit) and pickers (questionary)."""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterable, Iterator
from typing import Any

import questionary
from prompt_toolkit import PromptSession
from prompt_toolkit.completion import CompleteEvent, Completer, Completion, PathCompleter
from prompt_toolkit.document import Document
from prompt_toolkit.filters import is_searching
from prompt_toolkit.formatted_text import FormattedText
from prompt_toolkit.history import FileHistory, InMemoryHistory
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.styles import Style

from kunji.ui import palette as command_palette
from kunji.ui.theme import palette

SLASH_COMMANDS: dict[str, str] = {
    "/help": "Show commands and shortcuts",
    "/model": "Switch model, e.g. /model groq:llama-3.3-70b-versatile",
    "/models": "List models of the current provider (/models <filter>)",
    "/system": "Show or set the system prompt",
    "/cost": "Cost of this session and today",
    "/tokens": "Size of this conversation and what the next message costs to send",
    "/context": "Show which project instructions file (KUNJI.md / AGENTS.md) is loaded",
    "/file": "Attach a text file to your next message (/file clear to remove)",
    "/prompts": "List saved prompts; use one with @name <text>",
    "/history": "Recent saved chats (/history <text> to search)",
    "/retry": "Regenerate the last answer (/retry openai:gpt-4o: once with that model)",
    "/edit": "Edit your last message in $EDITOR and resend it",
    "/undo": "Remove your last question and its answer (repeat to go back further)",
    "/branch": "Save this chat and continue in a new copy, keeping the original",
    "/copy": "Copy the latest assistant response to the clipboard",
    "/new": "Start a new conversation",
    "/clear": "Start a new conversation (alias for /new)",
    "/save": "Export the conversation as a markdown file",
    "/exit": "Leave the chat (back to the menu if you came from it)",
    "/quit": "Leave the chat (alias for /exit)",
    "/q": "Leave the chat (alias for /exit)",
}


def prompt_style() -> Style:
    p = palette()
    return Style.from_dict(
        {
            "prompt": f"{p.accent} bold",
            "continuation": p.dim,
            "bottom-toolbar": f"noreverse {p.dim}",
            "bottom-toolbar.text": f"noreverse {p.dim}",
            "bar-ok": f"noreverse {p.accent}",
            "bar-warn": f"noreverse {p.warn}",
            "bar-error": f"noreverse {p.error}",
            "bar-empty": f"noreverse {p.border}",
            "completion-menu": f"bg:{p.menu_bg} {p.menu_fg}",
            "completion-menu.completion": f"bg:{p.menu_bg} {p.menu_fg}",
            "completion-menu.completion.current": f"bg:{p.chip_bg} {p.chip_fg}",
            "completion-menu.meta.completion": f"bg:{p.menu_bg} {p.dim}",
            "completion-menu.meta.completion.current": (f"bg:{p.menu_current_meta_bg} {p.chip_fg}"),
            "scrollbar.background": f"bg:{p.scrollbar_bg}",
            "scrollbar.button": f"bg:{p.border}",
        }
    )


def picker_style() -> questionary.Style:
    p = palette()
    return questionary.Style(
        [
            ("qmark", f"fg:{p.accent} bold"),
            ("question", "bold"),
            ("pointer", f"fg:{p.accent} bold"),
            ("highlighted", f"fg:{p.chip_fg} bg:{p.chip_bg}"),
            ("selected", f"fg:{p.accent}"),
            ("answer", f"fg:{p.accent} bold"),
            ("instruction", f"fg:{p.dim}"),
            ("text", ""),
            ("disabled", f"fg:{p.dim} italic"),
        ]
    )


class SlashCompleter(Completer):
    def __init__(
        self,
        model_refs: Callable[[], Iterable[str]],
        prompt_names: Callable[[], Iterable[str]] | None = None,
    ):
        self.model_refs = model_refs
        self.prompt_names = prompt_names or (lambda: [])
        self.paths = PathCompleter(expanduser=True)

    def get_completions(
        self, document: Document, complete_event: CompleteEvent
    ) -> Iterator[Completion]:
        text = document.text_before_cursor
        if "\n" in text:
            return
        if text.startswith("@") and " " not in text:
            for name in self.prompt_names():
                if name.startswith(text[1:].lower()):
                    yield Completion(f"@{name}", start_position=-len(text))
            return
        if text.startswith("/file ") and text[6:] != "clear":
            sub = Document(text[6:], len(text) - 6)
            yield from self.paths.get_completions(sub, complete_event)
            return
        if not text.startswith("/"):
            return
        if " " not in text:
            for cmd, desc in SLASH_COMMANDS.items():
                if cmd.startswith(text):
                    yield Completion(cmd, start_position=-len(text), display_meta=desc)
            return
        for prefix in ("/model ", "/retry "):
            if not text.startswith(prefix):
                continue
            arg = text[len(prefix) :]
            for ref in self.model_refs():
                if arg.lower() in ref.lower():
                    yield Completion(ref, start_position=-len(arg))


class PaletteRequested(Exception):
    """Ctrl+K was pressed. `text` is what was typed so far, so it can be put back."""

    def __init__(self, text: str = ""):
        super().__init__("command palette")
        self.text = text


def _bindings() -> KeyBindings:
    kb = KeyBindings()

    # While Ctrl+R search is active, Enter must reach prompt_toolkit's own search binding
    # (it puts the match in the input instead of sending it), so this binding steps aside.
    @kb.add("enter", filter=~is_searching)
    def _submit(event: KeyPressEvent) -> None:
        buf = event.current_buffer
        state = buf.complete_state
        if state and state.current_completion:
            buf.apply_completion(state.current_completion)
            return
        buf.validate_and_handle()

    @kb.add("escape", "enter")  # alt+enter / option+enter
    def _newline(event: KeyPressEvent) -> None:
        event.current_buffer.insert_text("\n")

    @kb.add("c-j")  # ctrl+j also inserts a newline (works in every terminal)
    def _newline2(event: KeyPressEvent) -> None:
        event.current_buffer.insert_text("\n")

    # Ctrl+K ends this prompt; the chat loop shows the palette and then prompts again. With no
    # real terminal (pipe, TERM=dumb) it does nothing, and /help still lists everything.
    # Not during Ctrl+R search: there the current buffer is the search query, not the draft.
    @kb.add("c-k", filter=~is_searching)
    def _palette(event: KeyPressEvent) -> None:
        if command_palette.palette_available():
            event.app.exit(exception=PaletteRequested(event.current_buffer.text))

    return kb


def chat_prompt(
    history_file: str | None,
    model_refs: Callable[[], Iterable[str]],
    toolbar: Callable[[], list[tuple[str, str]]],
    prompt_names: Callable[[], Iterable[str]] | None = None,
) -> PromptSession[str]:
    try:
        history = FileHistory(history_file) if history_file else InMemoryHistory()
    except OSError:
        history = InMemoryHistory()
    return PromptSession(
        history=history,
        completer=SlashCompleter(model_refs, prompt_names),
        complete_while_typing=True,
        key_bindings=_bindings(),
        multiline=True,
        style=prompt_style(),
        bottom_toolbar=lambda: FormattedText(toolbar()),
        prompt_continuation=lambda width, line_number, is_soft_wrap: [("class:continuation", "  ")],
        reserve_space_for_menu=6,
    )


PROMPT_MESSAGE = [("class:prompt", "› ")]


def interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def pick(message: str, choices: list[Any], default: Any = None) -> Any:
    return questionary.select(
        message,
        choices=choices,
        default=default,
        style=picker_style(),
        qmark="◆",
        pointer="❯",
        instruction="(↑/↓, enter)",
    ).ask()


def pick_or_type(message: str, choices: list[str], default: str = "") -> str | None:
    if not choices:
        text: str | None = questionary.text(
            message, default=default, style=picker_style(), qmark="◆"
        ).ask()
        return text
    answer: str | None = questionary.autocomplete(
        message,
        choices=choices,
        default=default,
        style=picker_style(),
        qmark="◆",
        match_middle=True,
        validate=lambda v: bool(v.strip()) or "Type a model name",
    ).ask()
    return answer


def secret(message: str) -> str | None:
    value: str | None = questionary.password(message, style=picker_style(), qmark="◆").ask()
    return value


def confirm(message: str, default: bool = True) -> bool:
    answer = questionary.confirm(message, default=default, style=picker_style(), qmark="◆").ask()
    return bool(answer)
