#!/usr/bin/env python3
"""Build one loadable NTCA TXT from a Pathfinder map and current annotation."""

from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ntca_evac_desktop.algorithm.scenario import build_scenario_file  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("map", type=Path)
    parser.add_argument("annotation", type=Path)
    parser.add_argument("parameters", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()

    map_bytes = args.map.read_bytes()
    annotation = json.loads(args.annotation.read_text(encoding="utf-8"))
    parameters = json.loads(args.parameters.read_text(encoding="utf-8"))
    rebound = deepcopy(annotation)
    rebound["source"] = {
        "file": args.output.name,
        "sha256": hashlib.sha256(map_bytes).hexdigest(),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(build_scenario_file(
        map_bytes,
        map_name=args.output.name,
        annotation=rebound,
        parameters=parameters,
        application="ntca-example-builder",
    ))
    print(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
