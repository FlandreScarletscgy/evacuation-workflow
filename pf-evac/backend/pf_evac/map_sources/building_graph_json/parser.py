"""Parser for floor/block/node/edge structured building JSON files."""

from __future__ import annotations

import json
from typing import Any, Iterable

from .model import (
    BuildingGraphBlock,
    BuildingGraphEdge,
    BuildingGraphFloor,
    BuildingGraphMap,
    BuildingGraphNode,
    BuildingGraphPassage,
    Point2,
)


DEFAULT_FLOOR_NAMES: tuple[str, ...] | None = None


def looks_like_building_graph_json(text: str) -> bool:
    """Return whether the JSON has the expected structured building shape."""
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return False
    building = payload.get("building") if isinstance(payload, dict) else None
    return (
        isinstance(building, dict)
        and isinstance(building.get("floorList"), list)
        and isinstance(building.get("passageList", []), list)
    )


def parse_building_graph_json(
    text: str,
    *,
    floor_names: Iterable[str] | None = DEFAULT_FLOOR_NAMES,
) -> BuildingGraphMap:
    """Parse the structured building JSON and keep the requested floors only."""
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("JSON 格式无效") from exc

    building = payload.get("building") if isinstance(payload, dict) else None
    if not isinstance(building, dict):
        raise ValueError("缺少 building 对象")

    raw_floors = building.get("floorList")
    if not isinstance(raw_floors, list) or not raw_floors:
        raise ValueError("building.floorList 为空")

    requested = {str(name) for name in floor_names} if floor_names is not None else None
    selected = [
        floor for floor in raw_floors
        if requested is None
        or str(floor.get("floorName") or floor.get("floorID") or "") in requested
    ]
    if not selected:
        raise ValueError("未找到可加载的楼层")

    base_height = _floor_height(selected[0], 0.0)
    floors = [
        _parse_floor(floor, z=_floor_height(floor, base_height) - base_height)
        for floor in selected
    ]
    node_ids = {node.id for floor in floors for node in floor.nodes}
    passages = [
        _parse_passage(item)
        for item in building.get("passageList", []) or []
        if isinstance(item, dict)
        and str(item.get("startNodeID")) in node_ids
        and str(item.get("endNodeID")) in node_ids
    ]

    return BuildingGraphMap(
        building_id=str(building.get("buildingID") or ""),
        building_name=str(building.get("buildingName") or ""),
        building_position=str(building.get("buildingPosition") or ""),
        floors=floors,
        passages=passages,
        source_floor_count=len(raw_floors),
    )


def _parse_floor(item: dict[str, Any], *, z: float) -> BuildingGraphFloor:
    floor_id = str(item.get("floorID") or item.get("floorName") or "")
    floor_name = str(item.get("floorName") or floor_id)
    return BuildingGraphFloor(
        id=floor_id,
        name=floor_name,
        z=float(z),
        outline=_points(item.get("floorOutline")),
        blocks=[
            _parse_block(block)
            for block in item.get("blockList", []) or []
            if isinstance(block, dict)
        ],
        nodes=[
            _parse_node(node)
            for node in item.get("nodeList", []) or []
            if isinstance(node, dict)
        ],
        edges=[
            _parse_edge(edge)
            for edge in item.get("edgeList", []) or []
            if isinstance(edge, dict)
        ],
    )


def _parse_block(item: dict[str, Any]) -> BuildingGraphBlock:
    link_edges = item.get("linkEdgeList") or []
    if isinstance(link_edges, str):
        link_edges = [link_edges]
    return BuildingGraphBlock(
        id=str(item.get("blockID") or ""),
        name=str(item.get("blockName") or item.get("blockID") or ""),
        outline=_points(item.get("blockOutline")),
        rgb=_optional_int(item.get("blockRGB")),
        opacity=_optional_float(item.get("blockOpacity")),
        link_edge_ids=[str(edge_id) for edge_id in link_edges if edge_id],
    )


def _parse_node(item: dict[str, Any]) -> BuildingGraphNode:
    node_type = item.get("nodeType") if isinstance(item.get("nodeType"), dict) else {}
    return BuildingGraphNode(
        id=str(item.get("nodeID") or ""),
        name=str(item.get("nodeName") or item.get("nodeID") or ""),
        position=_point(item.get("nodePosition")),
        type1=str(node_type.get("type1")) if node_type.get("type1") is not None else None,
        rgb=_optional_int(item.get("nodeRGB")),
        visible=bool(item.get("nodeVisible", True)),
    )


def _parse_edge(item: dict[str, Any]) -> BuildingGraphEdge:
    return BuildingGraphEdge(
        id=str(item.get("edgeID") or ""),
        start_node_id=str(item.get("startNodeID") or ""),
        end_node_id=str(item.get("endNodeID") or ""),
        edge_type=str(item.get("edgeType")) if item.get("edgeType") is not None else None,
        length=_optional_float(item.get("edgeLength")),
        width=_optional_float(item.get("edgeWidth")),
    )


def _parse_passage(item: dict[str, Any]) -> BuildingGraphPassage:
    return BuildingGraphPassage(
        id=str(item.get("passageID") or ""),
        start_node_id=str(item.get("startNodeID") or ""),
        end_node_id=str(item.get("endNodeID") or ""),
        passage_type=str(item.get("passageType") or ""),
        length=_optional_float(item.get("passageLength")),
        width=_optional_float(item.get("passageWidth")),
    )


def _floor_height(item: dict[str, Any], fallback: float) -> float:
    value = _optional_float(item.get("floorHeight"))
    return fallback if value is None else value


def _points(value: Any) -> list[Point2]:
    if not isinstance(value, list):
        return []
    out: list[Point2] = []
    for item in value:
        try:
            out.append(_point(item))
        except ValueError:
            continue
    if len(out) >= 2 and out[0] == out[-1]:
        out.pop()
    return out


def _point(value: Any) -> Point2:
    if not isinstance(value, list) or len(value) < 2:
        raise ValueError("point requires [x, y]")
    return float(value[0]), float(value[1])


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
