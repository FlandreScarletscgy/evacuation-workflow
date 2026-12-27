"""Connector compilation helpers for topology graphs."""

from __future__ import annotations

import math

from api.schemas import (
    CompiledConnectorLinkOut,
    CompiledConnectorOut,
    CompiledTopologyEdgeOut,
    CompiledTopologyNodeOut,
    TopologyCompileIssueOut,
)

from .validation import _issue


_BUILDING_GRAPH_VIRTUAL_DOOR_SLOT_COUNT = 2


def connector_id(node_id: str, region_id: str) -> str:
    safe_region_id = region_id.replace(":", "_")
    return f"connector:{node_id}:{safe_region_id}"

def connector_role(node_type: str) -> str:
    if node_type == "exit":
        return "sink"
    if node_type == "shared":
        return "transfer"
    return "internal"

def connector_lookup(
    connectors: list[CompiledConnectorOut],
) -> dict[tuple[str, str], CompiledConnectorOut]:
    return {
        (connector.node_id, connector.region_id): connector
        for connector in connectors
    }

def choose_edge_connector(
    lookup: dict[tuple[str, str], CompiledConnectorOut],
    node_id: str,
    preferred_region_id: str | None,
    region_ids: list[str],
) -> CompiledConnectorOut | None:
    if preferred_region_id is not None:
        connector = lookup.get((node_id, preferred_region_id))
        if connector is not None:
            return connector
    for region_id in region_ids:
        connector = lookup.get((node_id, region_id))
        if connector is not None:
            return connector
    return None

def _door_for_node(sess: _Session, node_id: str):
    node = sess.topology_nodes.get(node_id) or {}
    binding = node.get("binding") or {}
    try:
        door_id = int(binding.get("door_id"))
    except (TypeError, ValueError):
        return None
    for door in sess.model.doors:
        if door.id == door_id:
            return door
    return None

def _door_segment_for_node(sess: _Session, node_id: str):
    door = _door_for_node(sess, node_id)
    if door is None:
        return None
    for edge in sess.model.edges:
        if edge.node_id != door.door_node_id or edge.type not in ("door", "exit_door"):
            continue
        v1 = sess.model.verts.get(edge.v1)
        v2 = sess.model.verts.get(edge.v2)
        if v1 is None or v2 is None:
            continue
        return door, (float(v1.x), float(v1.y)), (float(v2.x), float(v2.y))
    return None

def _nearest_cells_for_connector(
    cells: list[object],
    x: float,
    y: float,
    grid_size: float,
    door_width: float | None,
) -> tuple[list[object], object | None]:
    if not cells:
        return [], None

    ranked = sorted(
        cells,
        key=lambda cell: ((cell.cx - x) ** 2 + (cell.cy - y) ** 2, cell.r, cell.c),
    )
    anchor = ranked[0]
    radius = grid_size * 1.5
    if door_width is not None:
        radius = max(radius, door_width / 2.0 + grid_size * 0.75)
    radius_sq = radius * radius
    selected = [
        cell for cell in ranked
        if (cell.cx - x) ** 2 + (cell.cy - y) ** 2 <= radius_sq
    ]
    if not selected:
        selected = [anchor]
    return selected, anchor

def _door_line_cells_for_connector(
    sess: _Session,
    node_id: str,
    region_cells: list[object],
    grid_size: float,
) -> tuple[list[object], object | None] | None:
    segment = _door_segment_for_node(sess, node_id)
    if segment is None or not region_cells:
        return None
    door, a, b = segment
    ax, ay = a
    bx, by = b
    dx = bx - ax
    dy = by - ay
    edge_len = math.hypot(dx, dy)
    if edge_len <= 1e-9:
        return None

    ux = dx / edge_len
    uy = dy / edge_len
    cx = (ax + bx) / 2.0
    cy = (ay + by) / 2.0
    try:
        door_width = float(door.width)
    except (TypeError, ValueError):
        door_width = edge_len
    half_len = max(edge_len, door_width) / 2.0 + grid_size * 0.05

    candidates = []
    for cell in region_cells:
        rel_x = float(cell.cx) - cx
        rel_y = float(cell.cy) - cy
        along = rel_x * ux + rel_y * uy
        if abs(along) > half_len:
            continue
        perp = abs(rel_x * (-uy) + rel_y * ux)
        candidates.append((perp, along, cell))

    if not candidates:
        return None

    nearest_perp = min(perp for perp, _, _ in candidates)
    row_tolerance = max(grid_size * 0.12, 1e-9)
    selected = [
        (along, cell)
        for perp, along, cell in candidates
        if perp <= nearest_perp + row_tolerance
    ]
    ordered = [
        cell for _, cell in sorted(
            selected,
            key=lambda item: (item[0], item[1].r, item[1].c),
        )
    ]
    anchor = min(
        ordered,
        key=lambda cell: ((cell.cx - cx) ** 2 + (cell.cy - cy) ** 2, cell.r, cell.c),
    )
    return ordered, anchor

