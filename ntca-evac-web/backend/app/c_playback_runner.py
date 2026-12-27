from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import subprocess
import tempfile
import time
from typing import Any


ACTION_NONE = 0
ACTION_EXIT = 1
ACTION_TRANSFER = 2


@dataclass(frozen=True)
class NativeAgentState:
    agent_id: int
    cell_key: str | None
    buffer_slot: int | None
    buffer_source_cell_key: str | None
    buffer_entry_cell_key: str | None


@dataclass(frozen=True)
class NativePlaybackFrame:
    step: int
    active: int
    evacuated: int
    buffered: int
    transfers: int
    dispatched: int
    exits: int
    occupied_cell_keys: tuple[str, ...]
    agents: tuple[NativeAgentState, ...]


@dataclass(frozen=True)
class NativePlaybackResult:
    steps: int
    evac_time: int
    frames: tuple[NativePlaybackFrame, ...]
    summary: dict[str, float | int]


def simulate_with_native_playback_engine(
    plan,
    agents,
    *,
    max_steps: int,
    threads: int,
    executable: Path,
) -> NativePlaybackResult:
    if not executable.is_file():
        raise FileNotFoundError(executable)

    id_to_cell = tuple(sorted(plan.cells))
    cell_to_id = {key: index for index, key in enumerate(id_to_cell)}
    slot_records = _slot_records(plan)
    agent_ids = tuple(int(agent.id) for agent in agents)
    if len(set(agent_ids)) != len(agent_ids):
        raise ValueError("C-v2 input agents must have unique IDs")

    with tempfile.TemporaryDirectory(prefix="ntca_web_c_v2_") as tmp:
        tmp_path = Path(tmp)
        plan_path = tmp_path / "plan.txt"
        frames_path = tmp_path / "frames.txt"
        _write_c_plan(
            plan,
            agents,
            max_steps,
            plan_path,
            id_to_cell,
            cell_to_id,
        )

        requested_threads = max(1, int(threads))
        measure_stdout, measure_elapsed = _run_engine(
            executable,
            plan_path,
            requested_threads,
        )
        measure = _parse_stdout_summary(measure_stdout, requested_threads)

        frame_stdout, frame_elapsed = _run_engine(
            executable,
            plan_path,
            requested_threads,
            frames_path=frames_path,
        )
        frame_stdout_summary = _parse_stdout_summary(
            frame_stdout,
            requested_threads,
        )
        frames, frame_file_summary = _read_frames_v2(
            frames_path,
            id_to_cell=id_to_cell,
            slot_records=slot_records,
            agent_ids=agent_ids,
        )

    for key in (
        "steps",
        "evac_time",
        "evacuated",
        "active",
        "total_transfers",
        "total_dispatched",
        "max_buffered",
    ):
        measured = int(measure[key])
        recorded = int(frame_stdout_summary[key])
        file_value = int(frame_file_summary[key])
        if measured != recorded or measured != file_value:
            raise ValueError(
                f"C-v2 replay changed simulation summary {key}: "
                f"measure={measured}, frame_run={recorded}, frame_file={file_value}"
            )

    compute_seconds = float(measure["median_seconds"])
    steps = int(frame_file_summary["steps"])
    summary: dict[str, float | int] = {
        "total_moves": 0,
        "total_blocked": 0,
        "total_dispatched": int(frame_file_summary["total_dispatched"]),
        "total_transfers": int(frame_file_summary["total_transfers"]),
        "max_buffered": int(frame_file_summary["max_buffered"]),
        "peak_active": max((frame.active for frame in frames), default=0),
        "peak_physical_active": max(
            (frame.active - frame.buffered for frame in frames),
            default=0,
        ),
        "peak_buffered": max((frame.buffered for frame in frames), default=0),
        "max_conservation_error": 0,
        "peak_region_density": 0,
        "compute_seconds": compute_seconds,
        "compute_ms": compute_seconds * 1000.0,
        "steps_per_second": steps / compute_seconds if compute_seconds > 0 else 0.0,
        "parallel_workers": requested_threads,
        "c_engine": 1,
        "c_model": 1,
        "c_frame_protocol": 2,
        "c_native_agent_ids": 1,
        "c_measure_seconds": compute_seconds,
        "c_measure_subprocess_seconds": measure_elapsed,
        "c_frame_subprocess_seconds": frame_elapsed,
        "stdout_lines": len(frame_stdout.splitlines()),
    }
    return NativePlaybackResult(
        steps=steps,
        evac_time=int(frame_file_summary["evac_time"]),
        frames=frames,
        summary=summary,
    )


