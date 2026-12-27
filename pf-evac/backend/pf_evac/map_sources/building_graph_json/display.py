"""Display adapter from structured building graph JSON to the existing canvas payload."""

from __future__ import annotations

from dataclasses import dataclass
import json
import math

from pf_core.model import (
    Door,
    DoorCenter,
    Edge,
    Floor,
    MapModel,
    NavMeshTri,
    Node,
    RoomCenter,
    Vert,
)

from .model import BuildingGraphFloor, BuildingGraphMap, Point2


_GEOMETRY_EPS = 1e-7
_DEFAULT_VIRTUAL_DOOR_WIDTH = 1.0


@dataclass
class _VertexBuilder:
    model: MapModel
    next_id: int = 1

    def add(self, x: float, y: float, z: float) -> int:
        vid = self.next_id
        self.next_id += 1
        self.model.verts[vid] = Vert(id=vid, x=float(x), y=float(y), z=float(z))
        return vid


@dataclass(frozen=True)
class _BlockEntry:
    floor_id: str
    block_id: str
    room_id: int
    outline: list[Point2]


@dataclass(frozen=True)
class _BoundaryHit:
    t: float
    u: float
    point: Point2
    tangent: Point2
    block: _BlockEntry


@dataclass(frozen=True)
class _VirtualDoorRecord:
    door_id: int
    point: Point2
    width: float


def building_graph_to_map_model(source: BuildingGraphMap) -> MapModel:
    """Create a display-only MapModel for the existing pf-evac renderer.

    This does not claim the source is a Pathfinder map. It builds enough
    Pathfinder-shaped geometry for floor switching, polygon display and grid
    preview while preserving the source boundary in ``model.params``.
    """
    model = MapModel()
    model.params["_source_kind"] = "building_graph_json"
    model.params["_building_id"] = source.building_id
    model.params["_building_name"] = source.building_name
    model.params["_source_floor_count"] = str(source.source_floor_count)
    model.floors = [
        Floor(id=index, name=floor.name, z=floor.z)
        for index, floor in enumerate(source.floors)
    ]
    model.params["_source_nodes_json"] = json.dumps(
        [
            {
                "id": node.id,
                "type": _display_node_type(node.type1),
                "source_type": node.type1 or "",
                "label": node.name or node.id,
                "x": node.position[0],
                "y": node.position[1],
                "z": floor.z,
                "floor_id": floor.id,
                "floor_name": floor.name,
            }
            for floor in source.floors
            for node in floor.nodes
            if node.visible
        ],
        ensure_ascii=False,
    )

    vertices = _VertexBuilder(model)
    block_room_ids: dict[tuple[str, str], int] = {}
    blocks_by_floor: dict[str, list[_BlockEntry]] = {}

    for floor_index, floor in enumerate(source.floors, start=1):
        for block_index, block in enumerate(floor.blocks, start=1):
            if len(block.outline) < 3:
                continue
            room_id = floor_index * 1000 + block_index
            block_room_ids[(floor.id, block.id)] = room_id
            blocks_by_floor.setdefault(floor.id, []).append(
                _BlockEntry(
                    floor_id=floor.id,
                    block_id=block.id,
                    room_id=room_id,
                    outline=block.outline,
                )
            )
            model.nodes[room_id] = Node(
                id=room_id,
                name=block.name or block.id,
                room_idx=room_id,
            )
            if block.rgb is not None:
                model.node_colors[room_id] = _rgba_from_rgb_int(
                    block.rgb,
                    block.opacity if block.opacity is not None else 0.72,
                )
            center = _polygon_centroid(block.outline)
            model.node_centers[room_id] = RoomCenter(
                node_id=room_id,
                x=center[0],
                y=center[1],
                z=floor.z,
            )
            _add_polygon_geometry(model, vertices, block.outline, floor.z, room_id)

    virtual_door_stats = _add_virtual_doors(model, vertices, source, blocks_by_floor)
    model.params["_virtual_transition_door_count"] = str(virtual_door_stats["transitions"])
    model.params["_virtual_exit_door_count"] = str(virtual_door_stats["exits"])
    model.params["_virtual_door_candidate_count"] = str(virtual_door_stats["candidates"])
    topology_metadata = _building_graph_topology_metadata(
        source,
        block_room_ids,
        virtual_door_stats["edge_transitions"],
        virtual_door_stats["exit_node_doors"],
    )
    model.params["_building_graph_topology_nodes_json"] = json.dumps(
        topology_metadata["nodes"],
        ensure_ascii=False,
    )
    model.params["_building_graph_topology_edges_json"] = json.dumps(
        topology_metadata["edges"],
        ensure_ascii=False,
    )

    # Draw floor outlines, source graph edges and explicit cross-floor passages.
    for floor in source.floors:
        _add_polyline_edges(model, vertices, floor.outline, floor.z, "floor_outline", closed=True)
        _add_graph_edges(model, vertices, floor)

    nodes_by_id = {
        node.id: (floor, node)
        for floor in source.floors
        for node in floor.nodes
    }
    for passage in source.passages:
        start = nodes_by_id.get(passage.start_node_id)
        end = nodes_by_id.get(passage.end_node_id)
        if start is None or end is None:
            continue
        start_floor, start_node = start
        end_floor, end_node = end
        edge_type = "stair_passage" if passage.passage_type == "stair" else "vertical_passage"
        _add_line_edge(
            model,
            vertices,
            start_node.position,
            start_floor.z,
            end_node.position,
            end_floor.z,
            edge_type,
        )
        if passage.passage_type == "stair":
            for floor, node in (start, end):
                room_id = _room_id_for_point(block_room_ids, floor, node.position)
                if room_id is not None:
                    model.stairs.add(room_id)

    return model


