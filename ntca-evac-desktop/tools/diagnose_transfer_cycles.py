from __future__ import annotations

import argparse
from collections import deque
from dataclasses import dataclass
from pathlib import Path
import sys
from typing import Any, Iterable


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ntca_evac_desktop.runtime_config import ProgramAConfig


@dataclass(frozen=True)
class TransferLeg:
    action_id: str
    node_id: str
    edge_id: str
    source_block_id: str
    downstream_block_id: str
    source_cell_keys: tuple[str, ...]
    entry_cell_keys: tuple[str, ...]


@dataclass(frozen=True)
class ReachableAction:
    action_id: str
    action_kind: str
    edge_id: str
    target_cell_key: str
    path_cell_keys: tuple[str, ...]


@dataclass(frozen=True)
class TransferCycleCandidate:
    source_block_id: str
    middle_block_id: str
    return_block_id: str
    first_action_id: str
    first_node_id: str
    first_edge_id: str
    entry_cell_key: str
    return_action_id: str
    return_node_id: str
    return_edge_id: str
    return_target_cell_key: str
    path_cell_keys: tuple[str, ...]

    @property
    def hop_count(self) -> int:
        return max(0, len(self.path_cell_keys) - 1)


def diagnose_transfer_cycles(
    plan: Any,
    *,
    block_filter: Iterable[str] | None = None,
    max_depth: int = 80,
) -> list[TransferCycleCandidate]:
    """Find transfer patterns where entering B from A is guided back to A."""
    selected_blocks = {str(item) for item in (block_filter or [])}
    transfer_legs = _transfer_legs(plan)
    transfer_by_action = {leg.action_id: leg for leg in transfer_legs}
    seen: set[tuple[str, str, str, str, str]] = set()
    out: list[TransferCycleCandidate] = []

    for leg in transfer_legs:
        if selected_blocks and not (
            leg.source_block_id in selected_blocks
            or leg.downstream_block_id in selected_blocks
        ):
            continue
        for entry_cell_key in leg.entry_cell_keys:
            for reached in reachable_actions_from_cell(plan, entry_cell_key, max_depth=max_depth):
                if reached.action_kind != "transfer":
                    continue
                return_leg = transfer_by_action.get(reached.action_id)
                if return_leg is None:
                    continue
                if return_leg.downstream_block_id != leg.source_block_id:
                    continue
                if return_leg.source_block_id != leg.downstream_block_id:
                    continue
                key = (
                    leg.action_id,
                    entry_cell_key,
                    return_leg.action_id,
                    reached.target_cell_key,
                    "|".join(reached.path_cell_keys),
                )
                if key in seen:
                    continue
                seen.add(key)
                out.append(
                    TransferCycleCandidate(
                        source_block_id=leg.source_block_id,
                        middle_block_id=leg.downstream_block_id,
                        return_block_id=return_leg.downstream_block_id,
                        first_action_id=leg.action_id,
                        first_node_id=leg.node_id,
                        first_edge_id=leg.edge_id,
                        entry_cell_key=entry_cell_key,
                        return_action_id=return_leg.action_id,
                        return_node_id=return_leg.node_id,
                        return_edge_id=return_leg.edge_id,
                        return_target_cell_key=reached.target_cell_key,
                        path_cell_keys=reached.path_cell_keys,
                    )
                )

    return sorted(out, key=lambda item: (
        item.hop_count,
        item.source_block_id,
        item.middle_block_id,
        item.first_action_id,
        item.return_action_id,
    ))


