from __future__ import annotations

from dataclasses import dataclass

from ntca_evac_desktop.simulation_ui.block_counts import (
    build_block_count_info_values,
    selected_block_id_from_cell_key,
    selected_block_id_from_topology,
)
from ntca_evac_desktop.simulation_ui.selection import SelectedTopologyObject


@dataclass
class FakeAgent:
    region_id: str
    cell_key: str


@dataclass
class FakeBlock:
    label: str


@dataclass
class FakePlan:
    blocks: dict[str, FakeBlock]


def _compiled() -> dict:
    return {
        "nodes": [
            {"id": "node-a", "region_ids": ["room:a"], "cell_key": "1,1,a"},
        ],
        "edges": [
            {"id": "edge-a", "region_ids": ["room:b"]},
        ],
        "connectors": [
            {"id": "connector-a", "region_id": "room:c"},
        ],
    }


def test_selected_block_id_from_cell_key_normalizes_room_prefix() -> None:
    assert selected_block_id_from_cell_key("1,2,10") == "room:10"
    assert selected_block_id_from_cell_key("1,2,room:10") == "room:10"
    assert selected_block_id_from_cell_key("bad") is None


def test_selected_block_id_from_topology_uses_object_region() -> None:
    assert selected_block_id_from_topology(
        _compiled(),
        SelectedTopologyObject("node", "node-a", "1,1,a"),
    ) == "room:a"
    assert selected_block_id_from_topology(
        _compiled(),
        SelectedTopologyObject("edge", "edge-a", "1,1,b"),
    ) == "room:b"
    assert selected_block_id_from_topology(
        _compiled(),
        SelectedTopologyObject("connector", "connector-a", "1,1,c"),
    ) == "room:c"


def test_build_block_count_info_values_shows_original_effective_and_override() -> None:
    values = build_block_count_info_values(
        block_id="room:a",
        source_agents=[
            FakeAgent("room:a", "a1"),
            FakeAgent("room:a", "a2"),
            FakeAgent("room:b", "b1"),
        ],
        agents=[
            FakeAgent("room:a", "a3"),
            FakeAgent("room:b", "b1"),
        ],
        block_overrides={"room:a": 1},
    )

    assert values == {
        "block_count_block": "room:a",
        "block_original_count": 2,
        "block_effective_count": 1,
        "block_override_count": 1,
        "block_override_entry": "1",
    }


def test_build_block_count_info_values_uses_current_count_without_override() -> None:
    values = build_block_count_info_values(
        block_id="room:a",
        source_agents=[],
        agents=[FakeAgent("room:a", "a1"), FakeAgent("room:b", "b1")],
        block_overrides={},
    )

    assert values["block_original_count"] == "-"
    assert values["block_effective_count"] == 1
    assert values["block_override_count"] == "-"
    assert values["block_override_entry"] == "1"


def test_build_block_count_info_values_uses_plan_block_display_name() -> None:
    values = build_block_count_info_values(
        block_id="room:a",
        source_agents=[],
        agents=[FakeAgent("room:a", "a1")],
        block_overrides={},
        plan=FakePlan(blocks={"room:a": FakeBlock("Room A")}),
    )

    assert values["block_count_block"] == "Room A (room:a)"


def test_build_block_count_info_values_empty_without_block() -> None:
    values = build_block_count_info_values(
        block_id=None,
        source_agents=[FakeAgent("room:a", "a1")],
        agents=[FakeAgent("room:a", "a1")],
        block_overrides={"room:a": 0},
    )

    assert values == {
        "block_count_block": "-",
        "block_original_count": "-",
        "block_effective_count": "-",
        "block_override_count": "-",
        "block_override_entry": "",
    }