def _building_graph_auto_door_cell_plan(
    sess: _Session,
    node_id: str,
    region_ids: list[str],
    cells_by_region: dict[str, list[object]],
    grid_size: float,
) -> dict[str, tuple[list[object], object | None]] | None:
    source = sess.topology_nodes.get(node_id) or {}
    binding = source.get("binding") or {}
    if sess.model.params.get("_source_kind") != "building_graph_json":
        return None
    if not source.get("auto") or binding.get("kind") != "door":
        return None
    if binding.get("connector_cell_overrides"):
        return None
    if len(region_ids) < 2:
        return None

    segment = _door_segment_for_node(sess, node_id)
    if segment is None:
        return None
    door, a, b = segment
    ax, ay = a
    bx, by = b
    dx = bx - ax
    dy = by - ay
    edge_len = math.hypot(dx, dy)
    if edge_len <= 1e-9:
        return None

    ux = dx / edge_len
    uy = dy / edge_len
    cx = (ax + bx) / 2.0
    cy = (ay + by) / 2.0
    try:
        door_width = float(door.width)
    except (TypeError, ValueError):
        door_width = edge_len

    candidates_by_region: dict[str, list[tuple[float, float, object]]] = {}
    for region_id in region_ids:
        candidates = _building_graph_door_candidates(
            cells_by_region.get(region_id, []),
            cx,
            cy,
            ux,
            uy,
            grid_size,
            door_width,
        )
        if len(candidates) < _BUILDING_GRAPH_VIRTUAL_DOOR_SLOT_COUNT:
            return None
        candidates_by_region[region_id] = candidates

    targets = _building_graph_door_slot_targets(candidates_by_region, grid_size)
    if targets is None:
        return None

    out: dict[str, tuple[list[object], object | None]] = {}
    for region_id, candidates in candidates_by_region.items():
        selected = _select_cells_for_door_targets(candidates, targets)
        if len(selected) != len(targets):
            return None
        anchor = min(
            selected,
            key=lambda cell: ((cell.cx - cx) ** 2 + (cell.cy - cy) ** 2, cell.r, cell.c),
        )
        out[region_id] = selected, anchor
    return out

def _building_graph_door_candidates(
    region_cells: list[object],
    cx: float,
    cy: float,
    ux: float,
    uy: float,
    grid_size: float,
    door_width: float,
) -> list[tuple[float, float, object]]:
    if not region_cells:
        return []

    half_span = max(
        door_width / 2.0 + grid_size * 1.1,
        grid_size * (_BUILDING_GRAPH_VIRTUAL_DOOR_SLOT_COUNT + 0.5),
    )
    candidates = []
    for cell in region_cells:
        rel_x = float(cell.cx) - cx
        rel_y = float(cell.cy) - cy
        along = rel_x * ux + rel_y * uy
        if abs(along) > half_span:
            continue
        perp = abs(rel_x * (-uy) + rel_y * ux)
        candidates.append((along, perp, cell))

    if not candidates:
        return []

    nearest_perp = min(perp for _, perp, _ in candidates)
    row_tolerance = max(grid_size * 0.35, 1e-9)
    row = [
        item for item in candidates
        if item[1] <= nearest_perp + row_tolerance
    ]
    if len(row) < _BUILDING_GRAPH_VIRTUAL_DOOR_SLOT_COUNT:
        row = [
            item for item in candidates
            if item[1] <= nearest_perp + grid_size * 1.1
        ]

    return sorted(row, key=lambda item: (item[0], item[1], item[2].r, item[2].c))

