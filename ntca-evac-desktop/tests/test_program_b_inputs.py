from __future__ import annotations

import json
from pathlib import Path

from ntca_evac_desktop.results_ui.inputs import (
    ProgramBInputSummary,
    load_program_b_input_pair,
)


def _write_rooms_csv(path: Path, initial: int = 3) -> None:
    path.write_text(
        '"time(s)","Remaining (Total)","Exited (Total)"\n'
        f"0,{initial},0\n"
        f"1,1,{initial - 1}\n"
        f"2,0,{initial}\n",
        encoding="utf-8",
    )


def test_load_program_b_input_pair_uses_native_result_loaders(tmp_path: Path) -> None:
    pathfinder_dir = tmp_path / "pathfinder-case"
    pathfinder_dir.mkdir()
    _write_rooms_csv(pathfinder_dir / "pathfinder-case_rooms.csv")

    ntca_dir = tmp_path / "ntca-run"
    ntca_dir.mkdir()
    _write_rooms_csv(ntca_dir / "ntca_rooms.csv")
    (ntca_dir / "ntca_summary.json").write_text(
        json.dumps({"source": "c_ntca"}),
        encoding="utf-8",
    )

    summary = load_program_b_input_pair(
        pathfinder_dir=pathfinder_dir,
        ntca_dir=ntca_dir,
    )

    assert isinstance(summary, ProgramBInputSummary)
    assert summary.pathfinder.source == "pathfinder"
    assert summary.ntca.source == "c_ntca"
    assert summary.pathfinder_initial_count == 3
    assert summary.ntca_initial_count == 3
    assert summary.sources == ("pathfinder", "c_ntca")
