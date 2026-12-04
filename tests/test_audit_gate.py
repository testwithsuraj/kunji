import importlib.util
import io
import json
from pathlib import Path

_path = Path(__file__).resolve().parent.parent / "scripts" / "audit_gate.py"
_spec = importlib.util.spec_from_file_location("audit_gate", _path)
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)


def _run(report):
    out = io.StringIO()
    code = gate.main(io.StringIO(json.dumps(report)), out)
    return code, out.getvalue()


def test_clean_report_passes():
    deps = [
        {"name": "httpx", "version": "1.0", "vulns": []},
        {"name": "kunji", "skip_reason": "not on PyPI"},
    ]
    code, text = _run({"dependencies": deps, "fixes": []})
    assert code == 0 and "No vulnerabilities" in text


def test_vulnerability_with_fix_fails():
    vuln = {"id": "PYSEC-1", "fix_versions": ["2.0"]}
    code, text = _run({"dependencies": [{"name": "x", "version": "1", "vulns": [vuln]}]})
    assert code == 1
    assert "::error::x 1: PYSEC-1 (fixed in 2.0)" in text


def test_vulnerability_without_fix_only_warns():
    vuln = {"id": "PYSEC-2", "fix_versions": []}
    code, text = _run({"dependencies": [{"name": "y", "version": "3", "vulns": [vuln]}]})
    assert code == 0 and "::warning::y 3: PYSEC-2" in text


def test_mixed_report_fails_on_fixable_one():
    deps = [
        {"name": "a", "version": "1", "vulns": [{"id": "A", "fix_versions": []}]},
        {"name": "b", "version": "1", "vulns": [{"id": "B", "fix_versions": ["1.1", "2.0"]}]},
    ]
    code, text = _run({"dependencies": deps})
    assert code == 1 and "1.1, 2.0" in text and "::warning::a 1" in text


def test_invalid_input_is_an_error():
    assert gate.main(io.StringIO("not json"), io.StringIO()) == 2
