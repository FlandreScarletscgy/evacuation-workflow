from __future__ import annotations

import pytest

from ntca_evac_desktop.simulation_ui.topology import (
    add_other_node,
    add_same_block_edge,
    delete_topology_object,
)


def _compiled() -> dict:
    return {
        "ok": True,
        "grid_size": 0.5,
        "region_runtimes": [
            {
                "region_id": "room:1",
                "cells": [
                    {"key": "0,0,1", "c": 0, "r": 0},
                    {"key": "1,0,1", "c": 1, "r": 0},
                    {"key": "2,0,1", "c": 2, "r": 0},
                    {"key": "3,0,1", "c": 3, "r": 0},
                ],
            },
            {
                "region_id": "room:2",
                "cells": [{"key": "5,0,2", "c": 5, "r": 0}],
            },
        ],
        "nodes": [
            {"id": "exit-a", "type": "exit", "region_ids": ["room:1"], "cell_key": "0,0,1"},
            {"id": "other-a", "type": "other", "region_ids": ["room:1"], "cell_key": "1,0,1"},
            {"id": "other-b", "type": "other", "region_ids": ["room:2"], "cell_key": "5,0,2"},
        ],
        "edges": [
            {
                "id": "edge-a",
                "from_node_id": "exit-a",
                "to_node_id": "other-a",
                "grid_size": 0.5,
                "distance": 0.5,
                "region_ids": ["room:1"],
                "cell_keys_count": 2,
                "segments": [
                    {
                        "id": "edge-a:seg-1",
                        "region_id": "room:1",
                        "cell_count": 2,
                        "cell_keys": ["0,0,1", "1,0,1"],
                    }
                ],
            },
            {
                "id": "edge-b",
                "from_node_id": "other-a",
                "to_node_id": "other-b",
                "grid_size": 0.5,
                "distance": 2.0,
                "region_ids": ["room:1", "room:2"],
                "cell_keys_count": 2,
                "segments": [],
            },
        ],
        "connectors": [
            {
                "id": "connector:exit-a:room_1",
                "node_id": "exit-a",
                "node_type": "exit",
                "region_id": "room:1",
                "role": "sink",
                "cell_keys": ["0,0,1"],
                "anchor_cell_key": "0,0,1",
                "cell_count": 1,
                "capacity_per_step": 1,
            },
            {
                "id": "connector:other-a:room_1",
                "node_id": "other-a",
                "node_type": "other",
                "region_id": "room:1",
                "role": "internal",
                "cell_keys": ["1,0,1"],
                "anchor_cell_key": "1,0,1",
                "cell_count": 1,
                "capacity_per_step": 1,
            },
        ],
        "connector_links": [
            {
                "edge_id": "edge-a",
                "from_node_id": "exit-a",
                "to_node_id": "other-a",
                "from_connector_id": "connector:exit-a:room_1",
                "to_connector_id": "connector:other-a:room_1",
                "from_region_id": "room:1",
                "to_region_id": "room:1",
                "segment_count": 1,
            },
            {
                "edge_id": "edge-b",
                "from_node_id": "other-a",
                "to_node_id": "other-b",
                "from_connector_id": "connector:other-a:room_1",
                "to_connector_id": "",
                "from_region_id": "room:1",
                "to_region_id": "room:2",
                "segment_count": 0,
            },
        ],
        "adjacency": {
            "exit-a": ["other-a"],
            "other-a": ["exit-a", "other-b"],
            "other-b": ["other-a"],
        },
        "exit_node_ids": ["exit-a"],
    }


def test_delete_topology_node_removes_related_edges_connectors_and_adjacency() -> None:
    original = _compiled()

    edited = delete_topology_object(original, "other-a")

    assert [item["id"] for item in edited["nodes"]] == ["exit-a", "other-b"]
    assert edited["edges"] == []
    assert edited["connectors"] == [original["connectors"][0]]
    assert edited["connector_links"] == []
    assert edited["adjacency"] == {"exit-a": [], "other-b": []}
    assert edited["exit_node_ids"] == ["exit-a"]
    assert len(original["edges"]) == 2


def test_delete_topology_edge_removes_link_and_rebuilds_adjacency() -> None:
    edited = delete_topology_object(_compiled(), "edge-a")

    assert [item["id"] for item in edited["edges"]] == ["edge-b"]
    assert [item["edge_id"] for item in edited["connector_links"]] == ["edge-b"]
    assert edited["adjacency"] == {
        "exit-a": [],
        "other-a": ["other-b"],
        "other-b": ["other-a"],
    }


