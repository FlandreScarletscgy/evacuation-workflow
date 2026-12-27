from __future__ import annotations

from dataclasses import dataclass

from ntca_evac_desktop.algorithm.occupants import snap_source_occupants_to_agents


@dataclass(frozen=True)
class FakeCell:
    key: str
    block_id: str
    region_id: str
    cx: float
    cy: float


@dataclass(frozen=True)
class FakeAgent:
    id: int
    cell_key: str
    region_id: str
    x: float
    y: float


@dataclass(frozen=True)
class FakePlan:
    cells: dict[str, FakeCell]
    static_fields: dict[str, dict[str, float]]


def _agent_factory(agent_id, cell):
    return FakeAgent(agent_id, cell.key, cell.region_id, cell.cx, cell.cy)


def test_snap_source_occupants_uses_nearest_reachable_cell_with_z_weight() -> None:
    plan = FakePlan(
        cells={
            "near-wrong-z": FakeCell("near-wrong-z", "room:a", "room:a", 0.0, 0.0),
            "far-right-z": FakeCell("far-right-z", "room:a", "room:a", 1.0, 0.0),
            "blocked": FakeCell("blocked", "room:a", "room:a", 0.1, 0.0),
        },
        static_fields={"room:a": {"near-wrong-z": 1.0, "far-right-z": 1.0, "blocked": float("inf")}},
    )
    compiled = {
        "region_runtimes": [
            {
                "cells": [
                    {"key": "near-wrong-z", "z": 2.0},
                    {"key": "far-right-z", "z": 0.0},
                    {"key": "blocked", "z": 0.0},
                ]
            }
        ]
    }

    agents = snap_source_occupants_to_agents(
        plan,
        compiled,
        [(0.0, 0.0, 0.0)],
        1,
        agent_factory=_agent_factory,
    )

    assert agents == [FakeAgent(0, "far-right-z", "room:a", 1.0, 0.0)]


def test_snap_source_occupants_does_not_reuse_cells() -> None:
    plan = FakePlan(
        cells={
            "a": FakeCell("a", "room:a", "room:a", 0.0, 0.0),
            "b": FakeCell("b", "room:a", "room:a", 1.0, 0.0),
        },
        static_fields={"room:a": {"a": 1.0, "b": 1.0}},
    )

    agents = snap_source_occupants_to_agents(
        plan,
        {"region_runtimes": [{"cells": [{"key": "a", "z": 0.0}, {"key": "b", "z": 0.0}]}]},
        [(0.0, 0.0, 0.0), (0.0, 0.0, 0.0)],
        2,
        agent_factory=_agent_factory,
    )

    assert [agent.cell_key for agent in agents] == ["a", "b"]
