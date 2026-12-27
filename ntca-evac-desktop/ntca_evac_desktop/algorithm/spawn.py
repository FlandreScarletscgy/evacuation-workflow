from __future__ import annotations

from dataclasses import is_dataclass, replace
import math
import random
from typing import Any, Callable


SpawnSourceFunc = Callable[[Any, dict[str, Any], list[tuple[float, float, float]], int], list[Any]]
AgentFactory = Callable[[int, Any], Any]


def spawn_agents_with_block_overrides(
    *,
    plan: Any,
    compiled: dict[str, Any],
    source_points: list[tuple[float, float, float]],
    count: int,
    block_overrides: dict[str, int],
    seed: int | None,
    spawn_source_func: SpawnSourceFunc | None = None,
    source_agents: list[Any] | None = None,
    agent_factory: AgentFactory | None = None,
) -> list[Any]:
    overrides = _normalize_overrides(block_overrides)
    source_agents = list(source_agents or [])
    if not source_agents and source_points and spawn_source_func is not None:
        source_agents = list(spawn_source_func(plan, compiled, source_points, max(0, int(count))))

    kept_agents = [
        agent for agent in source_agents
        if _agent_block_id(plan, agent) not in overrides
    ]
    used_cell_keys = {
        str(getattr(agent, "cell_key"))
        for agent in kept_agents
        if getattr(agent, "cell_key", None) is not None
    }

    rng = random.Random(seed)
    generated_agents: list[Any] = []
    factory = agent_factory or _default_agent_factory
    for block_id in sorted(overrides):
        generated_agents.extend(_spawn_block_agents(
            plan=plan,
            block_id=block_id,
            count=overrides[block_id],
            rng=rng,
            used_cell_keys=used_cell_keys,
            agent_factory=factory,
        ))

    return _renumber_agents([*kept_agents, *generated_agents])


def _spawn_block_agents(
    *,
    plan: Any,
    block_id: str,
    count: int,
    rng: random.Random,
    used_cell_keys: set[str],
    agent_factory: AgentFactory,
) -> list[Any]:
    if count <= 0:
        return []
    candidates = _reachable_block_cells(plan, block_id)
    if not candidates:
        return []

    unused = [cell for cell in candidates if _cell_key(cell) not in used_cell_keys]
    pool = unused or candidates
    rng.shuffle(pool)
    agents: list[Any] = []
    for index in range(count):
        cell = pool[index] if index < len(pool) else rng.choice(pool)
        used_cell_keys.add(_cell_key(cell))
        agents.append(agent_factory(len(agents), cell))
    return agents


def _reachable_block_cells(plan: Any, block_id: str) -> list[Any]:
    cells = getattr(plan, "cells", {}) or {}
    static_fields = getattr(plan, "static_fields", {}) or {}
    block_field = static_fields.get(block_id, {}) if isinstance(static_fields, dict) else {}
    out = []
    for cell in cells.values():
        if _cell_block_id(cell) != block_id:
            continue
        distance = block_field.get(_cell_key(cell), float("inf"))
        try:
            if math.isfinite(float(distance)):
                out.append(cell)
        except (TypeError, ValueError):
            continue
    return sorted(out, key=_cell_key)


def _agent_block_id(plan: Any, agent: Any) -> str | None:
    region_id = getattr(agent, "region_id", None)
    if region_id is not None:
        return str(region_id)
    cell_key = getattr(agent, "cell_key", None)
    if cell_key is None:
        return None
    cell = (getattr(plan, "cells", {}) or {}).get(str(cell_key))
    return _cell_block_id(cell) if cell is not None else None


def _cell_block_id(cell: Any) -> str:
    return str(getattr(cell, "block_id", getattr(cell, "region_id", "")))


def _cell_key(cell: Any) -> str:
    return str(getattr(cell, "key"))


def _normalize_overrides(block_overrides: dict[str, int]) -> dict[str, int]:
    out = {}
    for block_id, count in (block_overrides or {}).items():
        if block_id is None:
            continue
        out[str(block_id)] = max(0, int(count))
    return out


def _renumber_agents(agents: list[Any]) -> list[Any]:
    out = []
    for index, agent in enumerate(agents):
        if is_dataclass(agent):
            out.append(replace(agent, id=index))
            continue
        try:
            agent.id = index
        except AttributeError:
            pass
        out.append(agent)
    return out


def _default_agent_factory(agent_id: int, cell: Any) -> Any:
    from ntca_core.data_structure import ParallelAgent

    return ParallelAgent(
        id=agent_id,
        cell_key=_cell_key(cell),
        region_id=_cell_block_id(cell),
        x=float(getattr(cell, "cx")),
        y=float(getattr(cell, "cy")),
    )
