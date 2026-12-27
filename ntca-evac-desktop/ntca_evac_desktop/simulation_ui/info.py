from __future__ import annotations

from typing import Any


def build_info_values(
    *,
    scenario: Any,
    plan: Any,
    result: Any,
    current_index: int,
    settings: dict[str, object],
    cpu_count: int,
) -> tuple[dict[str, object], int, int]:
    frame_count = len(getattr(result, "per_step", []) or [])
    index = min(max(0, int(current_index)), max(0, frame_count - 1))
    step_data = result.per_step[index] if frame_count else {}
    seconds_per_step = float(settings.get("seconds_per_step", 1.0) or 1.0)
    evac_steps = int(getattr(result, "evac_time", -1))
    evac_seconds = "-" if evac_steps < 0 else f"{evac_steps * seconds_per_step:.2f}"

    values = {
        "scenario": getattr(scenario, "name", "-"),
        "grid_size": getattr(plan, "grid_size", "-"),
        "blocks": len(getattr(plan, "blocks", {}) or {}),
        "connectors": _shared_connector_count(plan),
        "buffers": len(getattr(plan, "buffer_grids", {}) or {}),
        "engine": settings.get("engine", "-"),
        "cpu_threads": max(1, int(cpu_count or 1)),
        "workers": getattr(result, "summary", {}).get("parallel_workers", "-"),
        "initial": int(getattr(result, "initial_count", 0)),
        "step": f"{index + 1 if frame_count else 0} / {frame_count}",
        "evacuated": step_data.get("evacuated", 0),
        "active": step_data.get("active", 0),
        "buffered": step_data.get("buffered", 0),
        "evac_steps": evac_steps,
        "evac_seconds": evac_seconds,
        "compute": f"{float(getattr(result, 'compute_seconds', 0.0)):.9f}",
        "max_buffered": int(getattr(result, "max_buffered", 0)),
        "transfers": int(getattr(result, "buffer_transfers", 0)),
    }
    return values, index, frame_count


def _shared_connector_count(plan: Any) -> int:
    return sum(
        1
        for item in (getattr(plan, "connect_grids", {}) or {}).values()
        if getattr(item, "node_type", None) == "shared"
    )
