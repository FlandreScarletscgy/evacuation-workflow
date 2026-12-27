"""Grid projection helpers for topology annotations and region divisions."""

from __future__ import annotations

from api.schemas import TopologyCompileIssueOut
from pf_core import Division, SubRegion, build_grid, split_cells_by_grid

from .validation import _issue


def room_region_id(room_id: int) -> str:
    return f"room:{room_id}"


def sub_region_region_id(division_id: str, sub_region_id: str) -> str:
    return f"sub:{division_id}:{sub_region_id}"


def division_parent_region_id(division: Division) -> str:
    return getattr(division, "parent_region_id", None) or room_region_id(division.room_id)


def parse_cell_key(key: str) -> tuple[int, int, int] | None:
    try:
        c, r, room_id = str(key).split(",", 2)
        return int(c), int(r), int(room_id)
    except (TypeError, ValueError):
        return None


def division_midpoint(division: Division) -> tuple[float, float]:
    return (
        (float(division.line_start.x) + float(division.line_end.x)) / 2.0,
        (float(division.line_start.y) + float(division.line_end.y)) / 2.0,
    )


def boundary_keys_for_division(division: Division) -> tuple[dict[str, list[str]], int]:
    if len(division.sub_regions) < 2:
        return {}, 0
    first, second = division.sub_regions[0], division.sub_regions[1]
    first_id = sub_region_region_id(division.id, first.id)
    second_id = sub_region_region_id(division.id, second.id)
    first_keys = set(first.cell_keys)
    second_keys = set(second.cell_keys)
    first_index = {
        parsed[:2]: key
        for key in first_keys
        if (parsed := parse_cell_key(key)) is not None
    }
    second_index = {
        parsed[:2]: key
        for key in second_keys
        if (parsed := parse_cell_key(key)) is not None
    }

    offsets = [(1, 0), (-1, 0)] if division.axis == "vertical" else [(0, 1), (0, -1)]
    out_first: list[str] = []
    out_second: list[str] = []
    seen_pairs: set[tuple[str, str]] = set()
    for (c, r), key in first_index.items():
        for dc, dr in offsets:
            other = second_index.get((c + dc, r + dr))
            if other is None:
                continue
            pair = tuple(sorted((key, other)))
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            out_first.append(key)
            out_second.append(other)

    return {
        first_id: sorted(set(out_first)),
        second_id: sorted(set(out_second)),
    }, len(seen_pairs)


def _grid_for_session(sess, size: float):
    grid = sess.grid_cache.get(size)
    if grid is None:
        grid = build_grid(sess.model, size)
        sess.grid_cache[size] = grid
    return grid


def _cell_at_world(grid, x: float, y: float):
    half = grid.grid_size / 2
    best = None
    best_d2 = float("inf")
    for cell in grid.cells:
        if abs(cell.cx - x) > half or abs(cell.cy - y) > half:
            continue
        d2 = (cell.cx - x) ** 2 + (cell.cy - y) ** 2
        if d2 < best_d2:
            best = cell
            best_d2 = d2
    return best

def _room_has_division(sess: _Session, room_id: int, grid_size: float) -> bool:
    leaves = _leaf_regions_for_grid(sess, grid_size)
    return _room_region_id(room_id) not in leaves

def _compiled_node_type(node: dict) -> str:
    source_type = str(node.get("type") or "other")
    if source_type == "transition":
        return "shared"
    if source_type in {"exit", "other"}:
        return source_type
    return "other"

def _room_label(sess: _Session, room_id: int) -> str:
    node = sess.model.nodes.get(room_id)
    if node and node.name:
        return node.name
    return f"房间 {room_id}"

def _region_leaf_from_room(sess: _Session, room_id: int, cell_keys: list[str]) -> dict:
    return {
        "id": _room_region_id(room_id),
        "label": _room_label(sess, room_id),
        "room_id": room_id,
        "grid_size": None,
        "source": "room",
        "division_id": None,
        "sub_region_id": None,
        "cell_keys": sorted(cell_keys),
    }

