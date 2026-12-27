"""Compatibility exports for topology-guided evacuation simulation.

The implementation now lives under ``pf_evac.shortest_path`` and ``pf_evac.ca_simulation``.
This module remains as the old public import path used by ``pf_core`` and the
API layer.
"""
from __future__ import annotations

from pf_evac.ca_simulation import (
    BlockParallelCAExecutor,
    analyze_parallel_phase,
    run_parallel_scan,
    simulate_parallel,
    spawn_parallel_from_points,
    spawn_parallel_random,
)
from pf_evac.data_structure import (
    Block,
    BlockBounds,
    BlockCell,
    BlockGrid,
    BlockRuntime,
    BufferGrid,
    CellAction,
    ConnectGrid,
    DirectedSegmentAction,
    DirectedTopologyLink,
    EvacBlock,
    EvacuationNetwork,
    Network,
    NetworkEdge,
    NetworkEdgeSegment,
    NetworkNode,
    ParallelAgent,
    ParallelBufferItem,
    ParallelCell,
    ParallelConnector,
    ParallelPlan,
    ParallelRegionRuntime,
    ParallelSimulationResult,
    PathPoint,
    PhaseThresholds,
    SharedNodeSchedule,
)
from pf_evac.shortest_path import build_parallel_plan, compute_node_distances
from pf_evac.shortest_path.graph import NEIGHBORS_8

__all__ = [
    "Block",
    "BlockBounds",
    "BlockCell",
    "BlockGrid",
    "BlockRuntime",
    "BufferGrid",
    "CellAction",
    "ConnectGrid",
    "DirectedSegmentAction",
    "DirectedTopologyLink",
    "EvacBlock",
    "EvacuationNetwork",
    "Network",
    "NEIGHBORS_8",
    "NetworkEdge",
    "NetworkEdgeSegment",
    "NetworkNode",
    "ParallelAgent",
    "ParallelBufferItem",
    "ParallelCell",
    "ParallelConnector",
    "ParallelPlan",
    "ParallelRegionRuntime",
    "ParallelSimulationResult",
    "PathPoint",
    "PhaseThresholds",
    "SharedNodeSchedule",
    "analyze_parallel_phase",
    "BlockParallelCAExecutor",
    "build_parallel_plan",
    "compute_node_distances",
    "run_parallel_scan",
    "simulate_parallel",
    "spawn_parallel_from_points",
    "spawn_parallel_random",
]
