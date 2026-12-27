from __future__ import annotations

import csv
import json
from io import StringIO

import pytest

from pf_core import (
    Block,
    BlockGrid,
    CellAction,
    ConnectGrid,
    Network,
    ParallelAgent,
    ParallelPlan,
    ParallelSimulationResult,
    analyze_parallel_phase,
    build_parallel_plan,
    compute_node_distances,
    parallel_scan_aggregates_csv,
    parallel_scan_report_payload,
    parallel_scan_runs_csv,
    run_parallel_scan,
    simulate_parallel,
    spawn_parallel_from_points,
    spawn_parallel_random,
    write_parallel_scan_report,
)
from pf_core.parallel_simulation import (
    DirectedSegmentAction,
    ParallelConnector,
    ParallelRegionRuntime,
)


def _two_region_compiled() -> dict:
    return {
        "ok": True,
        "grid_size": 1.0,
        "exit_node_ids": ["exit"],
        "nodes": [
            {
                "id": "source",
                "type": "other",
                "source_type": "other",
                "label": "source",
                "x": 0.5,
                "y": 0.5,
                "region_ids": ["region:a"],
                "cell_key": "0,0,10",
            },
            {
                "id": "exit",
                "type": "exit",
                "source_type": "exit",
                "label": "exit",
                "x": 3.5,
                "y": 0.5,
                "region_ids": ["region:b"],
                "cell_key": "3,0,20",
            },
        ],
        "edges": [
            {
                "id": "edge-source-exit",
                "from_node_id": "source",
                "to_node_id": "exit",
                "grid_size": 1.0,
                "distance": 4.0,
                "region_ids": ["region:a", "region:b"],
                "cell_keys_count": 4,
                "segments": [
                    {
                        "id": "edge-source-exit:seg-1",
                        "region_id": "region:a",
                        "cell_count": 2,
                        "cell_keys": ["0,0,10", "1,0,10"],
                    },
                    {
                        "id": "edge-source-exit:seg-2",
                        "region_id": "region:b",
                        "cell_count": 2,
                        "cell_keys": ["2,0,20", "3,0,20"],
                    },
                ],
            }
        ],
        "region_runtimes": [
            {
                "region_id": "region:a",
                "room_id": 10,
                "grid_size": 1.0,
                "origin_c": 0,
                "origin_r": 0,
                "cols": 2,
                "rows": 1,
                "cell_count": 2,
                "cell_keys": ["0,0,10", "1,0,10"],
                "cells": [
                    {
                        "key": "0,0,10",
                        "c": 0,
                        "r": 0,
                        "local_c": 0,
                        "local_r": 0,
                        "cx": 0.5,
                        "cy": 0.5,
                    },
                    {
                        "key": "1,0,10",
                        "c": 1,
                        "r": 0,
                        "local_c": 1,
                        "local_r": 0,
                        "cx": 1.5,
                        "cy": 0.5,
                    },
                ],
            },
            {
                "region_id": "region:b",
                "room_id": 20,
                "grid_size": 1.0,
                "origin_c": 2,
                "origin_r": 0,
                "cols": 2,
                "rows": 1,
                "cell_count": 2,
                "cell_keys": ["2,0,20", "3,0,20"],
                "cells": [
                    {
                        "key": "2,0,20",
                        "c": 2,
                        "r": 0,
                        "local_c": 0,
                        "local_r": 0,
                        "cx": 2.5,
                        "cy": 0.5,
                    },
                    {
                        "key": "3,0,20",
                        "c": 3,
                        "r": 0,
                        "local_c": 1,
                        "local_r": 0,
                        "cx": 3.5,
                        "cy": 0.5,
                    },
                ],
            },
        ],
        "connectors": [
            {
                "id": "connector:source:region_a",
                "node_id": "source",
                "node_type": "other",
                "region_id": "region:a",
                "role": "internal",
                "cell_keys": ["0,0,10"],
                "anchor_cell_key": "0,0,10",
                "cell_count": 1,
                "capacity_per_step": 1,
            },
            {
                "id": "connector:exit:region_b",
                "node_id": "exit",
                "node_type": "exit",
                "region_id": "region:b",
                "role": "sink",
                "cell_keys": ["3,0,20"],
                "anchor_cell_key": "3,0,20",
                "cell_count": 1,
                "capacity_per_step": 1,
            },
        ],
        "connector_links": [
            {
                "edge_id": "edge-source-exit",
                "from_node_id": "source",
                "to_node_id": "exit",
                "from_connector_id": "connector:source:region_a",
                "to_connector_id": "connector:exit:region_b",
                "from_region_id": "region:a",
                "to_region_id": "region:b",
                "segment_count": 2,
            }
        ],
        "adjacency": {"source": ["exit"], "exit": ["source"]},
        "issues": [],
    }