def _sub_region_leaf(sess: _Session, division: Division, sr: SubRegion, cell_keys: list[str]) -> dict:
    parent_id = _division_parent_region_id(division)
    parent_label = parent_id
    return {
        "id": _sub_region_region_id(division.id, sr.id),
        "label": f"{_room_label(sess, division.room_id)} · {sr.label}",
        "room_id": division.room_id,
        "grid_size": division.grid_size,
        "source": "sub_region",
        "division_id": division.id,
        "sub_region_id": sr.id,
        "parent_region_id": parent_id,
        "parent_label": parent_label,
        "cell_keys": sorted(cell_keys),
    }

def _project_division_for_parent(
    sess: _Session,
    grid,
    division: Division,
    parent: dict,
    issues: list[TopologyCompileIssueOut] | None = None,
) -> Division | None:
    parent_cells = _cells_for_keys(grid, parent["cell_keys"])
    if not parent_cells:
        if issues is not None:
            issues.append(_issue(
                "warning",
                "DIVISION_PARENT_EMPTY",
                f"切分 {division.id} 的父区域在 {grid.grid_size}m 网格下没有有效格子，已忽略该切分",
                region_id=division.id,
            ))
        return None

    try:
        projected = split_cells_by_grid(
            grid=grid,
            room_id=division.room_id,
            cells=parent_cells,
            axis=division.axis,
            position=division.position,
            division_id=division.id,
            parent_region_id=getattr(division, "parent_region_id", None),
            sub_region_prefix=division.id,
        )
    except ValueError as exc:
        if issues is not None:
            issues.append(_issue(
                "warning",
                "DIVISION_REPROJECT_FAILED",
                f"切分 {division.id} 无法投影到 {grid.grid_size}m 网格：{exc}",
                region_id=division.id,
            ))
        return None

    old_by_id = {sr.id: sr for sr in division.sub_regions}
    sub_regions: list[SubRegion] = []
    for index, sr in enumerate(projected.sub_regions):
        old = old_by_id.get(sr.id)
        if old is None and index < len(division.sub_regions):
            old = division.sub_regions[index]
        sub_regions.append(SubRegion(
            id=old.id if old is not None else sr.id,
            label=old.label if old is not None else sr.label,
            color=old.color if old is not None else sr.color,
            cell_keys=sr.cell_keys,
        ))

    return Division(
        id=division.id,
        room_id=division.room_id,
        grid_size=grid.grid_size,
        axis=projected.axis,
        position=projected.position,
        line_start=projected.line_start,
        line_end=projected.line_end,
        sub_regions=sub_regions,
        balance_delta=projected.balance_delta,
        snapped_to_balance=projected.snapped_to_balance,
        parent_region_id=getattr(division, "parent_region_id", None),
        parent_cell_keys=sorted(parent["cell_keys"]),
    )

