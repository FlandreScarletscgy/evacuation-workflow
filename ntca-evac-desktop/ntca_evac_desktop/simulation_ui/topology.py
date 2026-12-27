from __future__ import annotations

from copy import deepcopy
import math
from typing import Any

from .pathing import same_block_shortest_path


def delete_topology_object(compiled: dict[str, Any], object_id: str) -> dict[str, Any]:
    edited = deepcopy(compiled)
    target = str(object_id)
    node_ids = {str(item.get("id")) for item in edited.get("nodes", []) if isinstance(item, dict)}
    edge_ids = {str(item.get("id")) for item in edited.get("edges", []) if isinstance(item, dict)}
    connector_ids = {str(item.get("id")) for item in edited.get("connectors", []) if isinstance(item, dict)}

    removed_nodes: set[str] = set()
    removed_edges: set[str] = set()
    removed_connectors: set[str] = set()
    if target in node_ids:
        removed_nodes.add(target)
        edited["nodes"] = [
            item for item in edited.get("nodes", [])
            if str(item.get("id")) not in removed_nodes
        ]
        kept_edges = []
        for edge in edited.get("edges", []):
            if str(edge.get("from_node_id")) in removed_nodes or str(edge.get("to_node_id")) in removed_nodes:
                removed_edges.add(str(edge.get("id")))
                continue
            kept_edges.append(edge)
        edited["edges"] = kept_edges
        edited["connectors"] = [
            item for item in edited.get("connectors", [])
            if str(item.get("node_id")) not in removed_nodes
        ]
    elif target in edge_ids:
        removed_edges.add(target)
        edited["edges"] = [
            item for item in edited.get("edges", [])
            if str(item.get("id")) not in removed_edges
        ]
    elif target in connector_ids:
        removed_connectors.add(target)
        edited["connectors"] = [
            item for item in edited.get("connectors", [])
            if str(item.get("id")) not in removed_connectors
        ]
    else:
        raise ValueError(f"Unknown topology object: {target}")

    edge_ids = {
        str(item.get("id"))
        for item in edited.get("edges", [])
        if isinstance(item, dict)
    }
    edited["connector_links"] = [
        item for item in edited.get("connector_links", [])
        if str(item.get("edge_id")) in edge_ids
        and str(item.get("from_node_id")) not in removed_nodes
        and str(item.get("to_node_id")) not in removed_nodes
        and str(item.get("from_connector_id")) not in removed_connectors
        and str(item.get("to_connector_id")) not in removed_connectors
    ]
    edited["exit_node_ids"] = [
        str(node_id) for node_id in edited.get("exit_node_ids", [])
        if str(node_id) not in removed_nodes
    ]
    edited["adjacency"] = _rebuild_adjacency(edited)
    return edited


def add_other_node(
    compiled: dict[str, Any],
    *,
    node_id: str,
    cell_key: str,
    x: float,
    y: float,
    label: str | None = None,
    connector_cell_keys: list[str] | None = None,
) -> dict[str, Any]:
    edited = deepcopy(compiled)
    node_id = str(node_id)
    if node_id in _node_by_id(edited):
        raise ValueError(f"Duplicate node id: {node_id}")

    region_id = _region_id_from_cell_key(cell_key)
    cells = list(connector_cell_keys or [cell_key])
    node = {
        "id": node_id,
        "type": "other",
        "source_type": "manual",
        "label": label or node_id,
        "x": float(x),
        "y": float(y),
        "region_ids": [region_id],
        "cell_key": str(cell_key),
    }
    connector = {
        "id": connector_id(node_id, region_id),
        "node_id": node_id,
        "node_type": "other",
        "region_id": region_id,
        "role": "internal",
        "cell_keys": cells,
        "anchor_cell_key": str(cell_key),
        "cell_count": len(cells),
        "capacity_per_step": len(cells),
        "door_id": None,
        "door_width": None,
    }
    edited.setdefault("nodes", []).append(node)
    edited.setdefault("connectors", []).append(connector)
    edited["adjacency"] = _rebuild_adjacency(edited)
    return edited