def _building_graph_door_slot_targets(
    candidates_by_region: dict[str, list[tuple[float, float, object]]],
    grid_size: float,
) -> tuple[float, ...] | None:
    slot_count = _BUILDING_GRAPH_VIRTUAL_DOOR_SLOT_COUNT
    alongs = sorted({
        round(along, 6)
        for candidates in candidates_by_region.values()
        for along, _, _ in candidates
    })
    if len(alongs) < slot_count:
        return None

    target_tolerance = grid_size * 0.55
    common_alongs = [
        target for target in alongs
        if all(
            any(abs(along - target) <= target_tolerance for along, _, _ in candidates)
            for candidates in candidates_by_region.values()
        )
    ]
    if len(common_alongs) < slot_count:
        return tuple((index - (slot_count - 1) / 2.0) * grid_size for index in range(slot_count))

    best: tuple[tuple[float, float, float], tuple[float, ...]] | None = None
    for index, first in enumerate(common_alongs):
        for second in common_alongs[index + 1:]:
            separation = second - first
            if separation < grid_size * 0.35 or separation > grid_size * 1.8:
                continue
            center = (first + second) / 2.0
            score = (abs(separation - grid_size), abs(center), abs(first) + abs(second))
            if best is None or score < best[0]:
                best = (score, (first, second))

    if best is not None:
        return best[1]

    return tuple((index - (slot_count - 1) / 2.0) * grid_size for index in range(slot_count))

def _select_cells_for_door_targets(
    candidates: list[tuple[float, float, object]],
    targets: tuple[float, ...],
) -> list[object]:
    selected: list[object] = []
    used: set[int] = set()
    for target in targets:
        choice: tuple[tuple[float, float, int, int], int, object] | None = None
        for index, (along, perp, cell) in enumerate(candidates):
            if index in used:
                continue
            rank = (abs(along - target), perp, cell.r, cell.c)
            if choice is None or rank < choice[0]:
                choice = (rank, index, cell)
        if choice is None:
            continue
        used.add(choice[1])
        selected.append(choice[2])
    return selected

def _override_cells_for_connector(
    sess: _Session,
    node_id: str,
    region_id: str,
    region_cells: list[object],
    x: float,
    y: float,
) -> tuple[list[object], object | None] | None:
    source = sess.topology_nodes.get(node_id) or {}
    binding = source.get("binding") or {}
    overrides = binding.get("connector_cell_overrides")
    if not isinstance(overrides, dict) or region_id not in overrides:
        return None

    cells_by_key = {cell.key: cell for cell in region_cells}
    selected = []
    seen = set()
    for key in overrides.get(region_id, []) or []:
        text = str(key)
        if text in seen:
            continue
        seen.add(text)
        cell = cells_by_key.get(text)
        if cell is not None:
            selected.append(cell)

    if not selected:
        return [], None
    anchor = min(
        selected,
        key=lambda cell: ((cell.cx - x) ** 2 + (cell.cy - y) ** 2, cell.r, cell.c),
    )
    return selected, anchor

def _bound_cells_for_region_boundary_connector(
    sess: _Session,
    node_id: str,
    region_id: str,
    region_cells: list[object],
    x: float,
    y: float,
) -> tuple[list[object], object | None] | None:
    """Use explicit boundary connector cells when a transition node provides them."""
    source = sess.topology_nodes.get(node_id) or {}
    binding = source.get("binding") or {}
    if binding.get("kind") != "region_boundary":
        return None

    cell_keys_by_region = binding.get("cell_keys_by_region") or {}
    if not isinstance(cell_keys_by_region, dict):
        return None

    cells_by_key = {cell.key: cell for cell in region_cells}
    requested_keys: list[str] = []
    for key in cell_keys_by_region.get(region_id, []):
        text = str(key)
        if text not in requested_keys:
            requested_keys.append(text)

    # If the node was rebound through a parent region and the compiled region is
    # now a descendant, keep only boundary keys that still belong to this leaf.
    if not requested_keys:
        for keys in cell_keys_by_region.values():
            for key in keys or []:
                text = str(key)
                if text in cells_by_key and text not in requested_keys:
                    requested_keys.append(text)

    selected = [cells_by_key[key] for key in requested_keys if key in cells_by_key]
    if not selected:
        return None
    anchor = min(
        selected,
        key=lambda cell: ((cell.cx - x) ** 2 + (cell.cy - y) ** 2, cell.r, cell.c),
    )
    return selected, anchor

