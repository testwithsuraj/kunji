"""Saved prompts: reusable instructions you run with `kunji @name` or `@name` in chat.

Built-in prompts ship with kunji. Your own live as Markdown files in the `prompts`
folder next to config.toml (see `kunji prompts path`). A file with the same name as a
built-in replaces it.

Template placeholders:
  {input}     the text you type after the name, plus piped input and attached files
  {git_diff}  your staged git changes (or unstaged ones if nothing is staged)
"""

from __future__ import annotations

import re
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path

import tomli_w

from kunji.config import atomic_write, config_dir

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
MAX_DIFF_CHARS = 120_000
MAX_IMPORT_BYTES = 1_000_000
BUNDLE_KEYS = {"description", "template"}


class PromptError(Exception):
    def __init__(self, message: str, hint: str = ""):
        super().__init__(message)
        self.hint = hint


@dataclass(frozen=True)
class Prompt:
    name: str
    description: str
    template: str
    builtin: bool = False

    @property
    def needs_git(self) -> bool:
        return "{git_diff}" in self.template


BUILTIN: dict[str, Prompt] = {
    p.name: p
    for p in (
        Prompt(
            "commit",
            "Write a commit message for your staged git changes",
            "Write a git commit message for the changes below.\n"
            "Rules: a short imperative subject line (max 72 characters), a blank line, then "
            "a brief body explaining what changed and why if it isn't obvious. Plain text "
            "only, no markdown, no code fences. Reply with the message only.\n\n"
            "{input}\n\n{git_diff}",
            builtin=True,
        ),
        Prompt(
            "explain",
            "Explain code, an error or a concept in plain language",
            "Explain the following clearly and simply. Say what it does, why, and anything "
            "surprising. If it is an error, explain the likely cause and how to fix it.\n\n"
            "{input}",
            builtin=True,
        ),
        Prompt(
            "review",
            "Review code for bugs, security issues and readability",
            "Review this code like a careful senior engineer. List real problems first "
            "(bugs, security, data loss), then smaller improvements. Be specific and show "
            "corrected code where it helps. Skip praise.\n\n{input}",
            builtin=True,
        ),
        Prompt(
            "fix",
            "Find the bug and show the fixed code",
            "Find what is wrong and show the corrected code. Explain the fix in one or two "
            "sentences.\n\n{input}",
            builtin=True,
        ),
        Prompt(
            "summarize",
            "Summarize text in a few bullet points",
            "Summarize the following in 3–7 short bullet points, keeping names, numbers and "
            "decisions.\n\n{input}",
            builtin=True,
        ),
        Prompt(
            "grammar",
            "Fix spelling and grammar, keeping the meaning and tone",
            "Fix the spelling and grammar of the text below. Keep the meaning, tone and "
            "wording as close to the original as possible. Reply with the corrected text "
            "only, no explanations.\n\n{input}",
            builtin=True,
        ),
        Prompt(
            "translate",
            "Translate text (start with 'to Hindi:' to choose the language)",
            "Translate the text below. If it starts with an instruction like 'to Hindi:', "
            "translate into that language; otherwise translate into English (or into Hindi "
            "if it is already English). Reply with the translation only.\n\n{input}",
            builtin=True,
        ),
        Prompt(
            "tests",
            "Generate unit tests for the supplied code using pytest",
            "Write comprehensive pytest unit tests for the code below. Follow these rules:\n"
            "- Use pytest (the project's existing test framework)\n"
            "- Cover happy paths, edge cases, and error conditions\n"
            "- Use descriptive test function names starting with `test_`\n"
            "- Keep tests isolated and independent\n"
            "- If fixtures or mocks are needed, include them inline\n"
            "- Reply with only the test code, no explanations.\n\n"
            "{input}",
            builtin=True,
        ),
        Prompt(
            "docstring",
            "Add docstrings and comments to code, leaving the logic unchanged",
            "Add clear documentation to the code below, in the usual style for its language "
            "(Python docstrings, JSDoc, Go doc comments, Javadoc, and so on). Document every "
            "public function, class and module: what it does, its parameters, return value and "
            "errors it raises. Add short comments only where the code is hard to follow. "
            "Keep existing comments that are still accurate. Do not change the logic, names, "
            "formatting or behavior of the code. Reply with the complete updated code only, "
            "in one code block, with no explanation.\n\n{input}",
            builtin=True,
        ),
    )
}