def add_same_block_edge(
    compiled: dict[str, Any],
    *,
    edge_id: str,
    from_node_id: str,
    to_node_id: str,
    cell_keys: list[str] | None = None,
) -> dict[str, Any]:
    edited = deepcopy(compiled)
    edge_id = str(edge_id)
    if edge_id in {str(item.get("id")) for item in edited.get("edges", []) if isinstance(item, dict)}:
        raise ValueError(f"Duplicate edge id: {edge_id}")

    nodes = _node_by_id(edited)
    from_node = nodes.get(str(from_node_id))
    to_node = nodes.get(str(to_node_id))
    if from_node is None or to_node is None:
        raise ValueError("Both edge endpoints must exist")

    region_id = _same_region(from_node, to_node)
    if region_id is None:
        raise ValueError("Topology edge endpoints must be in the same block")

    if cell_keys is None:
        path_cell_keys = same_block_shortest_path(
            edited,
            str(from_node.get("cell_key")),
            str(to_node.get("cell_key")),
            region_id,
        )
    else:
        path_cell_keys = list(cell_keys)
    if not path_cell_keys:
        raise ValueError("Edge cell_keys cannot be empty")
    if any(_region_id_from_cell_key(key) != region_id for key in path_cell_keys):
        raise ValueError("Topology edge cell_keys must stay in the same block")
    _validate_same_block_edge_path(from_node, to_node, path_cell_keys)

    grid_size = float(edited.get("grid_size", 0.5) or 0.5)
    edge = {
        "id": edge_id,
        "from_node_id": str(from_node_id),
        "to_node_id": str(to_node_id),
        "grid_size": grid_size,
        "distance": _path_distance(path_cell_keys, grid_size),
        "region_ids": [region_id],
        "cell_keys_count": len(path_cell_keys),
        "segments": [
            {
                "id": f"{edge_id}:seg-1",
                "region_id": region_id,
                "cell_count": len(path_cell_keys),
                "cell_keys": path_cell_keys,
            }
        ],
    }
    edited.setdefault("edges", []).append(edge)
    edited.setdefault("connector_links", []).append(_connector_link_for_edge(edited, edge, region_id))
    edited["adjacency"] = _rebuild_adjacency(edited)
    return edited


def connector_id(node_id: str, region_id: str) -> str:
    return f"connector:{node_id}:{region_id.replace(':', '_')}"


def _node_by_id(compiled: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(item.get("id")): item
        for item in compiled.get("nodes", [])
        if isinstance(item, dict) and item.get("id") is not None
    }


def _rebuild_adjacency(compiled: dict[str, Any]) -> dict[str, list[str]]:
    node_ids = {str(node.get("id")) for node in compiled.get("nodes", []) if isinstance(node, dict)}
    adjacency: dict[str, set[str]] = {node_id: set() for node_id in node_ids}
    for edge in compiled.get("edges", []) or []:
        if not isinstance(edge, dict):
            continue
        from_id = str(edge.get("from_node_id"))
        to_id = str(edge.get("to_node_id"))
        if from_id not in node_ids or to_id not in node_ids:
            continue
        adjacency[from_id].add(to_id)
        adjacency[to_id].add(from_id)
    return {node_id: sorted(neighbors) for node_id, neighbors in sorted(adjacency.items())}


def _region_id_from_cell_key(cell_key: str) -> str:
    parts = str(cell_key).split(",")
    if len(parts) < 3:
        raise ValueError(f"Invalid cell_key: {cell_key}")
    raw = parts[2].strip()
    return raw if raw.startswith("room:") else f"room:{raw}"


def _node_regions(node: dict[str, Any]) -> set[str]:
    regions = {str(region_id) for region_id in node.get("region_ids", []) or []}
    if not regions and node.get("cell_key"):
        regions.add(_region_id_from_cell_key(str(node["cell_key"])))
    return regions


def _same_region(from_node: dict[str, Any], to_node: dict[str, Any]) -> str | None:
    common = sorted(_node_regions(from_node) & _node_regions(to_node))
    return common[0] if common else None


def _connector_link_for_edge(compiled: dict[str, Any], edge: dict[str, Any], region_id: str) -> dict[str, Any]:
    connectors = {
        (str(item.get("node_id")), str(item.get("region_id"))): str(item.get("id"))
        for item in compiled.get("connectors", []) or []
        if isinstance(item, dict)
    }
    return {
        "edge_id": edge["id"],
        "from_node_id": edge["from_node_id"],
        "to_node_id": edge["to_node_id"],
        "from_connector_id": connectors.get((edge["from_node_id"], region_id), ""),
        "to_connector_id": connectors.get((edge["to_node_id"], region_id), ""),
        "from_region_id": region_id,
        "to_region_id": region_id,
        "segment_count": len(edge.get("segments", []) or []),
    }


def _path_distance(cell_keys: list[str], grid_size: float) -> float:
    distance = 0.0
    for first, second in zip(cell_keys, cell_keys[1:]):
        c1, r1 = _coordinates_from_cell_key(first)
        c2, r2 = _coordinates_from_cell_key(second)
        step = math.hypot(c2 - c1, r2 - r1) * grid_size
        distance += step
    return distance


def _validate_same_block_edge_path(
    from_node: dict[str, Any],
    to_node: dict[str, Any],
    cell_keys: list[str],
) -> None:
    from_cell = str(from_node.get("cell_key"))
    to_cell = str(to_node.get("cell_key"))
    if cell_keys[0] != from_cell or cell_keys[-1] != to_cell:
        raise ValueError("Topology edge cell_keys must start and end at the endpoint nodes")
    for first, second in zip(cell_keys, cell_keys[1:]):
        c1, r1 = _coordinates_from_cell_key(first)
        c2, r2 = _coordinates_from_cell_key(second)
        if abs(c2 - c1) + abs(r2 - r1) != 1:
            raise ValueError("Topology edge cell_keys must be 4-neighbor orthogonal steps")


def _coordinates_from_cell_key(cell_key: str) -> tuple[int, int]:
    parts = str(cell_key).split(",")
    if len(parts) < 3:
        raise ValueError(f"Invalid cell_key: {cell_key}")
    return int(parts[0]), int(parts[1])
