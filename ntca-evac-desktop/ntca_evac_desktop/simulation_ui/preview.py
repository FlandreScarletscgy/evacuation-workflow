from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, Callable

from ..algorithm.spawn import spawn_agents_with_block_overrides


SpawnSourceFunc = Callable[[Any, dict[str, Any], list[tuple[float, float, float]], int], list[Any]]
SpawnRandomFunc = Callable[[Any, int, int | None], list[Any]]
SpawnBlockOverridesFunc = Callable[..., list[Any]]


@dataclass(frozen=True)
class ProgramAInitialPreview:
    agents: list[Any]
    source_agents: list[Any]
    result: Any


def build_initial_agent_preview(
    *,
    plan: Any,
    compiled: dict[str, Any],
    source_occupants: list[dict[str, object]],
    count: int,
    seed: int | None,
    spawn_block_overrides: dict[str, int] | None = None,
    spawn_source_func: SpawnSourceFunc | None = None,
    spawn_random_func: SpawnRandomFunc | None = None,
    spawn_block_overrides_func: SpawnBlockOverridesFunc | None = None,
) -> ProgramAInitialPreview:
    source_points = _source_points(source_occupants)
    source_spawner = spawn_source_func or _default_spawn_source_func()
    random_spawner = spawn_random_func or _default_spawn_random_func()
    block_overrides = dict(spawn_block_overrides or {})
    limit = max(0, int(count or 0))

    source_agents = source_spawner(plan, compiled, source_points, limit) if source_points else []
    if block_overrides:
        agents = (spawn_block_overrides_func or spawn_agents_with_block_overrides)(
            plan=plan,
            compiled=compiled,
            source_points=source_points,
            count=limit,
            block_overrides=block_overrides,
            seed=seed,
            spawn_source_func=source_spawner,
            source_agents=source_agents,
        )
    elif source_agents:
        agents = source_agents
    else:
        agents = random_spawner(plan, limit, seed) if limit > 0 else []

    return ProgramAInitialPreview(
        agents=list(agents),
        source_agents=list(source_agents),
        result=SimpleNamespace(
            per_step=[],
            state_matrix_series=[initial_state_matrix(plan, list(agents))],
        ),
    )


def initial_state_matrix(plan: Any, agents: list[Any]) -> dict[str, list[list[int]]]:
    occupied_by_block: dict[str, set[str]] = {}
    for agent in agents:
        if not bool(getattr(agent, "active", True)):
            continue
        cell_key = getattr(agent, "cell_key", None)
        region_id = getattr(agent, "region_id", None)
        if cell_key is None or region_id is None:
            continue
        occupied_by_block.setdefault(str(region_id), set()).add(str(cell_key))

    out: dict[str, list[list[int]]] = {}
    for block_id, block_grid in (getattr(plan, "block_grids", {}) or {}).items():
        occupied = occupied_by_block.get(str(block_id), set())
        matrix = [list(row) for row in getattr(block_grid, "walkable_matrix", []) or []]
        for row_index, row in enumerate(getattr(block_grid, "cell_key_matrix", []) or []):
            for col_index, cell_key in enumerate(row):
                if cell_key is not None and str(cell_key) in occupied:
                    matrix[row_index][col_index] = 2
        out[str(block_id)] = matrix
    return out


def _source_points(source_occupants: list[dict[str, object]]) -> list[tuple[float, float, float]]:
    points: list[tuple[float, float, float]] = []
    for item in source_occupants:
        try:
            points.append((float(item["x"]), float(item["y"]), float(item["z"])))
        except (KeyError, TypeError, ValueError):
            continue
    return points


def _default_spawn_source_func() -> SpawnSourceFunc:
    from ..algorithm.occupants import snap_source_occupants_to_agents

    return snap_source_occupants_to_agents


def _default_spawn_random_func() -> SpawnRandomFunc:
    from ntca_core.ca_simulation import spawn_parallel_random

    return spawn_parallel_random