def test_add_other_node_creates_node_connector_and_adjacency_entry() -> None:
    original = _compiled()

    edited = add_other_node(
        original,
        node_id="other-new",
        cell_key="2,0,1",
        x=1.0,
        y=0.0,
        label="手动节点",
        connector_cell_keys=["2,0,1", "2,1,1"],
    )

    node = edited["nodes"][-1]
    connector = edited["connectors"][-1]
    assert node == {
        "id": "other-new",
        "type": "other",
        "source_type": "manual",
        "label": "手动节点",
        "x": 1.0,
        "y": 0.0,
        "region_ids": ["room:1"],
        "cell_key": "2,0,1",
    }
    assert connector["id"] == "connector:other-new:room_1"
    assert connector["node_id"] == "other-new"
    assert connector["role"] == "internal"
    assert connector["cell_keys"] == ["2,0,1", "2,1,1"]
    assert edited["adjacency"]["other-new"] == []
    assert len(original["nodes"]) == 3


def test_add_same_block_edge_accepts_nodes_in_same_region() -> None:
    compiled = add_other_node(_compiled(), node_id="other-new", cell_key="2,0,1", x=1.0, y=0.0)

    edited = add_same_block_edge(
        compiled,
        edge_id="edge-new",
        from_node_id="other-a",
        to_node_id="other-new",
        cell_keys=["1,0,1", "2,0,1"],
    )

    edge = edited["edges"][-1]
    link = edited["connector_links"][-1]
    assert edge["id"] == "edge-new"
    assert edge["region_ids"] == ["room:1"]
    assert edge["cell_keys_count"] == 2
    assert edge["segments"] == [
        {
            "id": "edge-new:seg-1",
            "region_id": "room:1",
            "cell_count": 2,
            "cell_keys": ["1,0,1", "2,0,1"],
        }
    ]
    assert edited["adjacency"]["other-a"] == ["exit-a", "other-b", "other-new"]
    assert edited["adjacency"]["other-new"] == ["other-a"]
    assert link["from_connector_id"] == "connector:other-a:room_1"
    assert link["to_connector_id"] == "connector:other-new:room_1"


def test_add_same_block_edge_rebuilds_path_from_compiled_grid_when_cell_keys_omitted() -> None:
    compiled = add_other_node(_compiled(), node_id="other-new", cell_key="3,0,1", x=1.5, y=0.0)

    edited = add_same_block_edge(
        compiled,
        edge_id="edge-new",
        from_node_id="other-a",
        to_node_id="other-new",
    )

    edge = edited["edges"][-1]
    assert edge["cell_keys_count"] == 3
    assert edge["distance"] == 1.0
    assert edge["segments"][0]["cell_keys"] == ["1,0,1", "2,0,1", "3,0,1"]


def test_add_same_block_edge_rejects_diagonal_manual_cell_keys() -> None:
    compiled = _compiled()
    compiled["region_runtimes"][0]["cells"].append({"key": "2,1,1", "c": 2, "r": 1})
    compiled = add_other_node(compiled, node_id="other-new", cell_key="2,1,1", x=1.0, y=0.5)

    with pytest.raises(ValueError, match="orthogonal"):
        add_same_block_edge(
            compiled,
            edge_id="edge-new",
            from_node_id="other-a",
            to_node_id="other-new",
            cell_keys=["1,0,1", "2,1,1"],
        )


def test_add_same_block_edge_rejects_manual_cell_keys_that_do_not_match_endpoints() -> None:
    compiled = add_other_node(_compiled(), node_id="other-new", cell_key="3,0,1", x=1.5, y=0.0)

    with pytest.raises(ValueError, match="start and end"):
        add_same_block_edge(
            compiled,
            edge_id="edge-new",
            from_node_id="other-a",
            to_node_id="other-new",
            cell_keys=["2,0,1", "3,0,1"],
        )


def test_add_same_block_edge_rejects_cross_block_nodes() -> None:
    with pytest.raises(ValueError, match="same block"):
        add_same_block_edge(
            _compiled(),
            edge_id="edge-cross",
            from_node_id="other-a",
            to_node_id="other-b",
            cell_keys=["1,0,1", "5,0,2"],
        )
