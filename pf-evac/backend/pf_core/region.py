"""Grid-based room region splitting.

The split line is not treated as a new wall. It is a grid annotation that
divides one room into two sub-regions for later analysis.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .grid import GridCell, GridResult

MIN_SIDE_RATIO = 0.05
BALANCE_SNAP_CELLS = 0.75
BALANCE_SNAP_SPAN_RATIO = 0.08


class RegionSplitError(ValueError):
    """Raised when a room cannot be split by a valid grid boundary."""


@dataclass(frozen=True)
class Point:
    x: float
    y: float


@dataclass
class SubRegion:
    id: str
    label: str
    cell_keys: list[str]
    color: tuple[float, float, float]

    @property
    def cell_count(self) -> int:
        return len(self.cell_keys)


@dataclass
class Division:
    id: str
    room_id: int
    grid_size: float
    axis: str
    position: float
    line_start: Point
    line_end: Point
    sub_regions: list[SubRegion] = field(default_factory=list)
    balance_delta: int = 0
    snapped_to_balance: bool = False
    parent_region_id: str | None = None
    parent_cell_keys: list[str] = field(default_factory=list)


@dataclass
class _Candidate:
    axis: str
    position: float
    line_start: Point
    line_end: Point
    cells_a: list[GridCell]
    cells_b: list[GridCell]

    @property
    def balance_delta(self) -> int:
        return abs(len(self.cells_a) - len(self.cells_b))


def _key(cell: GridCell) -> str:
    return f"{cell.c},{cell.r},{cell.room_id}"


def _longest_run(values: list[int]) -> tuple[int, int] | None:
    if not values:
        return None
    values = sorted(set(values))
    best_start = best_end = values[0]
    cur_start = cur_end = values[0]
    for value in values[1:]:
        if value == cur_end + 1:
            cur_end = value
        else:
            if cur_end - cur_start > best_end - best_start:
                best_start, best_end = cur_start, cur_end
            cur_start = cur_end = value
    if cur_end - cur_start > best_end - best_start:
        best_start, best_end = cur_start, cur_end
    return best_start, best_end


def _room_cells(grid: GridResult, room_id: int) -> list[GridCell]:
    cells = [cell for cell in grid.cells if cell.room_id == room_id]
    if not cells:
        raise RegionSplitError(f"房间 {room_id} 没有可切分的网格")
    return cells


def _validate_split_cells(
    grid: GridResult,
    room_id: int,
    cells: list[GridCell],
) -> list[GridCell]:
    if not cells:
        raise RegionSplitError(f"房间 {room_id} 没有可切分的网格")
    out = [cell for cell in cells if cell.room_id == room_id]
    if not out:
        raise RegionSplitError(f"房间 {room_id} 没有可切分的网格")
    grid_keys = {_key(cell) for cell in grid.cells}
    out = [cell for cell in out if _key(cell) in grid_keys]
    if not out:
        raise RegionSplitError("目标区域没有当前网格下的有效格子")
    return out


def _min_side_count(total: int) -> int:
    return max(1, math.ceil(total * MIN_SIDE_RATIO))


def _vertical_candidates(room_cells: list[GridCell], size: float) -> list[_Candidate]:
    min_c = min(cell.c for cell in room_cells)
    max_c = max(cell.c for cell in room_cells)
    index = {(cell.c, cell.r) for cell in room_cells}
    min_side = _min_side_count(len(room_cells))
    out: list[_Candidate] = []

    for boundary_c in range(min_c + 1, max_c + 1):
        cells_a = [cell for cell in room_cells if cell.c < boundary_c]
        cells_b = [cell for cell in room_cells if cell.c >= boundary_c]
        if len(cells_a) < min_side or len(cells_b) < min_side:
            continue

        rows = [
            r for c, r in index
            if c == boundary_c - 1 and (boundary_c, r) in index
        ]
        run = _longest_run(rows)
        if run is None:
            continue

        y1 = run[0] * size
        y2 = (run[1] + 1) * size
        if y2 <= y1:
            continue

        x = boundary_c * size
        out.append(
            _Candidate(
                axis="vertical",
                position=x,
                line_start=Point(x=x, y=y1),
                line_end=Point(x=x, y=y2),
                cells_a=cells_a,
                cells_b=cells_b,
            )
        )
    return out


def _horizontal_candidates(room_cells: list[GridCell], size: float) -> list[_Candidate]:
    min_r = min(cell.r for cell in room_cells)
    max_r = max(cell.r for cell in room_cells)
    index = {(cell.c, cell.r) for cell in room_cells}
    min_side = _min_side_count(len(room_cells))
    out: list[_Candidate] = []

    for boundary_r in range(min_r + 1, max_r + 1):
        cells_a = [cell for cell in room_cells if cell.r < boundary_r]
        cells_b = [cell for cell in room_cells if cell.r >= boundary_r]
        if len(cells_a) < min_side or len(cells_b) < min_side:
            continue

        cols = [
            c for c, r in index
            if r == boundary_r - 1 and (c, boundary_r) in index
        ]
        run = _longest_run(cols)
        if run is None:
            continue

        x1 = run[0] * size
        x2 = (run[1] + 1) * size
        if x2 <= x1:
            continue

        y = boundary_r * size
        out.append(
            _Candidate(
                axis="horizontal",
                position=y,
                line_start=Point(x=x1, y=y),
                line_end=Point(x=x2, y=y),
                cells_a=cells_a,
                cells_b=cells_b,
            )
        )
    return out


def _choose_candidate(
    candidates: list[_Candidate],
    requested_position: float,
    size: float,
) -> tuple[_Candidate, bool]:
    if not candidates:
        raise RegionSplitError("当前房间没有有效的格子切分线")

    balanced = min(
        candidates,
        key=lambda c: (c.balance_delta, abs(c.position - requested_position)),
    )
    closest = min(
        candidates,
        key=lambda c: (abs(c.position - requested_position), c.balance_delta),
    )

    min_position = min(c.position for c in candidates)
    max_position = max(c.position for c in candidates)
    span = max(size, max_position - min_position)
    snap_distance = max(size * BALANCE_SNAP_CELLS, span * BALANCE_SNAP_SPAN_RATIO)

    if abs(requested_position - balanced.position) <= snap_distance:
        return balanced, True
    return closest, closest.position == balanced.position


def split_cells_by_grid(
    grid: GridResult,
    room_id: int,
    cells: list[GridCell],
    axis: str,
    position: float,
    division_id: str,
    parent_region_id: str | None = None,
    sub_region_prefix: str | None = None,
) -> Division:
    """Split an explicit set of same-room cells by a grid boundary.

    Args:
        grid: Current grid for the same grid size as the front-end view.
        room_id: Room/node id to split.
        cells: Current leaf-region cells to split.
        axis: ``"vertical"`` splits left/right; ``"horizontal"`` splits lower/upper.
        position: User's reference x/y position in world coordinates.
        division_id: Stable id assigned by the API/session layer.
        parent_region_id: Optional compiled id of the leaf region being split.
        sub_region_prefix: Optional stable prefix for generated sub-region ids.
    """
    if axis not in {"vertical", "horizontal"}:
        raise RegionSplitError("切分方向只支持 vertical / horizontal")

    room_cells = _validate_split_cells(grid, room_id, cells)
    candidates = (
        _vertical_candidates(room_cells, grid.grid_size)
        if axis == "vertical"
        else _horizontal_candidates(room_cells, grid.grid_size)
    )
    candidate, snapped = _choose_candidate(candidates, position, grid.grid_size)
    prefix = sub_region_prefix or str(room_id)

    sub_regions = [
        SubRegion(
            id=f"{prefix}-A",
            label="A",
            cell_keys=sorted(_key(cell) for cell in candidate.cells_a),
            color=(0.08, 0.72, 0.45),
        ),
        SubRegion(
            id=f"{prefix}-B",
            label="B",
            cell_keys=sorted(_key(cell) for cell in candidate.cells_b),
            color=(0.95, 0.45, 0.12),
        ),
    ]

    return Division(
        id=division_id,
        room_id=room_id,
        grid_size=grid.grid_size,
        axis=candidate.axis,
        position=candidate.position,
        line_start=candidate.line_start,
        line_end=candidate.line_end,
        sub_regions=sub_regions,
        balance_delta=candidate.balance_delta,
        snapped_to_balance=snapped,
        parent_region_id=parent_region_id,
        parent_cell_keys=sorted(_key(cell) for cell in room_cells),
    )


def split_room_by_grid(
    grid: GridResult,
    room_id: int,
    axis: str,
    position: float,
    division_id: str,
) -> Division:
    """Split a whole room by a grid boundary."""
    return split_cells_by_grid(
        grid=grid,
        room_id=room_id,
        cells=_room_cells(grid, room_id),
        axis=axis,
        position=position,
        division_id=division_id,
        parent_region_id=None,
        sub_region_prefix=str(room_id),
    )
