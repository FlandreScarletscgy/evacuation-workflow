from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


Point3D = tuple[float, float, float]
AgentFactory = Callable[[int, Any], Any]


@dataclass
class _KdNode:
    point: tuple[float, float, float]
    cell: Any
    axis: int
    left: "_KdNode | None" = None
    right: "_KdNode | None" = None


def snap_source_occupants_to_agents(
    plan: Any,
    compiled: dict[str, Any],
    occupants: list[Point3D],
    limit: int,
    *,
    agent_factory: AgentFactory | None = None,
) -> list[Any]:
    """Snap Pathfinder occupants to reachable cells using an exact 3D KD-tree."""
    if limit <= 0 or not occupants:
        return []

    z_by_key = _cell_z_index(compiled)
    candidates = [
        cell
        for key, cell in (getattr(plan, "cells", {}) or {}).items()
        if _is_reachable(plan, key, cell)
    ]
    if not candidates:
        return []

    root = _build_kd_tree([
        ((float(cell.cx), float(cell.cy), float(z_by_key.get(cell.key, 0.0)) * 8.0), cell)
        for cell in candidates
    ])
    make_agent = agent_factory or _default_agent_factory
    used: set[str] = set()
    agents: list[Any] = []
    for x, y, z in occupants[:limit]:
        cell = _nearest_unused(root, (float(x), float(y), float(z) * 8.0), used)
        if cell is None:
            break
        used.add(str(cell.key))
        agents.append(make_agent(len(agents), cell))
    return agents


def _is_reachable(plan: Any, key: str, cell: Any) -> bool:
    fields = (getattr(plan, "static_fields", {}) or {}).get(getattr(cell, "block_id", None), {})
    return fields.get(key, float("inf")) < float("inf")


def _build_kd_tree(items: list[tuple[tuple[float, float, float], Any]], depth: int = 0) -> _KdNode | None:
    if not items:
        return None
    axis = depth % 3
    items.sort(key=lambda item: item[0][axis])
    mid = len(items) // 2
    return _KdNode(
        point=items[mid][0],
        cell=items[mid][1],
        axis=axis,
        left=_build_kd_tree(items[:mid], depth + 1),
        right=_build_kd_tree(items[mid + 1 :], depth + 1),
    )


def _nearest_unused(
    node: _KdNode | None,
    target: tuple[float, float, float],
    used: set[str],
) -> Any | None:
    best_cell = None
    best_score = float("inf")

    def search(current: _KdNode | None) -> None:
        nonlocal best_cell, best_score
        if current is None:
            return
        delta = target[current.axis] - current.point[current.axis]
        first, second = (current.left, current.right) if delta < 0 else (current.right, current.left)
        search(first)

        cell_key = str(current.cell.key)
        if cell_key not in used:
            score = _distance_sq(target, current.point)
            if score < best_score:
                best_score = score
                best_cell = current.cell

        if delta * delta < best_score:
            search(second)

    search(node)
    return best_cell


def _distance_sq(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2


def _cell_z_index(compiled: dict[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {}
    for runtime in compiled.get("region_runtimes", []) or []:
        if not isinstance(runtime, dict):
            continue
        for cell in runtime.get("cells", []) or []:
            if not isinstance(cell, dict) or "key" not in cell or "z" not in cell:
                continue
            try:
                out[str(cell["key"])] = float(cell["z"])
            except (TypeError, ValueError):
                continue
    return out


def _default_agent_factory(agent_id: int, cell: Any) -> Any:
    from ntca_core.data_structure import ParallelAgent

    return ParallelAgent(
        id=agent_id,
        cell_key=cell.key,
        region_id=cell.region_id,
        x=cell.cx,
        y=cell.cy,
    )
