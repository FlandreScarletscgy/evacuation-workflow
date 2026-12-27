from __future__ import annotations

from dataclasses import dataclass

from ntca_evac_desktop.algorithm.spawn import spawn_agents_with_block_overrides


@dataclass(frozen=True)
class FakeCell:
    key: str
    region_id: str
    cx: float
    cy: float

    @property
    def block_id(self) -> str:
        return self.region_id


@dataclass
class FakeAgent:
    id: int
    cell_key: str
    region_id: str
    x: float
    y: float


@dataclass
class FakePlan:
    cells: dict[str, FakeCell]
    static_fields: dict[str, dict[str, float]]


def _plan() -> FakePlan:
    return FakePlan(
        cells={
            "a1": FakeCell("a1", "room:a", 1.0, 1.0),
            "a2": FakeCell("a2", "room:a", 2.0, 1.0),
            "b1": FakeCell("b1", "room:b", 1.0, 2.0),
        },
        static_fields={
            "room:a": {"a1": 1.0, "a2": 2.0},
            "room:b": {"b1": 1.0},
        },
    )


def _agent_factory(agent_id, cell):
    return FakeAgent(
        id=agent_id,
        cell_key=cell.key,
        region_id=cell.region_id,
        x=cell.cx,
        y=cell.cy,
    )


def test_spawn_agents_with_block_overrides_replaces_only_target_block() -> None:
    source_agents = [
        FakeAgent(0, "a1", "room:a", 1.0, 1.0),
        FakeAgent(1, "b1", "room:b", 1.0, 2.0),
    ]

    agents = spawn_agents_with_block_overrides(
        plan=_plan(),
        compiled={},
        source_points=[(1.0, 1.0, 0.0), (1.0, 2.0, 0.0)],
        count=2,
        block_overrides={"room:a": 2},
        seed=3,
        spawn_source_func=lambda *_args: source_agents,
        agent_factory=_agent_factory,
    )

    assert [agent.id for agent in agents] == [0, 1, 2]
    assert [(agent.region_id, agent.cell_key) for agent in agents] == [
        ("room:b", "b1"),
        ("room:a", "a2"),
        ("room:a", "a1"),
    ]


def test_spawn_agents_with_block_overrides_zero_clears_target_block() -> None:
    source_agents = [
        FakeAgent(0, "a1", "room:a", 1.0, 1.0),
        FakeAgent(1, "b1", "room:b", 1.0, 2.0),
    ]

    agents = spawn_agents_with_block_overrides(
        plan=_plan(),
        compiled={},
        source_points=[(1.0, 1.0, 0.0), (1.0, 2.0, 0.0)],
        count=2,
        block_overrides={"room:a": 0},
        seed=3,
        spawn_source_func=lambda *_args: source_agents,
        agent_factory=_agent_factory,
    )

    assert [(agent.region_id, agent.cell_key) for agent in agents] == [("room:b", "b1")]


def test_spawn_agents_with_block_overrides_can_work_without_source_agents() -> None:
    agents = spawn_agents_with_block_overrides(
        plan=_plan(),
        compiled={},
        source_points=[],
        count=0,
        block_overrides={"room:a": 1},
        seed=3,
        spawn_source_func=lambda *_args: [],
        agent_factory=_agent_factory,
    )

    assert [(agent.region_id, agent.cell_key) for agent in agents] == [("room:a", "a2")]