def prompts_dir() -> Path:
    return config_dir() / "prompts"


def _parse_file(name: str, text: str) -> Prompt:
    description = ""
    body = text
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            header = text[3:end]
            body = text[end + 4 :].lstrip("\n")
            for line in header.splitlines():
                key, _, value = line.partition(":")
                if key.strip().lower() == "description":
                    description = value.strip()
    return Prompt(name, description or "Your prompt", body.strip())


def user_prompts() -> dict[str, Prompt]:
    out: dict[str, Prompt] = {}
    folder = prompts_dir()
    if not folder.is_dir():
        return out
    for path in sorted(folder.glob("*.md")):
        name = path.stem.lower()
        if not NAME_RE.match(name):
            continue
        try:
            out[name] = _parse_file(name, path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
    return out


def all_prompts() -> dict[str, Prompt]:
    merged = dict(BUILTIN)
    merged.update(user_prompts())
    return dict(sorted(merged.items()))


def get(name: str) -> Prompt:
    name = name.lstrip("@").lower()
    found = all_prompts().get(name)
    if not found:
        raise PromptError(f"No prompt named @{name}.", hint="See them all with: kunji prompts")
    return found


_PRESET_REF = re.compile(r"^@([A-Za-z0-9][A-Za-z0-9-]*)$")


def preset_ref(text: str | None) -> str | None:
    """The prompt name if `text` is exactly one `@name` token, else None."""
    match = _PRESET_REF.match((text or "").strip())
    return match.group(1).lower() if match else None


def system_from_preset(ref: str) -> tuple[str, str]:
    """(name, text) of a saved prompt as a system prompt. Placeholder templates are refused."""
    name = preset_ref(ref)
    if name is None:
        raise PromptError(f"{ref!r} is not a prompt reference.", hint="Use the form @name")
    template = get(name).template
    if "{input}" in template or "{git_diff}" in template:
        raise PromptError(
            f"@{name} needs input or a git diff, so it can't be a system prompt.",
            hint="Use a prompt without {input} or {git_diff}.",
        )
    return name, template.strip()


def path_for(name: str) -> Path:
    return prompts_dir() / f"{name}.md"


def save(name: str, template: str, description: str = "") -> Path:
    if not NAME_RE.match(name):
        raise PromptError("Use lowercase letters, numbers and dashes for the name (max 32).")
    if not template.strip():
        raise PromptError("The prompt is empty.")
    header = f"---\ndescription: {description.strip() or 'Your prompt'}\n---\n\n"
    path = path_for(name)
    atomic_write(path, (header + template.strip() + "\n").encode("utf-8"))
    return path


def remove(name: str) -> bool:
    path = path_for(name)
    if path.exists():
        path.unlink()
        return True
    return False


def template_file(prompt: Prompt) -> str:
    return f"---\ndescription: {prompt.description}\n---\n\n{prompt.template}\n"


def export_toml(names: list[str]) -> str:
    """TOML text for your own prompts. No names means all of them."""
    mine = user_prompts()
    wanted = [n.lstrip("@").lower() for n in names] or list(mine)
    if not wanted:
        raise PromptError(
            "You have no prompts of your own to export.",
            hint="Create one: kunji prompts add <name>",
        )
    missing = [n for n in wanted if n not in mine]
    if missing:
        listed = ", ".join(f"@{n}" for n in missing)
        if all(n in BUILTIN for n in missing):
            raise PromptError(
                f"{listed} is built in, so there is nothing of yours to export.",
                hint="Change it first with: kunji prompts edit <name>",
            )
        raise PromptError(
            f"No prompt of yours named {listed}.", hint="See yours with: kunji prompts"
        )
    data = {
        n: {"description": mine[n].description, "template": mine[n].template}
        for n in dict.fromkeys(wanted)
    }
    return tomli_w.dumps(data)


def read_bundle_file(path: Path) -> str:
    """Read an export file without loading more than the size limit into memory."""
    try:
        with path.open("rb") as handle:
            raw = handle.read(MAX_IMPORT_BYTES + 1)
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise PromptError(f"Can't read {path}: {exc}") from exc
    if len(raw) > MAX_IMPORT_BYTES:
        raise PromptError("That file is too large to be a prompt list.")
    return text


def _bundle_problem(name: str, entry: object) -> str | None:
    """Return what is wrong with one exported prompt, or None if it is valid."""
    if not NAME_RE.match(name):
        return f"{name!r}: use lowercase letters, numbers and dashes (max 32)"
    if not isinstance(entry, dict):
        return f"{name}: must be a [{name}] table"
    if extra := sorted(set(entry) - BUNDLE_KEYS):
        return f"{name}: unknown key {', '.join(extra)}"
    if not isinstance(entry.get("template"), str) or not entry["template"].strip():
        return f"{name}: needs a non-empty template"
    if not isinstance(entry.get("description", ""), str):
        return f"{name}: description must be text"
    if len(entry.get("description", "").strip().splitlines()) > 1:
        return f"{name}: description must be one line"
    return None


def parse_bundle(text: str) -> dict[str, Prompt]:
    """Read and fully validate exported prompts. Raises one PromptError listing every problem."""
    if len(text.encode("utf-8")) > MAX_IMPORT_BYTES:
        raise PromptError("That file is too large to be a prompt list.")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise PromptError(f"That is not valid TOML: {exc}") from exc
    except RecursionError as exc:
        raise PromptError("That file is nested too deeply to be a prompt list.") from exc
    if not data:
        raise PromptError("The file has no prompts in it.")
    problems: list[str] = []
    out: dict[str, Prompt] = {}
    for name, entry in data.items():
        problem = _bundle_problem(name, entry)
        if problem:
            problems.append(problem)
        else:
            description = entry.get("description", "").strip() or "Your prompt"
            out[name] = Prompt(name, description, entry["template"].strip())
    if problems:
        raise PromptError(
            "Nothing imported. Fix these first:\n  " + "\n  ".join(problems),
        )
    return out


def plan_import(incoming: dict[str, Prompt]) -> dict[str, list[str]]:
    """Sort names into new / replace (yours) / builtin (overrides a built-in) / same."""
    mine = user_prompts()
    plan: dict[str, list[str]] = {"new": [], "replace": [], "builtin": [], "same": []}
    for name, prompt in incoming.items():
        old = mine.get(name)
        if old is not None:
            same = (old.description, old.template) == (prompt.description, prompt.template)
            plan["same" if same else "replace"].append(name)
        elif path_for(name).exists():
            plan["replace"].append(name)  # a file we can't read is still yours: ask first
        elif name in BUILTIN:
            plan["builtin"].append(name)
        else:
            plan["new"].append(name)
    return plan


def git_diff(cwd: Path | None = None) -> str:
    def run(*args: str) -> str:
        result = subprocess.run(
            ["git", *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=15,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode != 0:
            raise PromptError(
                "This folder is not a git repository.", hint="Run it inside your project folder."
            )
        return result.stdout

    try:
        diff = run("diff", "--staged")
        if not diff.strip():
            diff = run("diff")
    except FileNotFoundError as exc:
        raise PromptError("git is not installed or not on PATH.") from exc
    except subprocess.TimeoutExpired as exc:
        raise PromptError("git took too long to respond.") from exc
    if not diff.strip():
        raise PromptError(
            "There are no changes to describe.", hint="Edit some files (and `git add` them) first."
        )
    if len(diff) > MAX_DIFF_CHARS:
        diff = diff[:MAX_DIFF_CHARS] + "\n… (diff truncated)"
    return f"```diff\n{diff.rstrip()}\n```"


def render(
    prompt: Prompt, user_input: str = "", cwd: Path | None = None, has_images: bool = False
) -> str:
    """Fill a template. Plain replace (not str.format) so code with braces is safe."""
    text = prompt.template
    user_input = user_input.strip()
    if "{input}" in text:
        text = text.replace("{input}", user_input)
    elif user_input:
        text = f"{text}\n\n{user_input}"
    if prompt.needs_git:
        text = text.replace("{git_diff}", git_diff(cwd))
    if not user_input and not has_images and "{input}" in prompt.template and not prompt.needs_git:
        raise PromptError(
            f"@{prompt.name} needs something to work on.",
            hint=f'Example: kunji @{prompt.name} "your text"   or pipe text in',
        )
    return re.sub(r"\n{3,}", "\n\n", text).strip()
