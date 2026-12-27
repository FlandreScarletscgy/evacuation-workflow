"""Pure adapter for the proven pf-evac grid/topology compiler.

This module intentionally contains no FastAPI or Tkinter imports.  It builds
the small session-shaped object required by the imported geometry compiler and
returns ordinary dictionaries.  Keeping this adapter in the shared scenario
package lets both desktop and web API layers use one compiler interpretation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import sys
from typing import Any

from .contracts import ContractError


@dataclass
class CompilerSession:
    """Transport-neutral input state expected by the topology compiler."""

    model: Any
    map_name: str
    map_text: str
    grid_cache: dict[float, Any] = field(default_factory=dict)
    distance_cache: dict[float, Any] = field(default_factory=dict)
    parallel_plan_cache: dict[float, Any] = field(default_factory=dict)
    divisions: dict[str, Any] = field(default_factory=dict)
    topology_nodes: dict[str, dict[str, Any]] = field(default_factory=dict)
    topology_edges: dict[str, dict[str, Any]] = field(default_factory=dict)


def compile_legacy_topology(
    *,
    model: Any,
    map_name: str,
    map_text: str,
    spatial: dict[str, Any],
    grid_size: float,
    backend_root: str | Path,
) -> dict[str, Any]:
    """Compile formal spatial authoring data without starting an API app."""

    _ensure_backend_imports(backend_root)
    from pf_evac.network_construction.compiler import _compile_topology

    session = CompilerSession(model=model, map_name=map_name, map_text=map_text)
    _seed_door_nodes(session)
    _load_divisions(session, spatial.get("regions") or [])
    _seed_division_nodes(session)
    _overlay_nodes(session, (spatial.get("topology") or {}).get("nodes") or [])
    _load_edges(session, (spatial.get("topology") or {}).get("edges") or [])
    for object_id in spatial.get("disabled_auto_object_ids") or []:
        session.topology_nodes.pop(str(object_id), None)
        session.topology_edges.pop(str(object_id), None)

    compiled_model = _compile_topology(session, float(grid_size))
    compiled = compiled_model.model_dump()
    compiled["display_layers"] = _display_layers(model)
    compiled["stairs"] = sorted(int(item) for item in model.stairs)
    return compiled


def source_occupants(model: Any) -> list[dict[str, float | int]]:
    return [
        {
            "id": int(occupant.id),
            "x": float(occupant.x),
            "y": float(occupant.y),
            "z": float(occupant.z),
        }
        for occupant in model.occupants
    ]


def display_geometry(model: Any) -> dict[str, Any] | None:
    """Return additive source geometry for the desktop renderer."""

    if not model.verts or not model.navmesh:
        return None
    door_segments: dict[int, list[dict[str, float]]] = {}
    for edge in sorted(model.edges, key=lambda item: item.id):
        if edge.type not in {"door", "exit_door"} or edge.node_id is None:
            continue
        first = model.verts.get(edge.v1)
        second = model.verts.get(edge.v2)
        if first is None or second is None:
            continue
        door_segments[int(edge.node_id)] = [
            {"x": float(first.x), "y": float(first.y), "z": float(first.z)},
            {"x": float(second.x), "y": float(second.y), "z": float(second.z)},
        ]

    doors: list[dict[str, Any]] = []
    for door in sorted(model.doors, key=lambda item: item.id):
        item: dict[str, Any] = {
            "id": int(door.id),
            "node_id": int(door.door_node_id),
            "width": float(door.width),
            "from_room": int(door.n1),
            "to_room": None if door.n2 is None else int(door.n2),
        }
        center = model.door_centers.get(door.door_node_id)
        if center is not None:
            item["center"] = {
                "x": float(center.x),
                "y": float(center.y),
                "z": float(center.z),
            }
        if door.door_node_id in door_segments:
            item["endpoints"] = door_segments[door.door_node_id]
        doors.append(item)

    return {
        "schema": "pf-evac.pathfinder-display-geometry",
        "version": "1.0.0",
        "units": "m",
        "coordinate_system": "pathfinder_xyz",
        "floor_elevations": sorted({float(floor.z) for floor in model.floors}),
        "vertices": [
            {
                "id": int(vertex.id),
                "x": float(vertex.x),
                "y": float(vertex.y),
                "z": float(vertex.z),
            }
            for vertex in sorted(model.verts.values(), key=lambda item: item.id)
        ],
        "triangles": [
            {
                "id": int(triangle.id),
                "node_id": int(triangle.node_id),
                "type": str(triangle.type),
                "vertex_ids": [
                    int(triangle.v1),
                    int(triangle.v2),
                    int(triangle.v3),
                ],
            }
            for triangle in sorted(model.navmesh, key=lambda item: item.id)
        ],
        "stairs": [
            {
                "id": int(spec.id),
                "node_id": int(spec.node_id),
                "riser": None if spec.riser is None else float(spec.riser),
                "tread": None if spec.tread is None else float(spec.tread),
            }
            for spec in sorted(model.stair_specs.values(), key=lambda item: (item.id, item.node_id))
        ],
        "doors": doors,
    }


def _ensure_backend_imports(backend_root: str | Path) -> None:
    root = str(Path(backend_root).resolve())
    if root not in sys.path:
        sys.path.insert(0, root)


def _seed_door_nodes(session: CompilerSession) -> None:
    for door in session.model.doors:
        center = session.model.door_centers.get(door.door_node_id)
        if center is None:
            continue
        if door.is_exit:
            node_id = f"exit-door-{door.id}"
            node_type = "exit"
            label = f"出口 {door.id}"
            binding = {
                "kind": "door",
                "door_id": door.id,
                "door_node_id": door.door_node_id,
                "room_id": door.n1,
            }
        else:
            node_id = f"transition-door-{door.id}"
            node_type = "transition"
            label = f"过渡 {door.id}"
            binding = {
                "kind": "door",
                "door_id": door.id,
                "door_node_id": door.door_node_id,
                "from_room": door.n1,
                "to_room": door.n2,
            }
        session.topology_nodes[node_id] = {
            "id": node_id,
            "type": node_type,
            "label": label,
            "x": float(center.x),
            "y": float(center.y),
            "auto": True,
            "binding": binding,
        }


def _load_divisions(session: CompilerSession, payloads: list[Any]) -> None:
    from pf_core import Division, Point, SubRegion

    for item in payloads:
        if not isinstance(item, dict):
            continue
        try:
            sub_regions = [
                SubRegion(
                    id=str(child["id"]),
                    label=str(child.get("label") or child["id"]),
                    color=tuple(float(value) for value in child.get("color", (0.2, 0.6, 1.0))),
                    cell_keys=[str(key) for key in child.get("cell_keys", [])],
                )
                for child in item.get("sub_regions", [])
                if isinstance(child, dict)
            ]
            division = Division(
                id=str(item["id"]),
                room_id=int(item["room_id"]),
                grid_size=float(item["grid_size"]),
                axis=str(item["axis"]),
                position=float(item["position"]),
                line_start=Point(**item["line_start"]),
                line_end=Point(**item["line_end"]),
                sub_regions=sub_regions,
                balance_delta=int(item.get("balance_delta", 0)),
                snapped_to_balance=bool(item.get("snapped_to_balance", False)),
                parent_region_id=item.get("parent_region_id"),
                parent_cell_keys=[str(key) for key in item.get("parent_cell_keys", [])],
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ContractError(f"invalid region division {item.get('id')!r}: {exc}") from exc
        session.divisions[division.id] = division


def _seed_division_nodes(session: CompilerSession) -> None:
    from pf_evac.network_construction.projection import _upsert_auto_transition_for_division

    for division in sorted(session.divisions.values(), key=lambda item: item.id):
        _upsert_auto_transition_for_division(session, division)


def _overlay_nodes(session: CompilerSession, payloads: list[Any]) -> None:
    for item in payloads:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        try:
            node_id = str(item["id"])
            node = {
                "id": node_id,
                "type": str(item.get("type") or "other"),
                "label": str(item.get("label") or node_id),
                "x": float(item["x"]),
                "y": float(item["y"]),
                "binding": dict(item.get("binding") or {}),
                "auto": bool(item.get("auto", False)),
            }
        except (KeyError, TypeError, ValueError) as exc:
            raise ContractError(f"invalid topology node {item.get('id')!r}: {exc}") from exc
        session.topology_nodes[node_id] = node


def _load_edges(session: CompilerSession, payloads: list[Any]) -> None:
    for item in payloads:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        try:
            edge_id = str(item["id"])
            edge: dict[str, Any] = {
                "id": edge_id,
                "routing": str(item.get("routing") or "auto"),
                "from_node_id": str(item["from_node_id"]),
                "to_node_id": str(item["to_node_id"]),
                "grid_size": float(item["grid_size"]),
                "points": [
                    {"x": float(point["x"]), "y": float(point["y"])}
                    for point in item.get("points", [])
                ],
                "cell_keys": [str(key) for key in item.get("cell_keys", [])],
                "distance": float(item.get("distance", 0.0)),
                "auto": bool(item.get("auto", False)),
            }
            if edge["routing"] == "manual":
                edge["manual_waypoints"] = [
                    {"x": float(point["x"]), "y": float(point["y"])}
                    for point in item.get("manual_waypoints", [])
                ]
        except (KeyError, TypeError, ValueError) as exc:
            raise ContractError(f"invalid topology edge {item.get('id')!r}: {exc}") from exc
        session.topology_edges[edge_id] = edge


def _display_layers(model: Any) -> list[dict[str, Any]]:
    triangles: list[tuple[float, float, float]] = []
    flat_levels: set[float] = set()
    for triangle in model.navmesh:
        vertices = [model.verts.get(key) for key in (triangle.v1, triangle.v2, triangle.v3)]
        values = [float(vertex.z) for vertex in vertices if vertex is not None]
        if not values:
            continue
        center = round(sum(values) / len(values), 6)
        triangles.append((center, min(values), max(values)))
        if max(values) - min(values) <= 0.1:
            flat_levels.add(center)
    if not triangles:
        return []

    anchors = [
        (float(floor.z), str(floor.name), floor.id, "raw_floor_geometry")
        for floor in model.floors
        if any(abs(float(floor.z) - z) <= 0.1 for z in flat_levels)
    ]
    if not anchors:
        fallback_z = min(level for _center, level, _top in triangles)
        anchors = [(fallback_z, f"z={fallback_z:.2f}", None, "geometry")]

    grouped: list[list[tuple[float, float, float]]] = [[] for _anchor in anchors]
    for triangle in triangles:
        index = min(range(len(anchors)), key=lambda item: abs(triangle[0] - anchors[item][0]))
        grouped[index].append(triangle)

    layers: list[dict[str, Any]] = []
    for (z, name, raw_floor_id, source), members in zip(anchors, grouped):
        if not members:
            continue
        z_min = min(item[1] for item in members)
        z_max = max(item[2] for item in members)
        layers.append({
            "id": _display_layer_id(z),
            "name": name,
            "z": z,
            "z_min": z_min,
            "z_max": z_max,
            "z_tolerance": max(abs(z - z_min), abs(z_max - z)) + 1e-6,
            "vertex_count": len(members) * 3,
            "raw_floor_id": raw_floor_id,
            "source": source,
        })
    return layers


def _display_layer_id(z: float) -> str:
    token = f"{float(z):.6f}".rstrip("0").rstrip(".") or "0"
    return "layer:z" + token.replace("-", "m").replace(".", "p")