def _compile_connectors(
    sess: _Session,
    grid_size: float,
    nodes: list[CompiledTopologyNodeOut],
    cells_by_region: dict[str, list[object]],
    issues: list[TopologyCompileIssueOut],
) -> list[CompiledConnectorOut]:
    connectors: list[CompiledConnectorOut] = []

    for node in nodes:
        door = _door_for_node(sess, node.id)
        door_width = float(door.width) if door is not None else None
        door_id = int(door.id) if door is not None else None
        building_graph_door_plan = _building_graph_auto_door_cell_plan(
            sess,
            node.id,
            node.region_ids,
            cells_by_region,
            grid_size,
        )
        for region_id in node.region_ids:
            region_cells = cells_by_region.get(region_id, [])
            override_cells = _override_cells_for_connector(
                sess,
                node.id,
                region_id,
                region_cells,
                node.x,
                node.y,
            )
            bound_cells = _bound_cells_for_region_boundary_connector(
                sess,
                node.id,
                region_id,
                region_cells,
                node.x,
                node.y,
            )
            if override_cells is not None:
                selected, anchor = override_cells
            elif bound_cells is not None:
                selected, anchor = bound_cells
            elif (
                building_graph_door_plan is not None
                and region_id in building_graph_door_plan
            ):
                selected, anchor = building_graph_door_plan[region_id]
            else:
                door_line_cells = _door_line_cells_for_connector(
                    sess,
                    node.id,
                    region_cells,
                    grid_size,
                )
                if door_line_cells is not None:
                    selected, anchor = door_line_cells
                elif door is not None:
                    selected, anchor = [], None
                else:
                    selected, anchor = _nearest_cells_for_connector(
                        region_cells,
                        node.x,
                        node.y,
                        grid_size,
                        door_width,
                    )
            if not selected:
                issues.append(_issue(
                    "error",
                    "CONNECTOR_NO_CELLS",
                    f"节点 {node.label} 在区域 {region_id} 找不到连接器格子",
                    node_id=node.id,
                    region_id=region_id,
                ))
                continue
            cell_keys = [cell.key for cell in selected]
            connectors.append(CompiledConnectorOut(
                id=_connector_id(node.id, region_id),
                node_id=node.id,
                node_type=node.type,
                region_id=region_id,
                role=_connector_role(node.type),
                cell_keys=cell_keys,
                anchor_cell_key=anchor.key if anchor is not None else None,
                cell_count=len(cell_keys),
                capacity_per_step=len(cell_keys),
                door_id=door_id,
                door_width=door_width,
            ))

    connectors_by_node: dict[str, list[CompiledConnectorOut]] = {}
    for connector in connectors:
        if connector.node_type != "shared":
            continue
        connectors_by_node.setdefault(connector.node_id, []).append(connector)

    for node_id, node_connectors in connectors_by_node.items():
        if len(node_connectors) < 2:
            continue
        counts = {connector.cell_count for connector in node_connectors}
        if len(counts) <= 1:
            continue
        label = (sess.topology_nodes.get(node_id) or {}).get("label") or node_id
        detail = "，".join(
            f"{connector.region_id}={connector.cell_count}"
            for connector in sorted(node_connectors, key=lambda item: item.region_id)
        )
        issues.append(_issue(
            "error",
            "CONNECTOR_SLOT_COUNT_MISMATCH",
            f"过渡节点 {label} 两侧连接格点数量不一致：{detail}",
            node_id=node_id,
        ))

    return connectors

def _compile_connector_links(
    edges: list[CompiledTopologyEdgeOut],
    connectors: list[CompiledConnectorOut],
    issues: list[TopologyCompileIssueOut],
) -> list[CompiledConnectorLinkOut]:
    lookup = _connector_lookup(connectors)
    links: list[CompiledConnectorLinkOut] = []

    for edge in edges:
        if not edge.segments:
            continue
        first_region_id = edge.segments[0].region_id
        last_region_id = edge.segments[-1].region_id
        from_connector = _choose_edge_connector(
            lookup,
            edge.from_node_id,
            first_region_id,
            edge.region_ids,
        )
        to_connector = _choose_edge_connector(
            lookup,
            edge.to_node_id,
            last_region_id,
            list(reversed(edge.region_ids)),
        )
        if from_connector is None or to_connector is None:
            issues.append(_issue(
                "error",
                "EDGE_CONNECTOR_MISSING",
                f"连线 {edge.id} 无法绑定到起点或终点连接器",
                edge_id=edge.id,
            ))
            continue
        links.append(CompiledConnectorLinkOut(
            edge_id=edge.id,
            from_node_id=edge.from_node_id,
            to_node_id=edge.to_node_id,
            from_connector_id=from_connector.id,
            to_connector_id=to_connector.id,
            from_region_id=from_connector.region_id,
            to_region_id=to_connector.region_id,
            segment_count=len(edge.segments),
        ))

    return links


_connector_id = connector_id
_connector_role = connector_role
_connector_lookup = connector_lookup
_choose_edge_connector = choose_edge_connector


_connector_id = connector_id
_connector_role = connector_role
_connector_lookup = connector_lookup
_choose_edge_connector = choose_edge_connector
