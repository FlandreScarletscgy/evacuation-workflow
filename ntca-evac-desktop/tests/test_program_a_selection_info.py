from __future__ import annotations

from ntca_evac_desktop.simulation_ui.selection import SelectedTopologyObject
from ntca_evac_desktop.simulation_ui.selection_info import build_selection_info_values


def _compiled() -> dict:
    return {
        "regions": [
            {"id": "room:10", "label": "Room10"},
        ],
        "nodes": [
            {
                "id": "node-a",
                "type": "other",
                "label": "节点 A",
                "cell_key": "1,1,10",
                "region_ids": ["room:10"],
            },
        ],
        "edges": [
            {
                "id": "edge-a",
                "from_node_id": "node-a",
                "to_node_id": "node-b",
                "region_ids": ["room:10"],
            },
        ],
        "connectors": [
            {
                "id": "connector:node-a:room_10",
                "node_id": "node-a",
                "region_id": "room:10",
                "cell_keys": ["1,1,10", "1,2,10"],
            }
        ],
    }


def test_build_selection_info_values_for_node() -> None:
    values = build_selection_info_values(
        _compiled(),
        SelectedTopologyObject("node", "node-a", "1,1,10"),
    )

    assert values == {
        "selected_kind": "node",
        "selected_id": "node-a",
        "selected_label": "节点 A",
        "selected_cell": "1,1,10",
        "selected_block": "Room10 (room:10)",
    }


def test_build_selection_info_values_for_connector() -> None:
    values = build_selection_info_values(
        _compiled(),
        SelectedTopologyObject("connector", "connector:node-a:room_10", "1,2,10"),
    )

    assert values["selected_kind"] == "connector"
    assert values["selected_id"] == "connector:node-a:room_10"
    assert values["selected_label"] == "node-a"
    assert values["selected_cell"] == "1,2,10"
    assert values["selected_block"] == "Room10 (room:10)"


def test_build_selection_info_values_for_edge() -> None:
    values = build_selection_info_values(
        _compiled(),
        SelectedTopologyObject("edge", "edge-a", "1,1,10"),
    )

    assert values["selected_kind"] == "edge"
    assert values["selected_id"] == "edge-a"
    assert values["selected_label"] == "node-a -> node-b"
    assert values["selected_block"] == "Room10 (room:10)"


def test_build_selection_info_values_returns_empty_state_without_selection() -> None:
    assert build_selection_info_values(_compiled(), None) == {
        "selected_kind": "-",
        "selected_id": "-",
        "selected_label": "-",
        "selected_cell": "-",
        "selected_block": "-",
    }