def _add_virtual_doors(
    model: MapModel,
    vertices: _VertexBuilder,
    source: BuildingGraphMap,
    blocks_by_floor: dict[str, list[_BlockEntry]],
) -> dict[str, int]:
    """Infer high-confidence building-graph boundaries as Pathfinder-like doors.

    The generated doors are an adapter layer only. They let the existing
    topology editor seed transition/exit nodes and compile connector cells
    without changing the annotation schema.
    """
    next_door_id = len(model.doors) + 1
    next_door_node_id = max(model.nodes, default=0) + 1
    transition_count = 0
    exit_count = 0
    candidate_count = 0
    edge_transitions_by_source: list[dict[str, object]] = []
    exit_node_doors: list[dict[str, object]] = []

    for floor in source.floors:
        blocks = blocks_by_floor.get(floor.id, [])
        if not blocks:
            continue
        by_node_id = {node.id: node for node in floor.nodes}

        seen_transitions: dict[tuple[int, int, int, int], int] = {}
        transition_records: dict[tuple[int, int], list[_VirtualDoorRecord]] = {}
        for graph_edge in floor.edges:
            start = by_node_id.get(graph_edge.start_node_id)
            end = by_node_id.get(graph_edge.end_node_id)
            if start is None or end is None:
                continue
            edge_transitions = []
            for candidate in _transition_door_candidates(blocks, start.position, end.position):
                candidate_count += 1
                first_room, second_room, point, tangent, t = candidate
                key = (
                    min(first_room, second_room),
                    max(first_room, second_room),
                    round(point[0] * 1000),
                    round(point[1] * 1000),
                )
                pair_key = (min(first_room, second_room), max(first_room, second_room))
                width = _virtual_door_width(graph_edge.width)
                door_id = seen_transitions.get(key)
                if door_id is None:
                    existing = _nearby_transition_record(
                        transition_records.get(pair_key, []),
                        point,
                        width,
                    )
                    if existing is not None:
                        door_id = existing.door_id
                        seen_transitions[key] = door_id
                        next_door_id += 1
                    else:
                        door_id = next_door_id
                        seen_transitions[key] = door_id
                        next_door_id, next_door_node_id = _append_virtual_door(
                            model,
                            vertices,
                            door_id=door_id,
                            door_node_id=next_door_node_id,
                            door_type="door",
                            label=f"虚拟过渡 {graph_edge.id or door_id}",
                            center=point,
                            tangent=tangent,
                            z=floor.z,
                            width=width,
                            n1=first_room,
                            n2=second_room,
                        )
                        transition_records.setdefault(pair_key, []).append(
                            _VirtualDoorRecord(
                                door_id=door_id,
                                point=point,
                                width=width,
                            )
                        )
                        transition_count += 1
                edge_transitions.append({
                    "door_id": door_id,
                    "t": t,
                    "from_room": first_room,
                    "to_room": second_room,
                })
            edge_transitions_by_source.append({
                "floor_id": floor.id,
                "edge_id": graph_edge.id,
                "start_node_id": graph_edge.start_node_id,
                "end_node_id": graph_edge.end_node_id,
                "transition_doors": sorted(
                    edge_transitions,
                    key=lambda item: (float(item["t"]), int(item["door_id"])),
                ),
            })

        for node in floor.nodes:
            if node.type1 != "出口节点" or not node.visible:
                continue
            exit_candidate = _exit_door_candidate(blocks, node.position)
            if exit_candidate is None:
                continue
            room_id, center, tangent = exit_candidate
            next_door_id, next_door_node_id = _append_virtual_door(
                model,
                vertices,
                door_id=next_door_id,
                door_node_id=next_door_node_id,
                door_type="exit_door",
                label=f"虚拟出口 {node.name or node.id}",
                center=center,
                tangent=tangent,
                z=floor.z,
                width=_DEFAULT_VIRTUAL_DOOR_WIDTH,
                n1=room_id,
                n2=None,
            )
            exit_node_doors.append({
                "floor_id": floor.id,
                "node_id": node.id,
                "door_id": next_door_id - 1,
            })
            exit_count += 1

    return {
        "transitions": transition_count,
        "exits": exit_count,
        "candidates": candidate_count,
        "edge_transitions": edge_transitions_by_source,
        "exit_node_doors": exit_node_doors,
    }


