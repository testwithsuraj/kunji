"""`kunji ask --json-schema` / `--json`: JSON answers that are checked before they are printed."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import jsonschema
import jsonschema.validators
from jsonschema.exceptions import ValidationError

from kunji.i18n import t
from kunji.providers import Message
from kunji.providers.base import StructuredOutput

JSON_RULE = "Reply with a single JSON object only: no prose, no code fences."
EXIT_INVALID = 4


class SchemaError(Exception):
    """The schema file cannot be used."""


class InvalidAnswer(Exception):
    """The model's answer is still not valid after one retry."""


def load_schema(path: str) -> dict[str, Any]:
    try:
        text = Path(path).expanduser().read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise SchemaError(t("ask.json.schema_unreadable", path=path, error=exc)) from exc
    try:
        schema = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SchemaError(t("ask.json.schema_not_json", path=path, error=exc)) from exc
    if not isinstance(schema, dict):
        raise SchemaError(t("ask.json.schema_not_object", path=path))
    try:
        jsonschema.validators.validator_for(schema).check_schema(schema)
    except jsonschema.SchemaError as exc:
        raise SchemaError(t("ask.json.schema_invalid", path=path, error=exc.message)) from exc
    return schema


def _unfence(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.removesuffix("```").strip()
    return text


def _reject_constant(name: str) -> Any:
    raise ValueError(f"{name} is not allowed in JSON")


def _finite(value: Any) -> bool:
    """False if a number anywhere inside `value` is infinite or NaN (e.g. from `1e999`)."""
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, dict):
        return all(_finite(v) for v in value.values())
    if isinstance(value, list):
        return all(_finite(v) for v in value)
    return True


def _multiple_of(validator: Any, divisor: Any, instance: Any, schema: Any) -> Any:
    """`multipleOf` on decimal text, so 4.35 is a multiple of 0.01 (binary floats say no)."""
    if not validator.is_type(instance, "number"):
        return
    try:
        ok = Decimal(repr(instance)) % Decimal(repr(divisor)) == 0
    except (InvalidOperation, ZeroDivisionError):
        yield from jsonschema.Draft202012Validator.VALIDATORS["multipleOf"](
            validator, divisor, instance, schema
        )
        return
    if not ok:
        yield ValidationError(f"{instance!r} is not a multiple of {divisor!r}")


def check_answer(text: str, schema: dict[str, Any] | None) -> tuple[Any, str]:
    """(parsed JSON, "") when the answer is valid, else (None, what is wrong with it)."""
    try:
        value = json.loads(_unfence(text), parse_constant=_reject_constant)
    except ValueError as exc:  # includes json.JSONDecodeError
        return None, f"The answer is not valid JSON: {exc}"
    if not _finite(value):
        return None, "The answer is not valid JSON: a number is too large."
    if schema is None:
        if not isinstance(value, dict):
            return None, "The answer must be a JSON object."
        return value, ""
    base = jsonschema.validators.validator_for(schema)
    validator = jsonschema.validators.extend(base, {"multipleOf": _multiple_of})(schema)
    errors = sorted(validator.iter_errors(value), key=lambda e: list(map(str, e.absolute_path)))
    if errors:
        where = "/".join(str(p) for p in errors[0].absolute_path) or "(top level)"
        return None, f"The answer does not match the schema at {where}: {errors[0].message}"
    return value, ""


def ask_structured(
    run: Callable[[list[Message], StructuredOutput], str],
    content: Message,
    schema: dict[str, Any] | None,
) -> Any:
    """Ask once; if the answer is invalid, tell the model what is wrong and ask once more."""
    wanted = StructuredOutput(schema)
    messages = [content]
    text = run(messages, wanted)
    value, problem = check_answer(text, schema)
    if not problem:
        return value
    messages = [
        *messages,
        Message("assistant", text),
        Message("user", f"{problem}\nReply again with only the corrected JSON."),
    ]
    text = run(messages, wanted)
    value, problem = check_answer(text, schema)
    if problem:
        raise InvalidAnswer(problem)
    return value
