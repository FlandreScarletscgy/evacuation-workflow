from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from ntca_evac_desktop.results_ui.export import (
    export_program_a_run,
    result_run_directory,
    source_id_for_engine,
)


class FakeScenario:
    name = "case"
    compiled = {"ok": True}


class FakeAgent:
    def __init__(self, agent_id: int, cell_key: str | None, region_id: str | None) -> None:
        self.id = agent_id
        self.cell_key = cell_key
        self.region_id = region_id
        self.x = 1.5
        self.y = 2.5
        self.active = True
        self.buffer_id = None


def test_export_program_a_run_writes_flat_timestamped_result_folder(tmp_path: Path) -> None:
    room_calls = []
    summary_calls = []

    def fake_rooms_writer(*args, **kwargs):
        room_calls.append((args, kwargs))
        Path(args[2]).write_text("rooms", encoding="utf-8")

    def fake_summary_writer(*args, **kwargs):
        summary_calls.append((args, kwargs))
        Path(args[2]).write_text("summary", encoding="utf-8")

    result = export_program_a_run(
        scenario=FakeScenario(),
        scenario_path=Path("case.compiled.json"),
        plan="plan",
        result="result",
        settings={"seconds_per_step": 0.5, "engine": "C-NTCA", "seed": 7, "max_steps": 20},
        output_root=tmp_path,
        source_agents="embedded_source_occupants",
        rooms_writer=fake_rooms_writer,
        summary_writer=fake_summary_writer,
        clock=lambda: datetime(2026, 7, 6, 5, 53, 1),
    )

    assert result.run_dir == tmp_path / "20260706-055301_case_c_ntca"
    assert result.initial_agents_path is None
    assert (result.run_dir / "ntca_rooms.csv").read_text(encoding="utf-8") == "rooms"
    assert (result.run_dir / "ntca_summary.json").read_text(encoding="utf-8") == "summary"
    assert room_calls[0][0] == ("result", 0.5, result.run_dir / "ntca_rooms.csv")
    assert room_calls[0][1] == {"plan": "plan", "compiled": {"ok": True}}
    assert summary_calls[0][0] == ("result", 0.5, result.run_dir / "ntca_summary.json")
    assert summary_calls[0][1] == {
        "engine": "C-NTCA",
        "scenario_name": "case",
        "scenario_path": "case.compiled.json",
        "seed": 7,
        "max_steps": 20,
        "source_agents": "embedded_source_occupants",
        "plan": "plan",
        "compiled": {"ok": True},
    }


def test_export_program_a_run_optionally_writes_initial_agents(tmp_path: Path) -> None:
    def fake_rooms_writer(*args, **_kwargs):
        Path(args[2]).write_text("rooms", encoding="utf-8")

    def fake_summary_writer(*args, **_kwargs):
        Path(args[2]).write_text("summary", encoding="utf-8")

    result = export_program_a_run(
        scenario=FakeScenario(),
        scenario_path=Path("case.compiled.json"),
        plan="plan",
        result="result",
        settings={"seconds_per_step": 1.0, "engine": "C-传统CA"},
        output_root=tmp_path,
        source_agents="manual_block_counts",
        agents=[FakeAgent(3, "1,2,room:4", "room:4")],
        include_initial_agents=True,
        rooms_writer=fake_rooms_writer,
        summary_writer=fake_summary_writer,
        clock=lambda: datetime(2026, 7, 6, 5, 54, 12),
    )

    assert result.run_dir == tmp_path / "20260706-055412_case_c_traditional_ca"
    assert result.initial_agents_path == result.run_dir / "initial_agents.json"
    saved = json.loads(result.initial_agents_path.read_text(encoding="utf-8"))
    assert saved == [
        {
            "id": 3,
            "cell_key": "1,2,room:4",
            "region_id": "room:4",
            "x": 1.5,
            "y": 2.5,
            "active": True,
            "buffer_id": None,
        }
    ]


def test_result_run_directory_adds_suffix_when_timestamp_folder_exists(tmp_path: Path) -> None:
    now = datetime(2026, 7, 6, 5, 53, 1)
    existing = tmp_path / "20260706-055301_case_c_ntca"
    existing.mkdir()

    path = result_run_directory(
        output_root=tmp_path,
        scenario_name="case",
        source="c_ntca",
        now=now,
    )

    assert path == tmp_path / "20260706-055301_case_c_ntca-001"


def test_source_id_for_engine_is_c_only() -> None:
    assert source_id_for_engine("C-NTCA") == "c_ntca"
    assert source_id_for_engine("C-传统CA") == "c_traditional_ca"