def _building_graph_topology_metadata(
    source: BuildingGraphMap,
    block_room_ids: dict[tuple[str, str], int],
    edge_transitions: list[dict[str, object]],
    exit_node_doors: list[dict[str, object]],
) -> dict[str, list[dict[str, object]]]:
    exit_lookup = {
        (str(item.get("floor_id")), str(item.get("node_id"))): int(item["door_id"])
        for item in exit_node_doors
        if item.get("door_id") is not None
    }
    topology_nodes: list[dict[str, object]] = []
    node_lookup: dict[tuple[str, str], str] = {}
    node_key_by_source_id: dict[str, tuple[str, str]] = {}

    for floor in source.floors:
        for node in floor.nodes:
            if not node.visible:
                continue
            key = (floor.id, node.id)
            node_key_by_source_id[node.id] = key
            exit_door_id = exit_lookup.get(key)
            if node.type1 == "出口节点" and exit_door_id is not None:
                node_lookup[key] = f"exit-door-{exit_door_id}"
                continue
            room_id = _room_id_for_point(block_room_ids, floor, node.position)
            if room_id is None:
                continue
            topology_node_id = f"source-node-{_safe_token(floor.id)}-{_safe_token(node.id)}"
            node_lookup[key] = topology_node_id
            topology_nodes.append({
                "id": topology_node_id,
                "source_node_id": node.id,
                "floor_id": floor.id,
                "floor_name": floor.name,
                "type": "other",
                "label": node.name or node.id,
                "x": node.position[0],
                "y": node.position[1],
                "z": floor.z,
                "room_id": room_id,
            })

    topology_edges: list[dict[str, object]] = []
    for item in edge_transitions:
        floor_id = str(item.get("floor_id") or "")
        start_id = str(item.get("start_node_id") or "")
        end_id = str(item.get("end_node_id") or "")
        start_topology_id = node_lookup.get((floor_id, start_id))
        end_topology_id = node_lookup.get((floor_id, end_id))
        if start_topology_id is None or end_topology_id is None:
            continue
        transition_ids = [
            f"transition-door-{int(transition['door_id'])}"
            for transition in item.get("transition_doors", []) or []
            if isinstance(transition, dict) and transition.get("door_id") is not None
        ]
        ordered_node_ids = [start_topology_id, *transition_ids, end_topology_id]
        deduped_node_ids = []
        for node_id in ordered_node_ids:
            if deduped_node_ids and deduped_node_ids[-1] == node_id:
                continue
            deduped_node_ids.append(node_id)
        if len(deduped_node_ids) < 2:
            continue
        topology_edges.append({
            "id": str(item.get("edge_id") or ""),
            "floor_id": floor_id,
            "source_edge_id": str(item.get("edge_id") or ""),
            "routing": "auto",
            "kind": "edge",
            "node_ids": deduped_node_ids,
        })

    for passage in source.passages:
        start_key = node_key_by_source_id.get(passage.start_node_id)
        end_key = node_key_by_source_id.get(passage.end_node_id)
        if start_key is None or end_key is None:
            continue
        start_topology_id = node_lookup.get(start_key)
        end_topology_id = node_lookup.get(end_key)
        if start_topology_id is None or end_topology_id is None:
            continue
        topology_edges.append({
            "id": passage.id,
            "floor_id": "",
            "source_edge_id": passage.id,
            "routing": "fixed",
            "kind": "passage",
            "node_ids": [start_topology_id, end_topology_id],
        })

    return {
        "nodes": topology_nodes,
        "edges": topology_edges,
    }