def _shared_node_chain_compiled() -> dict:
    data = _two_region_compiled()
    data["nodes"] = [
        {
            "id": "source",
            "type": "other",
            "source_type": "other",
            "label": "source",
            "x": 0.5,
            "y": 0.5,
            "region_ids": ["region:a"],
            "cell_key": "0,0,10",
        },
        {
            "id": "shared",
            "type": "shared",
            "source_type": "transition",
            "label": "shared",
            "x": 1.5,
            "y": 0.5,
            "region_ids": ["region:a", "region:b"],
            "cell_key": "1,0,10",
        },
        {
            "id": "exit",
            "type": "exit",
            "source_type": "exit",
            "label": "exit",
            "x": 3.5,
            "y": 0.5,
            "region_ids": ["region:b"],
            "cell_key": "3,0,20",
        },
    ]
    data["edges"] = [
        {
            "id": "edge-source-shared",
            "from_node_id": "source",
            "to_node_id": "shared",
            "grid_size": 1.0,
            "distance": 2.0,
            "region_ids": ["region:a"],
            "cell_keys_count": 2,
            "segments": [
                {
                    "id": "edge-source-shared:seg-1",
                    "region_id": "region:a",
                    "cell_count": 2,
                    "cell_keys": ["0,0,10", "1,0,10"],
                }
            ],
        },
        {
            "id": "edge-shared-exit",
            "from_node_id": "shared",
            "to_node_id": "exit",
            "grid_size": 1.0,
            "distance": 2.0,
            "region_ids": ["region:b"],
            "cell_keys_count": 2,
            "segments": [
                {
                    "id": "edge-shared-exit:seg-1",
                    "region_id": "region:b",
                    "cell_count": 2,
                    "cell_keys": ["2,0,20", "3,0,20"],
                }
            ],
        },
    ]
    data["connectors"].append({
        "id": "connector:shared:region_a",
        "node_id": "shared",
        "node_type": "shared",
        "region_id": "region:a",
        "role": "transfer",
        "cell_keys": ["1,0,10"],
        "anchor_cell_key": "1,0,10",
        "cell_count": 1,
        "capacity_per_step": 1,
    })
    data["connectors"].append({
        "id": "connector:shared:region_b",
        "node_id": "shared",
        "node_type": "shared",
        "region_id": "region:b",
        "role": "transfer",
        "cell_keys": ["2,0,20"],
        "anchor_cell_key": "2,0,20",
        "cell_count": 1,
        "capacity_per_step": 1,
    })
    data["connector_links"] = [
        {
            "edge_id": "edge-source-shared",
            "from_node_id": "source",
            "to_node_id": "shared",
            "from_connector_id": "connector:source:region_a",
            "to_connector_id": "connector:shared:region_a",
            "from_region_id": "region:a",
            "to_region_id": "region:a",
            "segment_count": 1,
        },
        {
            "edge_id": "edge-shared-exit",
            "from_node_id": "shared",
            "to_node_id": "exit",
            "from_connector_id": "connector:shared:region_b",
            "to_connector_id": "connector:exit:region_b",
            "from_region_id": "region:b",
            "to_region_id": "region:b",
            "segment_count": 1,
        },
    ]
    data["adjacency"] = {
        "source": ["shared"],
        "shared": ["source", "exit"],
        "exit": ["shared"],
    }
    return data


def _wide_transfer_compiled() -> dict:
    data = _shared_node_chain_compiled()
    data["edges"] = [
        {
            "id": "edge-source-shared",
            "from_node_id": "source",
            "to_node_id": "shared",
            "grid_size": 1.0,
            "distance": 2.0,
            "region_ids": ["region:a"],
            "cell_keys_count": 2,
            "segments": [
                {
                    "id": "edge-source-shared:seg-1",
                    "region_id": "region:a",
                    "cell_count": 2,
                    "cell_keys": ["0,0,10", "0,1,10"],
                }
            ],
        },
        {
            "id": "edge-shared-exit",
            "from_node_id": "shared",
            "to_node_id": "exit",
            "grid_size": 1.0,
            "distance": 2.0,
            "region_ids": ["region:b"],
            "cell_keys_count": 4,
            "segments": [
                {
                    "id": "edge-shared-exit:seg-1",
                    "region_id": "region:b",
                    "cell_count": 4,
                    "cell_keys": ["1,0,20", "1,1,20", "2,0,20", "2,1,20"],
                }
            ],
        },
    ]
    data["region_runtimes"] = [
        {
            "region_id": "region:a",
            "room_id": 10,
            "grid_size": 1.0,
            "origin_c": 0,
            "origin_r": 0,
            "cols": 1,
            "rows": 2,
            "cell_count": 2,
            "cell_keys": ["0,0,10", "0,1,10"],
            "cells": [
                {
                    "key": "0,0,10",
                    "c": 0,
                    "r": 0,
                    "local_c": 0,
                    "local_r": 0,
                    "cx": 0.5,
                    "cy": 0.5,
                },
                {
                    "key": "0,1,10",
                    "c": 0,
                    "r": 1,
                    "local_c": 0,
                    "local_r": 1,
                    "cx": 0.5,
                    "cy": 1.5,
                },
            ],
        },
        {
            "region_id": "region:b",
            "room_id": 20,
            "grid_size": 1.0,
            "origin_c": 1,
            "origin_r": 0,
            "cols": 2,
            "rows": 2,
            "cell_count": 4,
            "cell_keys": ["1,0,20", "1,1,20", "2,0,20", "2,1,20"],
            "cells": [
                {
                    "key": "1,0,20",
                    "c": 1,
                    "r": 0,
                    "local_c": 0,
                    "local_r": 0,
                    "cx": 1.5,
                    "cy": 0.5,
                },
                {
                    "key": "1,1,20",
                    "c": 1,
                    "r": 1,
                    "local_c": 0,
                    "local_r": 1,
                    "cx": 1.5,
                    "cy": 1.5,
                },
                {
                    "key": "2,0,20",
                    "c": 2,
                    "r": 0,
                    "local_c": 1,
                    "local_r": 0,
                    "cx": 2.5,
                    "cy": 0.5,
                },
                {
                    "key": "2,1,20",
                    "c": 2,
                    "r": 1,
                    "local_c": 1,
                    "local_r": 1,
                    "cx": 2.5,
                    "cy": 1.5,
                },
            ],
        },
    ]
    data["connectors"] = [
        {
            "id": "connector:source:region_a",
            "node_id": "source",
            "node_type": "other",
            "region_id": "region:a",
            "role": "internal",
            "cell_keys": ["0,0,10", "0,1,10"],
            "anchor_cell_key": "0,0,10",
            "cell_count": 2,
            "capacity_per_step": 2,
        },
        {
            "id": "connector:shared:region_a",
            "node_id": "shared",
            "node_type": "shared",
            "region_id": "region:a",
            "role": "transfer",
            "cell_keys": ["0,0,10", "0,1,10"],
            "anchor_cell_key": "0,0,10",
            "cell_count": 2,
            "capacity_per_step": 2,
        },
        {
            "id": "connector:shared:region_b",
            "node_id": "shared",
            "node_type": "shared",
            "region_id": "region:b",
            "role": "transfer",
            "cell_keys": ["1,0,20", "1,1,20"],
            "anchor_cell_key": "1,0,20",
            "cell_count": 2,
            "capacity_per_step": 2,
        },
        {
            "id": "connector:exit:region_b",
            "node_id": "exit",
            "node_type": "exit",
            "region_id": "region:b",
            "role": "sink",
            "cell_keys": ["2,0,20", "2,1,20"],
            "anchor_cell_key": "2,0,20",
            "cell_count": 2,
            "capacity_per_step": 2,
        },
    ]
    data["connector_links"] = [
        {
            "edge_id": "edge-source-shared",
            "from_node_id": "source",
            "to_node_id": "shared",
            "from_connector_id": "connector:source:region_a",
            "to_connector_id": "connector:shared:region_a",
            "from_region_id": "region:a",
            "to_region_id": "region:a",
            "segment_count": 1,
        },
        {
            "edge_id": "edge-shared-exit",
            "from_node_id": "shared",
            "to_node_id": "exit",
            "from_connector_id": "connector:shared:region_b",
            "to_connector_id": "connector:exit:region_b",
            "from_region_id": "region:b",
            "to_region_id": "region:b",
            "segment_count": 1,
        },
    ]
    return data


