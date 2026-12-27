from __future__ import annotations

import json
from pathlib import Path

from ntca_core.data_structure import ParallelAgent, ParallelPlan


Point3D = tuple[float, float, float]


def load_pathfinder_occupants(path: Path) -> list[Point3D]:
    """Read Pathfinder [occupants] locations as x/y/z points."""
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return []

    section = ""
    points: list[Point3D] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line.lower()
            continue
        if section != "[occupants]":
            continue
        if ":" not in line:
            continue
        _index, payload = line.split(":", 1)
        try:
            data = json.loads(payload.strip())
            coords = [float(value) for value in str(data.get("loc", "")).split()]
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        if len(coords) >= 3:
            points.append((coords[0], coords[1], coords[2]))
    return points


def spawn_from_pathfinder_occupants(
    plan: ParallelPlan,
    compiled: dict,
    occupants: list[Point3D],
    limit: int,
) -> list[ParallelAgent]:
    """Snap Pathfinder occupants to reachable cells, preferring matching z."""
    if limit <= 0 or not occupants:
        return []

    z_by_key = _cell_z_index(compiled)
    candidates = [
        cell
        for key, cell in plan.cells.items()
        if plan.static_fields.get(cell.block_id, {}).get(key, float("inf")) < float("inf")
    ]
    if not candidates:
        return []

    used: set[str] = set()
    agents: list[ParallelAgent] = []
    for x, y, z in occupants[:limit]:
        best = None
        best_score = float("inf")
        for cell in candidates:
            if cell.key in used:
                continue
            dz = z_by_key.get(cell.key, z) - z
            score = (cell.cx - x) ** 2 + (cell.cy - y) ** 2 + (dz * 8.0) ** 2
            if score < best_score:
                best = cell
                best_score = score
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


def _cell_z_index(compiled: dict) -> dict[str, float]:
    out: dict[str, float] = {}
    for runtime in compiled.get("region_runtimes", []):
        if not isinstance(runtime, dict):
            continue
        for cell in runtime.get("cells", []):
            if not isinstance(cell, dict) or "key" not in cell or "z" not in cell:
                continue
            try:
                out[str(cell["key"])] = float(cell["z"])
            except (TypeError, ValueError):
                continue
    return out
