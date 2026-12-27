from __future__ import annotations

from dataclasses import dataclass
import sys
from pathlib import Path
from typing import Callable, MutableSequence

from ..runtime_config import ProgramAConfig


@dataclass(frozen=True)
class ProgramAShellSpec:
    title: str
    project_root: Path
    default_scenario: Path
    visible_engines: tuple[str, ...]
    default_engine: str


AppFactory = Callable[[ProgramAShellSpec], int | None]


def ensure_source_paths(
    config: ProgramAConfig,
    sys_path: MutableSequence[str] | None = None,
) -> None:
    paths = sys.path if sys_path is None else sys_path
    for path in reversed(config.source_paths):
        text = str(path)
        if text not in paths:
            paths.insert(0, text)


def build_shell_spec(config: ProgramAConfig) -> ProgramAShellSpec:
    return ProgramAShellSpec(
        title="NTCA 疏散仿真",
        project_root=config.project_root,
        default_scenario=config.default_scenario,
        visible_engines=config.visible_engines,
        default_engine=config.default_engine,
    )


def launch_program_a(
    config: ProgramAConfig | None = None,
    *,
    app_factory: AppFactory | None = None,
    sys_path: MutableSequence[str] | None = None,
) -> int:
    resolved = config or ProgramAConfig.from_project_root()
    ensure_source_paths(resolved, sys_path)
    factory = app_factory or _default_app_factory
    result = factory(build_shell_spec(resolved))
    return 0 if result is None else int(result)


def _default_app_factory(spec: ProgramAShellSpec) -> int:
    from .app import create_program_a_app

    app = create_program_a_app(spec)
    app.mainloop()
    return 0
