"""Compile topology annotations into evacuation runtime payloads."""

from __future__ import annotations

from api.schemas import (
    CompiledConnectorOut,
    CompiledRegionCellOut,
    CompiledRegionOut,
    CompiledRegionRuntimeOut,
    CompiledObstacleOverlayOut,
    CompiledTopologyEdgeOut,
    CompiledTopologyEdgeSegmentOut,
    CompiledTopologyNodeOut,
    TopologyCompileIssueOut,
    TopologyCompileResponse,
)

from .errors import HTTPException

from .binding import _node_region_cells
from .connectors import _compile_connectors, _compile_connector_links
from .pathing import _rebuild_topology_edge
from .projection import _compiled_node_type, _grid_for_session, _leaf_regions_for_grid
from .validation import _add_reachability_issues, _issue


# Match the display-layer geometry clustering tolerance without coupling the compiler to API code.
_OBSTACLE_Z_MATCH_TOLERANCE = 0.1


def _compile_regions(
    sess: _Session,
    grid_size: float,
    issues: list[TopologyCompileIssueOut],
) -> tuple[list[CompiledRegionOut], dict[str, str]]:
    leaves = _leaf_regions_for_grid(sess, grid_size, issues)
    regions: list[CompiledRegionOut] = []
    cell_region: dict[str, str] = {}

    for leaf in sorted(leaves.values(), key=lambda item: (item["room_id"], item["id"])):
        keys = sorted(leaf["cell_keys"])
        for key in keys:
            cell_region[key] = leaf["id"]
        regions.append(CompiledRegionOut(
            id=leaf["id"],
            label=leaf["label"],
            room_id=int(leaf["room_id"]),
            grid_size=grid_size,
            source=leaf["source"],
            cell_count=len(keys),
            division_id=leaf.get("division_id"),
            sub_region_id=leaf.get("sub_region_id"),
        ))

    return regions, cell_region

def _compile_nodes(
    sess: _Session,
    grid_size: float,
    cell_region: dict[str, str],
    issues: list[TopologyCompileIssueOut],
) -> list[CompiledTopologyNodeOut]:
    grid = _grid_for_session(sess, grid_size)
    out: list[CompiledTopologyNodeOut] = []

    for node_id in sorted(sess.topology_nodes):
        node = sess.topology_nodes[node_id]
        source_type = str(node.get("type") or "other")
        binding = node.get("binding") or {}
        if source_type == "other":
            try:
                binding_grid_size = float(binding.get("grid_size"))
            except (TypeError, ValueError):
                binding_grid_size = None
            if binding_grid_size is not None and binding_grid_size != float(grid_size):
                issues.append(_issue(
                    "warning",
                    "NODE_GRID_SIZE_MISMATCH",
                    f"节点 {node.get('label', node_id)} 绑定在 {binding_grid_size}m 网格，当前编译使用 {grid_size}m",
                    node_id=node_id,
                ))

        cells = _node_region_cells(sess, grid, node, cell_region)
        region_ids = []
        for cell in cells:
            region_id = cell_region.get(cell.key)
            if region_id and region_id not in region_ids:
                region_ids.append(region_id)

        if not region_ids:
            issues.append(_issue(
                "error",
                "NODE_NO_REGION",
                f"节点 {node.get('label', node_id)} 无法归属到当前区域集合",
                node_id=node_id,
            ))

        primary_cell = cells[0] if cells else None
        out.append(CompiledTopologyNodeOut(
            id=node_id,
            type=_compiled_node_type(node),
            source_type=source_type,
            label=str(node.get("label") or node_id),
            x=float(node["x"]),
            y=float(node["y"]),
            region_ids=region_ids,
            cell_key=primary_cell.key if primary_cell is not None else None,
        ))

    return out