def _leaf_regions_for_grid(
    sess: _Session,
    grid_size: float,
    issues: list[TopologyCompileIssueOut] | None = None,
    projected_divisions: dict[str, Division] | None = None,
) -> dict[str, dict]:
    grid = _grid_for_session(sess, grid_size)
    rooms = grid.cells_by_room()
    leaves: dict[str, dict] = {
        _room_region_id(room_id): _region_leaf_from_room(
            sess,
            room_id,
            [cell.key for cell in room_cells],
        )
        for room_id, room_cells in rooms.items()
    }

    for div in sess.divisions.values():
        parent_id = _division_parent_region_id(div)
        parent = leaves.get(parent_id)
        if parent is None:
            if issues is not None:
                issues.append(_issue(
                    "warning",
                    "DIVISION_PARENT_MISSING",
                    f"切分 {div.id} 的父区域不存在或已经被切分，已忽略该切分",
                    region_id=div.id,
                ))
            continue

        projected = _project_division_for_parent(sess, grid, div, parent, issues)
        if projected is None:
            continue
        if projected_divisions is not None:
            projected_divisions[projected.id] = projected

        parent_keys = set(parent["cell_keys"])
        leaves.pop(parent_id, None)
        covered: set[str] = set()
        valid_child_count = 0
        for sr in projected.sub_regions:
            valid_keys = sorted(
                key for key in sr.cell_keys
                if key in parent_keys
            )
            stale_count = len(sr.cell_keys) - len(valid_keys)
            region_id = _sub_region_region_id(projected.id, sr.id)
            if stale_count and issues is not None:
                issues.append(_issue(
                    "warning",
                    "SUB_REGION_STALE_CELLS",
                    f"子区域 {sr.id} 有 {stale_count} 个格子不属于当前父区域或网格，已忽略",
                    region_id=region_id,
                ))
            if not valid_keys:
                if issues is not None:
                    issues.append(_issue(
                        "error",
                        "EMPTY_SUB_REGION",
                        f"子区域 {sr.id} 在当前网格下没有有效格子",
                        region_id=region_id,
                    ))
                continue
            leaves[region_id] = _sub_region_leaf(sess, projected, sr, valid_keys)
            covered.update(valid_keys)
            valid_child_count += 1

        uncovered = sorted(parent_keys - covered)
        if uncovered:
            fallback_id = f"{parent_id}:unassigned:{div.id[:8]}"
            leaves[fallback_id] = {
                **parent,
                "id": fallback_id,
                "label": f"{parent['label']} · 未覆盖",
                "source": "room_remainder",
                "division_id": div.id,
                "sub_region_id": None,
                "parent_region_id": parent_id,
                "cell_keys": uncovered,
            }
            if issues is not None:
                issues.append(_issue(
                    "warning",
                    "DIVISION_UNCOVERED_CELLS",
                    f"切分 {div.id} 未覆盖 {len(uncovered)} 个父区域格子，已放入未覆盖区域",
                    region_id=fallback_id,
                ))
        if valid_child_count < 2 and issues is not None:
            issues.append(_issue(
                "error",
                "DIVISION_INCOMPLETE",
                f"切分 {div.id} 没有形成两个有效子区域",
                region_id=div.id,
            ))

    return leaves

def _cells_for_keys(grid, keys: list[str]) -> list[object]:
    by_key = {cell.key: cell for cell in grid.cells}
    return [by_key[key] for key in keys if key in by_key]

def _nearest_key_to_point(cells: list[object], x: float, y: float) -> str | None:
    if not cells:
        return None
    cell = min(cells, key=lambda item: ((item.cx - x) ** 2 + (item.cy - y) ** 2, item.r, item.c))
    return cell.key

def _auto_transition_binding_for_division(sess: _Session, division: Division) -> dict:
    grid = _grid_for_session(sess, division.grid_size)
    x, y = _division_midpoint(division)
    boundary_keys, capacity = _boundary_keys_for_division(division)
    if len(division.sub_regions) >= 2:
        for sr in division.sub_regions[:2]:
            region_id = _sub_region_region_id(division.id, sr.id)
            if boundary_keys.get(region_id):
                continue
            fallback_key = _nearest_key_to_point(_cells_for_keys(grid, sr.cell_keys), x, y)
            if fallback_key:
                boundary_keys[region_id] = [fallback_key]
    region_ids = [
        _sub_region_region_id(division.id, sr.id)
        for sr in division.sub_regions[:2]
    ]
    return {
        "kind": "region_boundary",
        "room_id": division.room_id,
        "grid_size": division.grid_size,
        "division_id": division.id,
        "region_ids": region_ids,
        "cell_keys_by_region": boundary_keys,
        "capacity": max(1, capacity),
        "line_start": {"x": division.line_start.x, "y": division.line_start.y},
        "line_end": {"x": division.line_end.x, "y": division.line_end.y},
    }

def _upsert_auto_transition_for_division(sess: _Session, division: Division) -> dict | None:
    if len(division.sub_regions) < 2:
        return None
    x, y = _division_midpoint(division)
    node_id = f"transition-split-{division.id}"
    node = {
        "id": node_id,
        "type": "transition",
        "label": f"切分过渡 {len([n for n in sess.topology_nodes.values() if n.get('type') == 'transition']) + 1}",
        "x": x,
        "y": y,
        "auto": True,
        "binding": _auto_transition_binding_for_division(sess, division),
    }
    sess.topology_nodes[node_id] = node
    return node


_room_region_id = room_region_id
_sub_region_region_id = sub_region_region_id
_division_parent_region_id = division_parent_region_id
_parse_cell_key = parse_cell_key
_division_midpoint = division_midpoint
_boundary_keys_for_division = boundary_keys_for_division
