"""Topology edge path projection helpers."""

from __future__ import annotations

import heapq
import math
import uuid

from .errors import HTTPException

from .binding import (
    _nearest_grid_cell,
    _node_cell_keys,
    _node_grid_cell,
    _node_region_cells,
    _node_room_ids,
)
from .projection import _grid_for_session, _leaf_regions_for_grid


def _clear_parallel_plan_cache(sess) -> None:
    sess.parallel_plan_cache.clear()


def _direction_index(dx: int, dy: int) -> int:
    sx = 0 if dx == 0 else (1 if dx > 0 else -1)
    sy = 0 if dy == 0 else (1 if dy > 0 else -1)
    dirs = {
        (0, 1): 0,
        (1, 0): 1,
        (0, -1): 2,
        (-1, 0): 3,
        (1, 1): 4,
        (1, -1): 5,
        (-1, 1): 6,
        (-1, -1): 7,
    }
    return dirs.get((sx, sy), 8)

def _build_door_jump_neighbors(sess: _Session, grid) -> dict[str, list[tuple[str, float, int]]]:
    size = grid.grid_size
    proximity_sq = (size * 2.0) ** 2
    jump_cost = size * 2.0
    cells_by_room: dict[int, list] = {}
    for cell in grid.cells:
        cells_by_room.setdefault(cell.room_id, []).append(cell)

    out: dict[str, list[tuple[str, float, int]]] = {}
    for door in sess.model.doors:
        if door.n2 is None:
            continue
        center = sess.model.door_centers.get(door.door_node_id)
        if center is None:
            continue
        sides = [(door.n1, door.n2), (door.n2, door.n1)]
        for from_room, to_room in sides:
            from_cells = [
                cell for cell in cells_by_room.get(from_room, [])
                if (cell.cx - center.x) ** 2 + (cell.cy - center.y) ** 2 < proximity_sq
            ]
            to_cells = [
                cell for cell in cells_by_room.get(to_room, [])
                if (cell.cx - center.x) ** 2 + (cell.cy - center.y) ** 2 < proximity_sq
            ]
            for cell in from_cells:
                items = out.setdefault(cell.key, [])
                for target in to_cells:
                    direction = _direction_index(target.c - cell.c, target.r - cell.r)
                    items.append((target.key, jump_cost, direction))
    return out

def _axis_orientation(a: dict, b: dict) -> str | None:
    if _same_point(a, b):
        return None
    if abs(float(a["x"]) - float(b["x"])) < 1e-9:
        return "vertical"
    if abs(float(a["y"]) - float(b["y"])) < 1e-9:
        return "horizontal"
    return None


def _collapse_collinear_points(points: list[dict]) -> list[dict]:
    if len(points) <= 2:
        return points

    simplified = [points[0]]
    for point in points[1:]:
        if len(simplified) < 2:
            simplified.append(point)
            continue
        a = simplified[-2]
        b = simplified[-1]
        abx = b["x"] - a["x"]
        aby = b["y"] - a["y"]
        bcx = point["x"] - b["x"]
        bcy = point["y"] - b["y"]
        cross = abx * bcy - aby * bcx
        dot = abx * bcx + aby * bcy
        if abs(cross) < 1e-9 and dot >= 0:
            simplified[-1] = point
        else:
            simplified.append(point)
    return simplified


def _orthogonal_corner(
    a: dict,
    b: dict,
    prev_point: dict | None,
    next_point: dict | None,
) -> dict:
    horizontal_first = {"x": float(b["x"]), "y": float(a["y"])}
    vertical_first = {"x": float(a["x"]), "y": float(b["y"])}
    prev_orientation = _axis_orientation(prev_point, a) if prev_point is not None else None
    next_orientation = _axis_orientation(b, next_point) if next_point is not None else None

    def score(corner: dict) -> int:
        value = 0
        first_orientation = _axis_orientation(a, corner)
        second_orientation = _axis_orientation(corner, b)
        if prev_orientation and first_orientation == prev_orientation:
            value -= 2
        if next_orientation and second_orientation == next_orientation:
            value -= 2
        return value

    if score(vertical_first) < score(horizontal_first):
        return vertical_first
    return horizontal_first


