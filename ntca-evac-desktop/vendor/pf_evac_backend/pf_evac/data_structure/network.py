"""Topology-network domain models."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class NetworkNode:
    id: str
    type: str
    label: str
    x: float
    y: float
    block_ids: tuple[str, ...]
    cell_key: str | None = None
    source_type: str | None = None

    @property
    def region_ids(self) -> tuple[str, ...]:
        """Compatibility alias while API payloads still call blocks regions."""
        return self.block_ids


@dataclass(frozen=True)
class NetworkEdgeSegment:
    id: str
    block_id: str
    cell_keys: tuple[str, ...]

    @property
    def region_id(self) -> str:
        return self.block_id

    @property
    def cell_count(self) -> int:
        return len(self.cell_keys)


@dataclass(frozen=True)
class NetworkEdge:
    id: str
    from_node_id: str
    to_node_id: str
    distance: float
    block_ids: tuple[str, ...]
    segments: tuple[NetworkEdgeSegment, ...]

    @property
    def region_ids(self) -> tuple[str, ...]:
        return self.block_ids

    @property
    def cell_keys(self) -> tuple[str, ...]:
        return tuple(
            key for segment in self.segments for key in segment.cell_keys
        )


@dataclass(frozen=True)
class EvacuationNetwork:
    nodes: dict[str, NetworkNode]
    edges: dict[str, NetworkEdge]
    adjacency: dict[str, tuple[str, ...]]
    exit_node_ids: tuple[str, ...]
    node_distance_to_exit: dict[str, float]


Network = EvacuationNetwork


@dataclass(frozen=True)
class DirectedTopologyLink:
    edge_id: str
    upstream_node_id: str
    downstream_node_id: str
    upstream_distance: float
    downstream_distance: float
    segment_count: int


@dataclass(frozen=True)
class _DirectedRoute:
    edge_id: str
    upstream_node_id: str
    downstream_node_id: str
    upstream_distance: float
    downstream_distance: float
    segments: tuple[tuple[str, tuple[str, ...]], ...]


@dataclass(frozen=True)
class SharedNodeSchedule:
    node_id: str
    distance_to_exit: float
    upstream_edge_ids: tuple[str, ...]
    downstream_edge_ids: tuple[str, ...]
    upstream_region_ids: tuple[str, ...]
    downstream_region_ids: tuple[str, ...]
    transfer_action_ids: tuple[str, ...]
