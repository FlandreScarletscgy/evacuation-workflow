"""出口动作、跨区动作和缓存槽辅助函数。"""

from __future__ import annotations

import random

from ntca_core.data_structure import BufferGrid, BufferSlotState, CellAction, ParallelAgent, ParallelPlan


def _apply_action(
    agent: ParallelAgent,
    action: CellAction,
    buffers: dict[str, list[BufferSlotState]],
    exit_steps: dict[int, int],
    step_index: int,
) -> str:
    """执行人员所在动作格对应的出口或跨区缓存动作。"""
    if action.kind == "exit":
        # 出口动作会让人员离开所有物理格点和缓存槽。
        agent.active = False
        agent.cell_key = None
        agent.region_id = None
        agent.buffer_id = None
        exit_steps[agent.id] = step_index
        return "exit"
    if action.kind == "transfer":
        # 跨区动作不直接写入下游 Block，只先进入对应的不可见缓存槽。
        slots = buffers.get(action.id)
        if not slots:
            return "blocked"
        source_cell_key = agent.cell_key
        slot = _slot_for_upstream_cell(slots, source_cell_key)
        if slot is None or slot.occupant_agent_id is not None:
            return "blocked"
        agent.cell_key = None
        agent.region_id = None
        agent.buffer_id = action.id
        slot.occupant_agent_id = agent.id
        return "transfer"
    return "none"

def _slot_for_upstream_cell(
    slots: list[BufferSlotState],
    upstream_cell_key: str | None,
) -> BufferSlotState | None:
    """按上游动作格点找到一一对应的缓存槽。"""
    for slot in slots:
        if slot.upstream_cell_key == upstream_cell_key:
            return slot
    return None

def _dispatchable_buffer_slot(
    slots: list[BufferSlotState],
    occupied_cell_keys: dict[str, int],
    valid_cell_keys: set[str],
) -> BufferSlotState | None:
    """寻找下游入口当前空闲、可以派发的缓存槽。"""
    for slot in slots:
        if slot.occupant_agent_id is None:
            continue
        entry_key = slot.downstream_cell_key
        if entry_key in valid_cell_keys and entry_key not in occupied_cell_keys:
            return slot
    return None


def _transfer_limit(
    buffer: BufferGrid,
    *,
    paper_mode: bool,
    upstream_active: bool,
    accumulator: float = 0.0,
) -> int:
    if not paper_mode:
        return buffer.capacity_per_step
    if buffer.max_flow_person_s is None:
        return len(buffer.slots) if upstream_active else 0
    return 1 if accumulator >= 1.0 else 0


def _paper_dispatch_pairs(
    buffer: BufferGrid,
    slots: list[BufferSlotState],
    occupied_cell_keys: dict[str, int],
    valid_cell_keys: set[str],
    limit: int,
    rng: random.Random,
    *,
    reserved_targets: tuple[str, ...] = (),
    protected_targets: frozenset[str] = frozenset(),
) -> list[tuple[BufferSlotState, str]]:
    """Select cached pedestrians and vacant entrances without replacement."""

    cached = [slot for slot in slots if slot.occupant_agent_id is not None]
    vacancies = list(dict.fromkeys(
        key
        for key in buffer.entry_cell_keys
        if key in valid_cell_keys and key not in occupied_cell_keys
    ))
    reserved = [key for key in reserved_targets if key in vacancies]
    available = [key for key in vacancies if key not in reserved and key not in protected_targets]
    count = min(limit, len(cached), len(vacancies))
    targets = reserved[:count]
    if len(targets) < count:
        targets.extend(rng.sample(available, min(count - len(targets), len(available))))
    if not targets:
        return []
    return list(zip(rng.sample(cached, len(targets)), targets))

def _dispatch_action_order(plan: ParallelPlan) -> list[str]:
    """生成缓存派发顺序：共享节点优先，其余动作按到出口距离排序。"""
    ordered: list[str] = []
    seen: set[str] = set()
    for schedule in plan.shared_node_schedules:
        for action_id in schedule.transfer_action_ids:
            if action_id not in plan.transfer_actions or action_id in seen:
                continue
            ordered.append(action_id)
            seen.add(action_id)

    remaining = sorted(
        (action_id for action_id in plan.transfer_actions if action_id not in seen),
        key=lambda action_id: (
            plan.transfer_actions[action_id].downstream_distance,
            action_id,
        ),
    )
    ordered.extend(remaining)
    return ordered
