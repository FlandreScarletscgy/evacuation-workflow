from __future__ import annotations

from ntca_evac_desktop.simulation_ui.selection import (
    SelectedTopologyObject,
    select_topology_object_at_cell,
    topology_objects_for_cell,
)


def _compiled() -> dict:
    return {
        "nodes": [
            {"id": "node-a", "type": "other", "label": "A", "cell_key": "1,1,10"},
            {"id": "node-b", "type": "exit", "label": "B", "cell_key": "4,1,10"},
        ],
        "edges": [
            {
                "id": "edge-a",
                "from_node_id": "node-a",
                "to_node_id": "node-b",
                "segments": [
                    {"cell_keys": ["1,1,10", "2,1,10", "3,1,10", "4,1,10"]},
                ],
            }
        ],
        "connectors": [
            {
                "id": "connector:node-a:room_10",
                "node_id": "node-a",
                "cell_keys": ["1,1,10", "1,2,10"],
            }
        ],
    }


def test_topology_objects_for_cell_returns_all_hits_in_stable_order() -> None:
    hits = topology_objects_for_cell(_compiled(), "1,1,10")

    assert hits == [
        SelectedTopologyObject(kind="node", object_id="node-a", cell_key="1,1,10"),
        SelectedTopologyObject(kind="connector", object_id="connector:node-a:room_10", cell_key="1,1,10"),
        SelectedTopologyObject(kind="edge", object_id="edge-a", cell_key="1,1,10"),
    ]


def test_select_topology_object_prefers_node_then_connector_then_edge() -> None:
    compiled = _compiled()

    assert select_topology_object_at_cell(compiled, "1,1,10") == SelectedTopologyObject(
        kind="node",
        object_id="node-a",
        cell_key="1,1,10",
    )
    assert select_topology_object_at_cell(compiled, "1,2,10") == SelectedTopologyObject(
        kind="connector",
        object_id="connector:node-a:room_10",
        cell_key="1,2,10",
    )
    assert select_topology_object_at_cell(compiled, "2,1,10") == SelectedTopologyObject(
        kind="edge",
        object_id="edge-a",
        cell_key="2,1,10",
    )


def test_select_topology_object_respects_visible_cells_filter() -> None:
    assert select_topology_object_at_cell(
        _compiled(),
        "2,1,10",
        visible_cell_keys={"1,1,10"},
    ) is None


def test_select_topology_object_returns_none_for_empty_cell() -> None:
    assert select_topology_object_at_cell(_compiled(), "8,8,10") is None
