"""Connector buffer transfer helpers for CA execution."""

from __future__ import annotations

from collections import deque

from pf_evac.data_structure import CellAction, ParallelAgent, ParallelBufferItem, ParallelPlan


def _apply_action(
    agent: ParallelAgent,
    action: CellAction,
    buffers: dict[str, deque[ParallelBufferItem]],
    exit_steps: dict[int, int],
    step_index: int,
) -> str:
    if action.kind == "exit":
        agent.active = False
        agent.cell_key = None
        agent.region_id = None
        agent.buffer_id = None
        exit_steps[agent.id] = step_index
        return "exit"
    if action.kind == "transfer":
        queue = buffers.setdefault(action.id, deque())
        source_cell_key = agent.cell_key
        target_keys = action.target_cell_keys or (action.target_cell_key,)
        try:
            slot_index = target_keys.index(source_cell_key)
        except ValueError:
            slot_index = 0
        if any(item.slot_index == slot_index for item in queue):
            return "blocked"
        agent.cell_key = None
        agent.region_id = None
        agent.buffer_id = action.id
        queue.append(ParallelBufferItem(
            agent_id=agent.id,
            slot_index=slot_index,
        ))
        return "transfer"
    return "none"

def _entry_key_for_buffer_slot(
    action: CellAction,
    slot_index: int,
) -> str | None:
    entry_keys = action.entry_cell_keys or (
        (action.entry_cell_key,) if action.entry_cell_key is not None else ()
    )
    if not entry_keys:
        return None
    if slot_index < len(entry_keys):
        return entry_keys[slot_index]
    return entry_keys[-1]

def _pop_buffer_item(queue: deque[ParallelBufferItem], index: int) -> ParallelBufferItem:
    if index == 0:
        return queue.popleft()
    queue.rotate(-index)
    item = queue.popleft()
    queue.rotate(index)
    return item

def _dispatch_action_order(plan: ParallelPlan) -> list[str]:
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
