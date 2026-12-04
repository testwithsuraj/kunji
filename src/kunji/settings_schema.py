"""The settings shown in the full-screen Settings form.

Add a `Setting` to `SETTINGS` and it appears in the form, is validated, and is saved.
Rules that already exist in `config.validate_setting` are reused, not repeated here.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from kunji.config import DEFAULTS, Config, ConfigError, coerce, validate_setting
from kunji.ui.fullscreen_form import Field
from kunji.ui.theme import THEME_CHOICES, apply_theme

CURRENCY_SUGGESTIONS = "USD, INR, EUR, GBP, AED, JPY"


@dataclass(frozen=True)
class Setting:
    field: Field
    convert: Callable[[str], Any] = str  # text -> config value; raises ValueError if unusable


def _rate(raw: str) -> float:
    try:
        value = float(raw)
    except ValueError:
        raise ValueError("Enter a number, e.g. 84.5") from None
    if not math.isfinite(value) or value <= 0:
        raise ValueError("The rate must be above 0")
    return value


def _currency(raw: str) -> str:
    code = raw.strip().upper()
    if not (len(code) == 3 and code.isascii() and code.isalpha()):
        raise ValueError("Enter a 3-letter currency code, e.g. AED")
    return code


def _checked(key: str, convert: Callable[[str], Any]) -> Callable[[str], str | None]:
    def run(raw: str) -> str | None:
        try:
            value = convert(raw)
            validate_setting(key, value)
        except (ValueError, ConfigError) as exc:
            return str(exc)
        return None

    return run


def _coerced(raw: str) -> Any:
    return coerce(raw.strip())


def _text(key: str, label: str, help: str, convert: Callable[[str], Any] = str) -> Setting:
    return Setting(Field(key, label, "text", help, validate=_checked(key, convert)), convert)


SETTINGS: tuple[Setting, ...] = (
    _text(
        "display.currency",
        "Currency",
        f"Any 3-letter code, e.g. {CURRENCY_SUGGESTIONS}. Costs are shown in it.",
        _currency,
    ),
    _text(
        "display.usd_rate",
        "Rate per 1 USD",
        "How many units of your currency equal 1 US dollar. Ignored for USD.",
        _rate,
    ),
    Setting(
        Field(
            "display.theme",
            "Colour theme",
            "choice",
            "Dark or light text colours. Auto picks one from your terminal, else dark.",
            choices=THEME_CHOICES,
        )
    ),
    Setting(Field("chat.history", "Save chats", "bool", "Keep a copy of every chat on disk.")),
    Setting(
        Field(
            "chat.reasoning",
            "Reasoning",
            "choice",
            "How hard reasoning models think (off, low, medium, high). /think changes it per chat.",
            choices=("off", "low", "medium", "high"),
        )
    ),
    Setting(
        Field(
            "chat.save_thinking",
            "Save reasoning",
            "bool",
            "Keep the model's reasoning in saved chats. Off by default.",
        )
    ),
    _text(
        "chat.keep_days",
        "Delete chats after",
        "Days to keep saved chats. 0 keeps them for ever.",
        _coerced,
    ),
    _text(
        "chat.system_prompt",
        "System prompt",
        "Instructions sent at the start of every new chat. Leave empty for none.",
    ),
    Setting(
        Field("updates.check", "Update check", "bool", "Look for a new kunji release once a day.")
    ),
    Setting(
        Field(
            "network.catalog",
            "Price list",
            "bool",
            "Download the model price list so costs can be shown.",
        )
    ),
    Setting(
        Field(
            "chat.project_file",
            "Project instructions",
            "bool",
            "Add KUNJI.md or AGENTS.md from the current folder to the system prompt.",
        )
    ),
)


def _default(key: str) -> Any:
    node: Any = DEFAULTS
    for part in key.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node


def initial_values(cfg: Config) -> dict[str, Any]:
    """Current values for the form."""
    values: dict[str, Any] = {}
    for s in SETTINGS:
        raw = cfg.get(s.field.key, _default(s.field.key))
        if s.field.kind == "bool":
            values[s.field.key] = bool(raw)
        else:
            values[s.field.key] = "" if raw is None else str(raw)
    return values


def form_fields(cfg: Config) -> list[Field]:
    out = []
    for s in SETTINGS:
        f = s.field
        current = str(cfg.get(f.key, _default(f.key)))
        if f.kind == "choice" and current not in f.choices:
            f = Field(f.key, f.label, f.kind, f.help, f.choices + (current,), f.validate)
        out.append(f)
    return out


def apply(cfg: Config, edited: dict[str, Any]) -> list[str]:
    """Write the edited values to `cfg` and save once. Returns the keys that changed.

    Nothing is written when nothing changed. Raises ConfigError if a value is not valid or
    the file cannot be written; `cfg` is unchanged in that case.
    """
    converted: dict[str, Any] = {}
    for s in SETTINGS:
        key = s.field.key
        if key not in edited:
            continue
        value = edited[key] if s.field.kind != "text" else s.convert(str(edited[key]))
        validate_setting(key, value)
        converted[key] = value
    if converted.get("display.currency") == "USD" and "display.usd_rate" in converted:
        converted["display.usd_rate"] = 1.0
    changed = [k for k, v in converted.items() if cfg.get(k, _default(k)) != v]
    if not changed:
        return []
    # Save a copy first, so a failed save leaves the live settings (and chat pruning) untouched.
    updated = Config(copy.deepcopy(cfg.data), cfg.path)
    for key in changed:
        updated.set(key, converted[key])
    try:
        updated.save()
    except OSError as exc:
        raise ConfigError(f"Could not save settings: {exc}") from exc
    cfg.data = updated.data
    if "display.theme" in changed:
        apply_theme(str(converted["display.theme"]))
    return changed
