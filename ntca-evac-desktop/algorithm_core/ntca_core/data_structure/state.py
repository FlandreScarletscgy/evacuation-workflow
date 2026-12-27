"""仿真计划、结果和相变阈值模型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .agent import PathPoint
from .block import BlockGrid, BlockRuntime, EvacBlock, ParallelCell
from .connector import BufferGrid, CellAction, ConnectGrid
from .network import DirectedTopologyLink, EvacuationNetwork, SharedNodeSchedule


@dataclass(init=False)
class ParallelPlan:
    """仿真前构建出的只读计划。"""

    grid_size: float
    blocks: dict[str, EvacBlock]
    block_runtimes: dict[str, BlockRuntime]
    buffer_grids: dict[str, BufferGrid]
    network: EvacuationNetwork
    cells: dict[str, ParallelCell]
    cell_keys_by_block: dict[str, list[str]]
    block_grids: dict[str, BlockGrid]
    neighbors: dict[str, list[tuple[str, float]]]
    node_distances: dict[str, float]
    directed_links: list[DirectedTopologyLink]
    shared_node_schedules: list[SharedNodeSchedule]
    connect_grids: dict[str, ConnectGrid]
    static_fields: dict[str, dict[str, float]]
    move_options: dict[str, tuple[tuple[str, ...], ...]]
    cell_actions: dict[str, CellAction]
    transfer_actions: dict[str, CellAction]
    exit_node_ids: list[str]
    paper_mode: bool
    delta_t_s: float
    move_weights: dict[str, tuple[tuple[float, ...], ...]]
    floor_priority: float
    configured_seed: int | None

    def __init__(
        self,
        grid_size: float,
        blocks: dict[str, EvacBlock],
        block_runtimes: dict[str, BlockRuntime],
        buffer_grids: dict[str, BufferGrid],
        network: EvacuationNetwork,
        cells: dict[str, ParallelCell],
        cell_keys_by_block: dict[str, list[str]] | None = None,
        block_grids: dict[str, BlockGrid] | None = None,
        neighbors: dict[str, list[tuple[str, float]]] | None = None,
        node_distances: dict[str, float] | None = None,
        directed_links: list[DirectedTopologyLink] | None = None,
        shared_node_schedules: list[SharedNodeSchedule] | None = None,
        connect_grids: dict[str, ConnectGrid] | None = None,
        static_fields: dict[str, dict[str, float]] | None = None,
        move_options: dict[str, tuple[tuple[str, ...], ...]] | None = None,
        cell_actions: dict[str, CellAction] | None = None,
        transfer_actions: dict[str, CellAction] | None = None,
        exit_node_ids: list[str] | None = None,
        paper_mode: bool = False,
        delta_t_s: float = 1.0,
        move_weights: dict[str, tuple[tuple[float, ...], ...]] | None = None,
        floor_priority: float = 0.5,
        configured_seed: int | None = None,
        *,
        cells_by_region: dict[str, list[str]] | None = None,
        region_runtimes: dict[str, BlockGrid] | None = None,
        connectors: dict[str, ConnectGrid] | None = None,
        region_distance_fields: dict[str, dict[str, float]] | None = None,
    ) -> None:
        if cell_keys_by_block is None:
            cell_keys_by_block = cells_by_region
        if block_grids is None:
            block_grids = region_runtimes
        if connect_grids is None:
            connect_grids = connectors
        if static_fields is None:
            static_fields = region_distance_fields
        if cell_keys_by_block is None:
            raise TypeError("ParallelPlan requires cell_keys_by_block")
        if block_grids is None:
            raise TypeError("ParallelPlan requires block_grids")
        if neighbors is None:
            raise TypeError("ParallelPlan requires neighbors")
        if node_distances is None:
            raise TypeError("ParallelPlan requires node_distances")
        if directed_links is None:
            raise TypeError("ParallelPlan requires directed_links")
        if shared_node_schedules is None:
            raise TypeError("ParallelPlan requires shared_node_schedules")
        if connect_grids is None:
            raise TypeError("ParallelPlan requires connect_grids")
        if static_fields is None:
            raise TypeError("ParallelPlan requires static_fields")
        if move_options is None:
            raise TypeError("ParallelPlan requires move_options")
        if cell_actions is None:
            raise TypeError("ParallelPlan requires cell_actions")
        if transfer_actions is None:
            raise TypeError("ParallelPlan requires transfer_actions")
        if exit_node_ids is None:
            raise TypeError("ParallelPlan requires exit_node_ids")

        self.grid_size = grid_size
        self.blocks = blocks
        self.block_runtimes = block_runtimes
        self.buffer_grids = buffer_grids
        self.network = network
        self.cells = cells
        self.cell_keys_by_block = cell_keys_by_block
        self.block_grids = block_grids
        self.neighbors = neighbors
        self.node_distances = node_distances
        self.directed_links = directed_links
        self.shared_node_schedules = shared_node_schedules
        self.connect_grids = connect_grids
        self.static_fields = static_fields
        self.move_options = move_options
        self.cell_actions = cell_actions
        self.transfer_actions = transfer_actions
        self.exit_node_ids = exit_node_ids
        self.paper_mode = paper_mode
        self.delta_t_s = delta_t_s
        self.move_weights = move_weights or {}
        self.floor_priority = floor_priority
        self.configured_seed = configured_seed

    @property
    def cells_by_region(self) -> dict[str, list[str]]:
        return self.cell_keys_by_block

    @property
    def region_runtimes(self) -> dict[str, BlockGrid]:
        return self.block_grids

    @property
    def connectors(self) -> dict[str, ConnectGrid]:
        return self.connect_grids

    @property
    def region_distance_fields(self) -> dict[str, dict[str, float]]:
        return self.static_fields


@dataclass
class ParallelSimulationResult:
    """一次仿真的结果和统计序列。"""

    grid_size: float
    steps: int
    initial_count: int
    evac_time: int
    paths: dict[int, list[PathPoint]]
    exit_steps: dict[int, int]
    per_step: list[dict[str, float | int]]
    directed_edges: int
    buffer_transfers: int
    max_buffered: int
    region_series: list[dict[str, dict[str, float | int]]]
    connector_series: list[dict[str, dict[str, int]]]
    summary: dict[str, Any]
    phase_analysis: dict[str, Any]
    compute_seconds: float = 0.0
    state_matrix_series: list[dict[str, list[list[int]]]] = field(default_factory=list)
    shared_node_schedules: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class PhaseThresholds:
    """结果分类使用的阈值。"""

    density_critical: float = 0.35
    density_blocked: float = 0.60
    blocked_ratio_critical: float = 0.25
    blocked_ratio_blocked: float = 0.55
    queue_ratio_critical: float = 0.10
    queue_ratio_blocked: float = 0.35
    tail_window: int = 5