def _single_slot_backpressure_compiled() -> dict:
    return {
        "ok": True,
        "grid_size": 1.0,
        "exit_node_ids": ["exit"],
        "nodes": [
            {
                "id": "source",
                "type": "other",
                "source_type": "other",
                "label": "source",
                "x": 0.5,
                "y": 0.5,
                "region_ids": ["region:a"],
                "cell_key": "0,0,10",
            },
            {
                "id": "shared",
                "type": "shared",
                "source_type": "transition",
                "label": "shared",
                "x": 2.5,
                "y": 0.5,
                "region_ids": ["region:a", "region:b"],
                "cell_key": "2,0,10",
            },
            {
                "id": "exit",
                "type": "exit",
                "source_type": "exit",
                "label": "exit",
                "x": 5.5,
                "y": 0.5,
                "region_ids": ["region:b"],
                "cell_key": "5,0,20",
            },
        ],
        "edges": [
            {
                "id": "edge-source-shared",
                "from_node_id": "source",
                "to_node_id": "shared",
                "grid_size": 1.0,
                "distance": 3.0,
                "region_ids": ["region:a"],
                "cell_keys_count": 3,
                "segments": [
                    {
                        "id": "edge-source-shared:seg-1",
                        "region_id": "region:a",
                        "cell_count": 3,
                        "cell_keys": ["0,0,10", "1,0,10", "2,0,10"],
                    }
                ],
            },
            {
                "id": "edge-shared-exit",
                "from_node_id": "shared",
                "to_node_id": "exit",
                "grid_size": 1.0,
                "distance": 3.0,
                "region_ids": ["region:b"],
                "cell_keys_count": 3,
                "segments": [
                    {
                        "id": "edge-shared-exit:seg-1",
                        "region_id": "region:b",
                        "cell_count": 3,
                        "cell_keys": ["3,0,20", "4,0,20", "5,0,20"],
                    }
                ],
            },
        ],
        "region_runtimes": [
            {
                "region_id": "region:a",
                "room_id": 10,
                "grid_size": 1.0,
                "origin_c": 0,
                "origin_r": 0,
                "cols": 3,
                "rows": 1,
                "cell_count": 3,
                "cell_keys": ["0,0,10", "1,0,10", "2,0,10"],
                "cells": [
                    {
                        "key": f"{c},0,10",
                        "c": c,
                        "r": 0,
                        "local_c": c,
                        "local_r": 0,
                        "cx": c + 0.5,
                        "cy": 0.5,
                    }
                    for c in range(3)
                ],
            },
            {
                "region_id": "region:b",
                "room_id": 20,
                "grid_size": 1.0,
                "origin_c": 3,
                "origin_r": 0,
                "cols": 3,
                "rows": 1,
                "cell_count": 3,
                "cell_keys": ["3,0,20", "4,0,20", "5,0,20"],
                "cells": [
                    {
                        "key": f"{c},0,20",
                        "c": c,
                        "r": 0,
                        "local_c": c - 3,
                        "local_r": 0,
                        "cx": c + 0.5,
                        "cy": 0.5,
                    }
                    for c in range(3, 6)
                ],
            },
        ],
        "connectors": [
            {
                "id": "connector:source:region_a",
                "node_id": "source",
                "node_type": "other",
                "region_id": "region:a",
                "role": "internal",
                "cell_keys": ["0,0,10"],
                "anchor_cell_key": "0,0,10",
                "cell_count": 1,
                "capacity_per_step": 1,
            },
            {
                "id": "connector:shared:region_a",
                "node_id": "shared",
                "node_type": "shared",
                "region_id": "region:a",
                "role": "transfer",
                "cell_keys": ["2,0,10"],
                "anchor_cell_key": "2,0,10",
                "cell_count": 1,
                "capacity_per_step": 1,
            },
            {
                "id": "connector:shared:region_b",
                "node_id": "shared",
                "node_type": "shared",
                "region_id": "region:b",
                "role": "transfer",
                "cell_keys": ["3,0,20"],
                "anchor_cell_key": "3,0,20",
                "cell_count": 1,
                "capacity_per_step": 1,
            },
            {
                "id": "connector:exit:region_b",
                "node_id": "exit",
                "node_type": "exit",
                "region_id": "region:b",
                "role": "sink",
                "cell_keys": ["5,0,20"],
                "anchor_cell_key": "5,0,20",
                "cell_count": 1,
                "capacity_per_step": 1,
            },
        ],
        "connector_links": [],
        "adjacency": {
            "source": ["shared"],
            "shared": ["source", "exit"],
            "exit": ["shared"],
        },
        "issues": [],
    }


