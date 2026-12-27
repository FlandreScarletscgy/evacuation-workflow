"""从编译载荷构建 Block、Network 和运行索引。"""

from __future__ import annotations

from dataclasses import replace
import math
from typing import Any

from ntca_core.data_structure import (
    BlockGrid,
    BlockBounds,
    BlockCell,
    BlockRuntime,
    BufferGrid,
    BufferSlot,
    CellAction,
    ConnectGrid,
    DirectedTopologyLink,
    EvacBlock,
    EvacuationNetwork,
    NetworkEdge,
    NetworkEdgeSegment,
    NetworkNode,
    ParallelCell,
)


NEIGHBORS_8 = (
    (0, 1),
    (1, 0),
    (0, -1),
    (-1, 0),
    (1, 1),
    (1, -1),
    (-1, 1),
    (-1, -1),
)


def _matrix_from_payload(
    payload: Any,
    rows: int,
    cols: int,
    default: int,
) -> list[list[int]]:
    """读取矩阵载荷；载荷不合法时返回指定默认矩阵。"""
    if not isinstance(payload, list) or len(payload) != rows:
        return [[default for _ in range(cols)] for _ in range(rows)]
    matrix: list[list[int]] = []
    for row in payload:
        if not isinstance(row, list) or len(row) != cols:
            return [[default for _ in range(cols)] for _ in range(rows)]
        matrix.append([int(value) for value in row])
    return matrix

def _cell_key_matrix_from_payload(
    payload: Any,
    rows: int,
    cols: int,
) -> list[list[str | None]]:
    """读取矩阵位置到格点键的映射；载荷不合法时返回空映射。"""
    if not isinstance(payload, list) or len(payload) != rows:
        return [[None for _ in range(cols)] for _ in range(rows)]
    matrix: list[list[str | None]] = []
    for row in payload:
        if not isinstance(row, list) or len(row) != cols:
            return [[None for _ in range(cols)] for _ in range(rows)]
        matrix.append([
            str(value) if value is not None else None
            for value in row
        ])
    return matrix

