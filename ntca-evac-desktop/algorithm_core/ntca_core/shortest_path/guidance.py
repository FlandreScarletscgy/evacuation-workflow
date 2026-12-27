"""将拓扑边定向，并转换为格点级动作。"""

from __future__ import annotations

from dataclasses import replace
import math
from typing import Any

from ntca_core.data_structure import (
    CellAction,
    ConnectGrid,
    DirectedTopologyLink,
    SharedNodeSchedule,
    _DirectedRoute,
)

from .shortest_path import _items_by_id


def _directed_edge_order(
    edge: dict[str, Any],
    node_distances: dict[str, float],
) -> tuple[str, str, bool] | None:
    """根据两端节点到出口的距离确定边方向。"""
    a = str(edge["from_node_id"])
    b = str(edge["to_node_id"])
    da = node_distances.get(a, float("inf"))
    db = node_distances.get(b, float("inf"))
    if math.isinf(da) and math.isinf(db):
        return None
    if da > db:
        return a, b, False
    if db > da:
        return b, a, True
    # 对称布局使用稳定规则打破并列。
    if a > b:
        return a, b, False
    return b, a, True

def _ordered_segments(edge: dict[str, Any], reversed_order: bool) -> list[dict[str, Any]]:
    """按疏散方向返回边上的区域片段和片段内格点序列。"""
    segments = [
        {
            "region_id": str(seg["region_id"]),
            "cell_keys": [str(key) for key in seg.get("cell_keys", [])],
        }
        for seg in edge.get("segments", [])
        if seg.get("cell_keys")
    ]
    if reversed_order:
        segments = list(reversed(segments))
        for segment in segments:
            segment["cell_keys"] = list(reversed(segment["cell_keys"]))
    return segments

def _connect_grid_capacity_for_node(
    connect_grids: dict[str, ConnectGrid],
    node_id: str,
    block_id: str,
) -> int:
    """读取某个节点在某个 Block 中的连通格每步容量。"""
    for connect_grid in connect_grids.values():
        if connect_grid.node_id == node_id and connect_grid.block_id == block_id:
            return connect_grid.capacity_per_step
    return 1

def _connect_grid_for_node(
    connect_grids: dict[str, ConnectGrid],
    node_id: str,
    block_id: str,
) -> ConnectGrid | None:
    """查找绑定到指定节点和 Block 的连通格集合。"""
    for connect_grid in connect_grids.values():
        if connect_grid.node_id == node_id and connect_grid.block_id == block_id:
            return connect_grid
    return None

def _connect_grid_cell_keys_for_node(
    connect_grids: dict[str, ConnectGrid],
    node_id: str,
    block_id: str,
    fallback: tuple[str, ...],
) -> tuple[str, ...]:
    connect_grid = _connect_grid_for_node(connect_grids, node_id, block_id)
    if connect_grid is None or not connect_grid.cell_keys:
        return fallback
    return connect_grid.cell_keys

def _choose_action(
    current: CellAction | None,
    candidate: CellAction,
) -> CellAction:
    """同一格点出现多个动作时，选择出口或更靠近出口的动作。"""
    if current is None:
        return candidate
    if candidate.kind == "exit" and current.kind != "exit":
        return candidate
    if candidate.downstream_distance < current.downstream_distance:
        return candidate
    if candidate.downstream_distance == current.downstream_distance and candidate.id < current.id:
        return candidate
    return current


def _complete_stair_end_connections(
    compiled: dict[str, Any],
    connect_grids: dict[str, ConnectGrid],
    actions: dict[str, CellAction],
) -> dict[str, CellAction]:
    """Expand a stair centerline transfer across its existing end connector."""

    model = compiled.get("ntca_model") or {}
    stair_block_ids = {
        str(item["block_id"])
        for item in model.get("stairs", [])
        if isinstance(item, dict) and item.get("block_id") is not None
    }
    if not stair_block_ids:
        return actions

    transfer_by_id = {
        action.id: action
        for action in actions.values()
        if action.kind == "transfer" and action.block_id in stair_block_ids
    }
    completed = dict(actions)
    expanded_connectors: dict[str, tuple[str, ...]] = {}
    for action_id in sorted(transfer_by_id):
        action = transfer_by_id[action_id]
        target_keys = action.target_cell_keys or (action.target_cell_key,)
        matches = [
            connector
            for connector in connect_grids.values()
            if connector.block_id == action.block_id
            and connector.role == "transfer"
            and any(key in connector.cell_keys for key in target_keys)
        ]
        if len(matches) != 1:
            continue
        connector_keys = tuple(matches[0].cell_keys)
        if not connector_keys or set(connector_keys) <= set(target_keys):
            continue

        # The old route centerline contributes one action at the interface.
        # Replace every cell mapping for that action ID so BufferGrid sees the
        # same complete source tuple regardless of dictionary iteration order.
        completed = {
            key: current
            for key, current in completed.items()
            if current.id != action_id
        }
        template = replace(
            action,
            target_cell_key=connector_keys[0],
            target_cell_keys=connector_keys,
        )
        for key in connector_keys:
            candidate = replace(template, target_cell_key=key)
            completed[key] = _choose_action(completed.get(key), candidate)
        expanded_connectors[action_id] = connector_keys

    # A connector cell can already carry a closer route. Keep that choice and
    # make each expanded action advertise only the cells it actually won.
    for action_id, connector_keys in expanded_connectors.items():
        selected_keys = tuple(
            key
            for key in connector_keys
            if completed.get(key) is not None
            and completed[key].id == action_id
        )
        for key in selected_keys:
            completed[key] = replace(
                completed[key],
                target_cell_key=key,
                target_cell_keys=selected_keys,
            )
    return completed

