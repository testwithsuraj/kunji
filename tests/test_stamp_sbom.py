import importlib.util
import json
from pathlib import Path

import pytest

_path = Path(__file__).resolve().parent.parent / "scripts" / "stamp_sbom.py"
_spec = importlib.util.spec_from_file_location("stamp_sbom", _path)
assert _spec and _spec.loader
stamp_sbom = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(stamp_sbom)


def test_stamp_sets_root_version():
    bom = {"metadata": {"component": {"name": "kunji", "type": "application"}}}
    assert stamp_sbom.stamp(bom, "1.2.3")["metadata"]["component"]["version"] == "1.2.3"


def test_stamp_requires_root_component():
    with pytest.raises(ValueError):
        stamp_sbom.stamp({"metadata": {}}, "1.2.3")


def test_main_rewrites_file(tmp_path):
    f = tmp_path / "x.cdx.json"
    f.write_text(json.dumps({"metadata": {"component": {"name": "kunji"}}}))
    assert stamp_sbom.main(["stamp_sbom.py", str(f), "9.9.9"]) == 0
    assert json.loads(f.read_text())["metadata"]["component"]["version"] == "9.9.9"
    assert stamp_sbom.main(["stamp_sbom.py", str(f)]) == 2