def _transition_door_candidates(
    blocks: list[_BlockEntry],
    start: Point2,
    end: Point2,
) -> list[tuple[int, int, Point2, Point2, float]]:
    length = math.dist(start, end)
    if length <= _GEOMETRY_EPS:
        return []

    hits = _boundary_hits(blocks, start, end)
    groups = _group_hits_by_t(hits)
    out: list[tuple[int, int, Point2, Point2, float]] = []
    sample_delta = max(1e-5, min(0.01, 0.2 / length))
    for group in groups:
        t = sum(hit.t for hit in group) / len(group)
        if t <= sample_delta or t >= 1.0 - sample_delta:
            continue
        before = _rooms_for_point(blocks, _interpolate(start, end, t - sample_delta))
        after = _rooms_for_point(blocks, _interpolate(start, end, t + sample_delta))
        if len(before) != 1 or len(after) != 1:
            continue
        first_room = before[0]
        second_room = after[0]
        if first_room == second_room:
            continue
        hit = max(group, key=lambda item: _vector_length(item.tangent))
        out.append((first_room, second_room, hit.point, hit.tangent, t))
    return out


def _nearby_transition_record(
    records: list[_VirtualDoorRecord],
    point: Point2,
    width: float,
) -> _VirtualDoorRecord | None:
    best: tuple[float, _VirtualDoorRecord] | None = None
    for record in records:
        threshold = max(_DEFAULT_VIRTUAL_DOOR_WIDTH, width, record.width)
        distance = math.dist(record.point, point)
        if distance > threshold + _GEOMETRY_EPS:
            continue
        item = (distance, record)
        if best is None or item[0] < best[0]:
            best = item
    return best[1] if best is not None else None


def _exit_door_candidate(
    blocks: list[_BlockEntry],
    point: Point2,
) -> tuple[int, Point2, Point2] | None:
    containing = [
        block
        for block in blocks
        if _point_in_polygon(point, block.outline)
    ]
    candidates = containing or blocks
    best: tuple[float, _BlockEntry, Point2, Point2] | None = None
    for block in candidates:
        nearest = _nearest_polygon_segment(point, block.outline)
        if nearest is None:
            continue
        distance, projected, tangent = nearest
        item = (distance, block, projected, tangent)
        if best is None or item[0] < best[0]:
            best = item
    if best is None:
        return None
    _, block, projected, tangent = best
    return block.room_id, projected, tangent


def _append_virtual_door(
    model: MapModel,
    vertices: _VertexBuilder,
    *,
    door_id: int,
    door_node_id: int,
    door_type: str,
    label: str,
    center: Point2,
    tangent: Point2,
    z: float,
    width: float,
    n1: int,
    n2: int | None,
) -> tuple[int, int]:
    tx, ty = _normalize(tangent)
    half_width = max(width, _DEFAULT_VIRTUAL_DOOR_WIDTH) / 2.0
    start = (center[0] - tx * half_width, center[1] - ty * half_width)
    end = (center[0] + tx * half_width, center[1] + ty * half_width)
    v1 = vertices.add(start[0], start[1], z)
    v2 = vertices.add(end[0], end[1], z)
    model.nodes[door_node_id] = Node(
        id=door_node_id,
        name=label,
        room_idx=-1,
    )
    model.edges.append(
        Edge(
            id=len(model.edges) + 1,
            type=door_type,
            node_id=door_node_id,
            v1=v1,
            v2=v2,
        )
    )
    model.doors.append(
        Door(
            id=door_id,
            door_node_id=door_node_id,
            width=max(width, _DEFAULT_VIRTUAL_DOOR_WIDTH),
            n1=n1,
            n2=n2,
        )
    )
    model.door_centers[door_node_id] = DoorCenter(
        door_node_id=door_node_id,
        x=center[0],
        y=center[1],
        z=z,
    )
    return door_id + 1, door_node_id + 1


