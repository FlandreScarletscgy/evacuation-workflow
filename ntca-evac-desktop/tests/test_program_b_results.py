from __future__ import annotations

import json
from pathlib import Path

import pytest

from ntca_evac_desktop.results_ui.results import (
    component_labels,
    load_ntca_result_directory,
    load_pathfinder_run,
    selected_component_series,
)


def _write_rooms_csv(path: Path, *, room_column: str = "Room08", initial: int = 3) -> None:
    path.write_text(
        '"time(s)","Remaining (Total)","Exited (Total)","' + room_column + '"\n'
        f"0,{initial},0,{initial}\n"
        f"1,1,{initial - 1},1\n"
        f"2,0,{initial},0\n",
        encoding="utf-8",
    )


def test_load_pathfinder_run_reads_room_columns_as_pathfinder_rooms(tmp_path: Path) -> None:
    root = tmp_path / "pathfinder-case"
    root.mkdir()
    _write_rooms_csv(root / "pathfinder-case_rooms.csv")

    run = load_pathfinder_run(root)

    assert run.source == "pathfinder"
    assert run.summary.initial_count == 3
    assert [component.label for component in run.components.values()] == ["Room08"]
    assert component_labels([run], "room") == []


def test_load_pathfinder_run_uses_doors_csv_only_for_global_fallback(tmp_path: Path) -> None:
    root = tmp_path / "pathfinder-case"
    root.mkdir()
    _write_rooms_csv(root / "pathfinder-case_doors.csv", room_column="Door01")

    run = load_pathfinder_run(root)

    assert run.source == "pathfinder"
    assert run.summary.initial_count == 3
    assert run.exited.values == [0, 2, 3]
    assert component_labels([run], "room") == []


def test_load_ntca_result_directory_requires_program_a_c_source(tmp_path: Path) -> None:
    root = tmp_path / "ntca-run"
    root.mkdir()
    _write_rooms_csv(root / "ntca_rooms.csv", room_column="room:0")
    (root / "ntca_summary.json").write_text(
        json.dumps({
            "source": "c_ntca",
            "components": {"rooms": {"0": {"label": "Room08"}}},
        }),
        encoding="utf-8",
    )

    run = load_ntca_result_directory(root)

    assert run.source == "c_ntca"
    assert component_labels([run], "room") == ["Room08"]


def test_load_ntca_result_directory_labels_blocks_as_ntca_objects(tmp_path: Path) -> None:
    root = tmp_path / "ntca-run"
    root.mkdir()
    _write_rooms_csv(root / "ntca_rooms.csv", room_column="block:room:0")
    (root / "ntca_summary.json").write_text(
        json.dumps({
            "source": "c_ntca",
            "components": {"blocks": {"room:0": {"label": "Room08"}}},
        }),
        encoding="utf-8",
    )

    run = load_ntca_result_directory(root)

    assert component_labels([run], "block") == ["Room08 [room:0]"]


def test_selected_room_series_adds_matching_pathfinder_curve(tmp_path: Path) -> None:
    pathfinder_root = tmp_path / "pathfinder-case"
    pathfinder_root.mkdir()
    _write_rooms_csv(pathfinder_root / "pathfinder-case_rooms.csv")
    ntca_root = tmp_path / "ntca-run"
    ntca_root.mkdir()
    _write_rooms_csv(ntca_root / "ntca_rooms.csv", room_column="room:0")
    (ntca_root / "ntca_summary.json").write_text(
        json.dumps({
            "source": "c_ntca",
            "components": {"rooms": {"0": {"label": "Room08"}}},
        }),
        encoding="utf-8",
    )

    series = selected_component_series(
        [load_pathfinder_run(pathfinder_root), load_ntca_result_directory(ntca_root)],
        selected_label="Room08",
        mode="room",
    )

    assert [item.label for item in series] == ["C-NTCA Room08", "Pathfinder Room08"]


def test_selected_room_series_does_not_show_reference_without_ntca(tmp_path: Path) -> None:
    pathfinder_root = tmp_path / "pathfinder-case"
    pathfinder_root.mkdir()
    _write_rooms_csv(pathfinder_root / "pathfinder-case_rooms.csv")

    series = selected_component_series(
        [load_pathfinder_run(pathfinder_root)],
        selected_label="Room08",
        mode="room",
    )

    assert series == []


def test_load_ntca_result_directory_guides_when_results_root_selected(tmp_path: Path) -> None:
    root = tmp_path / "results"
    run_dir = root / "20260706-055301_case_c_ntca"
    run_dir.mkdir(parents=True)
    _write_rooms_csv(run_dir / "ntca_rooms.csv", room_column="room:0")
    (run_dir / "ntca_summary.json").write_text(
        json.dumps({"source": "c_ntca"}),
        encoding="utf-8",
    )

    with pytest.raises(FileNotFoundError, match="timestamped NTCA result directory"):
        load_ntca_result_directory(root)


def test_load_ntca_result_directory_rejects_python_ntca_source(tmp_path: Path) -> None:
    root = tmp_path / "old-run"
    root.mkdir()
    _write_rooms_csv(root / "ntca_rooms.csv")
    (root / "ntca_summary.json").write_text(
        json.dumps({"source": "python_ntca"}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Unsupported NTCA result source"):
        load_ntca_result_directory(root)
