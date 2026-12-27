"""Data model for structured building graph JSON sources."""

from __future__ import annotations

from dataclasses import dataclass, field


Point2 = tuple[float, float]


@dataclass(frozen=True)
class BuildingGraphBlock:
    id: str
    name: str
    outline: list[Point2]
    rgb: int | None = None
    opacity: float | None = None
    link_edge_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class BuildingGraphNode:
    id: str
    name: str
    position: Point2
    type1: str | None = None
    rgb: int | None = None
    visible: bool = True


@dataclass(frozen=True)
class BuildingGraphEdge:
    id: str
    start_node_id: str
    end_node_id: str
    edge_type: str | None = None
    length: float | None = None
    width: float | None = None


@dataclass(frozen=True)
class BuildingGraphFloor:
    id: str
    name: str
    z: float
    outline: list[Point2]
    blocks: list[BuildingGraphBlock] = field(default_factory=list)
    nodes: list[BuildingGraphNode] = field(default_factory=list)
    edges: list[BuildingGraphEdge] = field(default_factory=list)


@dataclass(frozen=True)
class BuildingGraphPassage:
    id: str
    start_node_id: str
    end_node_id: str
    passage_type: str
    length: float | None = None
    width: float | None = None


@dataclass(frozen=True)
class BuildingGraphMap:
    building_id: str
    building_name: str
    building_position: str
    floors: list[BuildingGraphFloor]
    passages: list[BuildingGraphPassage]
    source_floor_count: int

    @property
    def node_ids(self) -> set[str]:
        return {node.id for floor in self.floors for node in floor.nodes}

