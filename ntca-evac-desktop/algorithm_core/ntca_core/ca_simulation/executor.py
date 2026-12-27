"""拓扑引导的同步 CA 执行器。"""

from __future__ import annotations

import random
import time
from concurrent.futures import ThreadPoolExecutor

from ntca_core.data_structure import BufferSlotState, ParallelAgent, ParallelPlan, ParallelSimulationResult, PathPoint

from .config import SynchronousCAConfig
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
    _dispatchable_buffer_slot,
    _dispatch_action_order,
    _paper_dispatch_pairs,
    _transfer_limit,
)


class SynchronousCAExecutor:
    """单线程同步 CA 执行器。"""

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
    """Block 级线程 CA 执行器，每步保持一个同步屏障。"""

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
    max_steps: int = 5000,
    seed: int | None = None,
    record_state_matrices: bool = False,
    record_paths: bool = True,
    record_region_series: bool = True,
    record_connector_series: bool = True,
    parallel_workers: int | None = None,
) -> ParallelSimulationResult:
    """运行 Block 级 CA；parallel_workers=1 时强制单线程。"""
    # 对外统一入口：线程数为 1 时走单线程执行器，其余情况允许线程池计算提案。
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


def _merge_reservations(
    plan: ParallelPlan,
    proposals: dict[str, tuple[int, int]],
    agents_by_id: dict[int, ParallelAgent],
    buffers: dict[str, list[BufferSlotState]],
    dispatch_order: list[str],
    active_blocks: set[str],
    accumulators: dict[str, float],
    occupied: dict[str, int],
    valid_cells: set[str],
    rng: random.Random,
) -> tuple[dict[str, list[str]], dict[str, int]]:
    """Reserve only floor-cache requests that actually contest a stair move."""

    counts = {"conflicts": 0, "floor_wins": 0, "stair_wins": 0}
    if not plan.paper_mode:
        return {}, counts
    stair_blocks = {block.id for block in plan.blocks.values() if block.kind == "stair"}
    floor_requests: dict[str, str] = {}
    requested: set[str] = set()
    for action_id in dispatch_order:
        buffer = plan.buffer_grids[action_id]
        if buffer.upstream_block_id in stair_blocks:
            continue
        limit = _transfer_limit(
            buffer,
            paper_mode=True,
            upstream_active=buffer.upstream_block_id in active_blocks,
            accumulator=accumulators.get(action_id, 0.0),
        )
        pairs = _paper_dispatch_pairs(
            buffer,
            buffers[action_id],
            occupied,
            valid_cells,
            limit,
            rng,
            protected_targets=frozenset(requested),
        )
        for _slot, target in pairs:
            floor_requests[target] = action_id
            requested.add(target)

    reservations: dict[str, list[str]] = {}
    for target, (agent_id, _contenders) in list(proposals.items()):
        action_id = floor_requests.get(target)
        if action_id is None or not agents_by_id[agent_id].from_stair:
            continue
        counts["conflicts"] += 1
        if rng.random() <= plan.floor_priority:
            proposals.pop(target)
            reservations.setdefault(action_id, []).append(target)
            counts["floor_wins"] += 1
        else:
            counts["stair_wins"] += 1
    return reservations, counts


