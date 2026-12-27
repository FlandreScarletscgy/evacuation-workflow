"""Build reusable topology-guided evacuation plans."""

from __future__ import annotations

from typing import Any

from pf_evac.data_structure import ParallelPlan

from .field import _build_move_options, _build_static_fields
from .graph import (
    _attach_connect_grids_to_blocks,
    _build_block_runtimes,
    _build_blocks,
    _build_buffer_grids,
    _build_connect_grids,
    _build_network,
    _build_neighbors,
    _block_grids_from_blocks,
    _cell_index_from_blocks,
)
from .guidance import _build_directed_actions
from .shortest_path import compute_node_distances


def build_parallel_plan(compiled: dict[str, Any]) -> ParallelPlan:
    """Build a reusable simulation plan from `/api/topology/compile` output."""
    if not compiled.get("ok", False):
        raise ValueError("compiled topology is not ok")

    grid_size = float(compiled["grid_size"])
    blocks = _build_blocks(compiled)
    cells, cell_keys_by_block = _cell_index_from_blocks(blocks)
    block_grids = _block_grids_from_blocks(blocks)
    neighbors = _build_neighbors(cells, cell_keys_by_block, grid_size)
    connect_grids = _build_connect_grids(compiled)
    node_distances = compute_node_distances(compiled)
    directed_links, cell_actions, shared_node_schedules = _build_directed_actions(
        compiled,
        connect_grids,
        node_distances,
    )
    transfer_actions = {
        action.id: action for action in cell_actions.values()
        if action.kind == "transfer"
    }
    static_fields = _build_static_fields(cell_keys_by_block, neighbors, cell_actions)
    move_options = _build_move_options(cell_keys_by_block, neighbors, static_fields)
    blocks = _attach_connect_grids_to_blocks(blocks, connect_grids)
    network = _build_network(compiled, node_distances, directed_links)
    buffer_grids = _build_buffer_grids(transfer_actions, cells, connect_grids)
    block_runtimes = _build_block_runtimes(
        blocks,
        network,
        connect_grids,
        buffer_grids,
        static_fields,
        move_options,
        cell_actions,
    )
    return ParallelPlan(
        grid_size=grid_size,
        blocks=blocks,
        block_runtimes=block_runtimes,
        buffer_grids=buffer_grids,
        network=network,
        cells=cells,
        cell_keys_by_block=cell_keys_by_block,
        block_grids=block_grids,
        neighbors=neighbors,
        node_distances=node_distances,
        directed_links=directed_links,
        shared_node_schedules=shared_node_schedules,
        connect_grids=connect_grids,
        static_fields=static_fields,
        move_options=move_options,
        cell_actions=cell_actions,
        transfer_actions=transfer_actions,
        exit_node_ids=[str(node_id) for node_id in compiled.get("exit_node_ids", [])],
    )