def test_parallel_plan_exposes_paper_level_blocks_and_network():
    plan = build_parallel_plan(_two_region_compiled())

    assert plan.cell_keys_by_block is plan.cells_by_region
    assert plan.block_grids is plan.region_runtimes
    assert plan.connect_grids is plan.connectors
    assert plan.static_fields is plan.region_distance_fields

    assert set(plan.blocks) == {"region:a", "region:b"}
    block_a = plan.blocks["region:a"]
    assert isinstance(block_a, Block)
    assert block_a.id == "region:a"
    assert block_a.cell_keys == ("0,0,10", "1,0,10")
    assert block_a.cell_count == 2
    assert block_a.bounds.origin_c == 0
    assert block_a.bounds.origin_r == 0
    assert block_a.bounds.cols == 2
    assert block_a.bounds.rows == 1
    assert block_a.walkable_matrix == ((0, 0),)
    assert block_a.cell_key_matrix == (("0,0,10", "1,0,10"),)
    assert block_a.matrix_cell_keys() == set(block_a.cell_keys)
    assert block_a.contains_cell("1,0,10")

    block_grid_a = plan.block_grids["region:a"]
    assert isinstance(block_grid_a, BlockGrid)
    assert plan.cell_keys_by_block["region:a"] == list(block_a.cell_keys)
    assert block_grid_a.walkable_matrix == block_a.walkable_matrix
    assert block_grid_a.cell_key_matrix == block_a.cell_key_matrix

    runtime_a = plan.block_runtimes["region:a"]
    assert runtime_a.block_id == block_a.id
    assert runtime_a.node_ids == ("source",)
    assert runtime_a.edge_segment_ids == ("edge-source-exit:seg-1",)
    assert runtime_a.connector_ids == ("connector:source:region_a",)
    assert runtime_a.buffer_grid_ids == ("edge-source-exit:seg-1",)
    assert runtime_a.static_field == plan.static_fields["region:a"]
    assert runtime_a.move_options["0,0,10"] == plan.move_options["0,0,10"]
    assert runtime_a.action_cell_keys == ("1,0,10",)

    assert "connector:source:region_a" in block_a.connector_ids
    connect_grid = plan.connect_grids["connector:source:region_a"]
    assert isinstance(connect_grid, ConnectGrid)
    assert connect_grid.block_id == block_a.id
    assert set(connect_grid.cell_keys) <= set(block_a.cell_keys)

    assert isinstance(plan.network, Network)
    assert set(plan.network.nodes) == {"source", "exit"}
    assert plan.network.exit_node_ids == ("exit",)
    edge = plan.network.edges["edge-source-exit"]
    assert edge.block_ids == ("region:a", "region:b")
    assert [segment.block_id for segment in edge.segments] == ["region:a", "region:b"]
    assert edge.cell_keys == ("0,0,10", "1,0,10", "2,0,20", "3,0,20")

    assert set(plan.buffer_grids) == {"edge-source-exit:seg-1"}
    buffer_grid = plan.buffer_grids["edge-source-exit:seg-1"]
    assert buffer_grid.action_id == "edge-source-exit:seg-1"
    assert buffer_grid.node_id == "exit"
    assert buffer_grid.upstream_block_id == "region:a"
    assert buffer_grid.downstream_block_id == "region:b"
    assert buffer_grid.source_cell_keys == ("1,0,10",)
    assert buffer_grid.entry_cell_keys == ("2,0,20",)
    assert buffer_grid.capacity_per_step == 1
    assert buffer_grid.slot_count == 1
    assert buffer_grid.upstream_connector_id is None
    assert buffer_grid.downstream_connector_id == "connector:exit:region_b"


def test_paper_level_names_keep_legacy_aliases():
    assert ParallelConnector is ConnectGrid
    assert DirectedSegmentAction is CellAction
    assert ParallelRegionRuntime is BlockGrid

    connect_grid = ParallelConnector(
        id="connect:grid",
        node_id="node",
        node_type="shared",
        region_id="block:a",
        role="source",
        cell_keys=("0,0,1",),
        capacity_per_step=1,
    )
    assert connect_grid.block_id == "block:a"
    assert connect_grid.region_id == "block:a"

    action = DirectedSegmentAction(
        id="action",
        kind="transfer",
        edge_id="edge",
        region_id="block:a",
        target_cell_key="0,0,1",
        downstream_node_id="node",
        downstream_distance=1.0,
    )
    assert action.block_id == "block:a"
    assert action.region_id == "block:a"

    block_grid = ParallelRegionRuntime(
        region_id="block:a",
        origin_c=0,
        origin_r=0,
        cols=1,
        rows=1,
        walkable_matrix=((0,),),
        cell_key_matrix=(("0,0,1",),),
    )
    assert block_grid.block_id == "block:a"
    assert block_grid.region_id == "block:a"


