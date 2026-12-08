"""The docs site (docs-site/) keeps its sidebar structure and its page conventions."""

import importlib.util
import re
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DOCS_SITE = ROOT / "docs-site"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_docs = _load("check_docs")
gen_docs = _load("gen_docs")


@pytest.fixture(scope="module")
def docs(tmp_path_factory):
    """The hand-written pages plus freshly generated ones, in a temporary folder."""
    out = tmp_path_factory.mktemp("docs") / "docs"
    shutil.copytree(check_docs.DOCS, out)
    mp = pytest.MonkeyPatch()
    mp.setattr(gen_docs, "DOCS", out)
    for name in ("gen_cli", "gen_chat_commands", "gen_env_vars", "gen_providers", "gen_changelog"):
        getattr(gen_docs, name)()
    yield out
    mp.undo()


def test_generated_changelog_has_no_repo_relative_links(docs):
    """The changelog is rendered one level deep, so a docs/... target would be a dead link."""
    page = (docs / "releases" / "changelog.md").read_text(encoding="utf-8")
    relative = re.findall(r"\]\((?!https?://|/|#|mailto:)[^)\s]+\)", page)
    assert relative == []


def test_every_page_has_a_description_summary_and_example(docs):
    problems = [p for page in check_docs.pages(docs) for p in check_docs.check_page(page, docs)]
    assert problems == []


def test_every_page_is_in_the_sidebar(docs):
    assert check_docs.sidebar_problems(docs) == []


def test_provider_pages_name_the_right_api(docs):
    """Bedrock speaks the Converse API, not the OpenAI format, so its page must not say it does."""
    page = (docs / "providers" / "bedrock.md").read_text(encoding="utf-8")
    assert "Bedrock Converse API" in page
    assert "OpenAI-compatible API" not in page


def test_cli_overview_documents_the_global_options(docs):
    """The root options (`--plain`, `--model`, ...) are easy to leave out of the generated
    reference, because they live on the Typer callback rather than on a command."""
    page = (docs / "reference" / "cli" / "index.md").read_text(encoding="utf-8")
    assert "## Global options" in page
    for flag in ("`--plain`", "`--model`", "`--version`", "`--help`"):
        assert flag in page


CONFIG = (DOCS_SITE / "astro.config.mjs").read_text(encoding="utf-8")


def test_sidebar_groups_follow_the_agreed_structure():
    groups = re.findall(r'^ {10}label: "([^"]+)"', CONFIG, flags=re.M)
    assert groups == [
        "Start",
        "Use kunji",
        "Providers",
        "Costs & safety",
        "Reference",
        "Help",
        "Guides & articles",
    ]


def test_how_to_articles_are_in_the_last_group_only():
    head, _, last = CONFIG.partition('label: "Guides & articles"')
    assert "how-to/" not in head
    assert last.count("how-to/") == len(list((check_docs.DOCS / "how-to").glob("*.md")))


def test_keys_page_exists_and_is_in_costs_and_safety():
    assert (check_docs.DOCS / "guides" / "keys.md").exists()
    costs = CONFIG.split('label: "Costs & safety"')[1].split('label: "Reference"')[0]
    assert 'slug: "guides/keys"' in costs


def test_theme_is_minimal():
    css = (DOCS_SITE / "src" / "styles" / "kunji.css").read_text(encoding="utf-8")
    assert "gradient(" not in css
    assert "IBM Plex" not in css
    assert re.search(r"--sl-font:\s*system-ui", css)
    assert "ibm-plex" not in CONFIG


def test_the_build_rejects_a_page_without_a_description():
    schema = (DOCS_SITE / "src" / "content.config.ts").read_text(encoding="utf-8")
    assert "description: z.string().min(1)" in schema


def test_opening_skips_multiline_html_comments():
    body = "<!--\n## hidden heading\n-->\nSummary.\n\n```bash\nkunji\n```\n\n## Next\n"
    lines = check_docs.opening(body)
    assert "## hidden heading" not in lines
    assert "Summary." in lines and "```bash" in lines
