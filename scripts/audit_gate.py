"""Fail CI only for known vulnerabilities that already have a fixed version.

    pip-audit --path <site-packages> --format json --progress-spinner off | python scripts/audit_gate.py

pip-audit alone fails on every advisory, including ones with no fix yet (nothing we can
upgrade to). This reads its JSON report from stdin, prints every finding, and exits 1 only
when at least one vulnerability lists a fix version.
"""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO


def fixable(report: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Return (fixable, unfixable) one-line descriptions from a pip-audit JSON report."""
    with_fix: list[str] = []
    without_fix: list[str] = []
    for dep in report.get("dependencies", []):
        for vuln in dep.get("vulns", []):
            fixes = vuln.get("fix_versions") or []
            line = f"{dep.get('name')} {dep.get('version')}: {vuln.get('id')}"
            if fixes:
                with_fix.append(f"{line} (fixed in {', '.join(fixes)})")
            else:
                without_fix.append(f"{line} (no fix available yet)")
    return with_fix, without_fix


def main(stdin: TextIO = sys.stdin, out: TextIO = sys.stdout) -> int:
    try:
        report = json.load(stdin)
    except json.JSONDecodeError as exc:
        print(f"audit_gate: not a pip-audit JSON report: {exc}", file=sys.stderr)
        return 2
    with_fix, without_fix = fixable(report)
    for line in without_fix:
        print(f"::warning::{line}", file=out)
    for line in with_fix:
        print(f"::error::{line}", file=out)
    if with_fix:
        print(f"{len(with_fix)} vulnerability(ies) have a fix: upgrade the dependency.", file=out)
        return 1
    print("No vulnerabilities with an available fix.", file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
