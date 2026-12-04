"""Workflow jobs must hold the token scopes their actions need (issue #220)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")


def _job(name: str) -> str:
    match = re.search(rf"^  {re.escape(name)}:\n(.*?)(?=^  \S|\Z)", PAGES, re.S | re.M)
    assert match, f"job {name} not found"
    return match.group(1)


def _permissions(job: str) -> dict[str, str]:
    match = re.search(r"^    permissions:\n((?:      \S.*\n)+)", job, re.M)
    if not match:
        return {}
    pairs = (line.split("#")[0].split(":", 1) for line in match.group(1).splitlines())
    return {key.strip(): value.strip() for key, value in pairs}


def test_pages_build_can_read_pages_settings_for_configure_pages():
    build = _job("build")
    assert "actions/configure-pages@" in build
    assert _permissions(build).get("pages") == "read"


def test_pages_build_cannot_publish():
    perms = _permissions(_job("build"))
    assert "pages" not in perms or perms["pages"] == "read"
    assert "id-token" not in perms


def test_pages_deploy_can_publish():
    perms = _permissions(_job("deploy"))
    assert perms["pages"] == "write"
    assert perms["id-token"] == "write"