def _run_engine(
    executable: Path,
    plan_path: Path,
    threads: int,
    *,
    frames_path: Path | None = None,
) -> tuple[str, float]:
    args = [
        str(executable),
        str(plan_path),
        str(threads),
        "--samples",
        "1",
        "--warmup",
        "0",
    ]
    if frames_path is not None:
        args.extend(("--frames", str(frames_path)))
    started = time.perf_counter()
    completed = subprocess.run(
        args,
        text=True,
        capture_output=True,
        check=False,
    )
    elapsed = max(0.0, time.perf_counter() - started)
    if completed.returncode != 0:
        detail = completed.stderr.strip() or completed.stdout.strip()
        raise RuntimeError(f"本地 C-NTCA 播放引擎运行失败: {detail}")
    return completed.stdout, elapsed


def _parse_stdout_summary(stdout: str, threads: int) -> dict[str, float | int]:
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
        if values and int(values.get("threads", "-1")) == threads:
            selected = values
            break
    if selected is None:
        raise RuntimeError(f"本地 C-NTCA 播放引擎没有输出统计行: {stdout.strip()}")
    return {
        "steps": int(selected["steps"]),
        "evac_time": int(selected["evac"]),
        "evacuated": int(selected["evacuated"]),
        "active": int(selected["active"]),
        "total_transfers": int(selected["transfers"]),
        "total_dispatched": int(selected["dispatched"]),
        "max_buffered": int(selected["max_buffered"]),
        "avg_seconds": float(selected["avg"]),
        "median_seconds": float(selected["median"]),
        "best_seconds": float(selected["best"]),
    }


def _read_frames_v2(
    path: Path,
    *,
    id_to_cell: tuple[str, ...],
    slot_records: tuple[tuple[str, str, str], ...],
    agent_ids: tuple[int, ...],
) -> tuple[tuple[NativePlaybackFrame, ...], dict[str, float | int]]:
    frames: list[NativePlaybackFrame] = []
    summary: dict[str, float | int] | None = None
    saw_v2_header = False

    with path.open("r", encoding="utf-8") as source:
        for raw_line in source:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith("#"):
                if line.startswith("# ntca c frames v2 "):
                    saw_v2_header = True
                continue
            parts = line.split()
            if parts[0] == "summary":
                if len(parts) != 9:
                    raise ValueError(f"Invalid C-v2 summary: {line}")
                summary = {
                    "steps": int(parts[1]),
                    "evac_time": int(parts[2]),
                    "evacuated": int(parts[3]),
                    "active": int(parts[4]),
                    "total_transfers": int(parts[5]),
                    "total_dispatched": int(parts[6]),
                    "max_buffered": int(parts[7]),
                    "frame_compute_seconds": float(parts[8]),
                }
                continue
            if parts[0] != "step":
                raise ValueError(f"Unknown C-v2 frame record: {line[:120]}")
            if len(parts) < 11:
                raise ValueError(f"Truncated C-v2 frame: {line[:120]}")

            step = int(parts[1])
            active = int(parts[2])
            evacuated = int(parts[3])
            buffered = int(parts[4])
            transfers = int(parts[5])
            dispatched = int(parts[6])
            exits = int(parts[7])
            occupied_count = int(parts[8])
            occupied_start = 9
            occupied_end = occupied_start + occupied_count
            if occupied_end + 2 > len(parts) or parts[occupied_end] != "tracks":
                raise ValueError(f"C-v2 frame {step} has no tracks marker")

            occupied_ids = tuple(
                int(value) for value in parts[occupied_start:occupied_end]
            )
            track_count = int(parts[occupied_end + 1])
            track_values = parts[occupied_end + 2:]
            if len(track_values) != track_count * 3:
                raise ValueError(
                    f"C-v2 frame {step} track payload mismatch: "
                    f"count={track_count}, values={len(track_values)}"
                )
            if track_count != active:
                raise ValueError(
                    f"C-v2 frame {step} active mismatch: "
                    f"tracks={track_count}, active={active}"
                )

            agent_states: list[NativeAgentState] = []
            physical_ids: list[int] = []
            buffered_records = 0
            seen_agent_ids: set[int] = set()
            for offset in range(0, len(track_values), 3):
                c_agent_id = int(track_values[offset])
                cell_id = int(track_values[offset + 1])
                slot_id = int(track_values[offset + 2])
                if c_agent_id < 0 or c_agent_id >= len(agent_ids):
                    raise ValueError(
                        f"C-v2 frame {step} invalid agent id {c_agent_id}"
                    )
                agent_id = agent_ids[c_agent_id]
                if agent_id in seen_agent_ids:
                    raise ValueError(
                        f"C-v2 frame {step} duplicate agent id {agent_id}"
                    )
                seen_agent_ids.add(agent_id)

                if cell_id >= 0:
                    if cell_id >= len(id_to_cell) or slot_id != -1:
                        raise ValueError(
                            f"C-v2 frame {step} invalid physical record "
                            f"agent={agent_id}, cell={cell_id}, slot={slot_id}"
                        )
                    physical_ids.append(cell_id)
                    agent_states.append(NativeAgentState(
                        agent_id=agent_id,
                        cell_key=id_to_cell[cell_id],
                        buffer_slot=None,
                        buffer_source_cell_key=None,
                        buffer_entry_cell_key=None,
                    ))
                    continue

                if cell_id != -1 or slot_id < 0 or slot_id >= len(slot_records):
                    raise ValueError(
                        f"C-v2 frame {step} invalid buffered record "
                        f"agent={agent_id}, cell={cell_id}, slot={slot_id}"
                    )
                buffered_records += 1
                _, source_key, entry_key = slot_records[slot_id]
                agent_states.append(NativeAgentState(
                    agent_id=agent_id,
                    cell_key=None,
                    buffer_slot=slot_id,
                    buffer_source_cell_key=source_key,
                    buffer_entry_cell_key=entry_key,
                ))

            if sorted(physical_ids) != sorted(occupied_ids):
                raise ValueError(
                    f"C-v2 frame {step} physical tracks do not equal occupied cells"
                )
            if len(physical_ids) != active - buffered:
                raise ValueError(
                    f"C-v2 frame {step} physical count mismatch: "
                    f"physical={len(physical_ids)}, active={active}, buffered={buffered}"
                )
            if buffered_records != buffered:
                raise ValueError(
                    f"C-v2 frame {step} buffered count mismatch: "
                    f"records={buffered_records}, buffered={buffered}"
                )

            frames.append(NativePlaybackFrame(
                step=step,
                active=active,
                evacuated=evacuated,
                buffered=buffered,
                transfers=transfers,
                dispatched=dispatched,
                exits=exits,
                occupied_cell_keys=tuple(id_to_cell[index] for index in occupied_ids),
                agents=tuple(sorted(agent_states, key=lambda item: item.agent_id)),
            ))

    if not saw_v2_header:
        raise ValueError(f"本地 C 播放引擎没有生成 frames v2: {path}")
    if summary is None:
        raise ValueError(f"本地 C 播放引擎没有生成 summary: {path}")
    if len(frames) != int(summary["steps"]):
        raise ValueError(
            f"C-v2 frame count mismatch: frames={len(frames)}, "
            f"steps={summary['steps']}"
        )
    return tuple(frames), summary