def _first_entry_after(
    segments: tuple[tuple[str, tuple[str, ...]], ...],
    avoid_cell_key: str,
) -> tuple[str, str] | None:
    """在下游片段中找第一个不是当前动作格的入口格。"""
    for region_id, cell_keys in segments:
        for key in cell_keys:
            if key != avoid_cell_key:
                return region_id, key
    return None

def _entry_keys_after(
    segments: tuple[tuple[str, tuple[str, ...]], ...],
    avoid_cell_key: str,
) -> tuple[str, ...]:
    """收集下游入口候选，保持顺序并去重。"""
    keys: list[str] = []
    for _region_id, cell_keys in segments:
        for key in cell_keys:
            if key != avoid_cell_key and key not in keys:
                keys.append(key)
    return tuple(keys)

def _append_unique(items: list[str], value: str) -> None:
    if value not in items:
        items.append(value)

def _build_shared_node_schedules(
    nodes: dict[str, dict[str, Any]],
    routes: list[_DirectedRoute],
    actions: dict[str, CellAction],
    node_distances: dict[str, float],
) -> list[SharedNodeSchedule]:
    """按到出口距离生成共享节点调度顺序。"""
    shared_node_ids = sorted(
        node_id for node_id, node in nodes.items()
        if str(node.get("type")) == "shared"
    )
    schedules: list[SharedNodeSchedule] = []
    for node_id in shared_node_ids:
        upstream_edge_ids: list[str] = []
        downstream_edge_ids: list[str] = []
        upstream_region_ids: list[str] = []
        downstream_region_ids: list[str] = []
        transfer_action_ids: list[str] = []

        for route in routes:
            if route.downstream_node_id == node_id:
                _append_unique(upstream_edge_ids, route.edge_id)
                if route.segments:
                    _append_unique(upstream_region_ids, route.segments[-1][0])
            if route.upstream_node_id == node_id:
                _append_unique(downstream_edge_ids, route.edge_id)
                if route.segments:
                    _append_unique(downstream_region_ids, route.segments[0][0])

        for action in actions.values():
            if action.kind == "transfer" and action.downstream_node_id == node_id:
                _append_unique(transfer_action_ids, action.id)

        schedules.append(SharedNodeSchedule(
            node_id=node_id,
            distance_to_exit=node_distances.get(node_id, float("inf")),
            upstream_edge_ids=tuple(upstream_edge_ids),
            downstream_edge_ids=tuple(downstream_edge_ids),
            upstream_region_ids=tuple(upstream_region_ids),
            downstream_region_ids=tuple(downstream_region_ids),
            transfer_action_ids=tuple(transfer_action_ids),
        ))

    return sorted(
        schedules,
        key=lambda item: (item.distance_to_exit, item.node_id),
    )

