"""Read CHANGELOG.md (Keep a Changelog), check it, and render it for the website.

    python scripts/changelog.py            # check CHANGELOG.md, exit 1 and list problems if invalid

CHANGELOG.md is the only source. scripts/build_site.py uses `render_page` and `render_feed`
from here to write site/changelog/index.html and site/changelog/feed.xml.
"""

from __future__ import annotations

import datetime as dt
import html
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"
REPO = "https://github.com/testwithsuraj/kunji"
SITE = "https://kunji.iamsuraj.me/"

GROUPS = ("Added", "Changed", "Deprecated", "Removed", "Fixed", "Security")
VERSION = r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?"
RELEASE_RE = re.compile(rf"^## \[({VERSION})\] - (\d{{4}}-\d{{2}}-\d{{2}})$")
UNRELEASED_RE = re.compile(r"^## \[Unreleased\]$", re.I)


@dataclass
class Release:
    version: str  # "Unreleased" or "0.1.4"
    date: str | None = None
    summary: str = ""
    groups: dict[str, list[str]] = field(default_factory=dict)

    @property
    def released(self) -> bool:
        return self.date is not None


def parse(text: str) -> tuple[list[Release], list[str]]:
    """Return (releases newest first, problems). Problems are human-readable strings."""
    problems: list[str] = []
    releases: list[Release] = []
    current: Release | None = None
    group: str | None = None
    summary: list[str] = []
    lines = text.splitlines()
    if not lines or lines[0].strip() != "# Changelog":
        problems.append("line 1: the file must start with '# Changelog'")

    def close_summary() -> None:
        if current is not None and not current.summary:
            current.summary = " ".join(" ".join(summary).split())

    for n, line in enumerate(lines, 1):
        if line.startswith("## "):
            close_summary()
            summary = []
            group = None
            m = RELEASE_RE.match(line)
            if UNRELEASED_RE.match(line):
                current = Release("Unreleased")
            elif m:
                try:
                    dt.date.fromisoformat(m.group(2))
                except ValueError:
                    problems.append(f"line {n}: {m.group(2)} is not a real date")
                current = Release(m.group(1), m.group(2))
            else:
                problems.append(
                    f"line {n}: release heading must be '## [Unreleased]' or "
                    f"'## [X.Y.Z] - YYYY-MM-DD', got {line!r}"
                )
                current = None
                continue
            releases.append(current)
        elif line.startswith("### "):
            name = line[4:].strip()
            if current is None:
                problems.append(f"line {n}: '### {name}' is outside a release")
                continue
            if name not in GROUPS:
                problems.append(
                    f"line {n}: '### {name}' is not one of {', '.join(GROUPS)} in {current.version}"
                )
                group = None
                continue
            if name in current.groups:
                problems.append(f"line {n}: '### {name}' appears twice in {current.version}")
            group = name
            current.groups.setdefault(name, [])
        elif current is not None and group is None and line.strip():
            summary.append(line.strip())
        elif current is not None and group is not None:
            if line.startswith("- "):
                current.groups[group].append(line[2:].strip())
            elif line.startswith("  ") and current.groups[group]:
                current.groups[group][-1] += " " + line.strip()
            elif line.strip():
                problems.append(
                    f"line {n}: text under '### {group}' in {current.version} must be a "
                    "'- ' bullet (indent continuation lines)"
                )
    close_summary()
    problems += _check_structure(releases)
    return releases, problems


def _check_structure(releases: list[Release]) -> list[str]:
    problems = []
    if not releases:
        return ["no releases found"]
    if releases[0].version != "Unreleased":
        problems.append("the first release must be '## [Unreleased]'")
    seen: set[str] = set()
    previous: tuple[int, ...] | None = None
    for rel in releases:
        if rel.version in seen:
            problems.append(f"{rel.version} is listed twice")
        seen.add(rel.version)
        if not rel.released:
            continue
        key = tuple(int(x) for x in re.findall(r"\d+", rel.version.split("-")[0]))
        if previous is not None and key >= previous:
            problems.append(f"{rel.version} is out of order (newest release goes first)")
        previous = key
        if not any(rel.groups.values()):
            problems.append(f"{rel.version} has no changes listed")
    for rel in releases:
        for name, items in rel.groups.items():
            if not items:
                problems.append(f"'### {name}' in {rel.version} has no bullets")
    dates = [r.date for r in releases if r.date]
    if dates != sorted(dates, reverse=True):
        problems.append("release dates must not increase going down the file")
    return problems


def load(path: Path = CHANGELOG) -> list[Release]:
    releases, problems = parse(path.read_text(encoding="utf-8"))
    if problems:
        raise ValueError("invalid CHANGELOG.md:\n  " + "\n  ".join(problems))
    return releases


# Rendering -------------------------------------------------------------------------------


