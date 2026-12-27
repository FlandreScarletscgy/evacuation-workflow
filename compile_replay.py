"""Export a desktop scenario for the local 3D viewer."""
import argparse
import json
from pathlib import Path

from ntca_evac_desktop.algorithm.scenario import compile_scenario_file


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", type=Path, help="Annotated Pathfinder TXT")
    args = parser.parse_args()
    payload = compile_scenario_file(args.scenario).payload
    target = Path(__file__).resolve().parent / "ntca-evac-web/fixtures/scenario.compiled.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    print(target)


if __name__ == "__main__":
    main()
