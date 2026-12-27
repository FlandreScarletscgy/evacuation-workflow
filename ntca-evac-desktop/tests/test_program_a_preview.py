from __future__ import annotations

from dataclasses import dataclass

from ntca_evac_desktop.simulation_ui.preview import build_initial_agent_preview, initial_state_matrix


@dataclass(frozen=True)
class FakeAgent:
    id: int
    cell_key: str
    region_id: str
    x: float = 0.0
    y: float = 0.0
    active: bool = True


@dataclass(frozen=True)
class FakeBlockGrid:
    walkable_matrix: list[list[int]]
    cell_key_matrix: list[list[str | None]]


@dataclass(frozen=True)
class FakePlan:
    block_grids: dict[str, FakeBlockGrid]


def _plan() -> FakePlan:
    return FakePlan(
        block_grids={
            "room:a": FakeBlockGrid(
                walkable_matrix=[[0, 0], [1, 0]],
                cell_key_matrix=[["a1", "a2"], [None, "a3"]],
            )
        }
    )


def test_initial_state_matrix_marks_active_agents_as_people() -> None:
    matrix = initial_state_matrix(
        _plan(),
        [
            FakeAgent(0, "a2", "room:a"),
            FakeAgent(1, "a3", "room:a", active=False),
        ],
    )

    assert matrix == {"room:a": [[0, 2], [1, 0]]}


def test_build_initial_agent_preview_uses_source_occupants_without_running_simulation() -> None:
    source_agents = [FakeAgent(0, "a2", "room:a")]
    calls = []

    preview = build_initial_agent_preview(
        plan=_plan(),
        compiled={"ok": True},
        source_occupants=[{"x": 1.0, "y": 2.0, "z": 0.0}],
        count=1,
        seed=7,
        spawn_source_func=lambda plan, compiled, points, limit: (
            calls.append(("source", plan, compiled, points, limit)) or source_agents
        ),
        spawn_random_func=lambda *_args: (_ for _ in ()).throw(AssertionError("should not random spawn")),
    )

    assert preview.agents == source_agents
    assert preview.source_agents == source_agents
    assert preview.result.per_step == []
    assert preview.result.state_matrix_series == [{"room:a": [[0, 2], [1, 0]]}]
    assert calls == [("source", _plan(), {"ok": True}, [(1.0, 2.0, 0.0)], 1)]


def test_build_initial_agent_preview_falls_back_to_random_without_source_occupants() -> None:
    random_agents = [FakeAgent(0, "a3", "room:a")]

    preview = build_initial_agent_preview(
        plan=_plan(),
        compiled={},
        source_occupants=[],
        count=1,
        seed=9,
        spawn_source_func=lambda *_args: [],
        spawn_random_func=lambda plan, count, seed: random_agents,
    )

    assert preview.agents == random_agents
    assert preview.source_agents == []
    assert preview.result.state_matrix_series == [{"room:a": [[0, 0], [1, 2]]}]
