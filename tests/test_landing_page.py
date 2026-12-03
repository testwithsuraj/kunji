"""The landing page (site-src/ -> site/) stays minimal, bilingual and in sync with its build."""

import importlib.util
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("build_site", ROOT / "scripts" / "build_site.py")
build_site = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_site)

SITE = ROOT / "site"
PAGES = {"en": SITE / "index.html", "hi": SITE / "hi" / "index.html"}


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self._text: list[str] = []
        self.in_footer = False
        self.footer_links: list[tuple[str, str]] = []
        self._href: str | None = None

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag == "footer":
            self.in_footer = True
        if tag == "a" and self.in_footer:
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_endtag(self, tag):
        if tag == "footer":
            self.in_footer = False
        if tag == "a" and self._href is not None:
            self.footer_links.append((self._href, "".join(self._text).strip()))
            self._href = None

    def handle_data(self, data):
        self._text.append(data)


def parse(lang):
    p = _Links()
    p.feed(PAGES[lang].read_text(encoding="utf-8"))
    return p


def test_committed_site_matches_a_fresh_build(tmp_path, monkeypatch):
    monkeypatch.setattr(build_site, "OUT", tmp_path)
    monkeypatch.setattr(build_site, "ROOT", tmp_path.parent)
    build_site.main()
    built = {p.relative_to(tmp_path) for p in tmp_path.rglob("*") if p.is_file()}
    for rel in built:
        assert (SITE / rel).read_text(encoding="utf-8") == (tmp_path / rel).read_text(
            encoding="utf-8"
        ), f"site/{rel} is stale: run python scripts/build_site.py"


def test_hero_has_the_pitch_and_install_tabs():
    en = PAGES["en"].read_text(encoding="utf-8")
    assert "<h1>Every AI model in your terminal. Your keys, your costs.</h1>" in en
    assert en.count('data-os="unix"') == 1 and en.count('data-os="win"') == 1
    assert en.count("data-copy=") == 2
    assert 'href="docs/"' in en and 'href="https://github.com/testwithsuraj/kunji"' in en


def test_one_demo_and_three_points_only():
    for lang in PAGES:
        p = parse(lang)
        ids = [a.get("id") for _, a in p.tags if a.get("id")]
        assert ids.count("screen") == 1  # a single terminal demo
        assert sum(1 for t, a in p.tags if t == "button" and "data-demo" in a) == 0
        assert sum(1 for t, _ in p.tags if t == "section") == 1
        assert sum(1 for t, a in p.tags if t == "li" and not a) >= 3
        text = PAGES[lang].read_text(encoding="utf-8")
        assert "contributors" not in text and "Product Demo" not in text


def test_footer_links_and_language_switch():
    en = parse("en").footer_links
    labels = [label for _, label in en]
    assert labels == ["Docs", "Changelog", "GitHub", "Privacy", "Terms", "हिन्दी"]
    assert en[-1][0] == "hi/"
    hi = parse("hi").footer_links
    assert [h for h, _ in hi][:3] == [
        "../docs/",
        build_site.REPO + "/blob/main/CHANGELOG.md",
        build_site.REPO,
    ]
    assert hi[-1] == ("../", "English")
    assert len(hi) == len(en)


def test_hindi_page_mirrors_the_english_one():
    en, hi = parse("en"), parse("hi")
    kinds = lambda p: [t for t, a in p.tags if t in {"h1", "h2", "button", "li", "a", "code"}]  # noqa: E731
    assert kinds(en) == kinds(hi)
    assert "आपके टर्मिनल में हर AI मॉडल" in PAGES["hi"].read_text(encoding="utf-8")


def test_features_page_is_gone():
    assert not (SITE / "features.html").exists() and not (SITE / "hi" / "features.html").exists()
    assert "features.html" not in (SITE / "sitemap.xml").read_text(encoding="utf-8")
    for page in SITE.rglob("*.html"):
        assert "features.html" not in page.read_text(encoding="utf-8"), page


def test_demo_can_be_paused():
    """WCAG 2.2.2: the looping demo needs a keyboard-operable pause control."""
    for lang in PAGES:
        buttons = [a for t, a in parse(lang).tags if t == "button" and "data-pause" in a]
        assert len(buttons) == 1, lang
        assert buttons[0].get("type") == "button" and buttons[0].get("data-play")
    js = (SITE / "app.js").read_text(encoding="utf-8")
    assert "data-pause" in js and "renderStatic()" in js


def test_page_weight_is_under_100_kb_without_fonts():
    for lang, page in PAGES.items():
        html = page.read_text(encoding="utf-8")
        assets = [SITE / "style.css", SITE / "app.js"]
        scripts = re.findall(r'<script src="([^"]+)"', html)
        assert [Path(s).name for s in scripts] == ["app.js"], "no extra scripts or frameworks"
        total = len(html.encode()) + sum(a.stat().st_size for a in assets)
        assert total < 100 * 1024, f"{lang}: {total} bytes"


def test_palette_matches_the_docs_theme():
    docs = (ROOT / "docs-site" / "src" / "styles" / "kunji.css").read_text().lower()
    css = (SITE / "style.css").read_text().lower()
    for colour in ("#167a47", "#3ddc84", "#14201a", "#101814", "#c6cec8", "#ecefec"):
        assert colour in docs and colour in css
    assert '[data-theme="dark"]' in css


@pytest.mark.parametrize("lang", ["en", "hi"])
def test_local_links_point_at_real_files(lang):
    base = PAGES[lang].parent
    for tag, attrs in parse(lang).tags:
        href = attrs.get("href") if tag in {"a", "link"} else attrs.get("src")
        if not href or re.match(r"^(https?:|#|/|mailto:)", href) or href.startswith("../docs/"):
            continue
        if href.startswith("docs/"):
            continue
        assert (base / href.split("#")[0]).exists(), href