def _orthogonalize_points(points: list[dict]) -> list[dict]:
    if len(points) <= 1:
        return points

    out = [points[0]]
    for index, point in enumerate(points[1:], start=1):
        start = out[-1]
        if _same_point(start, point):
            continue
        if _axis_orientation(start, point) is None:
            corner = _orthogonal_corner(
                start,
                point,
                out[-2] if len(out) >= 2 else None,
                points[index + 1] if index + 1 < len(points) else None,
            )
            if not _same_point(start, corner):
                out.append(corner)
        out.append(point)
    return _collapse_collinear_points(out)


def _simplify_path_points(cell_keys: list[str], cells_by_key: dict[str, object]) -> list[dict]:
    points = []
    for key in cell_keys:
        cell = cells_by_key.get(key)
        if cell is None:
            continue
        point = {"x": float(cell.cx), "y": float(cell.cy)}
        if not points or point != points[-1]:
            points.append(point)
    return _collapse_collinear_points(points)


def _polyline_distance(points: list[dict]) -> float:
    if len(points) < 2:
        return 0.0
    total = 0.0
    for a, b in zip(points, points[1:]):
        total += math.hypot(b["x"] - a["x"], b["y"] - a["y"])
    return total

def _same_point(a: dict, b: dict) -> bool:
    return abs(float(a["x"]) - float(b["x"])) < 1e-9 and abs(float(a["y"]) - float(b["y"])) < 1e-9

def _point_payload(point: dict) -> dict:
    try:
        return {"x": float(point["x"]), "y": float(point["y"])}
    except (KeyError, TypeError, ValueError):
        raise HTTPException(status_code=400, detail="手工连线折点格式无效")

def _manual_control_points(
    from_node: dict,
    to_node: dict,
    waypoints: list[dict],
) -> list[dict]:
    points = [
        {"x": float(from_node["x"]), "y": float(from_node["y"])},
        *[_point_payload(point) for point in waypoints],
        {"x": float(to_node["x"]), "y": float(to_node["y"])},
    ]
    out: list[dict] = []
    for point in points:
        if out and _same_point(out[-1], point):
            continue
        out.append(point)
    return out

def _validate_manual_geometry(points: list[dict]) -> None:
    if len(points) < 2:
        raise HTTPException(status_code=400, detail="手工连线至少需要两个端点")
    for a, b in zip(points, points[1:]):
        if _same_point(a, b):
            continue
        if abs(a["x"] - b["x"]) >= 1e-9 and abs(a["y"] - b["y"]) >= 1e-9:
            raise HTTPException(status_code=400, detail="手工连线只允许水平或垂直线段")

def _append_manual_sample(
    out: list[str],
    grid,
    x: float,
    y: float,
    snap_cells: list[object] | None = None,
    preferred_cell_keys: set[str] | None = None,
    preferred_room_ids: set[int] | None = None,
    preferred_z_values: set[float] | None = None,
) -> None:
    cell = _preferred_cell_at_world(
        grid,
        x,
        y,
        preferred_cell_keys or set(),
        preferred_room_ids or set(),
        preferred_z_values or set(),
    )
    if cell is None:
        cell = _nearby_snap_cell(grid, x, y, snap_cells or [])
    if cell is None:
        raise HTTPException(status_code=400, detail="手工连线穿过不可通行格子")
    if not out or out[-1] != cell.key:
        out.append(cell.key)

def _cells_at_world(grid, x: float, y: float) -> list[object]:
    half = grid.grid_size / 2
    cells = []
    for cell in grid.cells:
        if abs(cell.cx - x) > half or abs(cell.cy - y) > half:
            continue
        cells.append(cell)
    return cells

def _z_values_for_cell_keys(grid, cell_keys: set[str]) -> set[float]:
    if not cell_keys:
        return set()
    cells_by_key = {cell.key: cell for cell in grid.cells}
    out: set[float] = set()
    for key in cell_keys:
        cell = cells_by_key.get(key)
        if cell is not None:
            out.add(float(cell.z))
    return out

