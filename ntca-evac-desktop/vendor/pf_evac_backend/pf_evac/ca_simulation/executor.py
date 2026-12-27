"""Synchronous topology-guided CA executor."""

from __future__ import annotations

import random
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from pf_evac.data_structure import ParallelAgent, ParallelBufferItem, ParallelPlan, ParallelSimulationResult, PathPoint

from .model import SynchronousCAConfig
from .proposal import (
    merge_proposal_batch,
    proposal_batches_for_step,
    resolve_parallel_workers,
    single_thread_proposals,
)
from .result import (
    _connector_snapshot,
    _record_paths,
    _region_step_stats_from_counts,
    _shared_node_schedule_payload,
    _state_matrix_snapshot,
    analyze_parallel_phase,
)
from .transfer import (
    _apply_action,
    _dispatch_action_order,
    _entry_key_for_buffer_slot,
    _pop_buffer_item,
)


class SynchronousCAExecutor:
    """Single-thread synchronous CA executor with one barrier per time step."""

    def __init__(self, plan: ParallelPlan, config: SynchronousCAConfig | None = None) -> None:
        self.plan = plan
        self.config = config or SynchronousCAConfig()

    def run(self, agents: list[ParallelAgent]) -> ParallelSimulationResult:
        return _run_synchronous_ca(
            self.plan,
            agents,
            max_steps=self.config.max_steps,
            seed=self.config.seed,
            record_state_matrices=self.config.record_state_matrices,
            record_paths=self.config.record_paths,
            record_region_series=self.config.record_region_series,
            record_connector_series=self.config.record_connector_series,
            parallel_workers=1,
        )


class BlockParallelCAExecutor:
    """Block-level CA executor with one synchronization barrier per time step."""

    def __init__(self, plan: ParallelPlan, config: SynchronousCAConfig | None = None) -> None:
        self.plan = plan
        self.config = config or SynchronousCAConfig()

    def run(self, agents: list[ParallelAgent]) -> ParallelSimulationResult:
        return _run_synchronous_ca(
            self.plan,
            agents,
            max_steps=self.config.max_steps,
            seed=self.config.seed,
            record_state_matrices=self.config.record_state_matrices,
            record_paths=self.config.record_paths,
            record_region_series=self.config.record_region_series,
            record_connector_series=self.config.record_connector_series,
            parallel_workers=self.config.parallel_workers,
        )


def simulate_parallel(
    plan: ParallelPlan,
    agents: list[ParallelAgent],
    max_steps: int = 500,
    seed: int | None = None,
    record_state_matrices: bool = False,
    record_paths: bool = True,
    record_region_series: bool = True,
    record_connector_series: bool = True,
    parallel_workers: int | None = None,
) -> ParallelSimulationResult:
    """Run the block-parallel CA executor.

    Pass ``parallel_workers=1`` to force the historical single-thread path.
    """
    executor_cls = SynchronousCAExecutor if parallel_workers == 1 else BlockParallelCAExecutor
    return executor_cls(
        plan,
        SynchronousCAConfig(
            max_steps=max_steps,
            seed=seed,
            record_state_matrices=record_state_matrices,
            record_paths=record_paths,
            record_region_series=record_region_series,
            record_connector_series=record_connector_series,
            parallel_workers=parallel_workers,
        ),
    ).run(agents)


