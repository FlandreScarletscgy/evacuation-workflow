from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .policy import normalize_engine
from .engine import run_c_simulation
from .spawn import spawn_agents_with_block_overrides


BuildPlanFunc = Callable[[dict[str, Any]], Any]
SpawnSourceFunc = Callable[[Any, dict[str, Any], list[tuple[float, float, float]], int], list[Any]]
SpawnRandomFunc = Callable[[Any, int, int | None], list[Any]]
SpawnBlockOverridesFunc = Callable[..., list[Any]]
RunCFunc = Callable[..., Any]


@dataclass(frozen=True)
class ProgramASimulationState:
    plan: Any
    agents: list[Any]
    result: Any
    engine: str
    source_agents: list[Any] | None = None


def run_program_a_simulation(
    *,
    scenario: Any,
    source_occupants: list[dict[str, object]],
    settings: dict[str, object],
    project_root: str | Path,
    spawn_block_overrides: dict[str, int] | None = None,
    build_plan_func: BuildPlanFunc | None = None,
    spawn_source_func: SpawnSourceFunc | None = None,
    spawn_random_func: SpawnRandomFunc | None = None,
    spawn_block_overrides_func: SpawnBlockOverridesFunc | None = None,
    run_c_func: RunCFunc | None = None,
    prebuilt_plan: Any | None = None,
    prebuilt_agents: list[Any] | None = None,
    prebuilt_source_agents: list[Any] | None = None,
) -> ProgramASimulationState:
    engine = normalize_engine(settings.get("engine"))
    compiled = dict(getattr(scenario, "compiled"))
    plan_compiled = _compiled_for_engine(compiled, engine)
    reuse_preview = prebuilt_plan is not None and (
        engine != "C-传统CA" or not bool(getattr(prebuilt_plan, "paper_mode", False))
    )
    plan = (
        prebuilt_plan
        if reuse_preview
        else (build_plan_func or _default_build_plan_func())(plan_compiled)
    )
    count = max(0, int(settings.get("count", 0) or 0))
    seed = settings.get("seed")
    seed_value = int(seed) if seed is not None else None

    if reuse_preview and prebuilt_agents is not None:
        agents = list(prebuilt_agents)
        source_agents = list(prebuilt_source_agents or [])
    else:
        agents = []
        source_agents = []
        source_points = _source_points(source_occupants)
        source_spawner = spawn_source_func or _default_spawn_source_func()
        block_overrides = dict(spawn_block_overrides or {})
        if source_points:
            source_agents = source_spawner(
                plan,
                plan_compiled,
                source_points,
                count,
            )
        if block_overrides:
            agents = (spawn_block_overrides_func or spawn_agents_with_block_overrides)(
                plan=plan,
                compiled=plan_compiled,
                source_points=source_points,
                count=count,
                block_overrides=block_overrides,
                seed=seed_value,
                spawn_source_func=source_spawner,
                source_agents=source_agents,
            )
        elif source_agents:
            agents = source_agents
        if not agents:
            agents = (spawn_random_func or _default_spawn_random_func())(
                plan,
                count,
                seed_value,
            )

    runner = run_c_func or run_c_simulation
    result = runner(
        plan=plan,
        agents=agents,
        engine=engine,
        settings={**settings, "engine": engine},
        project_root=Path(project_root),
    )
    return ProgramASimulationState(
        plan=plan,
        source_agents=source_agents,
        agents=agents,
        result=result,
        engine=engine,
    )


def _compiled_for_engine(compiled: dict[str, Any], engine: str) -> dict[str, Any]:
    """Keep the frozen traditional baseline on its legacy monotone field plan."""

    if engine != "C-传统CA" or "ntca_model" not in compiled:
        return compiled
    legacy = dict(compiled)
    legacy.pop("ntca_model", None)
    return legacy


def _source_points(source_occupants: list[dict[str, object]]) -> list[tuple[float, float, float]]:
    out: list[tuple[float, float, float]] = []
    for item in source_occupants:
        try:
            out.append((float(item["x"]), float(item["y"]), float(item["z"])))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _default_build_plan_func() -> BuildPlanFunc:
    from ntca_core.shortest_path import build_plan

    return build_plan


def _default_spawn_source_func() -> SpawnSourceFunc:
    from .occupants import snap_source_occupants_to_agents

    return snap_source_occupants_to_agents


def _default_spawn_random_func() -> SpawnRandomFunc:
    from ntca_core.ca_simulation import spawn_parallel_random

    return spawn_parallel_random