def _preferred_cell_at_world(
    grid,
    x: float,
    y: float,
    preferred_cell_keys: set[str],
    preferred_room_ids: set[int],
    preferred_z_values: set[float],
):
    candidates = _cells_at_world(grid, x, y)
    if candidates and preferred_z_values:
        candidates = [
            cell for cell in candidates
            if any(abs(float(cell.z) - z) <= 1e-6 for z in preferred_z_values)
        ]
        if not candidates:
            return None
    if candidates and preferred_cell_keys:
        preferred = [
            cell for cell in candidates
            if cell.key in preferred_cell_keys
        ]
        if preferred:
            return min(
                preferred,
                key=lambda cell: ((cell.cx - x) ** 2 + (cell.cy - y) ** 2, cell.r, cell.c),
            )
    if candidates and preferred_room_ids:
        preferred = [
            cell for cell in candidates
            if int(cell.room_id) in preferred_room_ids
        ]
        if preferred:
            return min(
                preferred,
                key=lambda cell: ((cell.cx - x) ** 2 + (cell.cy - y) ** 2, cell.r, cell.c),
            )
    if candidates:
        return min(
            candidates,
            key=lambda cell: (cell.cx - x) ** 2 + (cell.cy - y) ** 2,
        )
    return None

def _nearby_snap_cell(grid, x: float, y: float, snap_cells: list[object]):
    if not snap_cells:
        return None
    tolerance = grid.grid_size * 1.35
    tolerance_sq = tolerance * tolerance
    best = None
    best_d2 = tolerance_sq
    for cell in snap_cells:
        d2 = (cell.cx - x) ** 2 + (cell.cy - y) ** 2
        if d2 <= best_d2:
            best = cell
            best_d2 = d2
    return best

def _manual_node_snap_cells(grid, from_node: dict, to_node: dict) -> list[object]:
    out = []
    seen = set()
    for node in (from_node, to_node):
        cell = _node_grid_cell(grid, node)
        if cell is None or cell.key in seen:
            continue
        seen.add(cell.key)
        out.append(cell)
    return out

def _append_manual_geometry_segment(
    out: list[str],
    grid,
    a: dict,
    b: dict,
    snap_cells: list[object] | None = None,
    preferred_cell_keys: set[str] | None = None,
    preferred_room_ids: set[int] | None = None,
    preferred_z_values: set[float] | None = None,
) -> None:
    if _same_point(a, b):
        _append_manual_sample(
            out,
            grid,
            a["x"],
            a["y"],
            snap_cells,
            preferred_cell_keys,
            preferred_room_ids,
            preferred_z_values,
        )
        return

    length = math.hypot(b["x"] - a["x"], b["y"] - a["y"])
    step = max(grid.grid_size * 0.35, 1e-6)
    samples = max(1, math.ceil(length / step))
    for index in range(samples + 1):
        t = index / samples
        x = a["x"] + (b["x"] - a["x"]) * t
        y = a["y"] + (b["y"] - a["y"]) * t
        _append_manual_sample(
            out,
            grid,
            x,
            y,
            snap_cells,
            preferred_cell_keys,
            preferred_room_ids,
            preferred_z_values,
        )

def _manual_cell_path(
    grid,
    points: list[dict],
    snap_cells: list[object] | None = None,
    preferred_cell_keys: set[str] | None = None,
    preferred_room_ids: set[int] | None = None,
    preferred_z_values: set[float] | None = None,
) -> list[str]:
    _validate_manual_geometry(points)
    out: list[str] = []
    for a, b in zip(points, points[1:]):
        _append_manual_geometry_segment(
            out,
            grid,
            a,
            b,
            snap_cells,
            preferred_cell_keys,
            preferred_room_ids,
            preferred_z_values,
        )
    if not out:
        raise HTTPException(status_code=400, detail="手工连线没有可用格子路径")
    return out

def _build_manual_topology_edge(
    sess: _Session,
    grid_size: float,
    from_node_id: str,
    to_node_id: str,
    waypoints: list[dict],
    edge_id: str | None = None,
) -> dict:
    if from_node_id == to_node_id:
        raise HTTPException(status_code=400, detail="不能连接同一个拓扑节点")
    from_node = sess.topology_nodes.get(from_node_id)
    to_node = sess.topology_nodes.get(to_node_id)
    if from_node is None or to_node is None:
        raise HTTPException(status_code=404, detail="拓扑节点不存在")

    grid = _grid_for_session(sess, grid_size)
    control_points = _manual_control_points(from_node, to_node, waypoints)
    snap_cells = _manual_node_snap_cells(grid, from_node, to_node)
    preferred_cell_keys = _node_cell_keys(from_node) | _node_cell_keys(to_node)
    preferred_room_ids = (
        _node_room_ids(from_node) | _node_room_ids(to_node)
        if preferred_cell_keys else set()
    )
    preferred_z_values = _z_values_for_cell_keys(grid, preferred_cell_keys)
    path_keys = _manual_cell_path(
        grid,
        control_points,
        snap_cells,
        preferred_cell_keys,
        preferred_room_ids,
        preferred_z_values,
    )
    points = control_points
    manual_waypoints = points[1:-1]

    return {
        "id": edge_id or f"edge-{uuid.uuid4().hex[:10]}",
        "routing": "manual",
        "from_node_id": from_node_id,
        "to_node_id": to_node_id,
        "grid_size": grid_size,
        "points": points,
        "cell_keys": path_keys,
        "distance": _polyline_distance(points),
        "manual_waypoints": manual_waypoints,
    }

