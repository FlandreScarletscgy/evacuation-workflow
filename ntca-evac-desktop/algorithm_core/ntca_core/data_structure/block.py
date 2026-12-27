"""Block 级领域模型。

Block 是局部 CA 更新的最小区域。权威边界来自可通行格点集合，
外接几何范围只用于快照和结果展示。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BlockCell:
    """Block 内的一个可通行物理格点。"""

    key: str
    block_id: str
    c: int
    r: int
    local_c: int
    local_r: int
    cx: float
    cy: float

    @property
    def region_id(self) -> str:
        """兼容旧载荷中的 region 命名。"""
        return self.block_id


@dataclass(frozen=True)
class BlockBounds:
    """Block 矩阵范围和对应的几何外接框。"""

    origin_c: int
    origin_r: int
    cols: int
    rows: int
    min_x: float
    min_y: float
    max_x: float
    max_y: float


@dataclass(frozen=True)
class EvacBlock:
    """可独立执行局部 CA 更新的子区域。"""

    id: str
    label: str
    room_id: int
    source: str
    grid_size: float
    cell_keys: tuple[str, ...]
    cells: dict[str, BlockCell]
    bounds: BlockBounds
    walkable_matrix: tuple[tuple[int, ...], ...]
    cell_key_matrix: tuple[tuple[str | None, ...], ...]
    kind: str = "flat"
    movement_interval_s: float = 1.0
    stair_direction: int = 0
    connector_ids: tuple[str, ...] = ()
    division_id: str | None = None
    sub_region_id: str | None = None

    @property
    def cell_count(self) -> int:
        return len(self.cell_keys)

    def contains_cell(self, cell_key: str) -> bool:
        return cell_key in self.cells

    def matrix_cell_keys(self) -> set[str]:
        return {
            key
            for row in self.cell_key_matrix
            for key in row
            if key is not None
        }


@dataclass(frozen=True)
class BlockRuntime:
    """仿真阶段按 Block 快速读取的运行时索引。"""

    block_id: str
    node_ids: tuple[str, ...]
    connector_ids: tuple[str, ...]
    edge_segment_ids: tuple[str, ...]
    buffer_grid_ids: tuple[str, ...]
    static_field: dict[str, float]
    move_options: dict[str, tuple[tuple[str, ...], ...]]
    action_cell_keys: tuple[str, ...] = ()

    @property
    def region_id(self) -> str:
        return self.block_id


@dataclass(frozen=True)
class ParallelCell:
    """全局格点索引中的物理格点。"""

    key: str
    region_id: str
    c: int
    r: int
    cx: float
    cy: float

    @property
    def block_id(self) -> str:
        return self.region_id


Block = EvacBlock


@dataclass(frozen=True, init=False)
class BlockGrid:
    """Block 的矩阵视图，用于状态快照和展示。"""

    block_id: str
    origin_c: int
    origin_r: int
    cols: int
    rows: int
    walkable_matrix: tuple[tuple[int, ...], ...]
    cell_key_matrix: tuple[tuple[str | None, ...], ...]

    def __init__(
        self,
        region_id: str | None = None,
        origin_c: int = 0,
        origin_r: int = 0,
        cols: int = 0,
        rows: int = 0,
        walkable_matrix: tuple[tuple[int, ...], ...] = (),
        cell_key_matrix: tuple[tuple[str | None, ...], ...] = (),
        *,
        block_id: str | None = None,
    ) -> None:
        resolved_block_id = block_id if block_id is not None else region_id
        if resolved_block_id is None:
            raise TypeError("BlockGrid requires block_id")
        object.__setattr__(self, "block_id", resolved_block_id)
        object.__setattr__(self, "origin_c", origin_c)
        object.__setattr__(self, "origin_r", origin_r)
        object.__setattr__(self, "cols", cols)
        object.__setattr__(self, "rows", rows)
        object.__setattr__(self, "walkable_matrix", walkable_matrix)
        object.__setattr__(self, "cell_key_matrix", cell_key_matrix)

    @property
    def region_id(self) -> str:
        return self.block_id


ParallelRegionRuntime = BlockGrid
