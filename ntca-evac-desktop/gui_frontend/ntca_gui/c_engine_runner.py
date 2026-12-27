from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import time
from typing import Any

from ntca_core.ca_simulation.result import _shared_node_schedule_payload, analyze_parallel_phase
from ntca_core.data_structure import ParallelAgent, ParallelPlan, ParallelSimulationResult


ACTION_NONE = 0
ACTION_EXIT = 1
ACTION_TRANSFER = 2


def simulate_with_c_engine(
    plan: ParallelPlan,
    agents: list[ParallelAgent],
    *,
    max_steps: int,
    threads: int,
    project_root: Path,
    engine: str = "ntca",
) -> ParallelSimulationResult:
    engine_id = _normalize_c_engine(engine)
    executable = _c_engine_executable(project_root, engine_id)
    id_to_cell = tuple(sorted(plan.cells))
    cell_to_id = {key: index for index, key in enumerate(id_to_cell)}

    with tempfile.TemporaryDirectory(prefix="ntca_c_engine_") as tmp:
        tmp_path = Path(tmp)
        plan_path = tmp_path / "plan.txt"
        frames_path = tmp_path / "frames.txt"
        _write_c_plan(plan, agents, max_steps, plan_path, id_to_cell, cell_to_id)

        measure_completed, measure_elapsed = _run_c_engine(
            executable,
            [
                str(plan_path),
                str(max(1, int(threads))),
                "--samples",
                "1",
                "--warmup",
                "0",
            ],
        )
        measure = _parse_c_stdout_summary(measure_completed.stdout, max(1, int(threads)))

        frame_completed, frame_elapsed = _run_c_engine(
            executable,
            [
                str(plan_path),
                str(max(1, int(threads))),
                "--samples",
                "1",
                "--warmup",
                "0",
                "--frames",
                str(frames_path),
            ],
        )
        return _read_c_frames(
            plan,
            frames_path,
            id_to_cell,
            initial_count=len(agents),
            threads=max(1, int(threads)),
            fallback_compute_seconds=measure["median_seconds"],
            stdout=frame_completed.stdout,
            compute_seconds_override=measure["median_seconds"],
            extra_summary={
                "c_model": 1 if engine_id == "ntca" else 2,
                "c_measure_seconds": measure["median_seconds"],
                "c_measure_subprocess_seconds": measure_elapsed,
                "c_frame_subprocess_seconds": frame_elapsed,
            },
        )


def simulate_with_c_engine_replay(
    plan: ParallelPlan,
    agents: list[ParallelAgent],
    *,
    max_steps: int,
    threads: int,
    project_root: Path,
    engine: str = "ntca",
) -> ParallelSimulationResult:
    return simulate_with_c_engine(
        plan,
        agents,
        max_steps=max_steps,
        threads=threads,
        project_root=project_root,
        engine=engine,
    )


def _normalize_c_engine(engine: str) -> str:
    normalized = str(engine).strip().lower()
    if normalized in {"traditional", "traditional_ca", "c-traditional", "c-传统ca"}:
        return "traditional"
    return "ntca"


def _c_engine_executable(project_root: Path, engine: str) -> Path:
    if engine == "traditional":
        name = "ntca_traditional_ca.exe" if sys.platform.startswith("win") else "ntca_traditional_ca_linux"
    else:
        name = "ntca_c_engine.exe" if sys.platform.startswith("win") else "ntca_c_engine_linux"
    executable = project_root / "c_engine" / "bin" / name
    if not executable.exists():
        raise FileNotFoundError(f"找不到 C 引擎: {executable}")
    return executable


def _run_c_engine(executable: Path, args: list[str]) -> tuple[subprocess.CompletedProcess[str], float]:
    started = time.perf_counter()
    completed = subprocess.run(
        [str(executable), *args],
        text=True,
        capture_output=True,
        check=False,
    )
    elapsed = time.perf_counter() - started
    if completed.returncode != 0:
        detail = completed.stderr.strip() or completed.stdout.strip()
        raise RuntimeError(f"C 引擎运行失败: {detail}")
    return completed, elapsed