def _add_polygon_geometry(
    model: MapModel,
    vertices: _VertexBuilder,
    points: list[Point2],
    z: float,
    room_id: int,
) -> None:
    vertex_ids = [vertices.add(x, y, z) for x, y in points]
    _add_outline_edges(model, vertex_ids, "boundary")
    for a, b, c in _triangulate(points):
        model.navmesh.append(
            NavMeshTri(
                id=len(model.navmesh) + 1,
                node_id=room_id,
                type="building_graph_block",
                v1=vertex_ids[a],
                v2=vertex_ids[b],
                v3=vertex_ids[c],
            )
        )


def _add_graph_edges(model: MapModel, vertices: _VertexBuilder, floor: BuildingGraphFloor) -> None:
    by_id = {node.id: node for node in floor.nodes}
    for edge in floor.edges:
        start = by_id.get(edge.start_node_id)
        end = by_id.get(edge.end_node_id)
        if start is None or end is None:
            continue
        edge_type = "stair_edge" if edge.edge_type == "楼梯边" else "graph_edge"
        _add_line_edge(model, vertices, start.position, floor.z, end.position, floor.z, edge_type)


def _add_polyline_edges(
    model: MapModel,
    vertices: _VertexBuilder,
    points: list[Point2],
    z: float,
    edge_type: str,
    *,
    closed: bool,
) -> None:
    if len(points) < 2:
        return
    vertex_ids = [vertices.add(x, y, z) for x, y in points]
    if closed:
        _add_outline_edges(model, vertex_ids, edge_type)
        return
    for first, second in zip(vertex_ids, vertex_ids[1:]):
        _append_edge(model, edge_type, first, second)


def _add_outline_edges(model: MapModel, vertex_ids: list[int], edge_type: str) -> None:
    for index, first in enumerate(vertex_ids):
        second = vertex_ids[(index + 1) % len(vertex_ids)]
        _append_edge(model, edge_type, first, second)


def _add_line_edge(
    model: MapModel,
    vertices: _VertexBuilder,
    start: Point2,
    start_z: float,
    end: Point2,
    end_z: float,
    edge_type: str,
) -> None:
    v1 = vertices.add(start[0], start[1], start_z)
    v2 = vertices.add(end[0], end[1], end_z)
    _append_edge(model, edge_type, v1, v2)


def _display_node_type(node_type: str | None) -> str:
    if node_type == "出口节点":
        return "exit"
    if node_type == "通道节点":
        return "transition"
    return "other"


def _safe_token(value: str) -> str:
    text = str(value)
    return "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in text) or "node"


def _append_edge(model: MapModel, edge_type: str, v1: int, v2: int) -> None:
    model.edges.append(
        Edge(id=len(model.edges) + 1, type=edge_type, v1=v1, v2=v2)
    )


def _virtual_door_width(value: float | None) -> float:
    if value is None or not math.isfinite(value) or value <= 0:
        return _DEFAULT_VIRTUAL_DOOR_WIDTH
    return max(float(value), _DEFAULT_VIRTUAL_DOOR_WIDTH)


def _boundary_hits(
    blocks: list[_BlockEntry],
    start: Point2,
    end: Point2,
) -> list[_BoundaryHit]:
    hits: list[_BoundaryHit] = []
    for block in blocks:
        outline = block.outline
        for first, second in zip(outline, outline[1:] + outline[:1]):
            hit = _segment_intersection(start, end, first, second)
            if hit is None:
                continue
            t, u, point = hit
            if t <= _GEOMETRY_EPS or t >= 1.0 - _GEOMETRY_EPS:
                continue
            if u <= _GEOMETRY_EPS or u >= 1.0 - _GEOMETRY_EPS:
                continue
            hits.append(
                _BoundaryHit(
                    t=t,
                    u=u,
                    point=point,
                    tangent=(second[0] - first[0], second[1] - first[1]),
                    block=block,
                )
            )
    return sorted(hits, key=lambda item: item.t)