def _shared_leaf_path_constraint(sess, grid, from_node: dict, to_node: dict):
    """Choose both endpoints on the same side of an artificial boundary.

    Only subdivided regions override the legacy room-based routing. Edges
    without a common leaf may still intentionally span multiple regions.
    """
    if not sess.divisions:
        return None
    leaves = _leaf_regions_for_grid(sess, grid.grid_size)
    cell_region = {
        key: region_id
        for region_id, leaf in leaves.items()
        for key in leaf["cell_keys"]
    }
    endpoints = [
        {cell_region[cell.key]: cell for cell in _node_region_cells(sess, grid, node, cell_region)
         if cell.key in cell_region}
        for node in (from_node, to_node)
    ]
    candidates = []
    for region_id in sorted(endpoints[0].keys() & endpoints[1].keys()):
        if not leaves[region_id].get("division_id"):
            continue
        start, goal = endpoints[0][region_id], endpoints[1][region_id]
        score = sum(
            (cell.cx - float(node["x"])) ** 2 + (cell.cy - float(node["y"])) ** 2
            for cell, node in ((start, from_node), (goal, to_node))
        )
        candidates.append((score, region_id, start, goal))
    if not candidates:
        return None
    _score, region_id, start, goal = min(candidates, key=lambda item: item[:2])
    return start, goal, set(leaves[region_id]["cell_keys"])