def _parse_c_stdout_summary(stdout: str, threads: int) -> dict[str, float]:
    selected: dict[str, str] | None = None
    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if not line.startswith("threads="):
            continue
        values: dict[str, str] = {}
        for token in line.split():
            if "=" not in token:
                continue
            key, value = token.split("=", 1)
            values[key] = value
        if not values:
            continue
        selected = values
        if int(values.get("threads", "-1")) == threads:
            break
    if selected is None:
        raise RuntimeError(f"C 引擎没有输出统计行: {stdout.strip()}")
    return {
        "avg_seconds": float(selected["avg"]),
        "median_seconds": float(selected["median"]),
        "best_seconds": float(selected["best"]),
    }


def _dispatch_action_ids(plan: ParallelPlan) -> list[str]:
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


def _write_array(out, values) -> None:
    out.write(" ".join(str(int(value)) for value in values))
    out.write("\n")


def _write_float_array(out, values) -> None:
    out.write(" ".join(format(float(value), ".17g") for value in values))
    out.write("\n")


def _write_c_plan(
    plan: ParallelPlan,
    agents: list[ParallelAgent],
    max_steps: int,
    path: Path,
    id_to_cell: tuple[str, ...],
    cell_to_id: dict[str, int],
) -> None:
    id_to_block = tuple(sorted(plan.blocks))
    block_to_id = {key: index for index, key in enumerate(id_to_block)}
    cell_block = [block_to_id[plan.cells[key].region_id] for key in id_to_cell]

    cell_group_offsets = [0]
    group_offsets = [0]
    option_cells: list[int] = []
    option_weights: list[float] = []
    for key in id_to_cell:
        weight_groups = plan.move_weights.get(key, ())
        for group_index, group in enumerate(plan.move_options.get(key, ())):
            weights = weight_groups[group_index] if group_index < len(weight_groups) else ()
            group_ids: list[int] = []
            group_weights: list[float] = []
            for option_index, item in enumerate(group):
                if item not in cell_to_id:
                    continue
                group_ids.append(cell_to_id[item])
                group_weights.append(float(weights[option_index]) if option_index < len(weights) else 1.0)
            if not group_ids:
                continue
            option_cells.extend(group_ids)
            option_weights.extend(group_weights)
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
        for slot_index, slot in enumerate(buffer_grid.slots):
            source_cell = cell_to_id.get(slot.upstream_cell_key)
            if source_cell is None:
                continue
            source_action[source_cell] = action_index
            source_slot[source_cell] = slot_index
        buffer_entry_cells.extend(
            cell_to_id[slot.downstream_cell_key]
            for slot in buffer_grid.slots
        )
        buffer_slot_offsets.append(len(buffer_entry_cells))
        buffer_capacity.append(buffer_grid.capacity_per_step)

    dispatch_order = [
        action_to_index[action_id]
        for action_id in _dispatch_action_ids(plan)
        if action_id in action_to_index
    ]
    initial_cells = [
        cell_to_id[agent.cell_key] if agent.cell_key is not None else -1
        for agent in agents
    ]
    initial_buffers = [
        action_to_index.get(agent.buffer_id, -1) if agent.buffer_id is not None else -1
        for agent in agents
    ]
    initial_from_stair = [bool(agent.from_stair) for agent in agents]

    with path.open("w", encoding="utf-8") as out:
        out.write("# ntca c prototype plan v2\n")
        _write_array(out, [
            len(id_to_cell),
            len(initial_cells),
            max(0, int(max_steps)),
            len(id_to_block),
            len(group_offsets) - 1,
            len(option_cells),
            len(transfer_action_ids),
            len(buffer_entry_cells),
            len(dispatch_order),
        ])
        _write_array(out, cell_group_offsets)
        _write_array(out, cell_block)
        _write_array(out, group_offsets)
        _write_array(out, option_cells)
        _write_array(out, action_kind)
        _write_array(out, source_action)
        _write_array(out, source_slot)
        _write_array(out, buffer_slot_offsets)
        _write_array(out, buffer_entry_cells)
        _write_array(out, buffer_capacity)
        _write_array(out, dispatch_order)
        _write_array(out, initial_cells)
        if plan.paper_mode:
            out.write("NTCA_PAPER_V1\n")
            out.write(
                f"{plan.delta_t_s:.17g} {plan.floor_priority:.17g} "
                f"{int(plan.configured_seed or 0)}\n"
            )
            _write_float_array(out, [plan.blocks[key].movement_interval_s for key in id_to_block])
            _write_array(out, [plan.blocks[key].kind == "stair" for key in id_to_block])
            _write_float_array(out, option_weights)
            _write_float_array(out, [
                -1.0 if plan.buffer_grids[key].max_flow_person_s is None
                else plan.buffer_grids[key].max_flow_person_s
                for key in transfer_action_ids
            ])
            _write_array(out, [
                block_to_id[plan.buffer_grids[key].upstream_block_id]
                for key in transfer_action_ids
            ])
            _write_array(out, initial_buffers)
            _write_array(out, initial_from_stair)