def test_parallel_plan_accepts_legacy_constructor_names():
    plan = build_parallel_plan(_two_region_compiled())

    legacy_plan = ParallelPlan(
        grid_size=plan.grid_size,
        blocks=plan.blocks,
        block_runtimes=plan.block_runtimes,
        buffer_grids=plan.buffer_grids,
        network=plan.network,
        cells=plan.cells,
        cells_by_region=plan.cells_by_region,
        region_runtimes=plan.region_runtimes,
        neighbors=plan.neighbors,
        node_distances=plan.node_distances,
        directed_links=plan.directed_links,
        shared_node_schedules=plan.shared_node_schedules,
        connectors=plan.connectors,
        region_distance_fields=plan.region_distance_fields,
        move_options=plan.move_options,
        cell_actions=plan.cell_actions,
        transfer_actions=plan.transfer_actions,
        exit_node_ids=plan.exit_node_ids,
    )

    assert legacy_plan.cell_keys_by_block is plan.cells_by_region
    assert legacy_plan.block_grids is plan.region_runtimes
    assert legacy_plan.connect_grids is plan.connectors
    assert legacy_plan.static_fields is plan.region_distance_fields


def test_paper_level_packages_keep_legacy_import_paths():
    from pf_evac.api_payload.api import parallel_simulation_response
    from pf_evac.ca import simulate_parallel as legacy_simulate_parallel
    from pf_evac.ca_simulation import simulate_parallel as preferred_simulate_parallel
    from pf_evac.domain import ParallelPlan as legacy_plan_cls
    from pf_evac.network_construction.compiler import _compile_topology
    from pf_evac.payload.api import parallel_simulation_response as legacy_response
    from pf_evac.routing import build_parallel_plan as legacy_build_parallel_plan
    from pf_evac.shortest_path import build_parallel_plan as preferred_build_parallel_plan
    from pf_evac.topology.compiler import _compile_topology as legacy_compile_topology

    assert legacy_plan_cls is ParallelPlan
    assert legacy_build_parallel_plan is preferred_build_parallel_plan
    assert legacy_simulate_parallel is preferred_simulate_parallel
    assert legacy_compile_topology is _compile_topology
    assert legacy_response is parallel_simulation_response


def test_parallel_plan_block_invariants_hold():
    plan = build_parallel_plan(_two_region_compiled())

    owned_cells: set[str] = set()
    for block in plan.blocks.values():
        assert len(block.walkable_matrix) == block.bounds.rows
        assert all(len(row) == block.bounds.cols for row in block.walkable_matrix)
        assert len(block.cell_key_matrix) == block.bounds.rows
        assert all(len(row) == block.bounds.cols for row in block.cell_key_matrix)
        assert block.matrix_cell_keys() == set(block.cell_keys)

        walkable_count = sum(
            1
            for row in block.walkable_matrix
            for value in row
            if value == 0
        )
        assert walkable_count == block.cell_count

        for key, cell in block.cells.items():
            assert key in block.cell_keys
            assert 0 <= cell.local_c < block.bounds.cols
            assert 0 <= cell.local_r < block.bounds.rows
            assert block.cell_key_matrix[cell.local_r][cell.local_c] == key

        assert not (owned_cells & set(block.cell_keys))
        owned_cells.update(block.cell_keys)

    assert owned_cells == set(plan.cells)

    for connector in plan.connectors.values():
        block = plan.blocks[connector.block_id]
        assert set(connector.cell_keys) <= set(block.cell_keys)

    for edge in plan.network.edges.values():
        for segment in edge.segments:
            block = plan.blocks[segment.block_id]
            assert set(segment.cell_keys) <= set(block.cell_keys)

    for block_id, runtime in plan.block_runtimes.items():
        block = plan.blocks[block_id]
        assert set(runtime.node_ids) <= set(plan.network.nodes)
        assert set(runtime.connector_ids) <= set(plan.connectors)
        assert set(runtime.buffer_grid_ids) <= set(plan.buffer_grids)
        assert set(runtime.static_field) == set(block.cell_keys)
        assert set(runtime.move_options) == set(block.cell_keys)
        assert set(runtime.action_cell_keys) <= set(block.cell_keys)
        for segment_id in runtime.edge_segment_ids:
            edge_id, _, _seg = segment_id.partition(":seg-")
            assert edge_id in plan.network.edges

    for action_id, buffer_grid in plan.buffer_grids.items():
        assert action_id in plan.transfer_actions
        upstream = plan.blocks[buffer_grid.upstream_block_id]
        assert set(buffer_grid.source_cell_keys) <= set(upstream.cell_keys)
        assert buffer_grid.entry_cell_keys
        assert buffer_grid.downstream_block_id is not None
        downstream = plan.blocks[buffer_grid.downstream_block_id]
        assert set(buffer_grid.entry_cell_keys) <= set(downstream.cell_keys)
        assert buffer_grid.slot_count >= 1


def test_node_distances_are_measured_to_exit():
    distances = compute_node_distances(_two_region_compiled())

    assert distances["exit"] == pytest.approx(0.0)
    assert distances["source"] == pytest.approx(4.0)


def test_parallel_plan_orients_edge_and_builds_transfer_action():
    plan = build_parallel_plan(_two_region_compiled())

    assert len(plan.directed_links) == 1
    link = plan.directed_links[0]
    assert link.upstream_node_id == "source"
    assert link.downstream_node_id == "exit"
    assert plan.cell_actions["1,0,10"].kind == "transfer"
    assert plan.cell_actions["1,0,10"].entry_cell_key == "2,0,20"
    assert plan.cell_actions["3,0,20"].kind == "exit"
    assert plan.region_distance_fields["region:a"]["0,0,10"] == pytest.approx(1.0)
    assert plan.region_runtimes["region:a"].walkable_matrix == ((0, 0),)
    assert plan.region_runtimes["region:a"].cell_key_matrix == (("0,0,10", "1,0,10"),)


