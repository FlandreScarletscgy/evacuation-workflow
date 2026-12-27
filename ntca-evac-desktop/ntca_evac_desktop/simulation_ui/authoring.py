"""Translate GUI edits into the annotation embedded in scenario TXT."""

from __future__ import annotations

from copy import deepcopy
import math
from typing import Any

from ntca_evac_desktop.algorithm.scenario import validate_parameters


def sync_annotation_from_compiled(
    annotation: dict[str, Any],
    before: dict[str, Any],
    after: dict[str, Any],
) -> dict[str, Any]:
    """Translate Program A's reconstructable topology edits to authoring data."""

    updated = deepcopy(annotation)
    spatial = updated["spatial"]
    topology = spatial["topology"]
    author_nodes = {
        str(item["id"]): deepcopy(item)
        for item in topology.get("nodes", [])
        if isinstance(item, dict) and item.get("id") is not None
    }
    author_edges = {
        str(item["id"]): deepcopy(item)
        for item in topology.get("edges", [])
        if isinstance(item, dict) and item.get("id") is not None
    }
    before_nodes = _items_by_id(before.get("nodes", []))
    after_nodes = _items_by_id(after.get("nodes", []))
    before_edges = _items_by_id(before.get("edges", []))
    after_edges = _items_by_id(after.get("edges", []))
    disabled = {str(item) for item in spatial.get("disabled_auto_object_ids", [])}

    for node_id in sorted(set(before_nodes) - set(after_nodes)):
        author = author_nodes.get(node_id)
        if author is not None and not bool(author.get("auto", False)):
            author_nodes.pop(node_id, None)
        else:
            disabled.add(node_id)
        for edge_id, edge in list(author_edges.items()):
            if node_id in {str(edge.get("from_node_id")), str(edge.get("to_node_id"))}:
                author_edges.pop(edge_id, None)

    for node_id in sorted(set(after_nodes) - set(before_nodes)):
        author_nodes[node_id] = _author_node(after, after_nodes[node_id])
        disabled.discard(node_id)

    for edge_id in sorted(set(before_edges) - set(after_edges)):
        author = author_edges.get(edge_id)
        if author is not None and not bool(author.get("auto", False)):
            author_edges.pop(edge_id, None)
        else:
            disabled.add(edge_id)

    for edge_id in sorted(set(after_edges) - set(before_edges)):
        author_edges[edge_id] = _author_edge(after, after_edges[edge_id])
        disabled.discard(edge_id)

    topology["nodes"] = [author_nodes[key] for key in sorted(author_nodes)]
    topology["edges"] = [author_edges[key] for key in sorted(author_edges)]
    spatial["disabled_auto_object_ids"] = sorted(disabled)
    return updated


def apply_run_settings(
    parameters: dict[str, Any],
    *,
    count: int,
    seed: int | None,
    workers: int | None,
    block_overrides: dict[str, int],
) -> dict[str, Any]:
    updated = deepcopy(parameters)
    updated["random"]["seed"] = seed
    updated["run"]["parallel_workers"] = 0 if workers is None else max(0, int(workers))
    population = updated["run"]["population"]
    population["random_count"] = max(0, int(count))
    population["block_overrides"] = {
        str(key): max(0, int(value))
        for key, value in sorted(block_overrides.items())
    }
    validate_parameters(updated)
    return updated


def _author_node(compiled: dict[str, Any], node: dict[str, Any]) -> dict[str, Any]:
    region_ids = [str(value) for value in node.get("region_ids", [])]
    region_id = region_ids[0] if region_ids else _region_from_cell(node.get("cell_key"))
    region = next(
        (item for item in compiled.get("regions", []) if str(item.get("id")) == region_id),
        {},
    )
    room_id = int(region.get("room_id", _room_id_from_region(region_id)))
    if region.get("division_id") and region.get("sub_region_id"):
        binding = {
            "kind": "sub_region",
            "room_id": room_id,
            "division_id": str(region["division_id"]),
            "sub_region_id": str(region["sub_region_id"]),
            "region_id": region_id,
        }
    else:
        binding = {"kind": "room", "room_id": room_id, "region_id": region_id}
    binding["authoring_point"] = {"x": float(node["x"]), "y": float(node["y"])}
    if node.get("cell_key") is not None:
        binding["cell_key_hint"] = str(node["cell_key"])
    return {
        "id": str(node["id"]),
        "type": "other",
        "label": str(node.get("label") or node["id"]),
        "x": float(node["x"]),
        "y": float(node["y"]),
        "binding": binding,
        "auto": False,
    }


def _author_edge(compiled: dict[str, Any], edge: dict[str, Any]) -> dict[str, Any]:
    keys = [
        str(key)
        for segment in edge.get("segments", [])
        for key in segment.get("cell_keys", [])
    ]
    points = _points_for_keys(compiled, keys)
    authoring_path = _collapse_points(points)
    return {
        "id": str(edge["id"]),
        "from_node_id": str(edge["from_node_id"]),
        "to_node_id": str(edge["to_node_id"]),
        "grid_size": float(edge.get("grid_size", compiled.get("grid_size", 0.5))),
        "routing": "manual",
        "points": points,
        "cell_keys": keys,
        "distance": float(edge.get("distance", 0.0)),
        "manual_waypoints": authoring_path[1:-1],
        "authoring": {"kind": "orthogonal_polyline", "grid_cell_keys_are_cache": True},
        "auto": False,
    }


def _points_for_keys(compiled: dict[str, Any], keys: list[str]) -> list[dict[str, float]]:
    cells = {
        str(cell["key"]): cell
        for runtime in compiled.get("region_runtimes", [])
        for cell in runtime.get("cells", [])
        if isinstance(cell, dict) and cell.get("key") is not None
    }
    return [
        {"x": float(cells[key]["cx"]), "y": float(cells[key]["cy"])}
        for key in keys
        if key in cells
    ]


def _collapse_points(points: list[dict[str, float]]) -> list[dict[str, float]]:
    if len(points) <= 2:
        return [dict(item) for item in points]
    out = [dict(points[0])]
    for point in points[1:]:
        if len(out) < 2:
            out.append(dict(point))
            continue
        first, second = out[-2], out[-1]
        cross = (
            (second["x"] - first["x"]) * (point["y"] - second["y"])
            - (second["y"] - first["y"]) * (point["x"] - second["x"])
        )
        if math.isclose(cross, 0.0, abs_tol=1e-9):
            out[-1] = dict(point)
        else:
            out.append(dict(point))
    return out


def _items_by_id(items: Any) -> dict[str, dict[str, Any]]:
    return {
        str(item["id"]): item
        for item in items or []
        if isinstance(item, dict) and item.get("id") is not None
    }


def _region_from_cell(value: Any) -> str:
    parts = str(value or "").split(",")
    return f"room:{parts[2]}" if len(parts) >= 3 else "room:-1"


def _room_id_from_region(region_id: str) -> int:
    if str(region_id).startswith("room:"):
        try:
            return int(str(region_id).split(":", 1)[1])
        except ValueError:
            pass
    return -1
