"""Check the structure of the docs pages.

    python scripts/gen_docs.py && python scripts/check_docs.py

Every page under docs-site/src/content/docs/ must
  * have a non-empty `description` in its frontmatter,
  * open with a one-paragraph summary (not a heading, list, table or code block), and
  * show a copyable example (a fenced code block) before its first `##` heading.

Every page must also be in the sidebar in docs-site/astro.config.mjs, and every sidebar entry
must point at a page that exists. The landing page (index.mdx) is exempt from the opening check.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs-site" / "src" / "content" / "docs"
CONFIG = ROOT / "docs-site" / "astro.config.mjs"

NOT_A_PARAGRAPH = re.compile(r"^(#|```|~~~|\||<[A-Za-z]|:::|- |\* |\+ |\d+[.)] |>|!\[)")


def split_frontmatter(text: str) -> tuple[dict[str, str], str]:
    m = re.match(r"---\n(.*?)\n---\n", text, flags=re.S)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep and not line.startswith((" ", "\t")):
            meta[key.strip()] = value.strip().strip("\"'")
    return meta, text[m.end():]


def opening(body: str) -> list[str]:
    """Lines before the first `##` heading, without imports and comments."""
    lines = []
    in_code = False
    in_comment = False
    for line in body.splitlines():
        if in_comment:
            in_comment = "-->" not in line
            continue
        if line.startswith(("```", "~~~")):
            in_code = not in_code
        elif not in_code and line.startswith("## "):
            break
        if not in_code and line.startswith("<!--"):
            in_comment = "-->" not in line
            continue
        if not in_code and line.startswith("import "):
            continue
        lines.append(line)
    return lines


def check_page(path: Path, docs: Path = DOCS) -> list[str]:
    rel = path.relative_to(docs).as_posix()
    meta, body = split_frontmatter(path.read_text(encoding="utf-8"))
    problems = []
    if not meta.get("description"):
        problems.append(f"{rel}: no description in the frontmatter")
    if rel == "index.mdx":
        return problems
    head = opening(body)
    first = next((line for line in head if line.strip()), "")
    if not first or NOT_A_PARAGRAPH.match(first):
        problems.append(f"{rel}: must open with a one-paragraph summary, not {first[:30]!r}")
    if not any(line.startswith(("```", "~~~")) for line in head):
        problems.append(f"{rel}: needs a copyable example (code block) before the first ## heading")
    return problems


def pages(docs: Path = DOCS) -> list[Path]:
    return sorted(p for p in docs.rglob("*") if p.suffix in {".md", ".mdx"})


def slug_of(path: Path, docs: Path = DOCS) -> str:
    return path.relative_to(docs).with_suffix("").as_posix()


def sidebar_problems(docs: Path = DOCS, config: Path = CONFIG) -> list[str]:
    text = config.read_text(encoding="utf-8")
    slugs = set(re.findall(r'slug:\s*"([^"]+)"', text))
    folders = re.findall(r'autogenerate:\s*\{\s*directory:\s*"([^"]+)"', text)
    existing = {slug_of(p, docs).removesuffix("/index") for p in pages(docs)}
    problems = [f"sidebar: no page for slug {s!r}" for s in sorted(slugs - existing)]
    for p in pages(docs):
        slug = slug_of(p, docs).removesuffix("/index")
        if slug in {"index"} or slug in slugs:
            continue
        if any(slug == d or slug.startswith(d + "/") for d in folders):
            continue
        problems.append(f"sidebar: {slug!r} is not in the sidebar")
    return problems


def main() -> int:
    problems = sidebar_problems()
    for p in pages():
        problems += check_page(p)
    for line in problems:
        print(line)
    print(f"{len(pages())} pages checked; {len(problems)} problems.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
