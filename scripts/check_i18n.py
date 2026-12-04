"""Find translation gaps: untranslated keys and user-facing strings that are not wrapped in t().

    python scripts/check_i18n.py          # exit 1 if a catalog or a converted screen has a gap
    python scripts/check_i18n.py --list   # also list every unwrapped string left in kunji

Catalog checks (always errors):
  * a key in src/kunji/locales/en.py that another language does not have (untranslated)
  * a key in another language that English does not have (stale or misspelt)
  * a translation whose `{name}` fields differ from the English ones, or that is empty
  * a `t("key")` call whose key is not in English, or whose key is not a plain string
  * an English key that no t("...") call uses (dead text)

Code check: strings passed to menus, hints, errors and tables (choice, select, text, hint, error,
success, warn, console.print, Strip, Card, ...) must go through t(). That check is an error only
inside the screens listed in CONVERTED, which grows as screens are translated; elsewhere it is
informational so the work left is visible (--list shows where). Add `# i18n: ignore` to a line for
a literal that must stay as it is (for example `@explain, @commit` prompt names).

The check is a heuristic on the syntax tree: it does not follow strings through variables.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

from kunji import i18n  # noqa: E402
from kunji.locales import en  # noqa: E402

# Screens whose strings are all wrapped: file (relative to src/) -> dotted names inside it.
# "*" is the whole file. A name matches itself and anything nested in it.
CONVERTED: dict[str, list[str]] = {
    "kunji/home.py": ["Home.header", "Home.run", "Home.main_choices", "select", "choice"],
    "kunji/ui/palette.py": ["*"],
}

# Calls whose positional string arguments are shown to the user.
FLAT_CALLS = {"choice", "select", "text", "hint", "error", "success", "warn", "print", "Choice"}
FLAT_CALLS |= {"Text", "from_markup", "Panel", "Rule"}  # Rich constructors that hold prose
# Calls whose arguments hold strings nested in lists/tuples (labels, titles, cells).
DEEP_CALLS = {"Strip", "Card", "Column", "Frame", "assemble", "ResponsiveTable"}
# Keyword arguments that carry user-facing text.
TEXT_KEYWORDS = {"message", "title", "note", "hint", "instruction", "empty", "label", "header"}

IGNORE_MARK = "i18n: ignore"
# A bare lowercase token ("k.dim", "chat", "--json") is a style, id or flag, not prose.
TOKEN = re.compile(r"^[a-z0-9_.:/@\-]+$")


def call_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def literal_texts(node: ast.AST, deep: bool) -> list[ast.Constant]:
    """String literals in `node` that read as prose (not inside a t() call)."""
    found: list[ast.Constant] = []

    def visit(n: ast.AST, top: bool) -> None:
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            found.append(n)
        elif isinstance(n, ast.JoinedStr):
            found.extend(
                p for p in n.values if isinstance(p, ast.Constant) and isinstance(p.value, str)
            )
        elif isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
            visit(n.left, False)
            visit(n.right, False)
        elif deep and isinstance(n, (ast.List, ast.Tuple)):
            for child in n.elts:
                visit(child, False)

    visit(node, True)
    return [c for c in found if prose(c.value)]


def prose(value: str) -> bool:
    return any(ch.isalpha() for ch in value) and not TOKEN.match(value)


class Scanner(ast.NodeVisitor):
    def __init__(self, rel: str, lines: list[str]):
        self.rel = rel
        self.lines = lines
        self.scope: list[str] = []
        self.keys_used: list[tuple[int, object]] = []
        self.unwrapped: list[tuple[int, str, str]] = []  # (line, scope, text)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef  # type: ignore[assignment]

    def visit_Call(self, node: ast.Call) -> None:
        name = call_name(node)
        if name == "t":
            first = node.args[0] if node.args else None
            ok = isinstance(first, ast.Constant) and isinstance(first.value, str)
            self.keys_used.append((node.lineno, first.value if ok else None))  # type: ignore[union-attr]
            for kw in node.keywords:  # fields are values, not text; still scan them
                self.visit(kw.value)
            return  # nothing inside a t() call is "unwrapped"
        if name in FLAT_CALLS or name in DEEP_CALLS:
            deep = name in DEEP_CALLS
            targets = list(node.args) + [k.value for k in node.keywords if k.arg in TEXT_KEYWORDS]
            for target in targets:
                for const in literal_texts(target, deep):
                    line = self.lines[const.lineno - 1] if const.lineno <= len(self.lines) else ""
                    if IGNORE_MARK not in line:
                        self.unwrapped.append((const.lineno, ".".join(self.scope), const.value))
        self.generic_visit(node)


def converted(rel: str, scope: str) -> bool:
    for pattern in CONVERTED.get(rel, []):
        if pattern == "*" or scope == pattern or scope.startswith(pattern + "."):
            return True
    return False


def check_catalogs() -> list[str]:
    errors = []
    english = en.MESSAGES
    for code, (_, catalog) in i18n.LANGUAGES.items():
        if code == "en":
            continue
        for key in sorted(english.keys() - catalog.keys()):
            errors.append(f"[{code}] untranslated: {key}")
        for key in sorted(catalog.keys() - english.keys()):
            errors.append(f"[{code}] not in English (stale or misspelt): {key}")
        for key in sorted(catalog.keys() & english.keys()):
            text = catalog[key]
            if not text.strip():
                errors.append(f"[{code}] empty: {key}")
            elif i18n.placeholders(text) != i18n.placeholders(english[key]):
                errors.append(
                    f"[{code}] {key}: fields {sorted(i18n.placeholders(text))} "
                    f"differ from English {sorted(i18n.placeholders(english[key]))}"
                )
    return errors


def scan_code() -> tuple[list[str], list[tuple[str, int, str, str]], set[str]]:
    errors: list[str] = []
    unwrapped: list[tuple[str, int, str, str]] = []
    used: set[str] = set()
    for path in sorted((SRC / "kunji").rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        if rel.startswith("kunji/locales/"):
            continue
        source = path.read_text(encoding="utf-8")
        scanner = Scanner(rel, source.splitlines())
        scanner.visit(ast.parse(source, filename=rel))
        for line, key in scanner.keys_used:
            if not isinstance(key, str):
                errors.append(f"{rel}:{line}: t() needs a plain string key, not an expression")
            elif key not in en.MESSAGES:
                errors.append(f"{rel}:{line}: t({key!r}) is not in src/kunji/locales/en.py")
            else:
                used.add(key)
        for line, scope, text in scanner.unwrapped:
            unwrapped.append((rel, line, scope, text))
            if converted(rel, scope):
                errors.append(f"{rel}:{line}: not wrapped in t(): {text!r}")
    return errors, unwrapped, used


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check kunji's translations.")
    parser.add_argument("--list", action="store_true", help="list every unwrapped string")
    args = parser.parse_args(argv)

    errors = check_catalogs()
    code_errors, unwrapped, used = scan_code()
    errors += code_errors
    errors += [f"English key never used by t(): {k}" for k in sorted(en.MESSAGES.keys() - used)]

    for message in errors:
        print(message)
    pending = [u for u in unwrapped if not converted(u[0], u[2])]
    if args.list:
        for rel, line, scope, text in pending:
            print(f"  todo {rel}:{line} ({scope or 'module'}): {text!r}")
    languages = ", ".join(c for c in i18n.LANGUAGES if c != "en")
    print(
        f"{len(en.MESSAGES)} messages; checked {languages}; "
        f"{len(pending)} strings elsewhere are not wrapped yet; {len(errors)} problems."
    )
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
