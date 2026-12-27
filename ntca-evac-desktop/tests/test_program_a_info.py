from __future__ import annotations

from dataclasses import dataclass, field

from ntca_evac_desktop.simulation_ui.info import build_info_values


@dataclass
class FakePlan:
    grid_size: float = 0.5
    blocks: dict = field(default_factory=lambda: {"a": object(), "b": object()})
    connect_grids: dict = field(default_factory=lambda: {
        "c1": type("CG", (), {"node_type": "shared"})(),
        "c2": type("CG", (), {"node_type": "exit"})(),
    })
    buffer_grids: dict = field(default_factory=lambda: {"b1": object()})


@dataclass
class FakeResult:
    per_step: list[dict]
    evac_time: int = 3
    initial_count: int = 10
    compute_seconds: float = 0.1234567894
    max_buffered: int = 2
    buffer_transfers: int = 5
    summary: dict = field(default_factory=lambda: {"parallel_workers": 4})


@dataclass
class FakeScenario:
    name: str = "case"


def test_build_info_values_matches_info_panel_fields() -> None:
    values, index, frame_count = build_info_values(
        scenario=FakeScenario(),
        plan=FakePlan(),
        result=FakeResult([
            {"evacuated": 0, "active": 10, "buffered": 0},
            {"evacuated": 2, "active": 8, "buffered": 1},
        ]),
        current_index=9,
        settings={"engine": "C-NTCA", "seconds_per_step": 0.5},
        cpu_count=16,
    )

    assert index == 1
    assert frame_count == 2
    assert values == {
        "scenario": "case",
        "grid_size": 0.5,
        "blocks": 2,
        "connectors": 1,
        "buffers": 1,
        "engine": "C-NTCA",
        "cpu_threads": 16,
        "workers": 4,
        "initial": 10,
        "step": "2 / 2",
        "evacuated": 2,
        "active": 8,
        "buffered": 1,
        "evac_steps": 3,
        "evac_seconds": "1.50",
        "compute": "0.123456789",
        "max_buffered": 2,
        "transfers": 5,
    }


def test_build_info_values_handles_unfinished_result() -> None:
    values, index, frame_count = build_info_values(
        scenario=FakeScenario(),
        plan=FakePlan(),
        result=FakeResult([], evac_time=-1),
        current_index=0,
        settings={"engine": "C-传统CA", "seconds_per_step": 1.0},
        cpu_count=8,
    )

    assert index == 0
    assert frame_count == 0
    assert values["step"] == "0 / 0"
    assert values["evac_seconds"] == "-"
    assert values["engine"] == "C-传统CA"
