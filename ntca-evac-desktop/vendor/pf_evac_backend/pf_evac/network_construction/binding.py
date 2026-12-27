"""Node, region, and connector binding helpers for topology compilation."""

from __future__ import annotations

from .errors import HTTPException

from api.schemas import (
    CompiledConnectorLinkOut,
    CompiledConnectorOut,
    CompiledTopologyEdgeOut,
    CompiledTopologyNodeOut,
    TopologyCompileIssueOut,
)

from .projection import (
    _division_parent_region_id,
    _grid_for_session,
    _leaf_regions_for_grid,
    _room_has_division,
    _room_region_id,
    _sub_region_region_id,
)
from .validation import _issue


def _clear_parallel_plan_cache(sess) -> None:
    sess.parallel_plan_cache.clear()


def _remove_other_nodes_for_room(sess: _Session, room_id: int) -> None:
    """Drop manual nodes whose area binding becomes invalid after re-splitting."""
    removed = False
    for node_id, node in list(sess.topology_nodes.items()):
        binding = node.get("binding") or {}
        try:
            bound_room_id = int(binding.get("room_id", -1))
        except (TypeError, ValueError):
            continue
        if node.get("type") == "other" and bound_room_id == room_id:
            sess.topology_nodes.pop(node_id, None)
            removed = True
    if removed:
        _clear_parallel_plan_cache(sess)

def _remove_other_nodes_for_division(sess: _Session, division: Division) -> None:
    sub_region_ids = {sr.id for sr in division.sub_regions}
    region_ids = {
        _sub_region_region_id(division.id, sr.id)
        for sr in division.sub_regions
    }
    removed = False
    for node_id, node in list(sess.topology_nodes.items()):
        if node_id == f"transition-split-{division.id}":
            sess.topology_nodes.pop(node_id, None)
            removed = True
            continue
        if node.get("auto"):
            continue
        binding = node.get("binding") or {}
        if binding.get("kind") == "region_boundary":
            bound_regions = {str(item) for item in binding.get("region_ids", [])}
            if bound_regions & region_ids:
                sess.topology_nodes.pop(node_id, None)
                removed = True
            continue
        if binding.get("kind") != "sub_region":
            continue
        if binding.get("division_id") == division.id:
            sess.topology_nodes.pop(node_id, None)
            removed = True
            continue
        try:
            bound_room_id = int(binding.get("room_id"))
        except (TypeError, ValueError):
            continue
        if bound_room_id == division.room_id and binding.get("sub_region_id") in sub_region_ids:
            sess.topology_nodes.pop(node_id, None)
            removed = True
    if removed:
        _clear_parallel_plan_cache(sess)

def _manual_node_region_id(node: dict) -> str | None:
    binding = node.get("binding") or {}
    if binding.get("kind") == "room":
        try:
            return _room_region_id(int(binding.get("room_id")))
        except (TypeError, ValueError):
            return None
    if binding.get("kind") == "sub_region":
        division_id = binding.get("division_id")
        sub_region_id = binding.get("sub_region_id")
        if division_id and sub_region_id:
            return _sub_region_region_id(str(division_id), str(sub_region_id))
    return None

def _remove_manual_nodes_for_parent_region(sess: _Session, parent_region_id: str) -> None:
    removed = False
    for node_id, node in list(sess.topology_nodes.items()):
        if node.get("auto"):
            continue
        binding = node.get("binding") or {}
        if binding.get("kind") == "region_boundary":
            if parent_region_id in {str(item) for item in binding.get("region_ids", [])}:
                sess.topology_nodes.pop(node_id, None)
                removed = True
            continue
        if _manual_node_region_id(node) == parent_region_id:
            sess.topology_nodes.pop(node_id, None)
            removed = True
    if removed:
        _clear_parallel_plan_cache(sess)

def _division_region_ids(division: Division) -> set[str]:
    return {
        _sub_region_region_id(division.id, sr.id)
        for sr in division.sub_regions
    }

def _division_and_descendant_ids(sess: _Session, division_id: str) -> set[str]:
    pending = [division_id]
    out: set[str] = set()
    while pending:
        current_id = pending.pop()
        if current_id in out:
            continue
        current = sess.divisions.get(current_id)
        if current is None:
            continue
        out.add(current_id)
        child_parent_ids = _division_region_ids(current)
        for candidate_id, candidate in sess.divisions.items():
            if candidate_id in out:
                continue
            if _division_parent_region_id(candidate) in child_parent_ids:
                pending.append(candidate_id)
    return out