def _calculate_topology_path(sess: _Session, grid_size: float, from_node_id: str, to_node_id: str) -> dict:
    if from_node_id == to_node_id:
        raise HTTPException(status_code=400, detail="不能连接同一个拓扑节点")
    from_node = sess.topology_nodes.get(from_node_id)
    to_node = sess.topology_nodes.get(to_node_id)
    if from_node is None or to_node is None:
        raise HTTPException(status_code=404, detail="拓扑节点不存在")

    grid = _grid_for_session(sess, grid_size)
    # 门节点通常各自绑定两个房间。一条连接两个门的边若存在共同房间，
    # 物理路径就必须留在该房间中。否则多楼层 XY 投影重叠时，最近格点和
    # door jump 可能把二楼房间错误地接到一楼梯段。
    shared_room_ids = _node_room_ids(from_node) & _node_room_ids(to_node)
    constrained_room_id: int | None = None
    constrained_endpoints: tuple[object, object] | None = None
    best_endpoint_score = float("inf")
    for room_id in sorted(shared_room_ids):
        start_candidate = _nearest_grid_cell(
            grid,
            float(from_node["x"]),
            float(from_node["y"]),
            {room_id},
        )
        goal_candidate = _nearest_grid_cell(
            grid,
            float(to_node["x"]),
            float(to_node["y"]),
            {room_id},
        )
        if start_candidate is None or goal_candidate is None:
            continue
        endpoint_score = (
            (start_candidate.cx - float(from_node["x"])) ** 2
            + (start_candidate.cy - float(from_node["y"])) ** 2
            + (goal_candidate.cx - float(to_node["x"])) ** 2
            + (goal_candidate.cy - float(to_node["y"])) ** 2
        )
        if endpoint_score < best_endpoint_score:
            best_endpoint_score = endpoint_score
            constrained_room_id = room_id
            constrained_endpoints = (start_candidate, goal_candidate)

    leaf_constraint = _shared_leaf_path_constraint(sess, grid, from_node, to_node)
    if leaf_constraint is not None:
        start_cell, goal_cell, _leaf_keys = leaf_constraint
    elif constrained_endpoints is not None:
        start_cell, goal_cell = constrained_endpoints
    else:
        start_cell = _node_grid_cell(grid, from_node)
        goal_cell = _node_grid_cell(grid, to_node)
    if start_cell is None or goal_cell is None:
        raise HTTPException(status_code=400, detail="节点无法吸附到有效格子")

    cells_by_key = {cell.key: cell for cell in grid.cells}
    cell_set = {
        key
        for key, cell in cells_by_key.items()
        if constrained_room_id is None or cell.room_id == constrained_room_id
    }
    if leaf_constraint is not None:
        cell_set = leaf_constraint[2]
    door_neighbors = _build_door_jump_neighbors(sess, grid)
    size = grid.grid_size
    turn_penalty = size * 3.0
    dirs = [
        (0, 1, size, 0),
        (1, 0, size, 1),
        (0, -1, size, 2),
        (-1, 0, size, 3),
    ]

    start_state = (start_cell.key, -1)
    goal_key = goal_cell.key
    dist = {start_state: 0.0}
    parent: dict[tuple[str, int], tuple[str, int] | None] = {start_state: None}
    heap = [(0.0, 0, start_state)]
    serial = 1
    found_state = None
    expansions = 0

    def heuristic(key: str) -> float:
        cell = cells_by_key[key]
        return math.hypot(cell.cx - goal_cell.cx, cell.cy - goal_cell.cy) * 0.9

    while heap:
        _, _, state = heapq.heappop(heap)
        key, prev_dir = state
        current_cost = dist[state]
        if key == goal_key:
            found_state = state
            break
        expansions += 1
        if expansions > max(250000, len(grid.cells) * 16):
            break

        cell = cells_by_key[key]
        for dc, dr, step_cost, direction in dirs:
            nkey = f"{cell.c + dc},{cell.r + dr},{cell.room_id}"
            if nkey not in cell_set:
                continue
            penalty = 0.0 if prev_dir in (-1, direction) else turn_penalty
            nstate = (nkey, direction)
            ncost = current_cost + step_cost + penalty
            if ncost >= dist.get(nstate, float("inf")):
                continue
            dist[nstate] = ncost
            parent[nstate] = state
            heapq.heappush(heap, (ncost + heuristic(nkey), serial, nstate))
            serial += 1

        for nkey, step_cost, direction in door_neighbors.get(key, []):
            if nkey not in cell_set:
                continue
            penalty = 0.0 if prev_dir in (-1, direction) else turn_penalty
            nstate = (nkey, direction)
            ncost = current_cost + step_cost + penalty
            if ncost >= dist.get(nstate, float("inf")):
                continue
            dist[nstate] = ncost
            parent[nstate] = state
            heapq.heappush(heap, (ncost + heuristic(nkey), serial, nstate))
            serial += 1

    if found_state is None:
        raise HTTPException(status_code=400, detail="两个节点之间没有可用格子路径")

    path_keys = []
    state = found_state
    while state is not None:
        path_keys.append(state[0])
        state = parent[state]
    path_keys.reverse()

    simplified = _simplify_path_points(path_keys, cells_by_key)
    points = _orthogonalize_points([
        {"x": float(from_node["x"]), "y": float(from_node["y"])},
        *simplified[1:-1],
        {"x": float(to_node["x"]), "y": float(to_node["y"])},
    ])
    if len(points) == 2 and points[0] == points[1]:
        points = [points[0]]

    return {
        "grid_size": grid_size,
        "points": points,
        "cell_keys": path_keys,
        "distance": _polyline_distance(points),
    }

def _build_topology_edge(
    sess: _Session,
    grid_size: float,
    from_node_id: str,
    to_node_id: str,
    edge_id: str | None = None,
) -> dict:
    path = _calculate_topology_path(sess, grid_size, from_node_id, to_node_id)
    return {
        "id": edge_id or f"edge-{uuid.uuid4().hex[:10]}",
        "routing": "auto",
        "from_node_id": from_node_id,
        "to_node_id": to_node_id,
        **path,
    }

