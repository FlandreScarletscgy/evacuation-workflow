from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

from .policy import to_c_engine_id


SimulateFunc = Callable[..., Any]


def run_c_simulation(
    *,
    plan: Any,
    agents: list[Any],
    engine: object,
    settings: dict[str, object],
    project_root: str | Path,
    simulate_func: SimulateFunc | None = None,
    cpu_count_func: Callable[[], int | None] | None = None,
) -> Any:
    """Run Program A simulation through the existing C runner only."""
    runner = simulate_func or _default_simulate_func()
    max_steps = int(settings.get("max_steps", 0) or 0)
    workers = settings.get("workers")
    threads = int(workers) if workers is not None else _auto_threads(cpu_count_func)

    return runner(
        plan,
        agents,
        max_steps=max_steps,
        threads=threads,
        project_root=Path(project_root),
        engine=to_c_engine_id(engine),
    )


def _auto_threads(cpu_count_func: Callable[[], int | None] | None) -> int:
    count = cpu_count_func() if cpu_count_func is not None else os.cpu_count()
    return max(1, int(count or 1))


def _default_simulate_func() -> SimulateFunc:
    from ntca_gui.c_engine_runner import simulate_with_c_engine

    return simulate_with_c_engine
