"""Agent spawning helpers for topology-guided CA."""

from __future__ import annotations

import random

from pf_evac.data_structure import ParallelAgent, ParallelPlan


def spawn_parallel_random(
    plan: ParallelPlan,
    count: int,
    seed: int | None = None,
) -> list[ParallelAgent]:
    rng = random.Random(seed)
    candidates = [
        key for key, cell in plan.cells.items()
        if plan.static_fields.get(cell.block_id, {}).get(key, float("inf")) < float("inf")
    ]
    if not candidates:
        return []
    rng.shuffle(candidates)
    agents: list[ParallelAgent] = []
    for i in range(max(0, count)):
        key = candidates[i] if i < len(candidates) else rng.choice(candidates)
        cell = plan.cells[key]
        agents.append(ParallelAgent(
            id=i,
            cell_key=key,
            region_id=cell.region_id,
            x=cell.cx,
            y=cell.cy,
        ))
    return agents

def spawn_parallel_from_points(
    plan: ParallelPlan,
    points: list[tuple[float, float]],
    limit: int | None = None,
) -> list[ParallelAgent]:
    candidates = [
        cell for key, cell in plan.cells.items()
        if plan.static_fields.get(cell.block_id, {}).get(key, float("inf")) < float("inf")
    ]
    if not candidates:
        return []

    used: set[str] = set()
    agents: list[ParallelAgent] = []
    source = points if limit is None else points[:limit]
    for x, y in source:
        best = None
        best_d2 = float("inf")
        for cell in candidates:
            if cell.key in used:
                continue
            d2 = (cell.cx - x) ** 2 + (cell.cy - y) ** 2
            if d2 < best_d2:
                best = cell
                best_d2 = d2
        if best is None:
            break
        used.add(best.key)
        agents.append(ParallelAgent(
            id=len(agents),
            cell_key=best.key,
            region_id=best.region_id,
            x=best.cx,
            y=best.cy,
        ))
    return agents
