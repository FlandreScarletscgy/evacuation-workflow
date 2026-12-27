from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    project_root: Path
    scenario_path: Path
    ntca_root: Path
    frontend_dist: Path
    max_agents: int = 1500

    @classmethod
    def from_environment(cls) -> "Settings":
        project_root = PROJECT_ROOT
        return cls(
            project_root=project_root,
            scenario_path=Path(
                os.environ.get(
                    "NTCA_WEB_SCENARIO",
                    project_root / "fixtures" / "scenario.compiled.json",
                )
            ).resolve(),
            ntca_root=Path(
                os.environ.get(
                    "NTCA_PROJECT_ROOT",
                    project_root.parent / "ntca-evac-desktop",
                )
            ).resolve(),
            frontend_dist=Path(
                os.environ.get(
                    "NTCA_WEB_FRONTEND_DIST",
                    project_root / "frontend" / "dist",
                )
            ).resolve(),
            max_agents=max(1, int(os.environ.get("NTCA_WEB_MAX_AGENTS", "1500"))),
        )