def _compile_region_runtimes(
    sess: _Session,
    grid_size: float,
    regions: list[CompiledRegionOut],
    cell_region: dict[str, str],
    issues: list[TopologyCompileIssueOut],
) -> tuple[list[CompiledRegionRuntimeOut], dict[str, list[object]]]:
    grid = _grid_for_session(sess, grid_size)
    cells_by_region: dict[str, list[object]] = {region.id: [] for region in regions}

    for cell in grid.cells:
        region_id = cell_region.get(cell.key)
        if region_id is None:
            continue
        cells_by_region.setdefault(region_id, []).append(cell)

    runtimes: list[CompiledRegionRuntimeOut] = []
    region_by_id = {region.id: region for region in regions}
    for region_id in sorted(cells_by_region):
        cells = sorted(cells_by_region[region_id], key=lambda cell: (cell.r, cell.c, cell.key))
        region = region_by_id.get(region_id)
        if not cells:
            issues.append(_issue(
                "error",
                "REGION_RUNTIME_EMPTY",
                f"区域 {region_id} 没有可用于运行时矩阵的格子",
                region_id=region_id,
            ))
            continue

        origin_c = min(cell.c for cell in cells)
        origin_r = min(cell.r for cell in cells)
        max_c = max(cell.c for cell in cells)
        max_r = max(cell.r for cell in cells)
        cols = max_c - origin_c + 1
        rows = max_r - origin_r + 1
        walkable_matrix = [[1 for _ in range(cols)] for _ in range(rows)]
        cell_key_matrix: list[list[str | None]] = [
            [None for _ in range(cols)] for _ in range(rows)
        ]
        runtime_cells = [
            CompiledRegionCellOut(
                key=cell.key,
                c=cell.c,
                r=cell.r,
                local_c=cell.c - origin_c,
                local_r=cell.r - origin_r,
                cx=float(cell.cx),
                cy=float(cell.cy),
                z=float(getattr(cell, "z", 0.0)),
            )
            for cell in cells
        ]
        for cell in cells:
            local_c = cell.c - origin_c
            local_r = cell.r - origin_r
            walkable_matrix[local_r][local_c] = 0
            cell_key_matrix[local_r][local_c] = cell.key
        runtimes.append(CompiledRegionRuntimeOut(
            region_id=region_id,
            room_id=region.room_id if region is not None else cells[0].room_id,
            grid_size=grid_size,
            origin_c=origin_c,
            origin_r=origin_r,
            cols=cols,
            rows=rows,
            walkable_matrix=walkable_matrix,
            cell_key_matrix=cell_key_matrix,
            cell_count=len(cells),
            cell_keys=[cell.key for cell in cells],
            cells=runtime_cells,
        ))

    return runtimes, cells_by_region

def _overlay_parent_candidates(
    obstacle_cells: list[object],
    cells_by_region: dict[str, list[object]],
    active_region_ids: set[str],
) -> tuple[str | None, dict[str, list[str]]]:
    by_cr: dict[tuple[int, int], list[tuple[str, object]]] = {}
    for region_id in active_region_ids:
        for cell in cells_by_region.get(region_id, []):
            by_cr.setdefault((cell.c, cell.r), []).append((region_id, cell))

    parent_keys: dict[str, list[str]] = {}
    seen_by_parent: dict[str, set[str]] = {}
    for cell in obstacle_cells:
        for parent_region_id, parent_cell in by_cr.get((cell.c, cell.r), []):
            if abs(
                float(getattr(parent_cell, "z", 0.0))
                - float(getattr(cell, "z", 0.0))
            ) > _OBSTACLE_Z_MATCH_TOLERANCE:
                continue
            seen = seen_by_parent.setdefault(parent_region_id, set())
            if parent_cell.key in seen:
                continue
            seen.add(parent_cell.key)
            parent_keys.setdefault(parent_region_id, []).append(parent_cell.key)

    if not parent_keys:
        return None, {}
    parent_region_id = sorted(
        parent_keys,
        key=lambda item: (-len(parent_keys[item]), item),
    )[0]
    return parent_region_id, parent_keys

def _runtime_without_cells(
    runtime: CompiledRegionRuntimeOut,
    removed_keys: set[str],
) -> CompiledRegionRuntimeOut:
    if not removed_keys:
        return runtime

    walkable_matrix = [list(row) for row in runtime.walkable_matrix]
    cell_key_matrix = [list(row) for row in runtime.cell_key_matrix]
    remaining_cells: list[CompiledRegionCellOut] = []
    for cell in runtime.cells:
        if cell.key in removed_keys:
            if 0 <= cell.local_r < len(walkable_matrix) and 0 <= cell.local_c < len(walkable_matrix[cell.local_r]):
                walkable_matrix[cell.local_r][cell.local_c] = 1
            if 0 <= cell.local_r < len(cell_key_matrix) and 0 <= cell.local_c < len(cell_key_matrix[cell.local_r]):
                cell_key_matrix[cell.local_r][cell.local_c] = None
            continue
        remaining_cells.append(cell)

    remaining_keys = [cell.key for cell in remaining_cells]
    return runtime.model_copy(update={
        "walkable_matrix": walkable_matrix,
        "cell_key_matrix": cell_key_matrix,
        "cell_count": len(remaining_cells),
        "cell_keys": remaining_keys,
        "cells": remaining_cells,
    })

