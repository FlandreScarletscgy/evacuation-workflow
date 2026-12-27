from __future__ import annotations

from collections import deque
from typing import Any


NEIGHBORS_4 = (
    (-1, 0),
    (0, -1),
    (0, 1),
    (1, 0),
)


def same_block_shortest_path(
    compiled: dict[str, Any],
    start_cell_key: str,
    goal_cell_key: str,
    region_id: str,
) -> list[str]:
    region = _normalize_region_id(region_id)
    start = str(start_cell_key)
    goal = str(goal_cell_key)
    if _region_from_cell_key(start) != region or _region_from_cell_key(goal) != region:
        raise ValueError("Path endpoints must stay in the same block")

    cells = _region_cells(compiled, region)
    if start not in cells or goal not in cells:
        raise ValueError("No same-block path between edge endpoints")
    if start == goal:
        return [start]

    by_cr = {(c, r): key for key, (c, r) in cells.items()}
    previous: dict[str, str | None] = {start: None}
    queue: deque[str] = deque([start])

    while queue:
        current = queue.popleft()
        c, r = cells[current]
        for dc, dr in NEIGHBORS_4:
            next_key = by_cr.get((c + dc, r + dr))
            if next_key is None or next_key in previous:
                continue
            previous[next_key] = current
            if next_key == goal:
                return _reconstruct_path(previous, goal)
            queue.append(next_key)

    raise ValueError("No same-block path between edge endpoints")


def extend_orthogonal_route(
    compiled: dict[str, Any],
    route_cell_keys: list[str],
    target_cell_key: str,
    region_id: str,
) -> list[str]:
    """Extend a user-drawn route with a valid orthogonal segment.

    Moving back over an existing route cell truncates the route to that cell,
    which gives drag-to-erase behavior during manual edge drawing.
    """

    route = [str(key) for key in route_cell_keys if key is not None]
    if not route:
        raise ValueError("Route must start from a cell")

    region = _normalize_region_id(region_id)
    target = str(target_cell_key)
    if _region_from_cell_key(target) != region:
        raise ValueError("Manual edge route must stay in the same block")
    if target in route:
        return route[: route.index(target) + 1]

    cells = _region_cells(compiled, region)
    if route[-1] not in cells or target not in cells:
        raise ValueError("Manual edge route must use compiled region cells")

    segment = _orthogonal_segment(cells, route[-1], target)
    extended = list(route)
    for key in segment[1:]:
        if key in extended:
            return extended[: extended.index(key) + 1]
        extended.append(key)
    return extended


def _region_cells(compiled: dict[str, Any], region_id: str) -> dict[str, tuple[int, int]]:
    for runtime in compiled.get("region_runtimes", []) or []:
        if not isinstance(runtime, dict):
            continue
        if _normalize_region_id(runtime.get("region_id")) != region_id:
            continue
        cells = _cells_from_payload(runtime)
        if cells:
            return cells
    return {}


def _cells_from_payload(runtime: dict[str, Any]) -> dict[str, tuple[int, int]]:
    cells: dict[str, tuple[int, int]] = {}
    for item in runtime.get("cells", []) or []:
        if not isinstance(item, dict) or item.get("key") is None:
            continue
        try:
            cells[str(item["key"])] = (int(item["c"]), int(item["r"]))
        except (KeyError, TypeError, ValueError):
            continue
    if cells:
        return cells

    for row in runtime.get("cell_key_matrix", []) or []:
        for key in row or []:
            if key is None:
                continue
            c, r = _coordinates_from_cell_key(str(key))
            cells[str(key)] = (c, r)
    return cells


def _orthogonal_segment(
    cells: dict[str, tuple[int, int]],
    start_key: str,
    target_key: str,
) -> list[str]:
    if start_key == target_key:
        return [start_key]

    by_cr = {(c, r): key for key, (c, r) in cells.items()}
    start = cells[start_key]
    target = cells[target_key]
    if start[0] == target[0] or start[1] == target[1]:
        return _straight_segment(by_cr, start, target)

    horizontal_first = abs(target[0] - start[0]) >= abs(target[1] - start[1])
    orders = ("horizontal", "vertical") if horizontal_first else ("vertical", "horizontal")
    for first_axis in (orders[0], orders[1]):
        corner = (target[0], start[1]) if first_axis == "horizontal" else (start[0], target[1])
        try:
            first = _straight_segment(by_cr, start, corner)
            second = _straight_segment(by_cr, corner, target)
        except ValueError:
            continue
        return [*first, *second[1:]]
    raise ValueError("No orthogonal route through compiled cells")


def _straight_segment(
    by_cr: dict[tuple[int, int], str],
    start: tuple[int, int],
    target: tuple[int, int],
) -> list[str]:
    c1, r1 = start
    c2, r2 = target
    if c1 != c2 and r1 != r2:
        raise ValueError("Segment must be horizontal or vertical")
    dc = _step(c2 - c1)
    dr = _step(r2 - r1)
    c, r = c1, r1
    out = []
    while True:
        key = by_cr.get((c, r))
        if key is None:
            raise ValueError("No orthogonal route through compiled cells")
        out.append(key)
        if (c, r) == (c2, r2):
            return out
        c += dc
        r += dr


def _step(delta: int) -> int:
    if delta < 0:
        return -1
    if delta > 0:
        return 1
    return 0


def _reconstruct_path(previous: dict[str, str | None], goal: str) -> list[str]:
    path = [goal]
    current = previous[goal]
    while current is not None:
        path.append(current)
        current = previous[current]
    path.reverse()
    return path


def _normalize_region_id(value: object) -> str:
    text = str(value)
    return text if text.startswith("room:") else f"room:{text}"


def _region_from_cell_key(cell_key: str) -> str:
    return _normalize_region_id(str(cell_key).split(",")[-1])


def _coordinates_from_cell_key(cell_key: str) -> tuple[int, int]:
    parts = str(cell_key).split(",")
    if len(parts) < 3:
        raise ValueError(f"Invalid cell_key: {cell_key}")
    return int(parts[0]), int(parts[1])