def _region_metadata(compiled: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """把区域元数据整理成按 ID 查询的字典。"""
    return {
        str(item["id"]): item
        for item in compiled.get("regions", [])
    }

def _block_cell_from_payload(
    block_id: str,
    payload: dict[str, Any],
    origin_c: int,
    origin_r: int,
) -> BlockCell:
    """把编译载荷中的单个格点转换为 Block 内格点对象。"""
    c = int(payload["c"])
    r = int(payload["r"])
    return BlockCell(
        key=str(payload["key"]),
        block_id=block_id,
        c=c,
        r=r,
        local_c=int(payload.get("local_c", c - origin_c)),
        local_r=int(payload.get("local_r", r - origin_r)),
        cx=float(payload["cx"]),
        cy=float(payload["cy"]),
    )

def _block_bounds(
    origin_c: int,
    origin_r: int,
    cols: int,
    rows: int,
    grid_size: float,
) -> BlockBounds:
    """由矩阵原点和尺寸计算 Block 的外接范围。"""
    return BlockBounds(
        origin_c=origin_c,
        origin_r=origin_r,
        cols=cols,
        rows=rows,
        min_x=origin_c * grid_size,
        min_y=origin_r * grid_size,
        max_x=(origin_c + cols) * grid_size,
        max_y=(origin_r + rows) * grid_size,
    )


def _prepare_stair_grids(compiled: dict[str, Any]) -> dict[str, Any]:
    """Project formal stair flights into tread rows inside their existing Blocks."""

    model = compiled.get("ntca_model") or {}
    stairs = {
        str(item["block_id"]): item
        for item in model.get("stairs", [])
        if isinstance(item, dict) and item.get("block_id")
    }
    if not stairs:
        return compiled
    if not model.get("paper_mode_ok"):
        raise ValueError("paper mechanism metadata contains errors")

    runtimes = {
        str(item["region_id"]): item
        for item in compiled.get("region_runtimes", [])
    }
    missing = sorted(set(stairs) - set(runtimes))
    if missing:
        raise ValueError(f"stair metadata refers to missing Blocks: {', '.join(missing)}")
    positions = {
        block_id: {
            str(cell["key"]): (float(cell["cx"]), float(cell["cy"]))
            for cell in runtimes[block_id].get("cells", [])
        }
        for block_id in stairs
    }
    replacements = {
        block_id: _stair_runtime(stair, float(compiled["grid_size"]))
        for block_id, stair in stairs.items()
    }
    nodes = {
        str(item["id"]): item
        for item in compiled.get("nodes", [])
        if item.get("id") is not None
    }
    prepared = dict(compiled)
    prepared["region_runtimes"] = [
        replacements.get(str(item["region_id"]), item)
        for item in compiled.get("region_runtimes", [])
    ]
    prepared["regions"] = [
        {**item, "cell_count": replacements[str(item["id"])]["cell_count"]}
        if str(item.get("id")) in replacements else item
        for item in compiled.get("regions", [])
    ]
    prepared["connectors"] = [
        _stair_connector(item, stairs, replacements, nodes)
        for item in compiled.get("connectors", [])
    ]
    prepared["edges"] = [
        _stair_edge(item, stairs, replacements, positions)
        for item in compiled.get("edges", [])
    ]
    return prepared


def _stair_runtime(stair: dict[str, Any], cell_size: float) -> dict[str, Any]:
    block_id = str(stair["block_id"])
    room_id = int(stair["source_node_id"])
    rows = int(stair.get("tread_count") or 0)
    cols = int(stair.get("lane_count") or 0)
    lower, upper = stair["lower_point"], stair["upper_point"]
    dx = float(upper["x"]) - float(lower["x"])
    dy = float(upper["y"]) - float(lower["y"])
    length = math.hypot(dx, dy)
    if rows <= 0 or cols <= 0 or length <= 0.0:
        raise ValueError(f"stair Block {block_id} has invalid tread geometry")
    left_x, left_y = -dy / length, dx / length
    cells: list[dict[str, Any]] = []
    matrix: list[list[str]] = []
    for row in range(rows):
        progress = (row + 0.5) / rows
        center_x = float(lower["x"]) + dx * progress
        center_y = float(lower["y"]) + dy * progress
        keys: list[str] = []
        for col in range(cols):
            key = f"{col},{row},{room_id}"
            offset = (col - (cols - 1) / 2.0) * cell_size
            keys.append(key)
            cells.append({
                "key": key,
                "c": col,
                "r": row,
                "local_c": col,
                "local_r": row,
                "cx": center_x + left_x * offset,
                "cy": center_y + left_y * offset,
            })
        matrix.append(keys)
    return {
        "region_id": block_id,
        "room_id": room_id,
        "grid_size": cell_size,
        "origin_c": 0,
        "origin_r": 0,
        "cols": cols,
        "rows": rows,
        "walkable_matrix": [[0] * cols for _ in range(rows)],
        "cell_key_matrix": matrix,
        "cell_count": len(cells),
        "cell_keys": [cell["key"] for cell in cells],
        "cells": cells,
    }


def _stair_connector(
    connector: dict[str, Any],
    stairs: dict[str, dict[str, Any]],
    runtimes: dict[str, dict[str, Any]],
    nodes: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    block_id = str(connector.get("region_id"))
    stair = stairs.get(block_id)
    node = nodes.get(str(connector.get("node_id")))
    if stair is None or node is None:
        return connector
    lower, upper = stair["lower_point"], stair["upper_point"]
    point = (float(node.get("x", 0.0)), float(node.get("y", 0.0)))
    distance = lambda end: math.hypot(point[0] - float(end["x"]), point[1] - float(end["y"]))
    row = 0 if distance(lower) <= distance(upper) else runtimes[block_id]["rows"] - 1
    keys = list(runtimes[block_id]["cell_key_matrix"][row])
    return {
        **connector,
        "cell_keys": keys,
        "anchor_cell_key": keys[len(keys) // 2],
        "cell_count": len(keys),
        "capacity_per_step": len(keys),
    }


def _stair_edge(
    edge: dict[str, Any],
    stairs: dict[str, dict[str, Any]],
    runtimes: dict[str, dict[str, Any]],
    old_positions: dict[str, dict[str, tuple[float, float]]],
) -> dict[str, Any]:
    segments: list[dict[str, Any]] = []
    changed = False
    for segment in edge.get("segments", []):
        block_id = str(segment.get("region_id"))
        stair = stairs.get(block_id)
        if stair is None:
            segments.append(segment)
            continue
        changed = True
        runtime = runtimes[block_id]
        rows = list(range(runtime["rows"]))
        old_keys = [str(key) for key in segment.get("cell_keys", [])]
        first = old_positions[block_id].get(old_keys[0]) if old_keys else None
        if first is not None:
            lower, upper = stair["lower_point"], stair["upper_point"]
            near = lambda end: math.hypot(first[0] - float(end["x"]), first[1] - float(end["y"]))
            if near(upper) < near(lower):
                rows.reverse()
        col = runtime["cols"] // 2
        segments.append({
            **segment,
            "cell_keys": [runtime["cell_key_matrix"][row][col] for row in rows],
        })
    return {**edge, "segments": segments} if changed else edge

def _build_blocks(compiled: dict[str, Any]) -> dict[str, EvacBlock]:
    """从编译后的 region_runtimes 构建可独立执行局部 CA 的 Block。"""
    grid_size = float(compiled["grid_size"])
    regions = _region_metadata(compiled)
    blocks: dict[str, EvacBlock] = {}

    for payload in compiled.get("region_runtimes", []):
        block_id = str(payload["region_id"])
        cell_payloads = list(payload.get("cells", []))
        if not cell_payloads:
            continue

        # 载荷可能没有显式矩阵尺寸，此时用格点范围推导。
        origin_c = int(payload.get("origin_c", min(int(cell["c"]) for cell in cell_payloads)))
        origin_r = int(payload.get("origin_r", min(int(cell["r"]) for cell in cell_payloads)))
        cols = int(payload.get("cols", 0) or 0)
        rows = int(payload.get("rows", 0) or 0)
        if cols <= 0:
            cols = max(int(cell["c"]) for cell in cell_payloads) - origin_c + 1
        if rows <= 0:
            rows = max(int(cell["r"]) for cell in cell_payloads) - origin_r + 1

        cells = {
            str(item["key"]): _block_cell_from_payload(block_id, item, origin_c, origin_r)
            for item in cell_payloads
        }
        # 先读原始矩阵，再用 cells 中的权威可通行格点覆盖矩阵值。
        walkable_matrix = _matrix_from_payload(
            payload.get("walkable_matrix"),
            rows,
            cols,
            1,
        )
        cell_key_matrix = _cell_key_matrix_from_payload(
            payload.get("cell_key_matrix"),
            rows,
            cols,
        )
        for cell in cells.values():
            if 0 <= cell.local_r < rows and 0 <= cell.local_c < cols:
                walkable_matrix[cell.local_r][cell.local_c] = 0
                cell_key_matrix[cell.local_r][cell.local_c] = cell.key

        metadata = regions.get(block_id, {})
        cell_keys = tuple(str(key) for key in payload.get("cell_keys", cells.keys()))
        blocks[block_id] = EvacBlock(
            id=block_id,
            label=str(metadata.get("label") or block_id),
            room_id=int(payload.get("room_id", metadata.get("room_id", -1))),
            source=str(metadata.get("source") or "compiled"),
            grid_size=grid_size,
            cell_keys=cell_keys,
            cells=cells,
            bounds=_block_bounds(origin_c, origin_r, cols, rows, grid_size),
            walkable_matrix=tuple(tuple(row) for row in walkable_matrix),
            cell_key_matrix=tuple(tuple(row) for row in cell_key_matrix),
            division_id=metadata.get("division_id"),
            sub_region_id=metadata.get("sub_region_id"),
        )

    return blocks

def _cell_index_from_blocks(
    blocks: dict[str, EvacBlock],
) -> tuple[dict[str, ParallelCell], dict[str, list[str]]]:
    """建立全局格点索引，以及每个 Block 拥有的格点键列表。"""
    cells: dict[str, ParallelCell] = {}
    cell_keys_by_block: dict[str, list[str]] = {}
    for block_id, block in blocks.items():
        cell_keys_by_block[block_id] = list(block.cell_keys)
        for cell in block.cells.values():
            cells[cell.key] = ParallelCell(
                key=cell.key,
                region_id=block_id,
                c=cell.c,
                r=cell.r,
                cx=cell.cx,
                cy=cell.cy,
            )
    return cells, cell_keys_by_block

def _block_grids_from_blocks(
    blocks: dict[str, EvacBlock],
) -> dict[str, BlockGrid]:
    """从 Block 提取只用于快照和绘制的矩阵视图。"""
    return {
        block_id: BlockGrid(
            block_id=block_id,
            origin_c=block.bounds.origin_c,
            origin_r=block.bounds.origin_r,
            cols=block.bounds.cols,
            rows=block.bounds.rows,
            walkable_matrix=block.walkable_matrix,
            cell_key_matrix=block.cell_key_matrix,
        )
        for block_id, block in blocks.items()
    }

def _build_cells(compiled: dict[str, Any]) -> tuple[dict[str, ParallelCell], dict[str, list[str]]]:
    """兼容旧调用路径：直接从 compiled 构建格点索引。"""
    return _cell_index_from_blocks(_build_blocks(compiled))

def _build_block_grids(
    compiled: dict[str, Any],
    cells: dict[str, ParallelCell],
    cell_keys_by_block: dict[str, list[str]],
) -> dict[str, BlockGrid]:
    """兼容旧调用路径：从 compiled 和格点索引构建矩阵视图。"""
    block_grids: dict[str, BlockGrid] = {}
    for payload in compiled.get("region_runtimes", []):
        block_id = str(payload["region_id"])
        block_keys = cell_keys_by_block.get(block_id, [])
        if not block_keys:
            continue
        block_cells = [cells[key] for key in block_keys]
        origin_c = int(payload.get("origin_c", min(cell.c for cell in block_cells)))
        origin_r = int(payload.get("origin_r", min(cell.r for cell in block_cells)))
        cols = int(payload.get("cols", 0) or 0)
        rows = int(payload.get("rows", 0) or 0)
        if cols <= 0:
            cols = max(cell.c for cell in block_cells) - origin_c + 1
        if rows <= 0:
            rows = max(cell.r for cell in block_cells) - origin_r + 1

        walkable_matrix = _matrix_from_payload(
            payload.get("walkable_matrix"),
            rows,
            cols,
            1,
        )
        cell_key_matrix = _cell_key_matrix_from_payload(
            payload.get("cell_key_matrix"),
            rows,
            cols,
        )
        for cell in block_cells:
            local_c = cell.c - origin_c
            local_r = cell.r - origin_r
            if 0 <= local_r < rows and 0 <= local_c < cols:
                walkable_matrix[local_r][local_c] = 0
                cell_key_matrix[local_r][local_c] = cell.key

        block_grids[block_id] = BlockGrid(
            block_id=block_id,
            origin_c=origin_c,
            origin_r=origin_r,
            cols=cols,
            rows=rows,
            walkable_matrix=tuple(tuple(row) for row in walkable_matrix),
            cell_key_matrix=tuple(tuple(row) for row in cell_key_matrix),
        )
    return block_grids


_build_region_runtimes = _build_block_grids

def _build_neighbors(
    cells: dict[str, ParallelCell],
    cell_keys_by_block: dict[str, list[str]],
    grid_size: float,
) -> dict[str, list[tuple[str, float]]]:
    """构建同 Block 内 8 邻域，禁止普通移动直接跨 Block。"""
    neighbors: dict[str, list[tuple[str, float]]] = {}
    for block_keys in cell_keys_by_block.values():
        # 只在同一 Block 内建立邻域，跨区移动必须经过 BufferGrid。
        by_cr = {(cells[key].c, cells[key].r): key for key in block_keys}
        for key in block_keys:
            cell = cells[key]
            out: list[tuple[str, float]] = []
            for dc, dr in NEIGHBORS_8:
                nkey = by_cr.get((cell.c + dc, cell.r + dr))
                if nkey is None:
                    continue
                step = grid_size if dc == 0 or dr == 0 else grid_size * 1.414
                out.append((nkey, step))
            neighbors[key] = out
    return neighbors

def _build_connect_grids(compiled: dict[str, Any]) -> dict[str, ConnectGrid]:
    """构建共享节点和出口节点绑定的连通格点集合。"""
    connect_grids: dict[str, ConnectGrid] = {}
    for item in compiled.get("connectors", []):
        node_type = str(item["node_type"])
        # other 节点只是拓扑折点，不对应跨区或出口动作。
        if node_type == "other":
            continue
        connect_grid = ConnectGrid(
            id=str(item["id"]),
            node_id=str(item["node_id"]),
            node_type=node_type,
            block_id=str(item["region_id"]),
            role=str(item["role"]),
            cell_keys=tuple(str(key) for key in item.get("cell_keys", [])),
            capacity_per_step=max(1, int(item.get("capacity_per_step") or 1)),
            buffer_cell_keys=tuple(str(key) for key in item.get("buffer_cell_keys", [])),
        )
        connect_grids[connect_grid.id] = connect_grid
    return connect_grids

def _attach_connect_grids_to_blocks(
    blocks: dict[str, EvacBlock],
    connect_grids: dict[str, ConnectGrid],
) -> dict[str, EvacBlock]:
    """把连通格 ID 回填到对应 Block，方便运行时按 Block 查询。"""
    connector_ids_by_block: dict[str, list[str]] = {block_id: [] for block_id in blocks}
    for connect_grid in connect_grids.values():
        if connect_grid.block_id in connector_ids_by_block:
            connector_ids_by_block[connect_grid.block_id].append(connect_grid.id)
    return {
        block_id: replace(
            block,
            connector_ids=tuple(sorted(connector_ids_by_block.get(block_id, []))),
        )
        for block_id, block in blocks.items()
    }

def _build_network(
    compiled: dict[str, Any],
    node_distances: dict[str, float],
    directed_links: list[DirectedTopologyLink],
) -> EvacuationNetwork:
    """把 compiled 中的节点、边和邻接表整理成拓扑网络对象。"""
    nodes = {
        str(item["id"]): NetworkNode(
            id=str(item["id"]),
            type=str(item.get("type") or "other"),
            source_type=str(item.get("source_type")) if item.get("source_type") is not None else None,
            label=str(item.get("label") or item["id"]),
            x=float(item.get("x", 0.0)),
            y=float(item.get("y", 0.0)),
            block_ids=tuple(str(region_id) for region_id in item.get("region_ids", [])),
            cell_key=str(item["cell_key"]) if item.get("cell_key") is not None else None,
        )
        for item in compiled.get("nodes", [])
    }
    edges = {
        str(item["id"]): NetworkEdge(
            id=str(item["id"]),
            from_node_id=str(item["from_node_id"]),
            to_node_id=str(item["to_node_id"]),
            distance=float(item.get("distance") or 0.0),
            block_ids=tuple(str(region_id) for region_id in item.get("region_ids", [])),
            segments=tuple(
                NetworkEdgeSegment(
                    id=str(segment["id"]),
                    block_id=str(segment["region_id"]),
                    cell_keys=tuple(str(key) for key in segment.get("cell_keys", [])),
                )
                for segment in item.get("segments", [])
            ),
        )
        for item in compiled.get("edges", [])
    }
    adjacency = {
        str(node_id): tuple(str(neighbor) for neighbor in neighbors)
        for node_id, neighbors in compiled.get("adjacency", {}).items()
    }
    return EvacuationNetwork(
        nodes=nodes,
        edges=edges,
        adjacency=adjacency,
        exit_node_ids=tuple(str(node_id) for node_id in compiled.get("exit_node_ids", [])),
        node_distance_to_exit=dict(node_distances),
    )

def _connect_grid_id_for(
    connect_grids: dict[str, ConnectGrid],
    node_id: str,
    block_id: str | None,
) -> str | None:
    """根据节点和 Block 反查 ConnectGrid ID。"""
    if block_id is None:
        return None
    for connect_grid in connect_grids.values():
        if connect_grid.node_id == node_id and connect_grid.block_id == block_id:
            return connect_grid.id
    return None

def _build_buffer_grids(
    transfer_actions: dict[str, CellAction],
    cells: dict[str, ParallelCell],
    connect_grids: dict[str, ConnectGrid],
) -> dict[str, BufferGrid]:
    """把跨区动作转换为不可见缓存槽结构。"""
    buffer_grids: dict[str, BufferGrid] = {}
    for action_id, action in sorted(transfer_actions.items()):
        source_keys = action.target_cell_keys or (action.target_cell_key,)
        raw_entry_keys = action.entry_cell_keys or (
            (action.entry_cell_key,) if action.entry_cell_key is not None else ()
        )
        # 上游动作格和下游入口格按槽位一一对应；入口不足时复用最后一个入口。
        entry_keys = tuple(
            raw_entry_keys[min(index, len(raw_entry_keys) - 1)]
            for index in range(len(source_keys))
        ) if raw_entry_keys else ()
        if len(source_keys) != len(entry_keys):
            raise ValueError(
                f"BufferGrid {action_id} requires equal upstream and downstream slot counts"
            )
        # buffer_cell_key 是逻辑 ID，不会进入物理格点矩阵。
        slots = tuple(
            BufferSlot(
                index=index,
                upstream_cell_key=source_key,
                buffer_cell_key=f"{action_id}:buffer-slot:{index}",
                downstream_cell_key=entry_key,
            )
            for index, (source_key, entry_key) in enumerate(zip(source_keys, entry_keys))
        )
        downstream_block_id = None
        for key in entry_keys:
            cell = cells.get(key)
            if cell is not None:
                downstream_block_id = cell.block_id
                break
        buffer_grids[action_id] = BufferGrid(
            id=action_id,
            action_id=action_id,
            node_id=action.downstream_node_id,
            upstream_block_id=action.block_id,
            downstream_block_id=downstream_block_id,
            source_cell_keys=tuple(source_keys),
            entry_cell_keys=tuple(entry_keys),
            capacity_per_step=min(max(1, action.capacity_per_step), len(slots)),
            slots=slots,
            upstream_connector_id=_connect_grid_id_for(
                connect_grids,
                action.downstream_node_id,
                action.block_id,
            ),
            downstream_connector_id=_connect_grid_id_for(
                connect_grids,
                action.downstream_node_id,
                downstream_block_id,
            ),
        )
    return buffer_grids


def _configure_blocks(
    blocks: dict[str, EvacBlock],
    cell_actions: dict[str, CellAction],
    model: dict[str, Any],
) -> dict[str, EvacBlock]:
    """Apply paper timing to existing Blocks without creating stair subclasses."""

    if not model:
        return blocks
    flat_interval = float(model["flat"]["movement_interval_s"])
    stairs = {
        str(item["block_id"]): item
        for item in model.get("stairs", [])
    }
    configured: dict[str, EvacBlock] = {}
    for block_id, block in blocks.items():
        stair = stairs.get(block_id)
        if stair is None:
            configured[block_id] = replace(block, movement_interval_s=flat_interval)
            continue
        target_rows = [
            block.cells[key].local_r
            for key in block.cell_keys
            if key in cell_actions
        ]
        if not target_rows:
            raise ValueError(f"stair Block {block_id} has no downstream action")
        direction = 1 if sum(target_rows) / len(target_rows) >= (block.bounds.rows - 1) / 2 else -1
        interval = stair["up_interval_s" if direction > 0 else "down_interval_s"]
        configured[block_id] = replace(
            block,
            kind="stair",
            movement_interval_s=float(interval),
            stair_direction=direction,
        )
    return configured


def _configure_buffer_grids(
    buffers: dict[str, BufferGrid],
    blocks: dict[str, EvacBlock],
    compiled: dict[str, Any],
    model: dict[str, Any],
) -> dict[str, BufferGrid]:
    """Attach one optional flow rate to existing directed BufferGrids."""

    if not model:
        return buffers
    stair_facts = {
        str(item["block_id"]): item
        for item in model.get("stairs", [])
    }
    connector_payloads = {
        str(item["id"]): item
        for item in compiled.get("connectors", [])
    }
    nodes = {
        str(item["id"]): item
        for item in compiled.get("nodes", [])
        if item.get("id") is not None
    }
    flows = model["capacity"]["specific_flow_person_m_s"]
    configured: dict[str, BufferGrid] = {}
    for action_id, buffer in buffers.items():
        upstream = blocks.get(buffer.upstream_block_id)
        downstream = blocks.get(buffer.downstream_block_id or "")
        rate: float | None = None
        if downstream is not None and downstream.kind == "stair":
            stair = stair_facts[downstream.id]
            node = nodes.get(buffer.node_id, {})
            x, y = float(node.get("x", 0.0)), float(node.get("y", 0.0))
            distance = lambda end: math.hypot(x - float(end["x"]), y - float(end["y"]))
            profile = "stair_up" if distance(stair["lower_point"]) <= distance(stair["upper_point"]) else "stair_down"
            rate = float(stair["clear_width_m"]) * float(flows[profile])
        elif upstream is None or upstream.kind != "stair":
            related = [
                connector_payloads.get(connector_id or "")
                for connector_id in (buffer.upstream_connector_id, buffer.downstream_connector_id)
            ]
            widths = [
                float(item["door_width"])
                for item in related
                if item is not None and item.get("door_width") is not None
            ]
            if widths:
                rate = min(widths) * float(flows["door"])
        configured[action_id] = replace(buffer, max_flow_person_s=rate)
    return configured

def _build_block_runtimes(
    blocks: dict[str, EvacBlock],
    network: EvacuationNetwork,
    connect_grids: dict[str, ConnectGrid],
    buffer_grids: dict[str, BufferGrid],
    fields: dict[str, dict[str, float]],
    move_options: dict[str, tuple[tuple[str, ...], ...]],
    cell_actions: dict[str, CellAction],
) -> dict[str, BlockRuntime]:
    """汇总每个 Block 在仿真阶段需要快速读取的索引。"""
    node_ids_by_block: dict[str, list[str]] = {block_id: [] for block_id in blocks}
    for node in network.nodes.values():
        for block_id in node.block_ids:
            if block_id in node_ids_by_block:
                node_ids_by_block[block_id].append(node.id)

    edge_segment_ids_by_block: dict[str, list[str]] = {block_id: [] for block_id in blocks}
    for edge in network.edges.values():
        for segment in edge.segments:
            if segment.block_id in edge_segment_ids_by_block:
                edge_segment_ids_by_block[segment.block_id].append(segment.id)

    buffer_ids_by_block: dict[str, list[str]] = {block_id: [] for block_id in blocks}
    for buffer_grid in buffer_grids.values():
        if buffer_grid.upstream_block_id in buffer_ids_by_block:
            buffer_ids_by_block[buffer_grid.upstream_block_id].append(buffer_grid.id)
        if (
            buffer_grid.downstream_block_id is not None
            and buffer_grid.downstream_block_id in buffer_ids_by_block
        ):
            buffer_ids_by_block[buffer_grid.downstream_block_id].append(buffer_grid.id)

    connector_ids_by_block: dict[str, list[str]] = {block_id: [] for block_id in blocks}
    for connect_grid in connect_grids.values():
        if connect_grid.block_id in connector_ids_by_block:
            connector_ids_by_block[connect_grid.block_id].append(connect_grid.id)

    runtimes: dict[str, BlockRuntime] = {}
    for block_id, block in blocks.items():
        action_cell_keys = tuple(
            sorted(key for key in block.cell_keys if key in cell_actions)
        )
        runtimes[block_id] = BlockRuntime(
            block_id=block_id,
            node_ids=tuple(sorted(set(node_ids_by_block.get(block_id, [])))),
            connector_ids=tuple(sorted(set(connector_ids_by_block.get(block_id, [])))),
            edge_segment_ids=tuple(sorted(set(edge_segment_ids_by_block.get(block_id, [])))),
            buffer_grid_ids=tuple(sorted(set(buffer_ids_by_block.get(block_id, [])))),
            static_field=dict(fields.get(block_id, {})),
            move_options={
                key: move_options[key]
                for key in block.cell_keys
                if key in move_options
            },
            action_cell_keys=action_cell_keys,
        )
    return runtimes
