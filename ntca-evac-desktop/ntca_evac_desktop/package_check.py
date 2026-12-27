from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


REQUIRED_PATHS = (
    "run.bat",
    "check_runtime.bat",
    "run_windows.bat",
    "run_windows.ps1",
    "run_program_a.py",
    "run_program_b.py",
    "README.md",
    "results",
    "tools/package_self_check.py",
    "ntca_evac_desktop/algorithm/scenario/compiler.py",
    "ntca_evac_desktop/algorithm/scenario/scenario_file.py",
    "ntca_evac_desktop/simulation_ui/app.py",
    "ntca_evac_desktop/results_ui/app.py",
    "ntca_evac_desktop/results_ui/results.py",
    "vendor/pf_evac_backend/pf_evac/__init__.py",
    "runtime/python.exe",
    "runtime/python312.dll",
    "runtime/DLLs/_tkinter.pyd",
    "runtime/DLLs/tcl86t.dll",
    "runtime/DLLs/tk86t.dll",
    "runtime/Lib/tkinter/__init__.py",
    "runtime/Lib/site-packages/jsonschema/__init__.py",
    "runtime/Lib/site-packages/numpy/__init__.py",
    "runtime/Lib/site-packages/pydantic/__init__.py",
    "runtime/runtime-manifest.json",
    "algorithm_core/ntca_core/__init__.py",
    "gui_frontend/ntca_gui/__init__.py",
    "c_engine/bin/ntca_c_engine.exe",
    "c_engine/bin/ntca_traditional_ca.exe",
    "references/maps/一教1000.txt",
)

FORBIDDEN_NAMES = (".venv", ".python", "__pycache__", ".pytest_cache")
FORBIDDEN_RELEASE_PATHS = (
    "references/compiled",
    "references/annotations",
    "defaults/parameters.json",
)


@dataclass(frozen=True)
class PackageCheckResult:
    root: Path
    missing_paths: tuple[str, ...]
    forbidden_paths: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.missing_paths and not self.forbidden_paths


def check_windows_package_root(
    root: str | Path,
    *,
    forbid_runtime_dirs: bool = True,
) -> PackageCheckResult:
    package_root = Path(root)
    missing = tuple(
        relative for relative in REQUIRED_PATHS
        if not (package_root / relative).exists()
    )
    forbidden = tuple(sorted(_forbidden_paths(
        package_root,
        include_runtime=forbid_runtime_dirs,
    )))
    return PackageCheckResult(
        root=package_root,
        missing_paths=missing,
        forbidden_paths=forbidden,
    )


def format_package_check_result(result: PackageCheckResult) -> str:
    lines = [f"Package root: {result.root}"]
    if result.ok:
        lines.append("OK: Windows package checklist passed")
        return "\n".join(lines)
    if result.missing_paths:
        lines.append("Missing required paths:")
        lines.extend(f"- {path}" for path in result.missing_paths)
    if result.forbidden_paths:
        lines.append("Forbidden runtime/cache paths:")
        lines.extend(f"- {path}" for path in result.forbidden_paths)
    return "\n".join(lines)


def _forbidden_paths(root: Path, *, include_runtime: bool) -> set[str]:
    if not root.exists():
        return set()
    out: set[str] = set()
    for relative in FORBIDDEN_RELEASE_PATHS:
        if (root / relative).exists():
            out.add(relative)
    for path in root.rglob("*"):
        if include_runtime and path.name in FORBIDDEN_NAMES:
            out.add(path.relative_to(root).as_posix())
        if path.is_file() and (
            path.name.endswith(".compiled.json")
            or path.name.endswith(".ntca.json")
        ):
            out.add(path.relative_to(root).as_posix())
    return out
