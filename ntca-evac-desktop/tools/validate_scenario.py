"""Compile and report a formal three-file NTCA scenario without running it."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ntca_evac_desktop.algorithm.scenario import compile_three_file_scenario, discover_scenario_files


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("map", type=Path, help="Pathfinder TXT source")
    parser.add_argument("--annotation", type=Path)
    parser.add_argument("--parameters", type=Path)
    args = parser.parse_args()
    files = discover_scenario_files(
        args.map,
        annotation_path=args.annotation,
        parameters_path=args.parameters,
    )
    state = compile_three_file_scenario(
        files.map_path,
        files.annotation_path,
        files.parameters_path,
    )
    model = state.compiled["ntca_model"]
    report = {
        "topology_ok": state.compiled["ok"],
        "paper_mode_ok": model["paper_mode_ok"],
        "scenario_ir_sha256": state.ir.sha256,
        "stats": state.compiled["stats"],
        "source_diagnostics": [item.__dict__ for item in state.source.diagnostics],
        "model_diagnostics": model["diagnostics"],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["topology_ok"] and report["paper_mode_ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