def _region_with_cell_count(
    region: CompiledRegionOut,
    cell_count: int,
) -> CompiledRegionOut:
    return region.model_copy(update={"cell_count": cell_count})

def _filter_node_regions(
    nodes: list[CompiledTopologyNodeOut],
    active_region_ids: set[str],
) -> list[CompiledTopologyNodeOut]:
    out: list[CompiledTopologyNodeOut] = []
    for node in nodes:
        region_ids = [
            region_id
            for region_id in node.region_ids
            if region_id in active_region_ids
        ]
        cell_key = node.cell_key
        out.append(node.model_copy(update={
            "region_ids": region_ids,
            "cell_key": cell_key if region_ids else None,
        }))
    return out

def _apply_obstacle_overlays(
    regions: list[CompiledRegionOut],
    region_runtimes: list[CompiledRegionRuntimeOut],
    cells_by_region: dict[str, list[object]],
    nodes: list[CompiledTopologyNodeOut],
    edges: list[CompiledTopologyEdgeOut],
    connectors: list[CompiledConnectorOut],
    issues: list[TopologyCompileIssueOut],
) -> tuple[
    list[CompiledRegionOut],
    list[CompiledRegionRuntimeOut],
    dict[str, list[object]],
    list[CompiledTopologyNodeOut],
    list[CompiledObstacleOverlayOut],
]:
    active_region_ids = {connector.region_id for connector in connectors}
    for edge in edges:
        for segment in edge.segments:
            active_region_ids.add(segment.region_id)

    region_by_id = {region.id: region for region in regions}
    runtime_by_region = {runtime.region_id: runtime for runtime in region_runtimes}
    active_region_ids &= set(region_by_id)
    active_room_ids = {
        region_by_id[region_id].room_id
        for region_id in active_region_ids
        if region_id in region_by_id
    }
    active_region_ids.update(
        region.id
        for region in regions
        if region.room_id in active_room_ids
        and region.source in {"sub_region", "room_remainder"}
    )

    protected_cell_keys: set[str] = set()
    for connector in connectors:
        protected_cell_keys.update(connector.cell_keys)
    for edge in edges:
        for segment in edge.segments:
            protected_cell_keys.update(segment.cell_keys)

    remove_from_parent: dict[str, set[str]] = {
        region_id: set() for region_id in active_region_ids
    }
    overlays: list[CompiledObstacleOverlayOut] = []
    for region_id in sorted(set(region_by_id) - active_region_ids):
        region = region_by_id[region_id]
        obstacle_cells = list(cells_by_region.get(region_id, []))
        if not obstacle_cells:
            continue
        obstacle_origin_c = min(cell.c for cell in obstacle_cells)
        obstacle_origin_r = min(cell.r for cell in obstacle_cells)
        parent_region_id, parent_keys = _overlay_parent_candidates(
            obstacle_cells,
            cells_by_region,
            active_region_ids,
        )
        mapped_parent_keys = sorted(parent_keys.get(parent_region_id, [])) if parent_region_id else []
        protected = [key for key in mapped_parent_keys if key in protected_cell_keys]
        removable_parent_keys = [
            key for key in mapped_parent_keys
            if key not in protected_cell_keys
        ]
        if protected:
            issues.append(_issue(
                "warning",
                "OBSTACLE_TOPOLOGY_CELL_CONFLICT",
                (
                    f"障碍区域 {region_id} 与活动区域 {parent_region_id} 的拓扑路径或连接格"
                    f"重叠 {len(protected)} 格，已保留这些拓扑格为可通行"
                ),
                region_id=region_id,
            ))
        if parent_region_id is not None:
            remove_from_parent.setdefault(parent_region_id, set()).update(removable_parent_keys)
        overlays.append(CompiledObstacleOverlayOut(
            region_id=region_id,
            room_id=region.room_id,
            label=region.label,
            parent_region_id=parent_region_id,
            reason="inactive_obstacle",
            cell_count=len(obstacle_cells),
            mapped_cell_count=len(removable_parent_keys),
            protected_cell_count=len(protected),
            cell_keys=sorted(cell.key for cell in obstacle_cells),
            mapped_parent_cell_keys=removable_parent_keys,
            cells=[
                CompiledRegionCellOut(
                    key=cell.key,
                    c=cell.c,
                    r=cell.r,
                    local_c=cell.c - obstacle_origin_c,
                    local_r=cell.r - obstacle_origin_r,
                    cx=float(cell.cx),
                    cy=float(cell.cy),
                    z=float(getattr(cell, "z", 0.0)),
                )
                for cell in sorted(
                    obstacle_cells,
                    key=lambda item: (item.r, item.c, item.key),
                )
            ],
        ))

    filtered_regions: list[CompiledRegionOut] = []
    filtered_runtimes: list[CompiledRegionRuntimeOut] = []
    filtered_cells_by_region: dict[str, list[object]] = {}
    for region_id in sorted(active_region_ids):
        runtime = runtime_by_region.get(region_id)
        region = region_by_id.get(region_id)
        if runtime is None or region is None:
            continue
        removed = remove_from_parent.get(region_id, set())
        filtered_runtime = _runtime_without_cells(runtime, removed)
        if filtered_runtime.cell_count <= 0:
            continue
        filtered_runtimes.append(filtered_runtime)
        filtered_regions.append(_region_with_cell_count(region, filtered_runtime.cell_count))
        filtered_cells_by_region[region_id] = [
            cell
            for cell in cells_by_region.get(region_id, [])
            if cell.key not in removed
        ]

    filtered_nodes = _filter_node_regions(nodes, {region.id for region in filtered_regions})
    return (
        filtered_regions,
        filtered_runtimes,
        filtered_cells_by_region,
        filtered_nodes,
        overlays,
    )

