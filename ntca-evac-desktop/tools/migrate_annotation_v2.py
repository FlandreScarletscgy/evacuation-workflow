"""Migrate a pf-evac 1.1 annotation to ``<map>.ntca.json``."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ntca_evac_desktop.algorithm.scenario import annotation_path_for, migrate_annotation, save_annotation


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("map", type=Path, help="Pathfinder TXT source")
    parser.add_argument("legacy_annotation", type=Path, help="pf-evac 1.0/1.1 annotation")
    parser.add_argument("--output", type=Path, help="defaults to <map>.ntca.json")
    args = parser.parse_args()
    payload = json.loads(args.legacy_annotation.read_text(encoding="utf-8"))
    output = args.output or annotation_path_for(args.map)
    save_annotation(output, migrate_annotation(payload, args.map), args.map)
    print(output.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
