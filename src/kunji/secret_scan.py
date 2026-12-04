"""Look for likely secrets in a message before it leaves this computer.

Regex only, works offline. Detected values are never shown in full: use `Finding.masked`.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from rich.text import Text

from kunji import keystore
from kunji.attachments import Attachment
from kunji.config import Config
from kunji.i18n import t
from kunji.ui import Card

REDACTED = "[REDACTED]"
MIN_KNOWN_LENGTH = 8

PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Anthropic key", re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}")),
    ("OpenAI-style key", re.compile(r"sk-[A-Za-z0-9_\-]{20,}")),
    ("GitHub token", re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}")),
    ("GitHub token", re.compile(r"github_pat_[A-Za-z0-9_]{22,}")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Slack token", re.compile(r"xox[bp]-[A-Za-z0-9\-]{10,}")),
    ("Google API key", re.compile(r"AIza[0-9A-Za-z_\-]{35}")),
    (
        "Private key",
        re.compile(
            r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
            re.DOTALL,
        ),
    ),
    (
        "JSON Web Token",
        re.compile(r"eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"),
    ),
)


@dataclass(frozen=True)
class Finding:
    kind: str
    value: str
    source: str  # "message", "input", or a file name
    line: int
    start: int  # offset of `value` in the scanned text

    @property
    def masked(self) -> str:
        return keystore.mask(self.value)


def enabled(cfg: Config) -> bool:
    return cfg.get("security.secret_scan", True) is not False


def known_keys(cfg: Config) -> list[str]:
    """The user's own stored provider keys (long enough to match safely)."""
    from kunji.providers.registry import all_specs, key_for

    found: list[str] = []
    for spec in all_specs(cfg).values():
        value, _ = key_for(spec)
        if value and len(value) >= MIN_KNOWN_LENGTH and value not in found:
            found.append(value)
    return found


def scan(text: str, source: str, known: Iterable[str] = ()) -> list[Finding]:
    spans: list[tuple[int, int, str]] = []
    for kind, pattern in PATTERNS:
        spans += [(m.start(), m.end(), kind) for m in pattern.finditer(text)]
    for secret in known:
        if len(secret) < MIN_KNOWN_LENGTH:
            continue
        for m in re.finditer(re.escape(secret), text):
            spans.append((m.start(), m.end(), "Your stored API key"))
    # Overlapping spans become one finding that covers all of them, named after the earliest.
    spans.sort(key=lambda s: (s[0], -(s[1] - s[0])))
    merged: list[tuple[int, int, str]] = []
    for start, end, kind in spans:
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end), merged[-1][2])
        else:
            merged.append((start, end, kind))
    return [
        Finding(kind, text[start:end], source, text.count("\n", 0, start) + 1, start)
        for start, end, kind in merged
    ]


def scan_message(
    text: str, items: Sequence[Attachment], known: Iterable[str] = (), source: str = "message"
) -> list[Finding]:
    known = list(known)
    findings = scan(text, source, known)
    for a in items:
        if a.image is None:
            findings += scan(a.text, a.display, known)
    return findings


def redact_text(text: str, known: Iterable[str] = ()) -> str:
    found = scan(text, "", known)
    for f in reversed(found):
        text = text[: f.start] + REDACTED + text[f.start + len(f.value) :]
    return text


def redact_attachments(items: Sequence[Attachment], known: Iterable[str] = ()) -> list[Attachment]:
    known = list(known)
    return [
        a if a.image is not None else dataclasses.replace(a, text=redact_text(a.text, known))
        for a in items
    ]


def card(findings: Sequence[Finding]) -> Card:
    """What was found: where (source:line), what kind, and the masked value."""
    rows = [
        (f"{f.source}:{f.line}", Text.assemble(f.kind, "\n", (f.masked, "k.accent")))
        for f in findings
    ]
    return Card(rows, title=t("secrets.title"))
