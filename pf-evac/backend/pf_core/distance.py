"""静态 BFS 距离场。

本模块刻意保持 BFS 语义：所有可移动邻接边都按 1 个 hop 计数，
不在 FIFO BFS 中混入正交/对角/过门的不同权重。API 仍以米为单位返回
``hop_count * grid_size``，供热力图和基线疏散模型使用；该值表示
BFS 近似距离，不声明为严格带权最短路。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .grid import GridCell, GridResult
from .model import MapModel

DOOR_PROXIMITY_FACTOR = 2.0  # "靠近门" 半径 = grid_size * 2

_DIRS = [(0, 1), (1, 0), (0, -1), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)]


@dataclass(frozen=True)
class BfsGraph:
    """Reusable unweighted movement graph for one grid size."""
    grid_size: float
    cell_by_key: dict[str, GridCell]
    neighbors: dict[str, tuple[str, ...]]
    exit_seed_keys: tuple[str, ...]
    door_jump_neighbors: dict[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass
class DistanceField:
    """距离场结果。

    - field:        key "c,r,room_id" -> BFS hop_count * grid_size
    - steps:        key "c,r,room_id" -> BFS hop_count
    - max_distance: 距离场中的最大值（用于前端热力图归一化）
    - grid_size:    生成时的网格尺寸
    - graph:        与该距离场一致的无权移动邻接图
    """
    field: dict[str, float]
    max_distance: float
    grid_size: float
    steps: dict[str, int] = field(default_factory=dict)
    graph: BfsGraph | None = None


def _nearby_cells(cells: list[GridCell], x: float, y: float, radius_sq: float) -> list[GridCell]:
    return [
        cell for cell in cells
        if (cell.cx - x) ** 2 + (cell.cy - y) ** 2 < radius_sq
    ]


def build_bfs_graph(model: MapModel, grid: GridResult) -> BfsGraph:
    """Build the unweighted movement graph used by BFS and the baseline CA."""
    size = grid.grid_size
    proximity_sq = (size * DOOR_PROXIMITY_FACTOR) ** 2

    cell_by_key = {cell.key: cell for cell in grid.cells}
    cells_by_room: dict[int, list[GridCell]] = {}
    cr_by_room: dict[int, dict[tuple[int, int], str]] = {}
    for cell in grid.cells:
        cells_by_room.setdefault(cell.room_id, []).append(cell)
        cr_by_room.setdefault(cell.room_id, {})[(cell.c, cell.r)] = cell.key

    neighbors: dict[str, list[str]] = {cell.key: [] for cell in grid.cells}
    for cell in grid.cells:
        by_cr = cr_by_room.get(cell.room_id, {})
        for dc, dr in _DIRS:
            nkey = by_cr.get((cell.c + dc, cell.r + dr))
            if nkey is not None:
                neighbors[cell.key].append(nkey)

    exit_seed_keys: list[str] = []
    for door in model.exit_doors():
        center = model.door_centers.get(door.door_node_id)
        if center is None:
            continue
        for cell in _nearby_cells(
            cells_by_room.get(door.n1, []),
            center.x,
            center.y,
            proximity_sq,
        ):
            if cell.key not in exit_seed_keys:
                exit_seed_keys.append(cell.key)

    door_jump_neighbors: dict[str, list[str]] = {}
    for door in model.doors:
        if door.n2 is None:
            continue
        center = model.door_centers.get(door.door_node_id)
        if center is None:
            continue
        side_a = _nearby_cells(cells_by_room.get(door.n1, []), center.x, center.y, proximity_sq)
        side_b = _nearby_cells(cells_by_room.get(door.n2, []), center.x, center.y, proximity_sq)
        for source, targets in ((side_a, side_b), (side_b, side_a)):
            target_keys = [cell.key for cell in targets]
            for cell in source:
                jumps = door_jump_neighbors.setdefault(cell.key, [])
                for target_key in target_keys:
                    if target_key not in jumps:
                        jumps.append(target_key)
                    if target_key not in neighbors[cell.key]:
                        neighbors[cell.key].append(target_key)

    return BfsGraph(
        grid_size=size,
        cell_by_key=cell_by_key,
        neighbors={key: tuple(values) for key, values in neighbors.items()},
        exit_seed_keys=tuple(exit_seed_keys),
        door_jump_neighbors={
            key: tuple(values) for key, values in door_jump_neighbors.items()
        },
    )


def build_distance_field(
    model: MapModel,
    grid: GridResult,
    graph: BfsGraph | None = None,
) -> DistanceField:
    """计算静态 BFS 距离场。"""
    bfs_graph = graph or build_bfs_graph(model, grid)
    size = grid.grid_size

    steps: dict[str, int] = {}
    queue: list[str] = []
    for key in bfs_graph.exit_seed_keys:
        if key not in steps:
            steps[key] = 0
            queue.append(key)

    head = 0
    while head < len(queue):
        key = queue[head]
        head += 1
        next_step = steps[key] + 1
        for nkey in bfs_graph.neighbors.get(key, ()):
            if nkey in steps:
                continue
            steps[nkey] = next_step
            queue.append(nkey)

    field = {key: float(step * size) for key, step in steps.items()}
    max_distance = max(field.values()) if field else 0.0
    return DistanceField(
        field=field,
        max_distance=max_distance,
        grid_size=size,
        steps=steps,
        graph=bfs_graph,
    )