def test_parallel_simulation_uses_buffer_and_evacates_agent():
    plan = build_parallel_plan(_two_region_compiled())
    agents = [
        ParallelAgent(
            id=0,
            cell_key="0,0,10",
            region_id="region:a",
            x=0.5,
            y=0.5,
        )
    ]

    result = simulate_parallel(
        plan,
        agents,
        max_steps=10,
        seed=1,
        record_state_matrices=True,
    )

    assert result.initial_count == 1
    assert result.evac_time == 2
    assert result.exit_steps[0] == 2
    assert result.buffer_transfers == 1
    assert result.per_step[-1]["evacuated"] == 1
    assert result.paths[0] == [(0.5, 0.5), (2.5, 0.5)]
    assert result.region_series[0]["region:a"]["occupied"] == 0
    assert result.region_series[0]["region:b"]["occupied"] == 1
    assert result.region_series[0]["region:b"]["density"] == pytest.approx(0.5)
    assert result.per_step[0]["physical_active"] == 1
    assert result.per_step[0]["conservation_delta"] == 0
    assert result.connector_series[0]["edge-source-exit:seg-1"]["entered"] == 1
    assert result.connector_series[0]["edge-source-exit:seg-1"]["dispatched"] == 1
    assert len(result.state_matrix_series) == result.steps
    assert result.state_matrix_series[0]["region:a"] == [[0, 0]]
    assert result.state_matrix_series[0]["region:b"] == [[2, 0]]
    assert result.state_matrix_series[-1]["region:b"] == [[0, 0]]
    assert result.summary["total_moves"] == 2
    assert result.summary["total_transfers"] == 1
    assert result.summary["peak_physical_active"] == 1
    assert result.summary["max_conservation_error"] == 0
    assert result.summary["peak_region_density"] == pytest.approx(0.5)
    assert result.compute_seconds >= 0.0
    assert result.summary["compute_seconds"] == pytest.approx(result.compute_seconds)
    assert result.summary["compute_ms"] == pytest.approx(result.compute_seconds * 1000.0)
    assert result.summary["steps_per_second"] >= 0.0
    assert result.phase_analysis["phase"] == "free_flow"
    assert result.phase_analysis["selected_model"] == "topology_parallel_ca"


def test_block_parallel_executor_matches_single_thread_barrier_semantics():
    plan = build_parallel_plan(_two_region_compiled())
    single_thread_agents = [
        ParallelAgent(
            id=0,
            cell_key="0,0,10",
            region_id="region:a",
            x=0.5,
            y=0.5,
        )
    ]
    parallel_agents = [
        ParallelAgent(
            id=0,
            cell_key="0,0,10",
            region_id="region:a",
            x=0.5,
            y=0.5,
        )
    ]

    single_thread = simulate_parallel(
        plan,
        single_thread_agents,
        max_steps=10,
        seed=1,
        parallel_workers=1,
    )
    block_parallel = simulate_parallel(
        plan,
        parallel_agents,
        max_steps=10,
        seed=1,
        parallel_workers=2,
    )

    assert block_parallel.evac_time == single_thread.evac_time
    assert block_parallel.buffer_transfers == single_thread.buffer_transfers
    assert block_parallel.exit_steps == single_thread.exit_steps
    assert block_parallel.summary["total_moves"] == single_thread.summary["total_moves"]
    assert block_parallel.summary["max_conservation_error"] == 0
    assert block_parallel.summary["parallel_workers"] == 2
    assert block_parallel.summary["parallel_block_tasks"] >= block_parallel.steps


def test_spawn_parallel_from_points_uses_nearest_reachable_cell():
    plan = build_parallel_plan(_two_region_compiled())

    agents = spawn_parallel_from_points(plan, [(0.1, 0.2), (10.0, 10.0)])

    assert [agent.cell_key for agent in agents] == ["0,0,10", "3,0,20"]


def test_spawn_parallel_random_allows_more_agents_than_reachable_cells():
    plan = build_parallel_plan(_two_region_compiled())

    agents = spawn_parallel_random(plan, 6, seed=1)

    assert len(agents) == 6
    assert len({agent.cell_key for agent in agents}) < len(agents)


def test_parallel_simulation_can_skip_replay_and_detail_series():
    plan = build_parallel_plan(_two_region_compiled())
    agents = spawn_parallel_random(plan, 4, seed=1)

    result = simulate_parallel(
        plan,
        agents,
        max_steps=5,
        seed=1,
        record_paths=False,
        record_region_series=False,
        record_connector_series=False,
    )

    assert result.paths == {}
    assert result.region_series == []
    assert result.connector_series == []
    assert result.per_step
    assert result.summary["total_moves"] >= 0
    assert result.phase_analysis["phase"] in {"free_flow", "critical", "blocked"}


def test_shared_node_terminal_routes_to_downstream_edge_buffer():
    plan = build_parallel_plan(_shared_node_chain_compiled())

    assert plan.node_distances["exit"] == pytest.approx(0.0)
    assert plan.node_distances["shared"] == pytest.approx(2.0)
    assert plan.node_distances["source"] == pytest.approx(4.0)
    assert plan.cell_actions["1,0,10"].kind == "transfer"
    assert plan.cell_actions["1,0,10"].entry_cell_key == "2,0,20"
    assert plan.region_distance_fields["region:a"]["0,0,10"] == pytest.approx(1.0)
    assert len(plan.shared_node_schedules) == 1
    schedule = plan.shared_node_schedules[0]
    assert schedule.node_id == "shared"
    assert schedule.distance_to_exit == pytest.approx(2.0)
    assert schedule.upstream_edge_ids == ("edge-source-shared",)
    assert schedule.downstream_edge_ids == ("edge-shared-exit",)
    assert schedule.upstream_region_ids == ("region:a",)
    assert schedule.downstream_region_ids == ("region:b",)
    assert schedule.transfer_action_ids == ("edge-source-shared:seg-1",)