def inline(text: str) -> str:
    """Escape HTML, then turn `code`, **bold** and [links](url) into tags."""
    codes: list[str] = []

    def stash(m: re.Match[str]) -> str:
        codes.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"\x00{len(codes) - 1}\x00"

    esc = html.escape(re.sub(r"`([^`]+)`", stash, text), quote=False)
    esc = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", esc)
    # `esc` is already entity-escaped, so a destination only needs its quotes escaped.
    esc = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
        lambda m: f'<a href="{m.group(2).replace(chr(34), "&quot;")}">{m.group(1)}</a>',
        esc,
    )
    return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], esc)


def anchor(rel: Release) -> str:
    return "unreleased" if not rel.released else rel.version


def compare_url(releases: list[Release], i: int) -> str:
    rel = releases[i]
    older = next((r for r in releases[i + 1 :] if r.released), None)
    if rel.released and older is None:
        return f"{REPO}/releases/tag/v{rel.version}"
    base = f"v{older.version}" if older else "v0.1.0"
    head = f"v{rel.version}" if rel.released else "HEAD"
    return f"{REPO}/compare/{base}...{head}"


def format_date(iso: str) -> str:
    d = dt.date.fromisoformat(iso)
    return f"{d.day} {d.strftime('%B %Y')}"


def render_groups(rel: Release) -> str:
    out = []
    for name in GROUPS:
        items = rel.groups.get(name)
        if not items:
            continue
        lis = "".join(f"<li>{inline(i)}</li>" for i in items)
        out.append(
            f'<section class="cl-group"><h3><span class="cl-tag cl-{name.lower()}">{name}'
            f"</span></h3><ul>{lis}</ul></section>"
        )
    return "".join(out)


def render_page(releases: list[Release]) -> str:
    """The body of /changelog/ (the shared header and footer are added by build_site.py)."""
    cards = []
    for i, rel in enumerate(releases):
        if rel.released:
            assert rel.date
            title = f"<h2>{html.escape(rel.version)}</h2>"
            meta = f'<time datetime="{rel.date}">{format_date(rel.date)}</time>'
            badge = ""
            cls = "cl-card"
        else:
            title = "<h2>Unreleased</h2>"
            meta = "Not released yet. These changes are on main and will ship in the next version."
            badge = '<span class="cl-badge">Not released</span>'
            cls = "cl-card cl-next"
        summary = f'<p class="cl-summary">{inline(rel.summary)}</p>' if rel.summary else ""
        compare = f'<a class="cl-compare" href="{compare_url(releases, i)}">Compare on GitHub</a>'
        cards.append(
            f'<article class="{cls}" id="{anchor(rel)}">'
            f'<header><div class="cl-head">{title}{badge}'
            f'<a class="cl-link" href="#{anchor(rel)}" aria-label="Link to {rel.version}">#</a>'
            f'</div><p class="cl-meta">{meta}</p></header>'
            f"{summary}{render_groups(rel)}<footer>{compare}</footer></article>"
        )
    return (
        '<div class="wrap doc changelog">\n'
        "  <h1>Changelog</h1>\n"
        '  <p class="updated">Every kunji release, newest first. To update, run '
        "<code>kunji upgrade</code>. "
        '<a href="feed.xml">Subscribe with RSS</a> or '
        f'<a href="{REPO}/releases">see downloads on GitHub</a>.</p>\n  '
        + "\n  ".join(cards)
        + "\n</div>"
    )


def render_feed(releases: list[Release]) -> str:
    """An Atom feed of released versions, newest first."""
    released = [r for r in releases if r.released]
    updated = f"{released[0].date}T00:00:00Z" if released else "1970-01-01T00:00:00Z"
    entries = []
    for rel in released:
        link = f"{SITE}changelog/#{rel.version}"
        content = (rel.summary and f"<p>{inline(rel.summary)}</p>") + render_groups(rel)
        entries.append(
            "  <entry>\n"
            f"    <title>kunji {html.escape(rel.version)}</title>\n"
            f'    <link href="{link}"/>\n'
            f"    <id>{link}</id>\n"
            f"    <updated>{rel.date}T00:00:00Z</updated>\n"
            f'    <content type="html">{html.escape(content, quote=False)}</content>\n'
            "  </entry>"
        )
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<feed xmlns="http://www.w3.org/2005/Atom">\n'
        "  <title>kunji changelog</title>\n"
        "  <author><name>Kunji contributors</name></author>\n"
        f'  <link href="{SITE}changelog/feed.xml" rel="self"/>\n'
        f'  <link href="{SITE}changelog/"/>\n'
        f"  <id>{SITE}changelog/</id>\n"
        f"  <updated>{updated}</updated>\n" + "\n".join(entries) + "\n</feed>\n"
    )


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    path = Path(args[0]) if args else CHANGELOG
    _, problems = parse(path.read_text(encoding="utf-8"))
    if problems:
        print(f"{path.name} is not valid Keep a Changelog:")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"{path.name} is valid")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
