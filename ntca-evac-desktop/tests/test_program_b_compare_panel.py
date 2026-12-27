from __future__ import annotations

import inspect

from ntca_evac_desktop.results_ui import compare_panel as program_b_compare_panel
from ntca_evac_desktop.results_ui import results as program_b_results
from ntca_evac_desktop.results_ui.results import (
    ComponentSeries,
    CurveSeries,
    EvacRunData,
    EvacRunSummary,
    PROGRAM_B_SOURCE_ORDER,
    selected_component_series,
)


def test_program_b_compare_panel_is_native_and_c_only() -> None:
    source = inspect.getsource(program_b_compare_panel)

    assert "ntca_gui" not in source
    assert "python_ntca" not in source
    assert "使用当前结果" not in source
    assert "导出当前结果" not in source
    assert "运行并加入" not in source
    assert "误差数字" not in source
    assert "密度" not in source
    assert "Density" not in source
    assert "Flow rate" not in source
    assert "MAE" not in source
    assert "RMSE" not in source
    assert PROGRAM_B_SOURCE_ORDER == ("pathfinder", "c_ntca", "c_traditional_ca")


def test_program_b_results_do_not_compute_error_metrics() -> None:
    source = inspect.getsource(program_b_results)

    assert "ComparisonMetrics" not in source
    assert "compare_runs" not in source
    assert "compare_series" not in source
    assert "interpolate_value" not in source
    assert "flow_series" not in source
    assert "density" not in source
    assert "OccupantStats" not in source
    assert "load_pathfinder_occupants" not in source
    assert "peak_value" not in source
    assert "clear_time" not in source


def test_program_b_default_ntca_directory_is_suite_results(tmp_path: Path) -> None:
    panel = program_b_compare_panel.NativeProgramBResultComparePanel.__new__(
        program_b_compare_panel.NativeProgramBResultComparePanel
    )
    panel.project_root = tmp_path / "suite"

    path = panel._default_ntca_results_directory()

    assert path == tmp_path / "suite" / "results"
    assert path.is_dir()


def test_program_b_block_selection_includes_matching_pathfinder_room() -> None:
    runs = [
        _run(
            "pathfinder",
            [
                _component("pathfinder:room:Room08#3", "Room08", "pathfinder_room", "pathfinder"),
                _component("pathfinder:room:Room10#4", "Room10", "pathfinder_room", "pathfinder"),
            ],
        ),
        _run(
            "c_ntca",
            [
                _component(
                    "c_ntca:block:room:0",
                    "Room08 [room:0]",
                    "ntca_block",
                    "c_ntca",
                    room_label="Room08",
                ),
                _component("c_ntca:room:0", "Room08", "ntca_room", "c_ntca"),
            ],
        ),
    ]

    series = selected_component_series(
        runs,
        selected_label="Room08 [room:0]",
        mode="block",
    )

    assert [item.label for item in series] == [
        "C-NTCA Room08",
        "C-NTCA Room08 [room:0]",
        "Pathfinder Room08",
    ]


def test_program_b_uses_step_points_for_count_curves() -> None:
    points = [(0.0, 9.0), (5.0, 4.0), (10.0, 2.0)]

    stepped = program_b_compare_panel._step_points(points)

    assert stepped == [
        (0.0, 9.0),
        (5.0, 9.0),
        (5.0, 4.0),
        (10.0, 4.0),
        (10.0, 2.0),
    ]


def _run(source: str, components: list[ComponentSeries]) -> EvacRunData:
    return EvacRunData(
        source=source,
        summary=EvacRunSummary(source=source, initial_count=1, total_evac_time=1.0),
        exited=CurveSeries(source, source, "exited", [0.0, 1.0], [0.0, 1.0], "#000000"),
        remaining=CurveSeries(source, source, "remaining", [0.0, 1.0], [1.0, 0.0], "#000000"),
        components={component.key: component for component in components},
    )


def _component(
    key: str,
    label: str,
    component_type: str,
    source: str,
    *,
    room_label: str | None = None,
) -> ComponentSeries:
    return ComponentSeries(
        key=key,
        label=label,
        component_type=component_type,
        source=source,
        occupancy=CurveSeries(label, source, "occupancy", [0.0, 1.0], [1.0, 0.0], "#000000"),
        room_label=room_label,
    )
