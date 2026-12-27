"""疏散拓扑网络模型。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class NetworkNode:
    """拓扑节点，类型通常为 shared、exit 或 other。"""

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
        """兼容编译载荷中的 region 命名。"""
        return self.block_ids


@dataclass(frozen=True)
class NetworkEdgeSegment:
    """拓扑边落在某个 Block 内的一段格点序列。"""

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
    """无向拓扑边及其经过的 Block 片段。"""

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
    """用于确定疏散方向的拓扑网络。"""

    nodes: dict[str, NetworkNode]
    edges: dict[str, NetworkEdge]
    adjacency: dict[str, tuple[str, ...]]
    exit_node_ids: tuple[str, ...]
    node_distance_to_exit: dict[str, float]


Network = EvacuationNetwork


@dataclass(frozen=True)
class DirectedTopologyLink:
    """按出口距离定向后的拓扑边摘要。"""

    edge_id: str
    upstream_node_id: str
    downstream_node_id: str
    upstream_distance: float
    downstream_distance: float
    segment_count: int


@dataclass(frozen=True)
class _DirectedRoute:
    """内部使用的有向路线，保留完整片段顺序。"""

    edge_id: str
    upstream_node_id: str
    downstream_node_id: str
    upstream_distance: float
    downstream_distance: float
    segments: tuple[tuple[str, tuple[str, ...]], ...]


@dataclass(frozen=True)
class SharedNodeSchedule:
    """共享节点缓存调度信息。"""

    node_id: str
    distance_to_exit: float
    upstream_edge_ids: tuple[str, ...]
    downstream_edge_ids: tuple[str, ...]
    upstream_region_ids: tuple[str, ...]
    downstream_region_ids: tuple[str, ...]
    transfer_action_ids: tuple[str, ...]