def test_shared_node_chain_evacuation_uses_two_stage_route():
    plan = build_parallel_plan(_shared_node_chain_compiled())
    agents = [
        ParallelAgent(
            id=0,
            cell_key="0,0,10",
            region_id="region:a",
            x=0.5,
            y=0.5,
        )
    ]

    result = simulate_parallel(plan, agents, max_steps=10, seed=1)

    assert result.evac_time == 2
    assert result.buffer_transfers == 1
    assert result.exit_steps[0] == 2
    assert result.shared_node_schedules[0]["node_id"] == "shared"


def test_wide_transfer_dispatches_multiple_cached_agents_per_step():
    plan = build_parallel_plan(_wide_transfer_compiled())
    agents = [
        ParallelAgent(
            id=0,
            cell_key="0,0,10",
            region_id="region:a",
            x=0.5,
            y=0.5,
        ),
        ParallelAgent(
            id=1,
            cell_key="0,1,10",
            region_id="region:a",
            x=0.5,
            y=1.5,
        ),
    ]

    assert plan.cell_actions["0,0,10"].kind == "transfer"
    assert plan.cell_actions["0,1,10"].kind == "transfer"
    assert plan.shared_node_schedules[0].transfer_action_ids == ("edge-source-shared:seg-1",)
    assert set(plan.cell_actions["0,0,10"].target_cell_keys) == {
        "0,0,10",
        "0,1,10",
    }
    assert set(plan.cell_actions["0,0,10"].entry_cell_keys) == {
        "1,0,20",
        "1,1,20",
    }

    result = simulate_parallel(plan, agents, max_steps=1, seed=1)

    assert result.per_step[0]["transfers"] == 2
    assert result.per_step[0]["dispatched"] == 2
    assert result.per_step[0]["buffered"] == 0
    assert sorted(agent.cell_key for agent in agents) == ["1,0,20", "1,1,20"]
    action_id = "edge-source-shared:seg-1"
    assert result.connector_series[0][action_id]["entered"] == 2
    assert result.connector_series[0][action_id]["dispatched"] == 2
    assert result.connector_series[0][action_id]["queued_slots"] == 0
    assert result.summary["total_dispatched"] == 2


def test_wide_transfer_preserves_cache_slot_alignment_when_entry_is_blocked():
    plan = build_parallel_plan(_wide_transfer_compiled())
    action_id = "edge-source-shared:seg-1"
    agents = [
        ParallelAgent(
            id=0,
            cell_key="0,0,10",
            region_id="region:a",
            x=0.5,
            y=0.5,
        ),
        ParallelAgent(
            id=1,
            cell_key="0,1,10",
            region_id="region:a",
            x=0.5,
            y=1.5,
        ),
        ParallelAgent(
            id=2,
            cell_key="1,0,20",
            region_id="region:b",
            x=1.5,
            y=0.5,
        ),
        ParallelAgent(
            id=3,
            cell_key="2,0,20",
            region_id="region:b",
            x=2.5,
            y=0.5,
        ),
        ParallelAgent(
            id=4,
            cell_key="2,1,20",
            region_id="region:b",
            x=2.5,
            y=1.5,
        ),
    ]

    result = simulate_parallel(
        plan,
        agents,
        max_steps=1,
        seed=1,
        record_state_matrices=True,
    )

    assert result.per_step[0]["transfers"] == 2
    assert result.per_step[0]["dispatched"] == 1
    assert result.per_step[0]["buffered"] == 1
    assert result.per_step[0]["active"] == 3
    assert result.per_step[0]["physical_active"] == 2
    assert result.per_step[0]["conservation_delta"] == 0
    assert agents[0].cell_key is None
    assert agents[0].buffer_id == action_id
    assert agents[1].cell_key == "1,1,20"
    assert agents[2].cell_key == "1,0,20"
    assert result.paths[0][-1] == (None, None)
    matrix_occupants = sum(
        1
        for matrix in result.state_matrix_series[0].values()
        for row in matrix
        for value in row
        if value == 2
    )
    assert matrix_occupants == result.per_step[0]["physical_active"]
    assert result.summary["max_conservation_error"] == 0
    assert result.connector_series[0][action_id]["entered"] == 2
    assert result.connector_series[0][action_id]["dispatched"] == 1
    assert result.connector_series[0][action_id]["queued"] == 1
    assert result.connector_series[0][action_id]["queued_slots"] == 1


