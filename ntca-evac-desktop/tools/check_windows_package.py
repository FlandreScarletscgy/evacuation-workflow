from __future__ import annotations

import argparse
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ntca_evac_desktop.package_check import (
    check_windows_package_root,
    format_package_check_result,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check NTCA local suite Windows package contents.")
    parser.add_argument("package_root", nargs="?", default=".", help="Path to staged package root")
    args = parser.parse_args(argv)

    result = check_windows_package_root(Path(args.package_root))
    print(format_package_check_result(result))
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