def _edge_region_segments(
    edge_id: str,
    cell_keys: list[str],
    cell_region: dict[str, str],
) -> tuple[list[str], list[CompiledTopologyEdgeSegmentOut]]:
    region_ids: list[str] = []
    segments: list[CompiledTopologyEdgeSegmentOut] = []
    current_region_id: str | None = None
    current_keys: list[str] = []

    def flush() -> None:
        nonlocal current_region_id, current_keys
        if current_region_id is None or not current_keys:
            return
        index = len(segments) + 1
        segments.append(CompiledTopologyEdgeSegmentOut(
            id=f"{edge_id}:seg-{index}",
            region_id=current_region_id,
            cell_count=len(current_keys),
            cell_keys=current_keys,
        ))
        current_region_id = None
        current_keys = []

    for key in cell_keys:
        region_id = cell_region.get(key)
        if region_id is None:
            flush()
            continue
        if region_id not in region_ids:
            region_ids.append(region_id)
        if region_id != current_region_id:
            flush()
            current_region_id = region_id
            current_keys = [key]
        else:
            current_keys.append(key)

    flush()
    return region_ids, segments

def _compile_edges(
    sess: _Session,
    grid_size: float,
    cell_region: dict[str, str],
    compiled_nodes: list[CompiledTopologyNodeOut],
    issues: list[TopologyCompileIssueOut],
) -> tuple[list[CompiledTopologyEdgeOut], dict[str, set[str]]]:
    grid_keys = _grid_for_session(sess, grid_size).cell_keys()
    edges: list[CompiledTopologyEdgeOut] = []
    compiled_nodes_by_id = {node.id: node for node in compiled_nodes}
    compiled_node_ids = set(compiled_nodes_by_id)
    adjacency: dict[str, set[str]] = {node_id: set() for node_id in compiled_node_ids}

    for edge_id in sorted(sess.topology_edges):
        edge = sess.topology_edges[edge_id]
        from_node_id = str(edge.get("from_node_id"))
        to_node_id = str(edge.get("to_node_id"))
        if from_node_id not in compiled_node_ids or to_node_id not in compiled_node_ids:
            issues.append(_issue(
                "error",
                "EDGE_MISSING_NODE",
                f"连线 {edge_id} 的端点节点不存在",
                edge_id=edge_id,
            ))
            continue

        try:
            projected_edge = _rebuild_topology_edge(sess, edge, grid_size)
        except HTTPException as exc:
            issues.append(_issue(
                "error",
                "EDGE_REPROJECT_FAILED",
                f"连线 {edge_id} 无法投影到 {grid_size}m 网格：{exc.detail}",
                edge_id=edge_id,
            ))
            continue

        cell_keys = [str(key) for key in projected_edge.get("cell_keys", [])]
        if projected_edge.get("routing") == "direct":
            region_ids: list[str] = []
            for node in (
                compiled_nodes_by_id.get(from_node_id),
                compiled_nodes_by_id.get(to_node_id),
            ):
                for region_id in (node.region_ids if node else []):
                    if region_id not in region_ids:
                        region_ids.append(region_id)
            if not region_ids:
                issues.append(_issue(
                    "error",
                    "EDGE_NO_REGION",
                    f"直连 {edge_id} 的端点未归属任何有效区域",
                    edge_id=edge_id,
                ))
                continue
            segments = [
                CompiledTopologyEdgeSegmentOut(
                    id=f"{edge_id}:seg-{index}",
                    region_id=region_id,
                    cell_count=0,
                    cell_keys=[],
                )
                for index, region_id in enumerate(region_ids, start=1)
            ]
            edges.append(CompiledTopologyEdgeOut(
                id=edge_id,
                from_node_id=from_node_id,
                to_node_id=to_node_id,
                grid_size=grid_size,
                distance=float(projected_edge.get("distance", grid_size)),
                region_ids=region_ids,
                cell_keys_count=0,
                segments=segments,
            ))
            adjacency[from_node_id].add(to_node_id)
            adjacency[to_node_id].add(from_node_id)
            continue

        if not cell_keys:
            issues.append(_issue(
                "error",
                "EDGE_EMPTY_PATH",
                f"连线 {edge_id} 没有格子路径",
                edge_id=edge_id,
            ))
            continue

        missing_keys = [key for key in cell_keys if key not in grid_keys]
        if missing_keys:
            issues.append(_issue(
                "error",
                "EDGE_STALE_CELLS",
                f"连线 {edge_id} 有 {len(missing_keys)} 个格子不属于当前网格",
                edge_id=edge_id,
            ))
            continue

        unmapped_keys = [key for key in cell_keys if key not in cell_region]
        if unmapped_keys:
            issues.append(_issue(
                "error",
                "EDGE_UNMAPPED_REGION",
                f"连线 {edge_id} 有 {len(unmapped_keys)} 个格子无法归属区域",
                edge_id=edge_id,
            ))
            continue

        region_ids, segments = _edge_region_segments(edge_id, cell_keys, cell_region)
        if not region_ids:
            issues.append(_issue(
                "error",
                "EDGE_NO_REGION",
                f"连线 {edge_id} 未穿过任何有效区域",
                edge_id=edge_id,
            ))
            continue

        edges.append(CompiledTopologyEdgeOut(
            id=edge_id,
            from_node_id=from_node_id,
            to_node_id=to_node_id,
            grid_size=grid_size,
            distance=float(projected_edge.get("distance", 0.0)),
            region_ids=region_ids,
            cell_keys_count=len(cell_keys),
            segments=segments,
        ))
        adjacency[from_node_id].add(to_node_id)
        adjacency[to_node_id].add(from_node_id)

    return edges, adjacency

