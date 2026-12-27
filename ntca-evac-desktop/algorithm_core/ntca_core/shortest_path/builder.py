"""构建可复用的拓扑引导仿真计划。"""

from __future__ import annotations

from typing import Any

from ntca_core.data_structure import ParallelPlan

from .static_field import _build_move_options, _build_paper_move_options, _build_static_fields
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
    _configure_blocks,
    _configure_buffer_grids,
    _prepare_stair_grids,
)
from .guidance import _build_directed_actions
from .shortest_path import compute_node_distances


def _validate_stair_end_connections(
    blocks: dict[str, Any],
    move_options: dict[str, tuple[tuple[str, ...], ...]],
    cell_actions: dict[str, Any],
) -> None:
    """Reject stair-end cells that can neither transfer nor keep moving."""

    for block in blocks.values():
        if block.kind != "stair":
            continue
        terminal_row = block.bounds.rows - 1 if block.stair_direction > 0 else 0
        missing = sorted(
            key
            for key in block.cell_keys
            if block.cells[key].local_r == terminal_row
            and key not in cell_actions
            and not move_options.get(key)
        )
        if missing:
            raise ValueError(
                "STAIR_END_CONNECTION_INCOMPLETE (楼梯末端衔接不完整): "
                f"{block.id}: {', '.join(missing)}"
            )


def build_parallel_plan(compiled: dict[str, Any]) -> ParallelPlan:
    """从拓扑编译结果构建可复用仿真计划。"""
    if not compiled.get("ok", False):
        raise ValueError("compiled topology is not ok")

    # 论文元数据只改变现有 Block 的格点视图；输入 compiled 保持不变。
    prepared = _prepare_stair_grids(compiled)
    model = prepared.get("ntca_model") or {}
    if model and not model.get("paper_mode_ok"):
        raise ValueError("paper mechanism metadata contains errors")
    grid_size = float(prepared["grid_size"])
    # 先建立物理空间：Block、格点索引、矩阵视图和同区域邻域。
    blocks = _build_blocks(prepared)
    cells, cell_keys_by_block = _cell_index_from_blocks(blocks)
    block_grids = _block_grids_from_blocks(blocks)
    neighbors = _build_neighbors(cells, cell_keys_by_block, grid_size)
    # 再建立拓扑空间：连通格、节点距离、有向边和格点动作。
    connect_grids = _build_connect_grids(prepared)
    node_distances = compute_node_distances(prepared)
    directed_links, cell_actions, shared_node_schedules = _build_directed_actions(
        prepared,
        connect_grids,
        node_distances,
    )
    # transfer action 会生成不可见缓存槽；exit action 只用于离开仿真。
    transfer_actions = {
        action.id: action for action in cell_actions.values()
        if action.kind == "transfer"
    }
    blocks = _configure_blocks(blocks, cell_actions, model)
    # 静态场和移动候选都只在 Block 内构建，跨区移动留给 BufferGrid。
    static_fields = _build_static_fields(cell_keys_by_block, neighbors, cell_actions)
    if model:
        move_options, move_weights = _build_paper_move_options(
            blocks,
            neighbors,
            static_fields,
            float(model["movement"]["static_field_sensitivity"]),
            float(model["movement"]["stair"]["right_preference_alpha"]),
        )
    else:
        move_options = _build_move_options(cell_keys_by_block, neighbors, static_fields)
        move_weights = {}
    _validate_stair_end_connections(blocks, move_options, cell_actions)
    blocks = _attach_connect_grids_to_blocks(blocks, connect_grids)
    network = _build_network(prepared, node_distances, directed_links)
    buffer_grids = _build_buffer_grids(transfer_actions, cells, connect_grids)
    buffer_grids = _configure_buffer_grids(buffer_grids, blocks, prepared, model)
    block_runtimes = _build_block_runtimes(
        blocks,
        network,
        connect_grids,
        buffer_grids,
        static_fields,
        move_options,
        cell_actions,
    )
    # ParallelPlan 是仿真主循环读取的完整只读计划。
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
        exit_node_ids=[str(node_id) for node_id in prepared.get("exit_node_ids", [])],
        paper_mode=bool(model),
        delta_t_s=float((model.get("clock") or {}).get("delta_t_s", 1.0)),
        move_weights=move_weights,
        floor_priority=float((model.get("merging") or {}).get("floor_priority", 0.5)),
        configured_seed=(model.get("random") or {}).get("seed"),
    )
