"""拓扑最短路径计算。"""

from __future__ import annotations

import heapq
from typing import Any


def _items_by_id(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(item["id"]): item for item in items}

def _edge_distances(compiled: dict[str, Any]) -> dict[tuple[str, str], float]:
    """把编译边转换为无向最短路使用的边长表。"""
    out: dict[tuple[str, str], float] = {}
    for edge in compiled.get("edges", []):
        a = str(edge["from_node_id"])
        b = str(edge["to_node_id"])
        dist = float(edge.get("distance") or 1.0)
        if dist <= 0:
            dist = 1.0
        # 同一对节点可能出现多条边，最短路只保留距离最短的一条。
        key = tuple(sorted((a, b)))
        out[key] = min(dist, out.get(key, float("inf")))
    return out

def compute_node_distances(compiled: dict[str, Any]) -> dict[str, float]:
    """计算每个拓扑节点到最近出口节点的无向最短距离。"""
    nodes = _items_by_id(compiled.get("nodes", []))
    exits = [str(node_id) for node_id in compiled.get("exit_node_ids", [])]
    if not exits:
        exits = [
            node_id for node_id, node in nodes.items()
            if str(node.get("type")) == "exit"
        ]

    # 这里使用无向图距离；疏散方向会在 guidance.py 中根据距离再确定。
    adjacency: dict[str, list[tuple[str, float]]] = {node_id: [] for node_id in nodes}
    for (a, b), dist in _edge_distances(compiled).items():
        adjacency.setdefault(a, []).append((b, dist))
        adjacency.setdefault(b, []).append((a, dist))

    # 多出口 Dijkstra：所有出口同时作为距离为 0 的起点。
    distances = {node_id: float("inf") for node_id in nodes}
    heap: list[tuple[float, str]] = []
    for node_id in exits:
        if node_id not in distances:
            continue
        distances[node_id] = 0.0
        heapq.heappush(heap, (0.0, node_id))

    while heap:
        dist, node_id = heapq.heappop(heap)
        if dist > distances[node_id]:
            continue
        for next_id, step in adjacency.get(node_id, []):
            ndist = dist + step
            if ndist >= distances.get(next_id, float("inf")):
                continue
            distances[next_id] = ndist
            heapq.heappush(heap, (ndist, next_id))

    return distances