def _build_direct_topology_edge(
    sess: _Session,
    grid_size: float,
    from_node_id: str,
    to_node_id: str,
    edge_id: str | None = None,
) -> dict:
    if from_node_id == to_node_id:
        raise HTTPException(status_code=400, detail="不能连接同一个拓扑节点")
    from_node = sess.topology_nodes.get(from_node_id)
    to_node = sess.topology_nodes.get(to_node_id)
    if from_node is None or to_node is None:
        raise HTTPException(status_code=404, detail="拓扑节点不存在")

    points = [
        {"x": float(from_node["x"]), "y": float(from_node["y"])},
        {"x": float(to_node["x"]), "y": float(to_node["y"])},
    ]
    return {
        "id": edge_id or f"edge-{uuid.uuid4().hex[:10]}",
        "routing": "direct",
        "from_node_id": from_node_id,
        "to_node_id": to_node_id,
        "grid_size": grid_size,
        "points": points,
        "cell_keys": [],
        "distance": max(_polyline_distance(points), float(grid_size)),
    }

def _build_fixed_topology_edge(
    sess: _Session,
    grid_size: float,
    from_node_id: str,
    to_node_id: str,
    edge_id: str | None = None,
) -> dict:
    if from_node_id == to_node_id:
        raise HTTPException(status_code=400, detail="不能连接同一个拓扑节点")
    from_node = sess.topology_nodes.get(from_node_id)
    to_node = sess.topology_nodes.get(to_node_id)
    if from_node is None or to_node is None:
        raise HTTPException(status_code=404, detail="拓扑节点不存在")

    grid = _grid_for_session(sess, grid_size)
    start_cell = _node_grid_cell(grid, from_node)
    goal_cell = _node_grid_cell(grid, to_node)
    if start_cell is None or goal_cell is None:
        raise HTTPException(status_code=400, detail="节点无法吸附到有效格子")

    cell_keys = [start_cell.key]
    if goal_cell.key != start_cell.key:
        cell_keys.append(goal_cell.key)
    points = [
        {"x": float(from_node["x"]), "y": float(from_node["y"])},
        {"x": float(to_node["x"]), "y": float(to_node["y"])},
    ]
    return {
        "id": edge_id or f"edge-{uuid.uuid4().hex[:10]}",
        "routing": "fixed",
        "from_node_id": from_node_id,
        "to_node_id": to_node_id,
        "grid_size": grid_size,
        "points": points,
        "cell_keys": cell_keys,
        "distance": max(_polyline_distance(points), float(grid_size)),
    }

def _rebuild_topology_edge(
    sess: _Session,
    edge: dict,
    grid_size: float | None = None,
) -> dict:
    size = float(grid_size if grid_size is not None else edge["grid_size"])
    if edge.get("routing") == "direct":
        return _build_direct_topology_edge(
            sess,
            size,
            str(edge["from_node_id"]),
            str(edge["to_node_id"]),
            edge_id=str(edge["id"]),
        )
    if edge.get("routing") == "fixed":
        return _build_fixed_topology_edge(
            sess,
            size,
            str(edge["from_node_id"]),
            str(edge["to_node_id"]),
            edge_id=str(edge["id"]),
        )
    if edge.get("routing") == "manual":
        return _build_manual_topology_edge(
            sess,
            size,
            str(edge["from_node_id"]),
            str(edge["to_node_id"]),
            [dict(point) for point in edge.get("manual_waypoints", [])],
            edge_id=str(edge["id"]),
        )
    return _build_topology_edge(
        sess,
        size,
        str(edge["from_node_id"]),
        str(edge["to_node_id"]),
        edge_id=str(edge["id"]),
    )

def _remove_duplicate_topology_edge(sess: _Session, edge: dict) -> None:
    endpoints = {edge["from_node_id"], edge["to_node_id"]}
    removed = False
    for edge_id, existing in list(sess.topology_edges.items()):
        if {existing.get("from_node_id"), existing.get("to_node_id")} == endpoints:
            sess.topology_edges.pop(edge_id, None)
            removed = True
    if removed:
        _clear_parallel_plan_cache(sess)

def _refresh_edges_for_node(sess: _Session, node_id: str) -> None:
    changed = False
    for edge_id, edge in list(sess.topology_edges.items()):
        if edge.get("from_node_id") != node_id and edge.get("to_node_id") != node_id:
            continue
        try:
            sess.topology_edges[edge_id] = _rebuild_topology_edge(sess, edge)
            changed = True
        except HTTPException:
            sess.topology_edges.pop(edge_id, None)
            changed = True
    if changed:
        _clear_parallel_plan_cache(sess)