def test_transfer_buffer_slot_capacity_blocks_second_agent_in_same_slot():
    plan = build_parallel_plan(_single_slot_backpressure_compiled())
    action_id = "edge-source-shared:seg-1"
    agents = [
        ParallelAgent(
            id=0,
            cell_key="2,0,10",
            region_id="region:a",
            x=2.5,
            y=0.5,
        ),
        ParallelAgent(
            id=1,
            cell_key="1,0,10",
            region_id="region:a",
            x=1.5,
            y=0.5,
        ),
        ParallelAgent(
            id=2,
            cell_key="0,0,10",
            region_id="region:a",
            x=0.5,
            y=0.5,
        ),
        ParallelAgent(
            id=10,
            cell_key="3,0,20",
            region_id="region:b",
            x=3.5,
            y=0.5,
        ),
        ParallelAgent(
            id=11,
            cell_key="4,0,20",
            region_id="region:b",
            x=4.5,
            y=0.5,
        ),
        ParallelAgent(
            id=12,
            cell_key="5,0,20",
            region_id="region:b",
            x=5.5,
            y=0.5,
        ),
    ]

    result = simulate_parallel(plan, agents, max_steps=2, seed=1)

    assert result.per_step[0]["transfers"] == 1
    assert result.per_step[0]["buffered"] == 1
    assert result.per_step[1]["transfers"] == 0
    assert result.per_step[1]["buffered"] == 1
    assert result.summary["max_buffered"] == 1
    assert result.summary["max_conservation_error"] == 0
    assert result.connector_series[1][action_id]["queued"] == 1
    assert result.connector_series[1][action_id]["queued_slots"] == 1
    assert agents[0].cell_key is None
    assert agents[0].buffer_id == action_id
    assert agents[1].cell_key == "2,0,10"
    assert agents[1].buffer_id is None
    assert result.paths[0][-1] == (None, None)
    assert result.paths[1][-1] == (2.5, 0.5)


def test_phase_analysis_marks_stalled_run_as_blocked():
    stalled = ParallelSimulationResult(
        grid_size=1.0,
        steps=5,
        initial_count=3,
        evac_time=-1,
        paths={},
        exit_steps={},
        per_step=[
            {
                "active": 3,
                "evacuated": 0,
                "buffered": 2,
                "transfers": 0,
                "dispatched": 0,
                "exits": 0,
                "moved": 0,
                "blocked": 3,
                "max_region_density": 0.75,
            }
            for _ in range(5)
        ],
        directed_edges=1,
        buffer_transfers=0,
        max_buffered=2,
        region_series=[],
        connector_series=[],
        summary={
            "total_moves": 0,
            "total_blocked": 15,
            "total_dispatched": 0,
            "total_transfers": 0,
            "max_buffered": 2,
            "peak_active": 3,
            "peak_buffered": 2,
            "peak_region_density": 0.75,
        },
        phase_analysis={},
    )

    analysis = analyze_parallel_phase(stalled)

    assert analysis["phase"] == "blocked"
    assert analysis["selected_model"] == "capacity_queue_parallel_ca"
    assert analysis["tail_stalled"] is True
    assert analysis["metrics"]["blocked_ratio"] == pytest.approx(1.0)


def test_parallel_scan_aggregates_counts_and_seeds():
    plan = build_parallel_plan(_two_region_compiled())

    scan = run_parallel_scan(
        plan,
        counts=[1, 2],
        seeds=[1, 2],
        max_steps=10,
        spawn_mode="random",
    )

    assert scan["stats"] == {
        "cases": 4,
        "counts": 2,
        "seeds": 2,
        "completed_cases": 4,
    }
    assert [item["count"] for item in scan["aggregates"]] == [1, 2]
    assert all(run["phase"] in {"free_flow", "critical", "blocked"} for run in scan["runs"])
    assert all(run["compute_seconds"] >= 0.0 for run in scan["runs"])
    assert all(run["compute_ms"] >= 0.0 for run in scan["runs"])
    assert scan["timing"]["compute_seconds"] >= 0.0
    assert scan["timing"]["avg_case_compute_seconds"] >= 0.0
    assert scan["timing"]["max_case_compute_seconds"] >= 0.0
    one_count = next(item for item in scan["aggregates"] if item["count"] == 1)
    assert one_count["runs"] == 2
    assert one_count["completion_rate"] == pytest.approx(1.0)
    assert one_count["avg_compute_seconds"] >= 0.0
    assert one_count["max_compute_seconds"] >= 0.0
    assert one_count["cases_per_second"] >= 0.0
    assert one_count["selected_model"] == "topology_parallel_ca"


def test_parallel_scan_report_exports_csv_and_json(tmp_path):
    plan = build_parallel_plan(_two_region_compiled())
    scan = run_parallel_scan(
        plan,
        counts=[1, 2],
        seeds=[1, 2],
        max_steps=10,
        spawn_mode="random",
    )

    runs_csv = parallel_scan_runs_csv(scan)
    run_rows = list(csv.DictReader(StringIO(runs_csv)))
    assert run_rows[0]["count"] == "1"
    assert run_rows[0]["completed"] == "true"
    assert "compute_seconds" in run_rows[0]

    aggregates_csv = parallel_scan_aggregates_csv(scan)
    aggregate_rows = list(csv.DictReader(StringIO(aggregates_csv)))
    assert aggregate_rows[0]["count"] == "1"
    assert json.loads(aggregate_rows[0]["phase_counts"]) == {"free_flow": 2}

    report = parallel_scan_report_payload(scan, metadata={"case": "unit"})
    assert report["schema_version"] == "parallel_scan_report.v1"
    assert report["metadata"] == {"case": "unit"}
    assert report["stats"]["cases"] == 4

    paths = write_parallel_scan_report(
        scan,
        output_dir=tmp_path,
        basename="scan",
        metadata={"case": "unit"},
    )
    report_body = json.loads((tmp_path / "scan.report.json").read_text(encoding="utf-8"))
    assert report_body["stats"]["cases"] == 4
    assert (tmp_path / "scan.runs.csv").read_text(encoding="utf-8") == runs_csv
    assert (tmp_path / "scan.aggregates.csv").read_text(encoding="utf-8") == aggregates_csv
    assert paths == {
        "report_json": str(tmp_path / "scan.report.json"),
        "runs_csv": str(tmp_path / "scan.runs.csv"),
        "aggregates_csv": str(tmp_path / "scan.aggregates.csv"),
    }