def _run_synchronous_ca(
    plan: ParallelPlan,
    agents: list[ParallelAgent],
    max_steps: int = 5000,
    seed: int | None = None,
    record_state_matrices: bool = False,
    record_paths: bool = True,
    record_region_series: bool = True,
    record_connector_series: bool = True,
    parallel_workers: int | None = 1,
) -> ParallelSimulationResult:
    """运行拓扑引导 CA，并返回可回放轨迹。"""
    # 状态保留在主线程；可选线程只计算 Block 内局部提案。
    compute_started_at = time.perf_counter()
    resolved_seed = seed if seed is not None else plan.configured_seed
    if resolved_seed is None:
        resolved_seed = random.SystemRandom().randrange(2**63)
    rng = random.Random(resolved_seed)
    # 并行路径使用稳定哈希选目标，保证同样 seed 下结果可复现。
    choice_seed = resolved_seed
    worker_count = resolve_parallel_workers(plan, parallel_workers)
    proposal_executor = (
        ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="ntca-block")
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
    # buffers 是运行时缓存槽状态；ParallelPlan 中的 BufferGrid 只描述槽结构。
    buffers: dict[str, list[BufferSlotState]] = {
        buffer_id: [BufferSlotState(slot=slot) for slot in buffer_grid.slots]
        for buffer_id, buffer_grid in plan.buffer_grids.items()
    }
    region_cell_counts = {
        block_id: len(cell_keys)
        for block_id, cell_keys in plan.cell_keys_by_block.items()
    }
    region_occupancy: dict[str, int] = {
        block_id: 0 for block_id in plan.cell_keys_by_block
    }
    # cell_occupancy 只记录物理格点；在不可见缓存槽中的人员不会出现在这里。
    cell_occupancy: dict[str, int] = {}
    active_total = 0
    physical_active = 0
    buffered_total = 0
    for agent in agents:
        if not agent.active:
            continue
        active_total += 1
        # 初始人员正常应在物理格点上；这里也兼容从缓存状态恢复的输入。
        if agent.cell_key is not None and agent.region_id is not None:
            physical_active += 1
            cell_occupancy[agent.cell_key] = cell_occupancy.get(agent.cell_key, 0) + 1
            region_occupancy[agent.region_id] = region_occupancy.get(agent.region_id, 0) + 1
        elif agent.buffer_id is not None:
            slots = buffers.get(agent.buffer_id)
            slot = next((item for item in slots or [] if item.occupant_agent_id is None), None)
            if slot is None:
                raise ValueError(f"agent {agent.id} refers to a full or missing buffer {agent.buffer_id}")
            slot.occupant_agent_id = agent.id
            buffered_total += 1

    # 缓存派发顺序固定，避免不同字典遍历顺序影响仿真结果。
    dispatch_order = _dispatch_action_order(plan)
    cell_actions = plan.cell_actions
    move_options = plan.move_options
    plan_cells = plan.cells
    valid_cell_keys = set(plan_cells)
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
    block_timers = {block_id: 0.0 for block_id in plan.blocks}
    block_activations = {block_id: 0 for block_id in plan.blocks}
    capacity_accumulators = {
        action_id: 0.0
        for action_id, buffer in plan.buffer_grids.items()
        if buffer.max_flow_person_s is not None
    }
    merge_totals = {"conflicts": 0, "floor_wins": 0, "stair_wins": 0}

    def decrement_cell(cell_key: str) -> None:
        """减少一个物理格点占用计数，计数归零时删除该格点。"""
        count = cell_occupancy.get(cell_key, 0)
        if count <= 1:
            cell_occupancy.pop(cell_key, None)
        else:
            cell_occupancy[cell_key] = count - 1

    def increment_cell(cell_key: str) -> None:
        """增加一个物理格点占用计数。"""
        cell_occupancy[cell_key] = cell_occupancy.get(cell_key, 0) + 1

    try:
        for step in range(max_steps):
            if active_total <= 0:
                break

            if plan.paper_mode:
                active_blocks: set[str] = set()
                for block_id, block in plan.blocks.items():
                    timer = block_timers[block_id] + plan.delta_t_s
                    if timer + 1e-12 >= block.movement_interval_s:
                        active_blocks.add(block_id)
                        block_activations[block_id] += 1
                        timer = 0.0
                    block_timers[block_id] = timer
                for action_id in capacity_accumulators:
                    rate = plan.buffer_grids[action_id].max_flow_person_s
                    capacity_accumulators[action_id] += float(rate) * plan.delta_t_s
            else:
                active_blocks = set(plan.blocks)

            moving_agents = [
                agent for agent in agents
                if agent.active
                and agent.cell_key is not None
                and agent.region_id in active_blocks
            ]

            # 每步先处理动作格点，再同步移动其余人员。
            transfers_this_step = 0
            evacuated_this_step = 0
            moves_this_step = 0
            blocked_this_step = 0
            dispatched_this_step = 0
            connector_entered: dict[str, int] = {}
            connector_dispatched: dict[str, int] = {}

            # 已在目标连接格上的人员先离开当前物理区域。
            # 成功进入出口或缓存后，该格点会在本步局部移动前被释放。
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
            # start_occupied 是本轮局部 CA 的同步读快照；后续提案阶段只读它。
            start_occupied = frozenset(cell_occupancy)

            if proposal_executor is None and not plan.paper_mode:
                # 单线程路径直接扫描所有仍在物理格点中的人员。
                proposals, blocked = single_thread_proposals(
                    moving_agents,
                    start_occupied,
                    move_options,
                    rng,
                )
                blocked_this_step += blocked
            else:
                # 论文模式和并行路径共用稳定的 Block 提案，线程只读共享状态。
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
                    plan.move_weights if plan.paper_mode else None,
                )
                if proposal_executor is not None:
                    parallel_block_tasks += len(batches)
                proposals = {}
                for batch in batches:
                    merge_proposal_batch(proposals, batch)
                    blocked_this_step += batch.blocked

            reservations, merge_counts = _merge_reservations(
                plan,
                proposals,
                agents_by_id,
                buffers,
                dispatch_order,
                active_blocks,
                capacity_accumulators,
                cell_occupancy,
                valid_cell_keys,
                rng,
            )
            blocked_this_step += merge_counts["floor_wins"]
            for key in merge_totals:
                merge_totals[key] += merge_counts[key]

            moved_ids: list[int] = []
            # 主线程统一写回胜出的普通移动，保证同一物理格点最多接收一个人。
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

            # 本轮移动后到达转移/出口目标的人员，在所有区域移动完成后再进入缓存。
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

            # 共享节点调度：下游入口空闲时，从上游缓存派发人员。
            protected_targets = {
                target
                for targets in reservations.values()
                for target in targets
            }
            for action_id in dispatch_order:
                action = transfer_actions.get(action_id)
                if action is None:
                    continue
                slots = buffers[action_id]
                buffer_grid = plan.buffer_grids[action_id]
                capacity = min(
                    _transfer_limit(
                        buffer_grid,
                        paper_mode=plan.paper_mode,
                        upstream_active=buffer_grid.upstream_block_id in active_blocks,
                        accumulator=capacity_accumulators.get(action_id, 0.0),
                    ),
                    len(slots),
                )
                if plan.paper_mode:
                    own_reservations = tuple(reservations.get(action_id, ()))
                    pairs = _paper_dispatch_pairs(
                        buffer_grid,
                        slots,
                        cell_occupancy,
                        valid_cell_keys,
                        capacity,
                        rng,
                        reserved_targets=own_reservations,
                        protected_targets=frozenset(protected_targets - set(own_reservations)),
                    )
                    for slot, entry_key in pairs:
                        agent_id = slot.occupant_agent_id
                        if agent_id is None:
                            continue
                        entry = plan_cells[entry_key]
                        agent = agents_by_id[agent_id]
                        agent.cell_key = entry.key
                        agent.region_id = entry.region_id
                        agent.x = entry.cx
                        agent.y = entry.cy
                        agent.buffer_id = None
                        upstream = plan.blocks.get(buffer_grid.upstream_block_id)
                        agent.from_stair = upstream is not None and upstream.kind == "stair"
                        slot.occupant_agent_id = None
                        buffered_total -= 1
                        physical_active += 1
                        increment_cell(entry.key)
                        region_occupancy[entry.region_id] = region_occupancy.get(entry.region_id, 0) + 1
                        connector_dispatched[action_id] = connector_dispatched.get(action_id, 0) + 1
                        dispatched_this_step += 1
                    if pairs and buffer_grid.max_flow_person_s is not None:
                        capacity_accumulators[action_id] = 0.0
                    continue
                while capacity > 0:
                    # 找到一个槽内有人且下游入口当前为空的缓存槽。
                    slot = _dispatchable_buffer_slot(
                        slots,
                        cell_occupancy,
                        valid_cell_keys,
                    )
                    if slot is None:
                        break
                    agent_id = slot.occupant_agent_id
                    if agent_id is None:
                        break
                    entry = plan_cells[slot.downstream_cell_key]
                    agent = agents_by_id[agent_id]
                    # 派发后，人员重新进入物理格点；缓存槽清空。
                    agent.cell_key = entry.key
                    agent.region_id = entry.region_id
                    agent.x = entry.cx
                    agent.y = entry.cy
                    agent.buffer_id = None
                    slot.occupant_agent_id = None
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
            # 守恒检查：未疏散人数应等于物理格点人数加缓存中人数。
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
                "time_s": (step + 1) * plan.delta_t_s,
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
                "active_blocks": len(active_blocks),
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
        "resolved_seed": resolved_seed,
        "delta_t_s": plan.delta_t_s,
        "simulated_time_s": steps * plan.delta_t_s,
        "evac_time_s": steps * plan.delta_t_s if active_total <= 0 else -1.0,
        "block_activations": block_activations,
        "capacity_accumulators": capacity_accumulators,
        "merge_conflicts": merge_totals["conflicts"],
        "merge_floor_wins": merge_totals["floor_wins"],
        "merge_stair_wins": merge_totals["stair_wins"],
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
