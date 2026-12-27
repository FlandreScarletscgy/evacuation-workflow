from __future__ import annotations

import argparse
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ntca_evac_desktop.package_self_check import (
    format_package_self_check_result,
    run_package_self_check,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run NTCA local suite package self-check.")
    parser.add_argument("package_root", nargs="?", default=".", help="Path to extracted package root")
    args = parser.parse_args(argv)

    result = run_package_self_check(Path(args.package_root))
    print(format_package_self_check_result(result))
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