def reachable_actions_from_cell(
    plan: Any,
    start_cell_key: str,
    *,
    max_depth: int = 80,
) -> list[ReachableAction]:
    """Follow downhill move_options until action cells are reached."""
    actions_by_cell = _cell_actions_by_target(plan)
    move_options = getattr(plan, "move_options", {}) or {}
    start = str(start_cell_key)
    queue: deque[tuple[str, tuple[str, ...]]] = deque([(start, (start,))])
    visited = {start}
    out: list[ReachableAction] = []

    while queue:
        cell_key, path = queue.popleft()
        action = actions_by_cell.get(cell_key)
        if action is not None:
            out.append(
                ReachableAction(
                    action_id=str(getattr(action, "id", "")),
                    action_kind=str(getattr(action, "kind", "")),
                    edge_id=str(getattr(action, "edge_id", "")),
                    target_cell_key=cell_key,
                    path_cell_keys=path,
                )
            )
            continue
        if len(path) - 1 >= max_depth:
            continue
        for next_key in _flatten_move_groups(move_options.get(cell_key, ())):
            next_text = str(next_key)
            if next_text in visited:
                continue
            visited.add(next_text)
            queue.append((next_text, (*path, next_text)))

    return out


def format_cycle_candidate(candidate: TransferCycleCandidate) -> str:
    path = " -> ".join(candidate.path_cell_keys)
    return "\n".join(
        [
            (
                f"{candidate.source_block_id} -> {candidate.middle_block_id} "
                f"-> {candidate.return_block_id}"
            ),
            (
                f"  first: {candidate.first_node_id} "
                f"action={candidate.first_action_id} edge={candidate.first_edge_id}"
            ),
            (
                f"  return: {candidate.return_node_id} "
                f"action={candidate.return_action_id} edge={candidate.return_edge_id}"
            ),
            (
                f"  entry={candidate.entry_cell_key} "
                f"return_target={candidate.return_target_cell_key} "
                f"hops={candidate.hop_count}"
            ),
            f"  path: {path}",
        ]
    )


def _transfer_legs(plan: Any) -> list[TransferLeg]:
    actions_by_id = {
        str(getattr(action, "id", "")): action
        for action in (getattr(plan, "transfer_actions", {}) or {}).values()
    }
    if not actions_by_id:
        actions_by_id = {
            str(getattr(action, "id", "")): action
            for action in (getattr(plan, "cell_actions", {}) or {}).values()
            if str(getattr(action, "kind", "")) == "transfer"
        }

    legs: list[TransferLeg] = []
    for buffer_grid in (getattr(plan, "buffer_grids", {}) or {}).values():
        action_id = str(getattr(buffer_grid, "action_id", ""))
        action = actions_by_id.get(action_id)
        legs.append(
            TransferLeg(
                action_id=action_id,
                node_id=str(getattr(buffer_grid, "node_id", "")),
                edge_id=str(getattr(action, "edge_id", "")) if action is not None else "",
                source_block_id=str(getattr(buffer_grid, "upstream_block_id", "")),
                downstream_block_id=str(getattr(buffer_grid, "downstream_block_id", "")),
                source_cell_keys=tuple(
                    str(key) for key in (getattr(buffer_grid, "source_cell_keys", ()) or ())
                ),
                entry_cell_keys=tuple(
                    str(key) for key in (getattr(buffer_grid, "entry_cell_keys", ()) or ())
                ),
            )
        )
    return legs


def _cell_actions_by_target(plan: Any) -> dict[str, Any]:
    return {
        str(key): action
        for key, action in (getattr(plan, "cell_actions", {}) or {}).items()
    }


def _flatten_move_groups(groups: Any) -> list[str]:
    out: list[str] = []
    for group in groups or ():
        if isinstance(group, (str, bytes)):
            out.append(str(group))
        else:
            out.extend(str(item) for item in group)
    return out


def _ensure_ntca_paths(project_root: Path) -> None:
    for path in reversed((project_root / "algorithm_core", project_root / "gui_frontend")):
        text = str(path)
        if text not in sys.path:
            sys.path.insert(0, text)


def _load_plan(scenario_path: Path, project_root: Path) -> tuple[Any, Any]:
    _ensure_ntca_paths(project_root)
    from ntca_core.scenario import load_scenario
    from ntca_core.shortest_path import build_plan

    scenario = load_scenario(scenario_path)
    return scenario, build_plan(scenario.compiled)