def _validate_other_node_binding(sess: _Session, grid_size: float, x: float, y: float, binding: dict) -> None:
    grid = _grid_for_session(sess, grid_size)
    cells = _cells_at_world(grid, x, y)
    if not cells:
        raise HTTPException(status_code=400, detail="节点位置必须落在有效网格内")
    candidate_keys = {cell.key for cell in cells}
    bound_keys = _binding_cell_keys(binding)

    kind = binding.get("kind")
    try:
        if kind == "room":
            room_id = int(binding.get("room_id"))
            if not any(cell.room_id == room_id for cell in cells):
                raise HTTPException(status_code=400, detail="节点位置不在绑定房间内")
            if bound_keys:
                if not (candidate_keys & bound_keys):
                    raise HTTPException(status_code=400, detail="节点位置不在当前楼层绑定格子内")
            if _room_has_division(sess, room_id, grid_size):
                raise HTTPException(status_code=400, detail="房间已切分，请绑定到 A/B 子区域")
            return

        if kind == "sub_region":
            room_id = int(binding.get("room_id"))
            sub_region_id = str(binding.get("sub_region_id"))
            division_id = binding.get("division_id")
            leaves = _leaf_regions_for_grid(sess, grid_size)
            region_id = str(binding.get("region_id") or "")
            if not region_id and division_id and sub_region_id:
                region_id = _sub_region_region_id(str(division_id), sub_region_id)
            leaf = leaves.get(region_id)
            allowed_keys = bound_keys or set(leaf["cell_keys"] if leaf is not None else [])
            if (
                leaf is not None
                and int(leaf["room_id"]) == room_id
                and candidate_keys & allowed_keys
            ):
                return
            raise HTTPException(status_code=400, detail="节点位置不在绑定子区域内")
    except HTTPException:
        raise
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="节点绑定信息不完整")

    raise HTTPException(status_code=400, detail="其他节点必须绑定房间或子区域")

def _cells_at_world(grid, x: float, y: float):
    half = grid.grid_size / 2
    cells = []
    for cell in grid.cells:
        if abs(cell.cx - x) > half or abs(cell.cy - y) > half:
            continue
        cells.append(cell)
    return cells

def _transition_node_capacity(node: dict) -> int | None:
    binding = node.get("binding") or {}
    try:
        capacity = int(binding.get("capacity"))
    except (TypeError, ValueError):
        return None
    return max(1, capacity)