def _cell_positions(plan: ParallelPlan) -> dict[str, tuple[str, int, int]]:
    positions: dict[str, tuple[str, int, int]] = {}
    for block_id, block_grid in plan.block_grids.items():
        for row_index, row in enumerate(block_grid.cell_key_matrix):
            for col_index, cell_key in enumerate(row):
                if cell_key is not None:
                    positions[cell_key] = (block_id, row_index, col_index)
    return positions


def _empty_matrices(plan: ParallelPlan) -> dict[str, list[list[int]]]:
    return {
        block_id: [list(row) for row in block_grid.walkable_matrix]
        for block_id, block_grid in plan.block_grids.items()
    }


def _read_c_frames(
    plan: ParallelPlan,
    frames_path: Path,
    id_to_cell: tuple[str, ...],
    *,
    initial_count: int,
    threads: int,
    fallback_compute_seconds: float,
    stdout: str,
    compute_seconds_override: float | None = None,
    extra_summary: dict[str, float | int] | None = None,
) -> ParallelSimulationResult:
    positions = _cell_positions(plan)
    per_step: list[dict[str, float | int]] = []
    state_matrix_series: list[dict[str, list[list[int]]]] = []
    summary: dict[str, Any] = {}
    paper_summary: dict[str, Any] = {}
    total_transfers = 0
    total_dispatched = 0
    max_buffered = 0

    with frames_path.open("r", encoding="utf-8") as frames:
        for raw_line in frames:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if parts[0] == "summary":
                summary = {
                    "steps": int(parts[1]),
                    "evac_time": int(parts[2]),
                    "evacuated": int(parts[3]),
                    "active": int(parts[4]),
                    "total_transfers": int(parts[5]),
                    "total_dispatched": int(parts[6]),
                    "max_buffered": int(parts[7]),
                    "compute_seconds": float(parts[8]),
                }
                continue
            if parts[0] == "paper_summary":
                block_count = int(parts[10])
                activation_start = 11
                activation_end = activation_start + block_count
                buffer_count = int(parts[activation_end])
                accumulator_start = activation_end + 1
                paper_summary = {
                    "delta_t_s": float(parts[1]),
                    "simulated_time_s": float(parts[2]),
                    "evac_time_s": float(parts[3]),
                    "resolved_seed": int(parts[4]),
                    "total_moves": int(parts[5]),
                    "total_blocked": int(parts[6]),
                    "merge_conflicts": int(parts[7]),
                    "merge_floor_wins": int(parts[8]),
                    "merge_stair_wins": int(parts[9]),
                    "block_activations": [
                        int(value) for value in parts[activation_start:activation_end]
                    ],
                    "capacity_accumulators": [
                        float(value)
                        for value in parts[accumulator_start:accumulator_start + buffer_count]
                    ],
                }
                continue
            if parts[0] != "step":
                continue
            step = int(parts[1])
            active = int(parts[2])
            evacuated = int(parts[3])
            buffered = int(parts[4])
            transfers = int(parts[5])
            dispatched = int(parts[6])
            exits = int(parts[7])
            occupied_count = int(parts[8])
            occupied_ids = [int(value) for value in parts[9:9 + occupied_count]]
            tail = 9 + occupied_count
            time_s = step * plan.delta_t_s
            moved = 0
            blocked = 0
            active_blocks = len(plan.blocks)
            if tail < len(parts) and parts[tail] == "paper" and len(parts) >= tail + 5:
                time_s = float(parts[tail + 1])
                moved = int(parts[tail + 2])
                blocked = int(parts[tail + 3])
                active_blocks = int(parts[tail + 4])

            matrices = _empty_matrices(plan)
            for cell_id in occupied_ids:
                if cell_id < 0 or cell_id >= len(id_to_cell):
                    continue
                cell_key = id_to_cell[cell_id]
                position = positions.get(cell_key)
                if position is None:
                    continue
                block_id, row_index, col_index = position
                matrices[block_id][row_index][col_index] = 2

            per_step.append({
                "time_s": time_s,
                "active": active,
                "physical_active": max(0, active - buffered),
                "evacuated": evacuated,
                "buffered": buffered,
                "conservation_delta": 0,
                "transfers": transfers,
                "dispatched": dispatched,
                "exits": exits,
                "moved": moved,
                "blocked": blocked,
                "active_blocks": active_blocks,
                "max_region_density": 0,
            })
            state_matrix_series.append(matrices)
            total_transfers += transfers
            total_dispatched += dispatched
            max_buffered = max(max_buffered, buffered)

    steps = len(per_step)
    evac_time = int(summary.get("evac_time", steps if per_step and per_step[-1]["active"] <= 0 else -1))
    compute_seconds = (
        float(compute_seconds_override)
        if compute_seconds_override is not None
        else float(summary.get("compute_seconds", fallback_compute_seconds))
    )
    result_summary: dict[str, Any] = {
        "total_moves": sum(int(item["moved"]) for item in per_step),
        "total_blocked": sum(int(item["blocked"]) for item in per_step),
        "total_dispatched": int(summary.get("total_dispatched", total_dispatched)),
        "total_transfers": int(summary.get("total_transfers", total_transfers)),
        "max_buffered": int(summary.get("max_buffered", max_buffered)),
        "peak_active": max((step["active"] for step in per_step), default=0),
        "peak_physical_active": max((step["physical_active"] for step in per_step), default=0),
        "peak_buffered": max_buffered,
        "max_conservation_error": 0,
        "peak_region_density": 0,
        "compute_seconds": compute_seconds,
        "compute_ms": compute_seconds * 1000.0,
        "steps_per_second": steps / compute_seconds if compute_seconds > 0 else 0.0,
        "parallel_workers": threads,
        "c_engine": 1,
    }
    if paper_summary:
        id_to_block = tuple(sorted(plan.blocks))
        transfer_action_ids = tuple(sorted(plan.transfer_actions))
        activations = list(paper_summary.get("block_activations", []))
        accumulators = list(paper_summary.get("capacity_accumulators", []))
        result_summary.update({
            "resolved_seed": int(paper_summary.get("resolved_seed", plan.configured_seed or 0)),
            "delta_t_s": float(paper_summary.get("delta_t_s", plan.delta_t_s)),
            "simulated_time_s": float(paper_summary.get("simulated_time_s", steps * plan.delta_t_s)),
            "evac_time_s": float(
                paper_summary.get(
                    "evac_time_s",
                    evac_time * plan.delta_t_s if evac_time >= 0 else -1.0,
                )
            ),
            "total_moves": int(paper_summary.get("total_moves", result_summary["total_moves"])),
            "total_blocked": int(paper_summary.get("total_blocked", result_summary["total_blocked"])),
            "block_activations": {
                block_id: activations[index] if index < len(activations) else 0
                for index, block_id in enumerate(id_to_block)
            },
            "capacity_accumulators": {
                action_id: accumulators[index] if index < len(accumulators) else 0.0
                for index, action_id in enumerate(transfer_action_ids)
                if plan.buffer_grids[action_id].max_flow_person_s is not None
            },
            "merge_conflicts": int(paper_summary.get("merge_conflicts", 0)),
            "merge_floor_wins": int(paper_summary.get("merge_floor_wins", 0)),
            "merge_stair_wins": int(paper_summary.get("merge_stair_wins", 0)),
        })
    if stdout:
        result_summary["stdout_lines"] = len(stdout.splitlines())
    if extra_summary:
        result_summary.update(extra_summary)

    result = ParallelSimulationResult(
        grid_size=plan.grid_size,
        steps=steps,
        initial_count=initial_count,
        evac_time=evac_time,
        paths={},
        exit_steps={},
        per_step=per_step,
        directed_edges=len(plan.directed_links),
        buffer_transfers=int(result_summary["total_transfers"]),
        max_buffered=int(result_summary["max_buffered"]),
        region_series=[],
        connector_series=[],
        summary=result_summary,
        phase_analysis={},
        compute_seconds=compute_seconds,
        state_matrix_series=state_matrix_series,
        shared_node_schedules=_shared_node_schedule_payload(plan.shared_node_schedules),
    )
    result.phase_analysis = analyze_parallel_phase(result)
    return result
