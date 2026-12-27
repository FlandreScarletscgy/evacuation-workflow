from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..runtime_config import ProgramBConfig


@dataclass(frozen=True)
class ProgramBShellSpec:
    title: str
    project_root: Path
    enable_simulation_run: bool


ProgramBAppFactory = Callable[[ProgramBShellSpec], int | None]


def build_program_b_shell_spec(config: ProgramBConfig) -> ProgramBShellSpec:
    return ProgramBShellSpec(
        title="NTCA 结果对比",
        project_root=config.project_root,
        enable_simulation_run=config.enable_simulation_run,
    )


def launch_program_b(
    config: ProgramBConfig | None = None,
    *,
    app_factory: ProgramBAppFactory | None = None,
) -> int:
    resolved = config or ProgramBConfig.from_project_root()
    factory = app_factory or _default_app_factory
    result = factory(build_program_b_shell_spec(resolved))
    return 0 if result is None else int(result)


def _default_app_factory(spec: ProgramBShellSpec) -> int:
    from .app import create_program_b_app

    app = create_program_b_app(spec)
    app.mainloop()
    return 0
