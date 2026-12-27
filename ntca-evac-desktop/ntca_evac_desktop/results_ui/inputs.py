from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .results import load_ntca_result_directory, load_pathfinder_run


@dataclass(frozen=True)
class ProgramBInputSummary:
    pathfinder: object
    ntca: object
    pathfinder_initial_count: int
    ntca_initial_count: int
    sources: tuple[str, str]


def load_program_b_input_pair(
    *,
    pathfinder_dir: str | Path,
    ntca_dir: str | Path,
) -> ProgramBInputSummary:
    pathfinder = load_pathfinder_run(Path(pathfinder_dir))
    ntca = load_ntca_result_directory(Path(ntca_dir))
    return ProgramBInputSummary(
        pathfinder=pathfinder,
        ntca=ntca,
        pathfinder_initial_count=int(pathfinder.summary.initial_count),
        ntca_initial_count=int(ntca.summary.initial_count),
        sources=(str(pathfinder.source), str(ntca.source)),
    )
