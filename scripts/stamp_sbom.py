"""Put the release version on the root component of a CycloneDX SBOM.

    python scripts/stamp_sbom.py kunji-0.1.5.cdx.json 0.1.5

kunji's version is dynamic, so `cyclonedx-py --pyproject` leaves the root component without
one. This sets it (and the file's own name stays a convenience, not the only record).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def stamp(bom: dict[str, Any], version: str) -> dict[str, Any]:
    """Set the root component's version; raise ValueError if the BOM has no root component."""
    root = bom.get("metadata", {}).get("component")
    if not isinstance(root, dict):
        raise ValueError("SBOM has no root component (metadata.component)")
    root["version"] = version
    return bom


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: stamp_sbom.py <sbom.json> <version>", file=sys.stderr)
        return 2
    path = Path(argv[1])
    try:
        bom = stamp(json.loads(path.read_text(encoding="utf-8")), argv[2])
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    path.write_text(json.dumps(bom, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