def _group_hits_by_t(hits: list[_BoundaryHit]) -> list[list[_BoundaryHit]]:
    groups: list[list[_BoundaryHit]] = []
    for hit in hits:
        if not groups or abs(groups[-1][0].t - hit.t) > 1e-5:
            groups.append([hit])
        else:
            groups[-1].append(hit)
    return groups


def _segment_intersection(
    start: Point2,
    end: Point2,
    first: Point2,
    second: Point2,
) -> tuple[float, float, Point2] | None:
    sx = end[0] - start[0]
    sy = end[1] - start[1]
    bx = second[0] - first[0]
    by = second[1] - first[1]
    denominator = _cross(sx, sy, bx, by)
    if abs(denominator) < _GEOMETRY_EPS:
        return None
    qx = first[0] - start[0]
    qy = first[1] - start[1]
    t = _cross(qx, qy, bx, by) / denominator
    u = _cross(qx, qy, sx, sy) / denominator
    if -_GEOMETRY_EPS <= t <= 1.0 + _GEOMETRY_EPS and -_GEOMETRY_EPS <= u <= 1.0 + _GEOMETRY_EPS:
        point = _interpolate(start, end, max(0.0, min(1.0, t)))
        return t, u, point
    return None


def _cross(ax: float, ay: float, bx: float, by: float) -> float:
    return ax * by - ay * bx


def _interpolate(start: Point2, end: Point2, t: float) -> Point2:
    return (
        start[0] + (end[0] - start[0]) * t,
        start[1] + (end[1] - start[1]) * t,
    )


def _rooms_for_point(blocks: list[_BlockEntry], point: Point2) -> list[int]:
    return [
        block.room_id
        for block in blocks
        if _point_in_polygon(point, block.outline)
    ]


def _nearest_polygon_segment(point: Point2, polygon: list[Point2]) -> tuple[float, Point2, Point2] | None:
    if len(polygon) < 2:
        return None
    best: tuple[float, Point2, Point2] | None = None
    for first, second in zip(polygon, polygon[1:] + polygon[:1]):
        distance, projected = _point_segment_distance(point, first, second)
        tangent = (second[0] - first[0], second[1] - first[1])
        if _vector_length(tangent) <= _GEOMETRY_EPS:
            continue
        item = (distance, projected, tangent)
        if best is None or item[0] < best[0]:
            best = item
    return best


def _point_segment_distance(point: Point2, first: Point2, second: Point2) -> tuple[float, Point2]:
    px, py = point
    x1, y1 = first
    x2, y2 = second
    dx = x2 - x1
    dy = y2 - y1
    length_sq = dx * dx + dy * dy
    if length_sq <= _GEOMETRY_EPS:
        return math.dist(point, first), first
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / length_sq))
    projected = (x1 + t * dx, y1 + t * dy)
    return math.dist(point, projected), projected


def _normalize(vector: Point2) -> Point2:
    length = _vector_length(vector)
    if length <= _GEOMETRY_EPS:
        return (1.0, 0.0)
    return vector[0] / length, vector[1] / length


def _vector_length(vector: Point2) -> float:
    return math.hypot(vector[0], vector[1])


def _triangulate(points: list[Point2]) -> list[tuple[int, int, int]]:
    cleaned = _clean_polygon(points)
    if len(cleaned) < 3:
        return []
    index_map = list(range(len(points)))
    if len(cleaned) != len(points):
        index_map = []
        used: set[int] = set()
        for point in cleaned:
            for index, candidate in enumerate(points):
                if index not in used and candidate == point:
                    used.add(index)
                    index_map.append(index)
                    break

    if _signed_area(cleaned) < 0:
        cleaned = list(reversed(cleaned))
        index_map = list(reversed(index_map))

    available = list(range(len(cleaned)))
    triangles: list[tuple[int, int, int]] = []
    guard = 0
    while len(available) > 3 and guard < len(cleaned) * len(cleaned):
        guard += 1
        clipped = False
        for i, current in enumerate(available):
            previous = available[i - 1]
            following = available[(i + 1) % len(available)]
            a, b, c = cleaned[previous], cleaned[current], cleaned[following]
            if not _is_convex(a, b, c):
                continue
            if any(
                _point_in_triangle(cleaned[other], a, b, c)
                for other in available
                if other not in {previous, current, following}
            ):
                continue
            triangles.append((index_map[previous], index_map[current], index_map[following]))
            available.pop(i)
            clipped = True
            break
        if not clipped:
            return _fan_triangulate(points)
    if len(available) == 3:
        triangles.append(tuple(index_map[index] for index in available))
    return triangles