def _validate_transition_node_binding(sess: _Session, grid_size: float, x: float, y: float, binding: dict) -> None:
    if binding.get("kind") != "region_boundary":
        raise HTTPException(status_code=400, detail="过渡节点必须绑定两个区域边界")
    try:
        room_id = int(binding.get("room_id"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="过渡节点绑定缺少房间")

    region_ids = [str(item) for item in binding.get("region_ids", [])]
    if len(region_ids) != 2 or len(set(region_ids)) != 2:
        raise HTTPException(status_code=400, detail="过渡节点必须绑定两个不同区域")

    leaves = _leaf_regions_for_grid(sess, grid_size)
    if any(region_id not in leaves for region_id in region_ids):
        raise HTTPException(status_code=400, detail="过渡节点绑定的区域不存在")
    if any(int(leaves[region_id]["room_id"]) != room_id for region_id in region_ids):
        raise HTTPException(status_code=400, detail="过渡节点两侧区域必须属于同一房间")

    cell_keys_by_region = binding.get("cell_keys_by_region") or {}
    if not isinstance(cell_keys_by_region, dict):
        raise HTTPException(status_code=400, detail="过渡节点缺少边界格子")
    for region_id in region_ids:
        keys = [str(key) for key in cell_keys_by_region.get(region_id, [])]
        if not keys:
            raise HTTPException(status_code=400, detail="过渡节点两侧都需要连接器格子")
        leaf_keys = set(leaves[region_id]["cell_keys"])
        if any(key not in leaf_keys for key in keys):
            raise HTTPException(status_code=400, detail="过渡节点连接器格子不属于绑定区域")

    if _transition_node_capacity({"binding": binding}) is None:
        raise HTTPException(status_code=400, detail="过渡节点容量必须为正整数")

def _binding_with_grid(binding: dict, grid_size: float) -> dict:
    out = dict(binding)
    out["grid_size"] = grid_size
    return out

def _node_room_ids(node: dict) -> set[int]:
    binding = node.get("binding") or {}
    room_ids: set[int] = set()
    for key in ("room_id", "from_room", "to_room"):
        value = binding.get(key)
        if value is None:
            continue
        try:
            room_ids.add(int(value))
        except (TypeError, ValueError):
            pass
    return room_ids

def _binding_cell_keys(binding: dict) -> set[str]:
    keys: set[str] = set()
    for key in binding.get("cell_keys") or []:
        keys.add(str(key))
    for values in (binding.get("cell_keys_by_region") or {}).values():
        for key in values or []:
            keys.add(str(key))
    return keys

def _node_cell_keys(node: dict) -> set[str]:
    return _binding_cell_keys(node.get("binding") or {})

def _nearest_cell(cells: list[object], x: float, y: float):
    if not cells:
        return None
    return min(
        cells,
        key=lambda cell: ((cell.cx - x) ** 2 + (cell.cy - y) ** 2, cell.r, cell.c),
    )

def _nearest_grid_cell(grid, x: float, y: float, room_ids: set[int] | None = None):
    best = None
    best_d2 = float("inf")
    for cell in grid.cells:
        if room_ids and cell.room_id not in room_ids:
            continue
        d2 = (cell.cx - x) ** 2 + (cell.cy - y) ** 2
        if d2 < best_d2:
            best = cell
            best_d2 = d2
    return best

def _node_grid_cell(grid, node: dict):
    node_keys = _node_cell_keys(node)
    if node_keys:
        cells_by_key = {cell.key: cell for cell in grid.cells}
        cells = [cells_by_key[key] for key in node_keys if key in cells_by_key]
        cell = _nearest_cell(cells, float(node["x"]), float(node["y"]))
        if cell is not None:
            return cell

    room_ids = _node_room_ids(node)
    cell = _nearest_grid_cell(grid, float(node["x"]), float(node["y"]), room_ids or None)
    if cell is None and room_ids:
        cell = _nearest_grid_cell(grid, float(node["x"]), float(node["y"]))
    return cell

def _descendant_region_ids_for_region(sess: _Session, region_id: str) -> set[str]:
    pending = [region_id]
    out: set[str] = set()
    while pending:
        parent_id = pending.pop()
        for division in sess.divisions.values():
            if _division_parent_region_id(division) != parent_id:
                continue
            for sr in division.sub_regions:
                child_id = _sub_region_region_id(division.id, sr.id)
                if child_id in out:
                    continue
                out.add(child_id)
                pending.append(child_id)
    return out

def _node_bound_region_id(node: dict) -> str | None:
    binding = node.get("binding") or {}
    if binding.get("kind") == "region_boundary":
        return None
    return _manual_node_region_id(node)

def _node_region_cells(
    sess: _Session,
    grid,
    node: dict,
    cell_region: dict[str, str] | None = None,
):
    binding = node.get("binding") or {}
    if binding.get("kind") == "region_boundary":
        out = []
        region_ids = [str(item) for item in binding.get("region_ids", [])]
        if cell_region is not None:
            for region_id in region_ids:
                accepted_region_ids = {
                    region_id,
                    *_descendant_region_ids_for_region(sess, region_id),
                }
                candidates = [
                    cell for cell in grid.cells
                    if cell_region.get(cell.key) in accepted_region_ids
                ]
                if candidates:
                    out.append(min(
                        candidates,
                        key=lambda cell: ((cell.cx - float(node["x"])) ** 2 + (cell.cy - float(node["y"])) ** 2, cell.r, cell.c),
                    ))
            return out

        cells_by_key = {cell.key: cell for cell in grid.cells}
        for region_id in region_ids:
            keys = [
                str(key)
                for key in (binding.get("cell_keys_by_region") or {}).get(region_id, [])
                if str(key) in cells_by_key
            ]
            candidates = [cells_by_key[key] for key in keys]
            if candidates:
                out.append(min(
                    candidates,
                    key=lambda cell: ((cell.cx - float(node["x"])) ** 2 + (cell.cy - float(node["y"])) ** 2, cell.r, cell.c),
                ))
        return out

    bound_region_id = _node_bound_region_id(node)
    node_keys = _node_cell_keys(node)
    if node_keys and cell_region is not None:
        cells_by_key = {cell.key: cell for cell in grid.cells}
        candidates = [
            cells_by_key[key]
            for key in node_keys
            if key in cells_by_key and key in cell_region
        ]
        cell = _nearest_cell(candidates, float(node["x"]), float(node["y"]))
        if cell is not None:
            return [cell]

    if bound_region_id is not None and cell_region is not None:
        accepted_region_ids = {
            bound_region_id,
            *_descendant_region_ids_for_region(sess, bound_region_id),
        }
        candidates = [
            cell for cell in grid.cells
            if cell_region.get(cell.key) in accepted_region_ids
        ]
        if candidates:
            return [min(
                candidates,
                key=lambda cell: (
                    (cell.cx - float(node["x"])) ** 2 + (cell.cy - float(node["y"])) ** 2,
                    cell.r,
                    cell.c,
                ),
            )]

    room_ids = sorted(_node_room_ids(node))
    cells = []
    if room_ids:
        for room_id in room_ids:
            cell = _nearest_grid_cell(
                grid,
                float(node["x"]),
                float(node["y"]),
                {room_id},
            )
            if cell is not None:
                cells.append(cell)
    else:
        cell = _node_grid_cell(grid, node)
        if cell is not None:
            cells.append(cell)
    return cells
