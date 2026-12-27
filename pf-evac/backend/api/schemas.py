"""API 请求/响应模型（pydantic）。

前后端之间的数据契约。所有从前端进入的数据都经 pydantic 校验，
避免未经验证的输入进入核心层。
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# 响应模型
# ---------------------------------------------------------------------------

class StatsResponse(BaseModel):
    """实体计数（加载后返回，供前端展示与自检）。"""
    floors: int
    verts: int
    nodes: int
    edges: int
    navmesh: int
    doors: int
    occupants: int
    node_colors: int


class FloorInfo(BaseModel):
    id: int
    name: str
    z: float


class DisplayLayerInfo(BaseModel):
    id: str
    name: str
    z: float
    z_min: float
    z_max: float
    z_tolerance: float
    vertex_count: int
    raw_floor_id: int | None = None
    source: str = "geometry"


class VertOut(BaseModel):
    id: int
    x: float
    y: float
    z: float


class EdgeOut(BaseModel):
    id: int
    type: str
    v1: int
    v2: int
    node_id: int | None = None


class NavTriOut(BaseModel):
    id: int
    node_id: int
    v1: int
    v2: int
    v3: int


class DoorOut(BaseModel):
    id: int
    door_node_id: int
    width: float
    n1: int
    n2: int | None = None
    is_exit: bool


class StairSpecOut(BaseModel):
    id: int
    node_id: int
    riser: float | None = None
    tread: float | None = None


class SourceNodeOut(BaseModel):
    id: str
    type: str
    source_type: str = ""
    label: str
    x: float
    y: float
    z: float
    floor_id: str = ""
    floor_name: str = ""


class LoadResponse(BaseModel):
    """加载地图后的完整几何数据（一次性下发，前端缓存）。"""
    session_id: str
    map_name: str = ""
    stats: StatsResponse
    floors: list[FloorInfo]
    raw_floors: list[FloorInfo] = Field(default_factory=list)
    display_layers: list[DisplayLayerInfo] = Field(default_factory=list)
    bounds: dict[str, float]  # minX maxX minY maxY（当前楼层）
    # 几何（扁平数组，前端直接绘制）
    verts: list[VertOut]
    edges: list[EdgeOut]
    navmesh: list[NavTriOut]
    doors: list[DoorOut]
    stairs: list[int] = Field(default_factory=list)
    stair_specs: list[StairSpecOut] = Field(default_factory=list)
    source_nodes: list[SourceNodeOut] = Field(default_factory=list)
    # 每房间颜色（room_id -> [r,g,b,a]）
    node_colors: dict[int, list[float]]
    source_sha256: str = ""
    formal_annotation_available: bool = False
    formal_annotation_error: str | None = None


class GridCellOut(BaseModel):
    c: int
    r: int
    cx: float
    cy: float
    z: float
    room_id: int


class GridResponse(BaseModel):
    grid_size: float
    count: int
    cells: list[GridCellOut]


class DistanceFieldResponse(BaseModel):
    grid_size: float
    max_distance: float
    # key "c,r,room_id" -> 距离
    field: dict[str, float]
    reachable: int


class PointOut(BaseModel):
    x: float
    y: float


class RegionSplitRequest(BaseModel):
    """Create a grid-based A/B split for a room or current leaf region."""
    session_id: str = Field(..., min_length=8, max_length=64)
    grid_size: float = Field(0.5, ge=0.2, le=5.0)
    room_id: int
    axis: str = Field(..., pattern="^(vertical|horizontal)$")
    position: float
    parent_region_id: str | None = Field(None, max_length=160)
    target_cell_keys: list[str] | None = None


class SubRegionOut(BaseModel):
    id: str
    label: str
    color: tuple[float, float, float]
    cell_count: int
    cell_keys: list[str]


class DivisionOut(BaseModel):
    id: str
    room_id: int
    grid_size: float
    axis: str
    position: float
    line_start: PointOut
    line_end: PointOut
    sub_regions: list[SubRegionOut]
    balance_delta: int
    snapped_to_balance: bool
    parent_region_id: str | None = None
    parent_cell_keys: list[str] = Field(default_factory=list)


class DivisionResponse(BaseModel):
    division: DivisionOut


class RegionsListResponse(BaseModel):
    divisions: list[DivisionOut]


class TopologyNodeOut(BaseModel):
    id: str
    type: str
    label: str
    x: float
    y: float
    binding: dict[str, Any]
    auto: bool = False


class TopologyNodesResponse(BaseModel):
    nodes: list[TopologyNodeOut]


class TopologyEdgeOut(BaseModel):
    id: str
    from_node_id: str
    to_node_id: str
    grid_size: float
    routing: str = "auto"
    points: list[PointOut]
    cell_keys: list[str]
    distance: float
    manual_waypoints: list[PointOut] = Field(default_factory=list)


class TopologyEdgesResponse(BaseModel):
    edges: list[TopologyEdgeOut]


class TopologyNodeCreateRequest(BaseModel):
    session_id: str = Field(..., min_length=8, max_length=64)
    grid_size: float = Field(0.5, ge=0.2, le=5.0)
    type: str = Field("other", pattern="^(other|transition)$")
    label: str | None = Field(None, max_length=80)
    x: float
    y: float
    binding: dict[str, Any]


class TopologyNodeMoveRequest(BaseModel):
    session_id: str = Field(..., min_length=8, max_length=64)
    grid_size: float = Field(0.5, ge=0.2, le=5.0)
    x: float
    y: float


class TopologyConnectorOverridesRequest(BaseModel):
    session_id: str = Field(..., min_length=8, max_length=64)
    grid_size: float = Field(0.5, ge=0.2, le=5.0)
    overrides: dict[str, list[str]] = Field(default_factory=dict)


class TopologyEdgeRequest(BaseModel):
    session_id: str = Field(..., min_length=8, max_length=64)
    grid_size: float = Field(0.5, ge=0.2, le=5.0)
    from_node_id: str = Field(..., min_length=1, max_length=120)
    to_node_id: str = Field(..., min_length=1, max_length=120)
    routing: str = Field("auto", pattern="^(auto|direct)$")


class TopologyManualEdgeRequest(TopologyEdgeRequest):
    waypoints: list[PointOut] = Field(default_factory=list, max_length=120)


class TopologyCompileRequest(BaseModel):
    session_id: str = Field(..., min_length=8, max_length=64)
    grid_size: float = Field(0.5, ge=0.2, le=5.0)


class CompiledRegionOut(BaseModel):
    id: str
    label: str
    room_id: int
    grid_size: float
    source: str
    cell_count: int
    division_id: str | None = None
    sub_region_id: str | None = None


class CompiledTopologyNodeOut(BaseModel):
    id: str
    type: str
    source_type: str
    label: str
    x: float
    y: float
    region_ids: list[str]
    cell_key: str | None = None


class CompiledTopologyEdgeSegmentOut(BaseModel):
    id: str
    region_id: str
    cell_count: int
    cell_keys: list[str]


class CompiledTopologyEdgeOut(BaseModel):
    id: str
    from_node_id: str
    to_node_id: str
    grid_size: float
    distance: float
    region_ids: list[str]
    cell_keys_count: int
    segments: list[CompiledTopologyEdgeSegmentOut]


class CompiledRegionCellOut(BaseModel):
    key: str
    c: int
    r: int
    local_c: int
    local_r: int
    cx: float
    cy: float
    z: float = 0.0


class CompiledRegionRuntimeOut(BaseModel):
    region_id: str
    room_id: int
    grid_size: float
    origin_c: int
    origin_r: int
    cols: int
    rows: int
    walkable_matrix: list[list[int]] = Field(default_factory=list)
    cell_key_matrix: list[list[str | None]] = Field(default_factory=list)
    cell_count: int
    cell_keys: list[str]
    cells: list[CompiledRegionCellOut]


class CompiledObstacleOverlayOut(BaseModel):
    region_id: str
    room_id: int
    label: str
    parent_region_id: str | None = None
    reason: str
    cell_count: int
    mapped_cell_count: int
    protected_cell_count: int = 0
    cell_keys: list[str] = Field(default_factory=list)
    mapped_parent_cell_keys: list[str] = Field(default_factory=list)
    cells: list[CompiledRegionCellOut] = Field(default_factory=list)


class CompiledConnectorOut(BaseModel):
    id: str
    node_id: str
    node_type: str
    region_id: str
    role: str
    cell_keys: list[str]
    anchor_cell_key: str | None = None
    cell_count: int
    capacity_per_step: int
    door_id: int | None = None
    door_width: float | None = None


class CompiledConnectorLinkOut(BaseModel):
    edge_id: str
    from_node_id: str
    to_node_id: str
    from_connector_id: str
    to_connector_id: str
    from_region_id: str
    to_region_id: str
    segment_count: int


class TopologyCompileIssueOut(BaseModel):
    severity: str
    code: str
    message: str
    node_id: str | None = None
    edge_id: str | None = None
    region_id: str | None = None


class TopologyCompileResponse(BaseModel):
    ok: bool
    grid_size: float
    region_granularity: str
    display_layers: list[DisplayLayerInfo] = Field(default_factory=list)
    stairs: list[int] = Field(default_factory=list)
    stats: dict[str, int]
    exit_node_ids: list[str]
    regions: list[CompiledRegionOut]
    nodes: list[CompiledTopologyNodeOut]
    edges: list[CompiledTopologyEdgeOut]
    region_runtimes: list[CompiledRegionRuntimeOut] = Field(default_factory=list)
    obstacle_overlays: list[CompiledObstacleOverlayOut] = Field(default_factory=list)
    connectors: list[CompiledConnectorOut] = Field(default_factory=list)
    connector_links: list[CompiledConnectorLinkOut] = Field(default_factory=list)
    adjacency: dict[str, list[str]]
    issues: list[TopologyCompileIssueOut]


class AnnotationSaveRequest(BaseModel):
    session_id: str = Field(..., min_length=8, max_length=64)


class AnnotationResponse(BaseModel):
    map_name: str
    annotation_file: str
    regions: list[DivisionOut]
    topology_nodes: list[TopologyNodeOut]
    topology_edges: list[TopologyEdgeOut]
    formal_version: str = "2.0.0"
    formal_annotation_file: str = ""
    formal_annotation_error: str | None = None


class FormalAnnotationResponse(BaseModel):
    filename: str
    annotation: dict[str, Any]
    source_sha256: str
    valid: bool = True
    error: str | None = None


class FormalCompileRequest(BaseModel):
    session_id: str = Field(..., min_length=8, max_length=64)
    parameters: dict[str, Any] | None = None


class SimulateRequest(BaseModel):
    """疏散模拟请求。"""
    session_id: str = Field(..., min_length=8, max_length=64)
    grid_size: float = Field(0.5, ge=0.2, le=5.0)
    spawn_mode: str = Field("random", pattern="^(random|occupants)$")
    count: int | None = Field(None, ge=1)  # random 模式必填
    max_steps: int = Field(500, ge=10, le=5000)
    seed: int | None = None


class SimulationResponse(BaseModel):
    """疏散模拟结果（供前端时间轴回放）。"""
    grid_size: float
    steps: int
    initial_count: int
    evac_time: int  # -1 表示未完成
    compute_seconds: float = 0.0
    # paths: agent_id -> [(cx, cy), ...]
    paths: dict[int, list[tuple[float, float]]]
    # exit_steps: agent_id -> 到达出口的步索引；-1 未疏散
    exit_steps: dict[int, int]
    # 每步统计
    per_step: list[dict[str, float | int]]


class ParallelSimulateRequest(BaseModel):
    """Topology-driven parallel CA simulation request."""
    session_id: str = Field(..., min_length=8, max_length=64)
    grid_size: float = Field(0.5, ge=0.2, le=5.0)
    spawn_mode: str = Field("occupants", pattern="^(random|occupants)$")
    count: int | None = Field(None, ge=1)
    max_steps: int = Field(500, ge=1, le=5000)
    seed: int | None = None
    parallel_workers: int | None = Field(None, ge=1, le=128)
    include_paths: bool = True
    include_detail_series: bool = True
    include_state_matrices: bool = False


class ParallelSimulationResponse(BaseModel):
    """Topology-driven parallel CA result."""
    grid_size: float
    steps: int
    initial_count: int
    evac_time: int
    compute_seconds: float = 0.0
    # Buffered agents have no physical cell, so their replay point is (null, null).
    paths: dict[int, list[tuple[float | None, float | None]]]
    exit_steps: dict[int, int]
    per_step: list[dict[str, float | int]]
    directed_edges: int
    buffer_transfers: int
    max_buffered: int
    region_series: list[dict[str, dict[str, float | int]]] = Field(default_factory=list)
    connector_series: list[dict[str, dict[str, int]]] = Field(default_factory=list)
    state_matrix_series: list[dict[str, list[list[int]]]] = Field(default_factory=list)
    shared_node_schedules: list[dict[str, Any]] = Field(default_factory=list)
    summary: dict[str, float | int] = Field(default_factory=dict)
    phase_analysis: dict[str, Any] = Field(default_factory=dict)


class ParallelScanRequest(BaseModel):
    """Batch scan request for phase-transition experiments."""
    session_id: str = Field(..., min_length=8, max_length=64)
    grid_size: float = Field(0.5, ge=0.2, le=5.0)
    spawn_mode: str = Field("random", pattern="^(random|occupants)$")
    counts: list[int] = Field(..., min_length=1, max_length=20)
    seeds: list[int] = Field(..., min_length=1, max_length=20)
    max_steps: int = Field(500, ge=1, le=5000)
    parallel_workers: int | None = Field(None, ge=1, le=128)


class ParallelScanResponse(BaseModel):
    """Compact batch scan result."""
    grid_size: float
    spawn_mode: str
    counts: list[int]
    seeds: list[int]
    max_steps: int
    runs: list[dict[str, Any]]
    aggregates: list[dict[str, Any]]
    stats: dict[str, int]
    timing: dict[str, float | int] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    detail: str
