"""Every GitHub Actions workflow must parse, and no mapping may repeat a key.

GitHub rejects a whole workflow file that repeats a key in one mapping: the run is created but
fails with zero jobs and the workflow is listed by its file path instead of its name. That is
exactly how `release.yml` broke on main in December 2026 — a merge resolution left two `needs:`
keys in `github-release`, so every Release run failed with no jobs at all, while `zizmor` (which
does not check duplicate keys) stayed green.
"""

from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"

# A guard that finds no files passes silently, which is the failure it exists to prevent.
EXPECTED = {"ci.yml", "release.yml", "pages.yml", "zizmor.yml"}


class _StrictLoader(yaml.SafeLoader):
    """A SafeLoader that refuses a mapping with the same key twice."""


def _no_duplicate_keys(loader, node, deep=False):
    seen = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in seen:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"found a duplicate key {key!r}",
                key_node.start_mark,
            )
        seen[key] = loader.construct_object(value_node, deep=deep)
    return seen


_StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _no_duplicate_keys)


def _load(text: str) -> dict:
    loader = _StrictLoader(text)
    try:
        return loader.get_single_data()
    finally:
        loader.dispose()


def _parse(path: Path) -> dict:
    return _load(path.read_text(encoding="utf-8"))


def test_the_workflow_folder_is_where_we_expect_it() -> None:
    """Without this, a renamed folder would turn both checks below into an empty passing run."""
    found = {path.name for path in WORKFLOWS.glob("*.yml")}
    assert found >= EXPECTED, f"{WORKFLOWS} is missing {sorted(EXPECTED - found)}"
    assert len(found) >= 10


def test_the_loader_rejects_a_duplicate_key() -> None:
    """The guard has to fail on the exact shape that broke release.yml."""
    text = "jobs:\n  github-release:\n    needs: [dist]\n    needs: [dist, sbom]\n"
    with pytest.raises(yaml.constructor.ConstructorError, match="duplicate key 'needs'"):
        _load(text)


@pytest.mark.parametrize("path", sorted(WORKFLOWS.glob("*.yml")), ids=lambda p: p.name)
def test_workflow_parses_without_duplicate_keys(path: Path) -> None:
    assert _parse(path)


@pytest.mark.parametrize("path", sorted(WORKFLOWS.glob("*.yml")), ids=lambda p: p.name)
def test_workflow_has_a_name_and_jobs(path: Path) -> None:
    data = _parse(path)
    assert isinstance(data.get("name"), str) and data["name"].strip()
    assert data.get("jobs"), "a workflow without jobs would never run"
