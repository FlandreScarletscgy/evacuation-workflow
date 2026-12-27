"""Build blocks, network objects, and compatibility indexes for plans."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from pf_evac.data_structure import (
    BlockGrid,
    BlockBounds,
    BlockCell,
    BlockRuntime,
    BufferGrid,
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

def _build_blocks(compiled: dict[str, Any]) -> dict[str, EvacBlock]:
    """Build paper-level CA blocks from compiled region runtimes."""
    grid_size = float(compiled["grid_size"])
    regions = _region_metadata(compiled)
    blocks: dict[str, EvacBlock] = {}

    for payload in compiled.get("region_runtimes", []):
        block_id = str(payload["region_id"])
        cell_payloads = list(payload.get("cells", []))
        if not cell_payloads:
            continue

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
    return _cell_index_from_blocks(_build_blocks(compiled))

def _build_block_grids(
    compiled: dict[str, Any],
    cells: dict[str, ParallelCell],
    cell_keys_by_block: dict[str, list[str]],
) -> dict[str, BlockGrid]:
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
    neighbors: dict[str, list[tuple[str, float]]] = {}
    for block_keys in cell_keys_by_block.values():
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
    connect_grids: dict[str, ConnectGrid] = {}
    for item in compiled.get("connectors", []):
        connect_grid = ConnectGrid(
            id=str(item["id"]),
            node_id=str(item["node_id"]),
            node_type=str(item["node_type"]),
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
    buffer_grids: dict[str, BufferGrid] = {}
    for action_id, action in sorted(transfer_actions.items()):
        source_keys = action.target_cell_keys or (action.target_cell_key,)
        raw_entry_keys = action.entry_cell_keys or (
            (action.entry_cell_key,) if action.entry_cell_key is not None else ()
        )
        entry_keys = tuple(
            raw_entry_keys[min(index, len(raw_entry_keys) - 1)]
            for index in range(len(source_keys))
        ) if raw_entry_keys else ()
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
            capacity_per_step=action.capacity_per_step,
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

def _build_block_runtimes(
    blocks: dict[str, EvacBlock],
    network: EvacuationNetwork,
    connect_grids: dict[str, ConnectGrid],
    buffer_grids: dict[str, BufferGrid],
    fields: dict[str, dict[str, float]],
    move_options: dict[str, tuple[tuple[str, ...], ...]],
    cell_actions: dict[str, CellAction],
) -> dict[str, BlockRuntime]:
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
