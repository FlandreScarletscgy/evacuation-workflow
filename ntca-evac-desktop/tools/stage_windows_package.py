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
from ntca_evac_desktop.package_stage import (
    create_windows_package_archive,
    stage_windows_package,
)
from ntca_evac_desktop.runtime_config import DEFAULT_NTCA_PROJECT_ROOT


DEFAULT_PACKAGE_ROOT = (
    Path(__file__).resolve().parents[2]
    / "packages"
    / "ntca-evac"
    / "staging"
    / "ntca-evac"
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stage the NTCA Windows package.")
    parser.add_argument(
        "--editor-root",
        type=Path,
        default=ROOT,
        help="desktop source root",
    )
    parser.add_argument(
        "--ntca-source-root",
        type=Path,
        default=DEFAULT_NTCA_PROJECT_ROOT,
        help="NTCA runtime source root",
    )
    parser.add_argument(
        "--package-root",
        type=Path,
        default=DEFAULT_PACKAGE_ROOT,
        help="output staged package root",
    )
    parser.add_argument(
        "--archive-path",
        type=Path,
        default=None,
        help="optional zip archive path to create after the package checklist passes",
    )
    args = parser.parse_args(argv)

    stage_result = stage_windows_package(
        editor_root=args.editor_root,
        ntca_source_root=args.ntca_source_root,
        package_root=args.package_root,
    )
    check_result = check_windows_package_root(stage_result.package_root)
    print(format_package_check_result(check_result))
    if not check_result.ok:
        return 1
    if args.archive_path is not None:
        archive_result = create_windows_package_archive(
            package_root=stage_result.package_root,
            archive_path=args.archive_path,
        )
        print(f"Archive: {archive_result.archive_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
