"""Adapter to the workspace-owned formal NTCA scenario package.

Production installs ``ntca-evac-desktop`` through ``requirements.txt``.  The
source-tree fallback keeps backend tests and a checked-out monorepo runnable
without maintaining a second copy of the contracts/compiler.
"""

from __future__ import annotations

from pathlib import Path
import sys


def _ensure_shared_package() -> None:
    try:
        import ntca_evac_desktop.algorithm.scenario  # noqa: F401
        return
    except ModuleNotFoundError:
        project = Path(__file__).resolve().parents[3] / "ntca-evac-desktop"
        if not project.is_dir():
            raise
        project_text = str(project)
        if project_text not in sys.path:
            sys.path.insert(0, project_text)


_ensure_shared_package()

from ntca_evac_desktop.algorithm.scenario import (  # noqa: E402,F401
    build_scenario_file,
    ContractError,
    DEFAULT_PARAMETERS,
    compile_three_file_scenario,
    create_annotation_for_source,
    migrate_annotation_for_source,
    validate_annotation_for_source,
    validate_parameters,
)


__all__ = [
    "build_scenario_file",
    "ContractError",
    "DEFAULT_PARAMETERS",
    "compile_three_file_scenario",
    "create_annotation_for_source",
    "migrate_annotation_for_source",
    "validate_annotation_for_source",
    "validate_parameters",
]
