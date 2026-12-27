from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

from .algorithm.policy import DEFAULT_ENGINE, VISIBLE_ENGINE_VALUES


DEFAULT_NTCA_PROJECT_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_SCENARIO = "一教1000.txt"


def source_path_entries(project_root: str | Path) -> tuple[Path, Path]:
    root = Path(project_root)
    return (
        root / "algorithm_core",
        root / "gui_frontend",
    )


def default_project_root(package_root: str | Path | None = None) -> Path:
    configured = os.environ.get("NTCA_PROJECT_ROOT")
    if configured:
        return Path(configured)
    root = Path(package_root) if package_root is not None else Path(__file__).resolve().parents[1]
    if (root / "algorithm_core").is_dir() and (root / "gui_frontend").is_dir():
        return root
    return DEFAULT_NTCA_PROJECT_ROOT


def preferred_scenario_path(project_root: str | Path) -> Path:
    root = Path(project_root)
    return root / "references" / "maps" / DEFAULT_SCENARIO


@dataclass(frozen=True)
class ProgramAConfig:
    project_root: Path
    default_scenario: Path
    source_paths: tuple[Path, Path]
    visible_engines: tuple[str, ...] = VISIBLE_ENGINE_VALUES
    default_engine: str = DEFAULT_ENGINE

    @classmethod
    def from_project_root(
        cls,
        project_root: str | Path | None = None,
        *,
        package_root: str | Path | None = None,
    ) -> "ProgramAConfig":
        root = Path(project_root) if project_root is not None else default_project_root(package_root)
        return cls(
            project_root=root,
            default_scenario=preferred_scenario_path(root),
            source_paths=source_path_entries(root),
        )


@dataclass(frozen=True)
class ProgramBConfig:
    project_root: Path
    enable_simulation_run: bool = False

    @classmethod
    def from_project_root(
        cls,
        project_root: str | Path | None = None,
        *,
        package_root: str | Path | None = None,
    ) -> "ProgramBConfig":
        root = Path(project_root) if project_root is not None else default_project_root(package_root)
        return cls(project_root=root)
