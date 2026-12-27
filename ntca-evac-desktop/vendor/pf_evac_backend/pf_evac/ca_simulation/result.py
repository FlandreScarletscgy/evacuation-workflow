"""CA result snapshots, statistics, and phase analysis."""

from __future__ import annotations

import math
from collections import deque
from typing import Any

from pf_evac.data_structure import (
    ParallelAgent,
    ParallelBufferItem,
    ParallelPlan,
    ParallelSimulationResult,
    PathPoint,
    PhaseThresholds,
    SharedNodeSchedule,
)


def _record_paths(
    agents: list[ParallelAgent],
    paths: dict[int, list[PathPoint]],
) -> None:
    for agent in agents:
        if agent.active:
            if agent.cell_key is None or agent.region_id is None:
                paths[agent.id].append((None, None))
            else:
                paths[agent.id].append((agent.x, agent.y))

def _region_step_stats(
    plan: ParallelPlan,
    agents: list[ParallelAgent],
) -> dict[str, dict[str, float | int]]:
    occupied_by_block: dict[str, int] = {
        block_id: 0 for block_id in plan.cell_keys_by_block
    }
    for agent in agents:
        if not agent.active or agent.region_id is None:
            continue
        occupied_by_block[agent.region_id] = occupied_by_block.get(agent.region_id, 0) + 1

    out: dict[str, dict[str, float | int]] = {}
    for block_id, cell_keys in plan.cell_keys_by_block.items():
        cells = len(cell_keys)
        occupied = occupied_by_block.get(block_id, 0)
        out[block_id] = {
            "occupied": occupied,
            "cells": cells,
            "density": occupied / cells if cells else 0.0,
        }
    return out

def _region_step_stats_from_counts(
    region_occupancy: dict[str, int],
    region_cell_counts: dict[str, int],
) -> dict[str, dict[str, float | int]]:
    out: dict[str, dict[str, float | int]] = {}
    for region_id, cells in region_cell_counts.items():
        occupied = region_occupancy.get(region_id, 0)
        out[region_id] = {
            "occupied": occupied,
            "cells": cells,
            "density": occupied / cells if cells else 0.0,
        }
    return out

def _state_matrix_snapshot(
    plan: ParallelPlan,
    agents: list[ParallelAgent],
) -> dict[str, list[list[int]]]:
    occupied_by_block: dict[str, set[str]] = {}
    for agent in agents:
        if not agent.active or agent.cell_key is None or agent.region_id is None:
            continue
        occupied_by_block.setdefault(agent.region_id, set()).add(agent.cell_key)

    out: dict[str, list[list[int]]] = {}
    for block_id, block_grid in plan.block_grids.items():
        occupied = occupied_by_block.get(block_id, set())
        matrix = [list(row) for row in block_grid.walkable_matrix]
        for row_index, row in enumerate(block_grid.cell_key_matrix):
            for col_index, cell_key in enumerate(row):
                if cell_key is not None and cell_key in occupied:
                    matrix[row_index][col_index] = 2
        out[block_id] = matrix
    return out

def _shared_node_schedule_payload(
    schedules: list[SharedNodeSchedule],
) -> list[dict[str, Any]]:
    return [
        {
            "node_id": schedule.node_id,
            "distance_to_exit": (
                None if math.isinf(schedule.distance_to_exit)
                else schedule.distance_to_exit
            ),
            "upstream_edge_ids": list(schedule.upstream_edge_ids),
            "downstream_edge_ids": list(schedule.downstream_edge_ids),
            "upstream_region_ids": list(schedule.upstream_region_ids),
            "downstream_region_ids": list(schedule.downstream_region_ids),
            "transfer_action_ids": list(schedule.transfer_action_ids),
        }
        for schedule in schedules
    ]

def _connector_snapshot(
    buffers: dict[str, deque[ParallelBufferItem]],
    entered: dict[str, int],
    dispatched: dict[str, int],
) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    action_ids = set(buffers) | set(entered) | set(dispatched)
    for action_id in sorted(action_ids):
        queue = buffers.get(action_id)
        out[action_id] = {
            "entered": entered.get(action_id, 0),
            "dispatched": dispatched.get(action_id, 0),
            "queued": len(queue) if queue is not None else 0,
            "queued_slots": (
                len({item.slot_index for item in queue})
                if queue is not None else 0
            ),
        }
    return out

def analyze_parallel_phase(
    result: ParallelSimulationResult,
    thresholds: PhaseThresholds | None = None,
) -> dict[str, Any]:
    """Classify congestion phase and select the next model family.

    The paper's fourth section names blocking phase transition and model
    selection but leaves the numeric rule open. This deterministic rule is
    intentionally transparent: it combines cell density, blocked move ratio,
    connector queues, and end-of-run stagnation.
    """
    limits = thresholds or PhaseThresholds()
    total_moves = int(result.summary.get("total_moves", 0))
    total_blocked = int(result.summary.get("total_blocked", 0))
    move_attempts = total_moves + total_blocked
    blocked_ratio = total_blocked / move_attempts if move_attempts else 0.0
    peak_region_density = float(result.summary.get("peak_region_density", 0.0))
    peak_buffered = int(result.summary.get("peak_buffered", result.max_buffered))
    queue_ratio = peak_buffered / result.initial_count if result.initial_count else 0.0

    tail = result.per_step[-limits.tail_window:] if limits.tail_window > 0 else []
    tail_stalled = bool(tail) and all(
        int(step.get("active", 0)) > 0
        and int(step.get("moved", 0)) == 0
        and int(step.get("blocked", 0)) > 0
        for step in tail
    )
    completed = result.evac_time >= 0

    blocked_score = 0
    critical_score = 0
    if peak_region_density >= limits.density_blocked:
        blocked_score += 1
    elif peak_region_density >= limits.density_critical:
        critical_score += 1
    if blocked_ratio >= limits.blocked_ratio_blocked:
        blocked_score += 1
    elif blocked_ratio >= limits.blocked_ratio_critical:
        critical_score += 1
    if queue_ratio >= limits.queue_ratio_blocked:
        blocked_score += 1
    elif queue_ratio >= limits.queue_ratio_critical:
        critical_score += 1
    if tail_stalled or not completed:
        blocked_score += 1

    if blocked_score >= 2:
        phase = "blocked"
        selected_model = "capacity_queue_parallel_ca"
    elif blocked_score or critical_score >= 2:
        phase = "critical"
        selected_model = "congestion_aware_parallel_ca"
    else:
        phase = "free_flow"
        selected_model = "topology_parallel_ca"

    return {
        "phase": phase,
        "selected_model": selected_model,
        "completed": completed,
        "tail_stalled": tail_stalled,
        "metrics": {
            "blocked_ratio": blocked_ratio,
            "peak_region_density": peak_region_density,
            "peak_buffered": peak_buffered,
            "queue_ratio": queue_ratio,
            "move_attempts": move_attempts,
            "total_moves": total_moves,
            "total_blocked": total_blocked,
        },
        "thresholds": {
            "density_critical": limits.density_critical,
            "density_blocked": limits.density_blocked,
            "blocked_ratio_critical": limits.blocked_ratio_critical,
            "blocked_ratio_blocked": limits.blocked_ratio_blocked,
            "queue_ratio_critical": limits.queue_ratio_critical,
            "queue_ratio_blocked": limits.queue_ratio_blocked,
            "tail_window": limits.tail_window,
        },
    }