def _compile_topology(sess: _Session, grid_size: float) -> TopologyCompileResponse:
    issues: list[TopologyCompileIssueOut] = []
    regions, cell_region = _compile_regions(sess, grid_size, issues)
    region_runtimes, cells_by_region = _compile_region_runtimes(
        sess,
        grid_size,
        regions,
        cell_region,
        issues,
    )
    nodes = _compile_nodes(sess, grid_size, cell_region, issues)
    edges, adjacency_sets = _compile_edges(
        sess,
        grid_size,
        cell_region,
        nodes,
        issues,
    )
    connectors = _compile_connectors(
        sess,
        grid_size,
        nodes,
        cells_by_region,
        issues,
    )
    connector_links = _compile_connector_links(edges, connectors, issues)
    regions, region_runtimes, cells_by_region, nodes, obstacle_overlays = (
        _apply_obstacle_overlays(
            regions,
            region_runtimes,
            cells_by_region,
            nodes,
            edges,
            connectors,
            issues,
        )
    )
    exit_node_ids = _add_reachability_issues(nodes, adjacency_sets, issues)
    adjacency = {
        node_id: sorted(neighbors)
        for node_id, neighbors in sorted(adjacency_sets.items())
    }
    error_count = sum(1 for issue in issues if issue.severity == "error")
    warning_count = sum(1 for issue in issues if issue.severity == "warning")

    return TopologyCompileResponse(
        ok=error_count == 0,
        grid_size=grid_size,
        region_granularity="split_region_or_room",
        stats={
            "regions": len(regions),
            "region_runtimes": len(region_runtimes),
            "nodes": len(nodes),
            "edges": len(edges),
            "connectors": len(connectors),
            "connector_links": len(connector_links),
            "obstacle_overlays": len(obstacle_overlays),
            "obstacle_cells": sum(item.cell_count for item in obstacle_overlays),
            "obstacle_mapped_cells": sum(item.mapped_cell_count for item in obstacle_overlays),
            "exits": len(exit_node_ids),
            "errors": error_count,
            "warnings": warning_count,
        },
        exit_node_ids=exit_node_ids,
        regions=regions,
        nodes=nodes,
        edges=edges,
        region_runtimes=region_runtimes,
        obstacle_overlays=obstacle_overlays,
        connectors=connectors,
        connector_links=connector_links,
        adjacency=adjacency,
        issues=issues,
    )
