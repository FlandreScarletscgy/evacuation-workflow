from __future__ import annotations

from pathlib import Path
import argparse
import sys


ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = ROOT / "ntca-evac-sim"
sys.path.insert(0, str(SOURCE_ROOT / "algorithm_core"))

from ntca_core.ca_simulation import spawn_parallel_random
from ntca_core.scenario import load_scenario
from ntca_core.shortest_path import build_plan


ACTION_NONE = 0
ACTION_EXIT = 1
ACTION_TRANSFER = 2


def dispatch_action_ids(plan) -> list[str]:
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


def write_array(out, values) -> None:
    out.write(" ".join(str(int(value)) for value in values))
    out.write("\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=1000)
    args = parser.parse_args()

    scenario = load_scenario(SOURCE_ROOT / "references" / "compiled" / "yijiao_1f.compiled.json")
    plan = build_plan(scenario.compiled)
    agents = spawn_parallel_random(plan, max(0, args.count), scenario.seed)

    id_to_cell = tuple(sorted(plan.cells))
    cell_to_id = {key: index for index, key in enumerate(id_to_cell)}
    id_to_block = tuple(sorted(plan.blocks))
    block_to_id = {key: index for index, key in enumerate(id_to_block)}
    cell_block = [block_to_id[plan.cells[key].region_id] for key in id_to_cell]

    cell_group_offsets = [0]
    group_offsets = [0]
    option_cells: list[int] = []
    for key in id_to_cell:
        for group in plan.move_options.get(key, ()):
            group_ids = [cell_to_id[item] for item in group if item in cell_to_id]
            if not group_ids:
                continue
            option_cells.extend(group_ids)
            group_offsets.append(len(option_cells))
        cell_group_offsets.append(len(group_offsets) - 1)

    transfer_action_ids = tuple(sorted(plan.transfer_actions))
    action_to_index = {action_id: index for index, action_id in enumerate(transfer_action_ids)}
    action_kind = [ACTION_NONE] * len(id_to_cell)
    source_action = [-1] * len(id_to_cell)
    source_slot = [-1] * len(id_to_cell)
    for key, action in plan.cell_actions.items():
        cell_id = cell_to_id.get(key)
        if cell_id is None:
            continue
        if action.kind == "exit":
            action_kind[cell_id] = ACTION_EXIT
        elif action.kind == "transfer":
            action_kind[cell_id] = ACTION_TRANSFER
            source_action[cell_id] = action_to_index[action.id]

    buffer_slot_offsets = [0]
    buffer_entry_cells: list[int] = []
    buffer_capacity: list[int] = []
    for action_id in transfer_action_ids:
        buffer_grid = plan.buffer_grids[action_id]
        action_index = action_to_index[action_id]
        for slot_index, source_key in enumerate(buffer_grid.source_cell_keys):
            source_cell = cell_to_id[source_key]
            source_action[source_cell] = action_index
            source_slot[source_cell] = slot_index
        buffer_entry_cells.extend(cell_to_id[key] for key in buffer_grid.entry_cell_keys)
        buffer_slot_offsets.append(len(buffer_entry_cells))
        buffer_capacity.append(buffer_grid.capacity_per_step)

    dispatch_order = [
        action_to_index[action_id]
        for action_id in dispatch_action_ids(plan)
        if action_id in action_to_index
    ]
    initial_cells = [
        cell_to_id[agent.cell_key] if agent.cell_key is not None else -1
        for agent in agents
    ]

    target = Path(__file__).resolve().parent / "data" / f"plan_{len(agents)}.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as out:
        out.write("# ntca c prototype plan v2\n")
        write_array(out, [
            len(id_to_cell),
            len(initial_cells),
            scenario.max_steps,
            len(id_to_block),
            len(group_offsets) - 1,
            len(option_cells),
            len(transfer_action_ids),
            len(buffer_entry_cells),
            len(dispatch_order),
        ])
        write_array(out, cell_group_offsets)
        write_array(out, cell_block)
        write_array(out, group_offsets)
        write_array(out, option_cells)
        write_array(out, action_kind)
        write_array(out, source_action)
        write_array(out, source_slot)
        write_array(out, buffer_slot_offsets)
        write_array(out, buffer_entry_cells)
        write_array(out, buffer_capacity)
        write_array(out, dispatch_order)
        write_array(out, initial_cells)

    print(target)
    print(
        f"grid_size={scenario.grid_size} cells={len(id_to_cell)} "
        f"blocks={len(id_to_block)} agents={len(initial_cells)} "
        f"buffers={len(transfer_action_ids)} slots={len(buffer_entry_cells)}"
    )


if __name__ == "__main__":
    main()