def _run_synchronous_ca(
    plan: ParallelPlan,
    agents: list[ParallelAgent],
    max_steps: int = 500,
    seed: int | None = None,
    record_state_matrices: bool = False,
    record_paths: bool = True,
    record_region_series: bool = True,
    record_connector_series: bool = True,
    parallel_workers: int | None = 1,
) -> ParallelSimulationResult:
    """Run topology-driven parallel CA and return replay-friendly traces."""
    compute_started_at = time.perf_counter()
    rng = random.Random(seed)
    choice_seed = seed if seed is not None else rng.randrange(2**63)
    worker_count = resolve_parallel_workers(plan, parallel_workers)
    proposal_executor = (
        ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="pf-evac-block")
        if worker_count > 1 else None
    )
    parallel_block_tasks = 0
    max_steps = max(0, max_steps)
    paths: dict[int, list[PathPoint]] = (
        {agent.id: [(agent.x, agent.y)] for agent in agents}
        if record_paths else {}
    )
    exit_steps: dict[int, int] = {agent.id: -1 for agent in agents}
    agents_by_id = {agent.id: agent for agent in agents}
    buffers: dict[str, deque[ParallelBufferItem]] = {
        action_id: deque() for action_id in plan.transfer_actions
    }
    region_cell_counts = {
        block_id: len(cell_keys)
        for block_id, cell_keys in plan.cell_keys_by_block.items()
    }
    region_occupancy: dict[str, int] = {
        block_id: 0 for block_id in plan.cell_keys_by_block
    }
    cell_occupancy: dict[str, int] = {}
    active_total = 0
    physical_active = 0
    buffered_total = 0
    for agent in agents:
        if not agent.active:
            continue
        active_total += 1
        if agent.cell_key is not None and agent.region_id is not None:
            physical_active += 1
            cell_occupancy[agent.cell_key] = cell_occupancy.get(agent.cell_key, 0) + 1
            region_occupancy[agent.region_id] = region_occupancy.get(agent.region_id, 0) + 1
        elif agent.buffer_id is not None:
            buffered_total += 1

    dispatch_order = _dispatch_action_order(plan)
    cell_actions = plan.cell_actions
    move_options = plan.move_options
    plan_cells = plan.cells
    transfer_actions = plan.transfer_actions
    per_step: list[dict[str, int]] = []
    region_series: list[dict[str, dict[str, float | int]]] = []
    connector_series: list[dict[str, dict[str, int]]] = []
    state_matrix_series: list[dict[str, list[list[int]]]] = []
    total_transfers = 0
    max_buffered = 0
    total_moves = 0
    total_blocked = 0
    total_dispatched = 0
    peak_active = 0
    peak_physical_active = 0
    peak_buffered = 0
    peak_region_density = 0.0
    max_conservation_error = 0

    def decrement_cell(cell_key: str) -> None:
        count = cell_occupancy.get(cell_key, 0)
        if count <= 1:
            cell_occupancy.pop(cell_key, None)
        else:
            cell_occupancy[cell_key] = count - 1

    def increment_cell(cell_key: str) -> None:
        cell_occupancy[cell_key] = cell_occupancy.get(cell_key, 0) + 1

    try:
        for step in range(max_steps):
            if active_total <= 0:
                break

            start_occupied = frozenset(cell_occupancy)
            moving_agents = [
                agent for agent in agents
                if agent.active and agent.cell_key is not None and agent.region_id is not None
            ]

            transfers_this_step = 0
            evacuated_this_step = 0
            moves_this_step = 0
            blocked_this_step = 0
            dispatched_this_step = 0
            connector_entered: dict[str, int] = {}
            connector_dispatched: dict[str, int] = {}

            # Agents already on a target connector leave the physical region first.
            for agent in list(moving_agents):
                if agent.cell_key is None:
                    continue
                action = cell_actions.get(agent.cell_key)
                if action is None:
                    continue
                source_cell_key = agent.cell_key
                source_region_id = agent.region_id
                outcome = _apply_action(agent, action, buffers, exit_steps, step + 1)
                if outcome == "transfer":
                    decrement_cell(source_cell_key)
                    region_occupancy[source_region_id] = region_occupancy.get(source_region_id, 0) - 1
                    physical_active -= 1
                    buffered_total += 1
                    transfers_this_step += 1
                    connector_entered[action.id] = connector_entered.get(action.id, 0) + 1
                elif outcome == "exit":
                    decrement_cell(source_cell_key)
                    region_occupancy[source_region_id] = region_occupancy.get(source_region_id, 0) - 1
                    physical_active -= 1
                    active_total -= 1
                    evacuated_this_step += 1
            moving_agents = [
                agent for agent in moving_agents
                if agent.active and agent.cell_key is not None and agent.region_id is not None
            ]

            if proposal_executor is None:
                proposals, blocked = single_thread_proposals(
                    moving_agents,
                    start_occupied,
                    move_options,
                    rng,
                )
                blocked_this_step += blocked
            else:
                block_agent_views: dict[str, list[tuple[int, str]]] = {}
                for agent in moving_agents:
                    assert agent.cell_key is not None
                    assert agent.region_id is not None
                    block_agent_views.setdefault(agent.region_id, []).append(
                        (agent.id, agent.cell_key)
                    )
                batches = proposal_batches_for_step(
                    proposal_executor,
                    block_agent_views,
                    start_occupied,
                    move_options,
                    choice_seed,
                    step,
                )
                parallel_block_tasks += len(batches)
                proposals = {}
                for batch in batches:
                    merge_proposal_batch(proposals, batch)
                    blocked_this_step += batch.blocked

            moved_ids: list[int] = []
            for target_key, (agent_id, contender_count) in proposals.items():
                agent = agents_by_id[agent_id]
                target = plan_cells[target_key]
                source_cell_key = agent.cell_key
                source_region_id = agent.region_id
                if source_cell_key is not None:
                    decrement_cell(source_cell_key)
                increment_cell(target.key)
                if source_region_id is not None and source_region_id != target.region_id:
                    region_occupancy[source_region_id] = region_occupancy.get(source_region_id, 0) - 1
                    region_occupancy[target.region_id] = region_occupancy.get(target.region_id, 0) + 1
                agent.cell_key = target.key
                agent.region_id = target.region_id
                agent.x = target.cx
                agent.y = target.cy
                moved_ids.append(agent_id)
                moves_this_step += 1
                blocked_this_step += max(0, contender_count - 1)

            # Agents that reached a transfer/exit target in this CA update enter
            # buffers only after all regions have completed their local move.
            for agent_id in sorted(moved_ids):
                agent = agents_by_id[agent_id]
                if not agent.active or agent.cell_key is None:
                    continue
                action = cell_actions.get(agent.cell_key)
                if action is None:
                    continue
                source_cell_key = agent.cell_key
                source_region_id = agent.region_id
                outcome = _apply_action(agent, action, buffers, exit_steps, step + 1)
                if outcome == "transfer":
                    decrement_cell(source_cell_key)
                    region_occupancy[source_region_id] = region_occupancy.get(source_region_id, 0) - 1
                    physical_active -= 1
                    buffered_total += 1
                    transfers_this_step += 1
                    connector_entered[action.id] = connector_entered.get(action.id, 0) + 1
                elif outcome == "exit":
                    decrement_cell(source_cell_key)
                    region_occupancy[source_region_id] = region_occupancy.get(source_region_id, 0) - 1
                    physical_active -= 1
                    active_total -= 1
                    evacuated_this_step += 1
                elif outcome == "blocked":
                    blocked_this_step += 1

            # Shared-node scheduling: dispatch upstream buffers into downstream
            # entrance cells if those physical cells are free.
            for action_id in dispatch_order:
                action = transfer_actions.get(action_id)
                if action is None:
                    continue
                queue = buffers[action_id]
                capacity = action.capacity_per_step
                while capacity > 0 and queue:
                    dispatch_index = None
                    dispatch_entry_key = None
                    for index, item in enumerate(queue):
                        entry_key = _entry_key_for_buffer_slot(action, item.slot_index)
                        if entry_key is None:
                            continue
                        if entry_key in plan_cells and entry_key not in cell_occupancy:
                            dispatch_index = index
                            dispatch_entry_key = entry_key
                            break
                    if dispatch_index is None or dispatch_entry_key is None:
                        break
                    item = _pop_buffer_item(queue, dispatch_index)
                    agent = agents_by_id[item.agent_id]
                    entry = plan_cells[dispatch_entry_key]
                    agent.cell_key = entry.key
                    agent.region_id = entry.region_id
                    agent.x = entry.cx
                    agent.y = entry.cy
                    agent.buffer_id = None
                    buffered_total -= 1
                    physical_active += 1
                    increment_cell(entry.key)
                    region_occupancy[entry.region_id] = region_occupancy.get(entry.region_id, 0) + 1
                    connector_dispatched[action_id] = connector_dispatched.get(action_id, 0) + 1
                    dispatched_this_step += 1
                    capacity -= 1

            total_transfers += transfers_this_step
            total_moves += moves_this_step
            total_blocked += blocked_this_step
            total_dispatched += dispatched_this_step
            buffered_now = buffered_total
            max_buffered = max(max_buffered, buffered_now)
            evacuated_total = len(agents) - active_total
            conservation_delta = active_total - physical_active - buffered_now
            max_region_density = max(
                (
                    region_occupancy.get(region_id, 0) / cells
                    for region_id, cells in region_cell_counts.items()
                    if cells
                ),
                default=0.0,
            )
            peak_active = max(peak_active, active_total)
            peak_physical_active = max(peak_physical_active, physical_active)
            peak_buffered = max(peak_buffered, buffered_now)
            peak_region_density = max(peak_region_density, max_region_density)
            max_conservation_error = max(max_conservation_error, abs(int(conservation_delta)))
            if record_region_series:
                region_series.append(
                    _region_step_stats_from_counts(region_occupancy, region_cell_counts)
                )
            if record_connector_series:
                connector_series.append(
                    _connector_snapshot(buffers, connector_entered, connector_dispatched)
                )
            if record_state_matrices:
                state_matrix_series.append(_state_matrix_snapshot(plan, agents))
            per_step.append({
                "active": active_total,
                "physical_active": physical_active,
                "evacuated": evacuated_total,
                "buffered": buffered_now,
                "conservation_delta": conservation_delta,
                "transfers": transfers_this_step,
                "dispatched": dispatched_this_step,
                "exits": evacuated_this_step,
                "moved": moves_this_step,
                "blocked": blocked_this_step,
                "max_region_density": max_region_density,
            })
            if record_paths:
                _record_paths(agents, paths)
    finally:
        if proposal_executor is not None:
            proposal_executor.shutdown(wait=True)

    steps = len(per_step)
    evac_time = steps if active_total <= 0 else -1
    compute_seconds = max(0.0, time.perf_counter() - compute_started_at)
    summary: dict[str, float | int] = {
        "total_moves": total_moves,
        "total_blocked": total_blocked,
        "total_dispatched": total_dispatched,
        "total_transfers": total_transfers,
        "max_buffered": max_buffered,
        "peak_active": peak_active,
        "peak_physical_active": peak_physical_active,
        "peak_buffered": peak_buffered,
        "max_conservation_error": max_conservation_error,
        "peak_region_density": peak_region_density,
        "compute_seconds": compute_seconds,
        "compute_ms": compute_seconds * 1000.0,
        "steps_per_second": steps / compute_seconds if compute_seconds > 0 else 0.0,
        "parallel_workers": worker_count,
        "parallel_block_tasks": parallel_block_tasks,
    }
    result = ParallelSimulationResult(
        grid_size=plan.grid_size,
        steps=steps,
        initial_count=len(agents),
        evac_time=evac_time,
        paths=paths,
        exit_steps=exit_steps,
        per_step=per_step,
        directed_edges=len(plan.directed_links),
        buffer_transfers=total_transfers,
        max_buffered=max_buffered,
        region_series=region_series,
        connector_series=connector_series,
        state_matrix_series=state_matrix_series,
        summary=summary,
        phase_analysis={},
        compute_seconds=compute_seconds,
        shared_node_schedules=_shared_node_schedule_payload(plan.shared_node_schedules),
    )
    result.phase_analysis = analyze_parallel_phase(result)
    return result