def _fan_triangulate(points: list[Point2]) -> list[tuple[int, int, int]]:
    return [(0, index, index + 1) for index in range(1, len(points) - 1)]


def _clean_polygon(points: list[Point2]) -> list[Point2]:
    out: list[Point2] = []
    for point in points:
        if not out or point != out[-1]:
            out.append(point)
    if len(out) >= 2 and out[0] == out[-1]:
        out.pop()
    return out


def _signed_area(points: list[Point2]) -> float:
    area = 0.0
    for index, point in enumerate(points):
        nxt = points[(index + 1) % len(points)]
        area += point[0] * nxt[1] - nxt[0] * point[1]
    return area / 2.0


def _is_convex(a: Point2, b: Point2, c: Point2) -> bool:
    return ((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) > 1e-9


def _point_in_triangle(p: Point2, a: Point2, b: Point2, c: Point2) -> bool:
    def sign(p1: Point2, p2: Point2, p3: Point2) -> float:
        return (p1[0] - p3[0]) * (p2[1] - p3[1]) - (p2[0] - p3[0]) * (p1[1] - p3[1])

    d1 = sign(p, a, b)
    d2 = sign(p, b, c)
    d3 = sign(p, c, a)
    has_neg = d1 < -1e-9 or d2 < -1e-9 or d3 < -1e-9
    has_pos = d1 > 1e-9 or d2 > 1e-9 or d3 > 1e-9
    return not (has_neg and has_pos)


def _polygon_centroid(points: list[Point2]) -> Point2:
    area = _signed_area(points)
    if abs(area) < 1e-9:
        return (
            sum(point[0] for point in points) / len(points),
            sum(point[1] for point in points) / len(points),
        )
    cx = 0.0
    cy = 0.0
    for index, point in enumerate(points):
        nxt = points[(index + 1) % len(points)]
        cross = point[0] * nxt[1] - nxt[0] * point[1]
        cx += (point[0] + nxt[0]) * cross
        cy += (point[1] + nxt[1]) * cross
    scale = 1.0 / (6.0 * area)
    return cx * scale, cy * scale


def _rgba_from_rgb_int(value: int, opacity: float) -> tuple[float, float, float, float]:
    red = ((value >> 16) & 0xFF) / 255.0
    green = ((value >> 8) & 0xFF) / 255.0
    blue = (value & 0xFF) / 255.0
    return red, green, blue, max(0.0, min(1.0, float(opacity)))


def _room_id_for_point(
    block_room_ids: dict[tuple[str, str], int],
    floor: BuildingGraphFloor,
    point: Point2,
) -> int | None:
    for block in floor.blocks:
        if _point_in_polygon(point, block.outline):
            return block_room_ids.get((floor.id, block.id))
    candidates: list[tuple[float, int]] = []
    for block in floor.blocks:
        room_id = block_room_ids.get((floor.id, block.id))
        if room_id is None or len(block.outline) < 3:
            continue
        center = _polygon_centroid(block.outline)
        candidates.append((math.dist(point, center), room_id))
    return min(candidates, default=(0.0, None), key=lambda item: item[0])[1]


def _point_in_polygon(point: Point2, polygon: list[Point2]) -> bool:
    if len(polygon) < 3:
        return False
    x, y = point
    inside = False
    for index, first in enumerate(polygon):
        second = polygon[(index + 1) % len(polygon)]
        x1, y1 = first
        x2, y2 = second
        cross = (x - x1) * (y2 - y1) - (y - y1) * (x2 - x1)
        if (
            abs(cross) < 1e-8
            and min(x1, x2) - 1e-8 <= x <= max(x1, x2) + 1e-8
            and min(y1, y2) - 1e-8 <= y <= max(y1, y2) + 1e-8
        ):
            return True
        if (y1 > y) != (y2 > y):
            x_intersection = (x2 - x1) * (y - y1) / (y2 - y1 + 1e-300) + x1
            if x < x_intersection:
                inside = not inside
    return inside
