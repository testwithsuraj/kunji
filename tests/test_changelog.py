"""scripts/changelog.py: Keep a Changelog check, page and feed; build_site output."""

import importlib.util
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def _load(name):
    sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod  # dataclasses look the module up while the class is created
    spec.loader.exec_module(mod)
    return mod


cl = _load("changelog")

GOOD = """# Changelog

## [Unreleased]

### Added
- New **thing** with `code` and <b>.

## [0.2.0] - 2026-02-01

Short summary.

### Fixed
- A bug
  that wraps.

## [0.1.0] - 2026-01-01

### Added
- First.
"""


def test_the_repository_changelog_is_valid():
    assert cl.main([]) == 0


def test_parse_good():
    releases, problems = cl.parse(GOOD)
    assert problems == []
    assert [r.version for r in releases] == ["Unreleased", "0.2.0", "0.1.0"]
    assert releases[1].summary == "Short summary."
    assert releases[1].groups["Fixed"] == ["A bug that wraps."]


def problems_of(text):
    return cl.parse(text)[1]


def test_rejects_bad_heading_group_date_and_order():
    assert problems_of(GOOD.replace("## [0.2.0] - 2026-02-01", "## 0.2.0"))
    assert problems_of(GOOD.replace("### Fixed", "### Stuff"))
    assert problems_of(GOOD.replace("2026-02-01", "2026-13-01"))
    swapped = GOOD.replace("[0.2.0] - 2026-02-01", "[0.0.9] - 2026-02-01")
    assert any("out of order" in p for p in problems_of(swapped))
    assert problems_of(GOOD.replace("## [Unreleased]", "## [0.3.0] - 2026-03-01"))
    assert problems_of(GOOD.replace("- First.", "First."))
    assert problems_of(GOOD.replace("# Changelog", "# Changes", 1))


def test_page_has_cards_anchors_compare_and_unreleased_first():
    page = cl.render_page(cl.parse(GOOD)[0])
    assert page.index('id="unreleased"') < page.index('id="0.2.0"') < page.index('id="0.1.0"')
    assert "Not released" in page
    assert f"{cl.REPO}/compare/v0.1.0...v0.2.0" in page
    assert f"{cl.REPO}/compare/v0.2.0...HEAD" in page
    assert f"{cl.REPO}/releases/tag/v0.1.0" in page
    assert "cl-fixed" in page and "<strong>thing</strong>" in page
    assert "&lt;b&gt;" in page and "<b>" not in page


def test_feed_is_atom_with_one_entry_per_release():
    feed = cl.render_feed(cl.parse(GOOD)[0])
    root = ET.fromstring(feed)  # noqa: S314  (our own output)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    ids = [e.find("a:id", ns).text for e in root.findall("a:entry", ns)]
    assert ids == [f"{cl.SITE}changelog/#0.2.0", f"{cl.SITE}changelog/#0.1.0"]
    assert root.find("a:updated", ns).text == "2026-02-01T00:00:00Z"
    assert root.find("a:author/a:name", ns).text == "Kunji contributors"


def test_inline_bold_spans_code_and_escapes_once():
    assert cl.inline("**Faster `a<b`.**") == "<strong>Faster <code>a&lt;b</code>.</strong>"
    assert "**" not in cl.inline("**Faster `kunji history search`.** Rest")
    out = cl.inline("[Compare](https://example.com/?a=1&b=2)")
    assert 'href="https://example.com/?a=1&amp;b=2"' in out
    assert "amp;amp;" not in out


def test_site_check_also_catches_untracked_generated_files():
    wf = (SCRIPTS.parent / ".github" / "workflows" / "changelog.yml").read_text(encoding="utf-8")
    assert "git status --porcelain" in wf


def test_built_site_files_match_changelog():
    build = _load("build_site")
    site = build.OUT
    page = (site / "changelog" / "index.html").read_text(encoding="utf-8")
    releases = cl.load()
    for rel in releases:
        assert f'id="{cl.anchor(rel)}"' in page
    assert (site / "changelog" / "feed.xml").read_text(encoding="utf-8") == cl.render_feed(releases)
    assert "https://kunji.iamsuraj.me/changelog/</loc>" in (site / "sitemap.xml").read_text()
    assert 'href="/changelog/"' in (site / "404.html").read_text(encoding="utf-8")
    for name in ("index.html", "features.html", "privacy.html", "terms.html"):
        assert "blob/main/CHANGELOG.md" not in (site / name).read_text(encoding="utf-8")
    assert 'href="../changelog/"' in (site / "hi" / "index.html").read_text(encoding="utf-8")