def _build_directed_actions(
    compiled: dict[str, Any],
    connect_grids: dict[str, ConnectGrid],
    node_distances: dict[str, float],
) -> tuple[
    list[DirectedTopologyLink],
    dict[str, CellAction],
    list[SharedNodeSchedule],
    ]:
    nodes = _items_by_id(compiled.get("nodes", []))
    actions: dict[str, CellAction] = {}
    routes: list[_DirectedRoute] = []

    # 节点到出口距离决定边方向：远端流向近端。
    for edge in compiled.get("edges", []):
        ordered = _directed_edge_order(edge, node_distances)
        if ordered is None:
            continue
        upstream_node_id, downstream_node_id, reversed_order = ordered
        ordered_segments = _ordered_segments(edge, reversed_order)
        if not ordered_segments:
            continue

        edge_id = str(edge["id"])
        routes.append(_DirectedRoute(
            edge_id=edge_id,
            upstream_node_id=upstream_node_id,
            downstream_node_id=downstream_node_id,
            upstream_distance=node_distances.get(upstream_node_id, float("inf")),
            downstream_distance=node_distances.get(downstream_node_id, float("inf")),
            segments=tuple(
                (segment["region_id"], tuple(segment["cell_keys"]))
                for segment in ordered_segments
            ),
        ))

    # 每个节点可能有多条下游路线，调度动作取最靠近出口的一条作为默认下游。
    outgoing_by_node: dict[str, list[_DirectedRoute]] = {}
    for route in routes:
        outgoing_by_node.setdefault(route.upstream_node_id, []).append(route)
    for route_list in outgoing_by_node.values():
        route_list.sort(key=lambda r: (r.downstream_distance, r.edge_id))

    def next_downstream_route(node_id: str) -> _DirectedRoute | None:
        candidates = outgoing_by_node.get(node_id, [])
        return candidates[0] if candidates else None

    directed_links = [
        DirectedTopologyLink(
            edge_id=route.edge_id,
            upstream_node_id=route.upstream_node_id,
            downstream_node_id=route.downstream_node_id,
            upstream_distance=route.upstream_distance,
            downstream_distance=route.downstream_distance,
            segment_count=len(route.segments),
        )
        for route in routes
    ]

    for route in routes:
        for index, segment in enumerate(route.segments):
            region_id, cell_keys = segment
            if not cell_keys:
                continue
            target_key = cell_keys[-1]
            next_segment = route.segments[index + 1] if index + 1 < len(route.segments) else None
            downstream_node = nodes.get(route.downstream_node_id, {})
            kind = "internal"
            entry_key = None
            entry_keys: tuple[str, ...] = ()
            capacity = 1
            action_distance = route.downstream_distance
            target_keys = (target_key,)

            if next_segment is not None and next_segment[1]:
                entry = _first_entry_after((next_segment,), target_key)
                if entry is not None:
                    kind = "transfer"
                    next_region_id, entry_key = entry
                    target_keys = (target_key,)
                    entry_keys = _entry_keys_after((next_segment,), target_key)
                    capacity = _connect_grid_capacity_for_node(
                        connect_grids,
                        route.downstream_node_id,
                        next_region_id,
                    )
            elif str(downstream_node.get("type")) == "exit":
                kind = "exit"
                target_keys = _connect_grid_cell_keys_for_node(
                    connect_grids,
                    route.downstream_node_id,
                    region_id,
                    (target_key,),
                )
                capacity = _connect_grid_capacity_for_node(
                    connect_grids,
                    route.downstream_node_id,
                    region_id,
                )
                action_distance = 0.0
            elif str(downstream_node.get("type")) == "shared":
                downstream_route = next_downstream_route(route.downstream_node_id)
                if downstream_route is not None and downstream_route.segments:
                    entry = _first_entry_after(downstream_route.segments, target_key)
                    if entry is not None:
                        next_region_id, entry_key = entry
                        if next_region_id != region_id:
                            kind = "transfer"
                            target_keys = _connect_grid_cell_keys_for_node(
                                connect_grids,
                                route.downstream_node_id,
                                region_id,
                                (target_key,),
                            )
                            entry_keys = _connect_grid_cell_keys_for_node(
                                connect_grids,
                                route.downstream_node_id,
                                next_region_id,
                                _entry_keys_after(downstream_route.segments, target_key),
                            )
                            capacity = _connect_grid_capacity_for_node(
                                connect_grids,
                                route.downstream_node_id,
                                next_region_id,
                            )
                            action_distance = downstream_route.downstream_distance

            if kind in {"exit", "transfer"}:
                # 动作格点是 StaticField 的目标，也是出口或跨区缓存入口。
                if kind == "transfer" and not entry_keys:
                    entry_keys = (entry_key,) if entry_key is not None else ()
                for action_target_key in target_keys:
                    action = CellAction(
                        id=f"{route.edge_id}:seg-{index + 1}",
                        kind=kind,
                        edge_id=route.edge_id,
                        block_id=region_id,
                        target_cell_key=action_target_key,
                        downstream_node_id=route.downstream_node_id,
                        downstream_distance=action_distance,
                        entry_cell_key=entry_keys[0] if entry_keys else entry_key,
                        target_cell_keys=target_keys,
                        entry_cell_keys=entry_keys,
                        capacity_per_step=max(1, capacity),
                    )
                    actions[action_target_key] = _choose_action(
                        actions.get(action_target_key),
                        action,
                    )

    actions = _complete_stair_end_connections(
        compiled,
        connect_grids,
        actions,
    )
    shared_node_schedules = _build_shared_node_schedules(
        nodes,
        routes,
        actions,
        node_distances,
    )
    return directed_links, actions, shared_node_schedules