def _run_smoke(
    *,
    scenario: Any,
    plan: Any,
    seeds: list[int],
    max_steps: int,
    tail: int,
    block_filter: set[str],
) -> list[str]:
    from ntca_core.ca_simulation import spawn_parallel_random, simulate_parallel

    coordinate_index = _coordinate_index(plan)
    lines: list[str] = []
    for seed in seeds:
        agents = spawn_parallel_random(plan, scenario.spawn_count, seed)
        result = simulate_parallel(
            plan,
            agents,
            max_steps=max_steps,
            seed=seed,
            record_paths=True,
            record_region_series=False,
            record_connector_series=False,
            parallel_workers=1,
        )
        last = result.per_step[-1] if result.per_step else {}
        active_ids = [
            int(agent_id)
            for agent_id, step in (getattr(result, "exit_steps", {}) or {}).items()
            if int(step) < 0
        ]
        lines.append(
            (
                f"seed={seed} evac_time={result.evac_time} "
                f"evacuated={last.get('evacuated')} active={last.get('active')}"
            )
        )
        for agent_id in sorted(active_ids):
            path = (getattr(result, "paths", {}) or {}).get(agent_id, [])
            lines.append(f"  active agent={agent_id} tail:")
            for point in path[-tail:]:
                candidates = _cells_at_point(coordinate_index, point, block_filter)
                suffix = ", ".join(
                    f"{cell.key}@{cell.block_id}" for cell in candidates[:6]
                )
                if len(candidates) > 6:
                    suffix += f", +{len(candidates) - 6}"
                lines.append(f"    {point} -> {suffix or '-'}")
    return lines


def _coordinate_index(plan: Any) -> dict[tuple[float, float], list[Any]]:
    out: dict[tuple[float, float], list[Any]] = {}
    for cell in (getattr(plan, "cells", {}) or {}).values():
        key = (round(float(getattr(cell, "cx", 0.0)), 6), round(float(getattr(cell, "cy", 0.0)), 6))
        out.setdefault(key, []).append(cell)
    return out


def _cells_at_point(
    coordinate_index: dict[tuple[float, float], list[Any]],
    point: Any,
    block_filter: set[str],
) -> list[Any]:
    try:
        x, y = point
    except (TypeError, ValueError):
        return []
    candidates = coordinate_index.get((round(float(x), 6), round(float(y), 6)), [])
    if block_filter:
        filtered = [
            cell for cell in candidates
            if str(getattr(cell, "block_id", getattr(cell, "region_id", ""))) in block_filter
        ]
        if filtered:
            return filtered
    return candidates


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Diagnose A-B-A transfer loops in a compiled NTCA scenario."
    )
    parser.add_argument("--scenario", type=Path, required=True)
    parser.add_argument("--ntca-root", type=Path, default=None)
    parser.add_argument("--blocks", nargs="*", default=())
    parser.add_argument("--max-depth", type=int, default=80)
    parser.add_argument("--seeds", nargs="*", type=int, default=())
    parser.add_argument("--max-steps", type=int, default=1000)
    parser.add_argument("--tail", type=int, default=20)
    args = parser.parse_args(argv)

    project_root = args.ntca_root or ProgramAConfig.from_project_root().project_root
    scenario, plan = _load_plan(args.scenario, project_root)
    block_filter = {str(item) for item in args.blocks}
    candidates = diagnose_transfer_cycles(
        plan,
        block_filter=block_filter,
        max_depth=max(0, int(args.max_depth)),
    )

    print(f"scenario: {args.scenario}")
    print(f"ntca_root: {project_root}")
    print(f"blocks: {', '.join(sorted(block_filter)) if block_filter else 'all'}")
    print(f"transfer_cycle_candidates: {len(candidates)}")
    for index, candidate in enumerate(candidates, start=1):
        print(f"\n[{index}] {format_cycle_candidate(candidate)}")

    if args.seeds:
        print("\nsmoke:")
        for line in _run_smoke(
            scenario=scenario,
            plan=plan,
            seeds=args.seeds,
            max_steps=max(1, int(args.max_steps)),
            tail=max(1, int(args.tail)),
            block_filter=block_filter,
        ):
            print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
