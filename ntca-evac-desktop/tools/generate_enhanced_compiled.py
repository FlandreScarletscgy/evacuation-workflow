from __future__ import annotations

import argparse
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ntca_evac_desktop.enhanced_compiled import write_enhanced_compiled


DEFAULT_SOURCE = Path(
    "references/compiled/example.0.5m.display.compiled.json"
)
DEFAULT_OCCUPANTS = Path(
    "references/pathfinder-runs/example/example.txt"
)
DEFAULT_OUTPUT = Path(
    "references/compiled/example.0.5m.embedded-occupants.compiled.json"
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create an enhanced compiled scenario with embedded Pathfinder occupants.",
    )
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--occupants-map", type=Path, default=DEFAULT_OCCUPANTS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--force", action="store_true", help="overwrite output if it exists")
    args = parser.parse_args()

    target = write_enhanced_compiled(
        args.source,
        args.occupants_map,
        args.output,
        overwrite=args.force,
    )
    print(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