def _dispatch_action_ids(plan) -> list[str]:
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


def _slot_records(plan) -> tuple[tuple[str, str, str], ...]:
    records: list[tuple[str, str, str]] = []
    for action_id in sorted(plan.transfer_actions):
        buffer_grid = plan.buffer_grids[action_id]
        records.extend(
            (action_id, slot.upstream_cell_key, slot.downstream_cell_key)
            for slot in buffer_grid.slots
        )
    return tuple(records)


def _write_array(target, values) -> None:
    target.write(" ".join(str(int(value)) for value in values))
    target.write("\n")


def _write_c_plan(
    plan,
    agents,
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
    for key in id_to_cell:
        for group in plan.move_options.get(key, ()):
            group_ids = [cell_to_id[item] for item in group if item in cell_to_id]
            if not group_ids:
                continue
            option_cells.extend(group_ids)
            group_offsets.append(len(option_cells))
        cell_group_offsets.append(len(group_offsets) - 1)

    transfer_action_ids = tuple(sorted(plan.transfer_actions))
    action_to_index = {
        action_id: index for index, action_id in enumerate(transfer_action_ids)
    }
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
        buffer_entry_cells.extend(
            cell_to_id[key] for key in buffer_grid.entry_cell_keys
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

    with path.open("w", encoding="utf-8") as target:
        target.write("# ntca c prototype plan v2\n")
        _write_array(target, [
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
        _write_array(target, cell_group_offsets)
        _write_array(target, cell_block)
        _write_array(target, group_offsets)
        _write_array(target, option_cells)
        _write_array(target, action_kind)
        _write_array(target, source_action)
        _write_array(target, source_slot)
        _write_array(target, buffer_slot_offsets)
        _write_array(target, buffer_entry_cells)
        _write_array(target, buffer_capacity)
        _write_array(target, dispatch_order)
        _write_array(target, initial_cells)
