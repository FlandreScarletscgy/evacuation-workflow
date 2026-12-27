"""Topology shortest-path utilities."""

from __future__ import annotations

import heapq
from typing import Any


def _items_by_id(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(item["id"]): item for item in items}

def _edge_distances(compiled: dict[str, Any]) -> dict[tuple[str, str], float]:
    out: dict[tuple[str, str], float] = {}
    for edge in compiled.get("edges", []):
        a = str(edge["from_node_id"])
        b = str(edge["to_node_id"])
        dist = float(edge.get("distance") or 1.0)
        if dist <= 0:
            dist = 1.0
        key = tuple(sorted((a, b)))
        out[key] = min(dist, out.get(key, float("inf")))
    return out

def compute_node_distances(compiled: dict[str, Any]) -> dict[str, float]:
    """Compute shortest undirected topology distance to any exit node."""
    nodes = _items_by_id(compiled.get("nodes", []))
    exits = [str(node_id) for node_id in compiled.get("exit_node_ids", [])]
    if not exits:
        exits = [
            node_id for node_id, node in nodes.items()
            if str(node.get("type")) == "exit"
        ]

    adjacency: dict[str, list[tuple[str, float]]] = {node_id: [] for node_id in nodes}
    for (a, b), dist in _edge_distances(compiled).items():
        adjacency.setdefault(a, []).append((b, dist))
        adjacency.setdefault(b, []).append((a, dist))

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
