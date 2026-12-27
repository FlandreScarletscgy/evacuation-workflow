"""Batch scan utilities for phase-transition experiments."""

from __future__ import annotations

import time
from typing import Any

from pf_evac.data_structure import ParallelPlan

from .executor import simulate_parallel
from .spawn import spawn_parallel_from_points, spawn_parallel_random


def _mode_label(counts: dict[str, int], fallback: str = "") -> str:
    if not counts:
        return fallback
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))[0][0]

def run_parallel_scan(
    plan: ParallelPlan,
    counts: list[int],
    seeds: list[int],
    max_steps: int,
    spawn_mode: str = "random",
    occupant_points: list[tuple[float, float]] | None = None,
    parallel_workers: int | None = None,
) -> dict[str, Any]:
    """Run a compact batch scan for phase-transition experiments.

    The scan deliberately omits full paths and time-series payloads. It keeps
    per-run scalar metrics plus per-count aggregates suitable for plots.
    """
    if spawn_mode not in {"random", "occupants"}:
        raise ValueError("spawn_mode must be random or occupants")
    if not counts:
        raise ValueError("counts must not be empty")
    if not seeds:
        raise ValueError("seeds must not be empty")
    if spawn_mode == "occupants" and occupant_points is None:
        raise ValueError("occupant_points are required for occupants mode")

    scan_started_at = time.perf_counter()
    runs: list[dict[str, Any]] = []
    for count in counts:
        for seed in seeds:
            if spawn_mode == "random":
                agents = spawn_parallel_random(plan, count, seed=seed)
            else:
                agents = spawn_parallel_from_points(
                    plan,
                    occupant_points or [],
                    limit=count,
                )
            result = simulate_parallel(
                plan,
                agents,
                max_steps=max_steps,
                seed=seed,
                record_paths=False,
                record_region_series=False,
                record_connector_series=False,
                parallel_workers=parallel_workers,
            )
            phase = result.phase_analysis
            metrics = dict(phase.get("metrics", {}))
            runs.append({
                "count": count,
                "seed": seed,
                "initial_count": result.initial_count,
                "steps": result.steps,
                "evac_time": result.evac_time,
                "completed": result.evac_time >= 0,
                "phase": str(phase.get("phase", "")),
                "selected_model": str(phase.get("selected_model", "")),
                "blocked_ratio": float(metrics.get("blocked_ratio", 0.0)),
                "peak_region_density": float(metrics.get("peak_region_density", 0.0)),
                "peak_buffered": int(metrics.get("peak_buffered", 0)),
                "queue_ratio": float(metrics.get("queue_ratio", 0.0)),
                "total_moves": int(result.summary.get("total_moves", 0)),
                "total_blocked": int(result.summary.get("total_blocked", 0)),
                "total_transfers": int(result.summary.get("total_transfers", 0)),
                "compute_seconds": result.compute_seconds,
                "compute_ms": result.compute_seconds * 1000.0,
            })

    aggregates: list[dict[str, Any]] = []
    for count in counts:
        group = [run for run in runs if run["count"] == count]
        completed = [run for run in group if run["completed"]]
        phase_counts: dict[str, int] = {}
        model_counts: dict[str, int] = {}
        for run in group:
            phase_counts[run["phase"]] = phase_counts.get(run["phase"], 0) + 1
            model_counts[run["selected_model"]] = model_counts.get(run["selected_model"], 0) + 1
        group_compute_seconds = sum(float(run["compute_seconds"]) for run in group)
        aggregates.append({
            "count": count,
            "runs": len(group),
            "completed_runs": len(completed),
            "completion_rate": len(completed) / len(group) if group else 0.0,
            "avg_evac_time": (
                sum(run["evac_time"] for run in completed) / len(completed)
                if completed else -1.0
            ),
            "avg_blocked_ratio": (
                sum(run["blocked_ratio"] for run in group) / len(group)
                if group else 0.0
            ),
            "avg_peak_region_density": (
                sum(run["peak_region_density"] for run in group) / len(group)
                if group else 0.0
            ),
            "max_peak_buffered": max((run["peak_buffered"] for run in group), default=0),
            "avg_compute_seconds": (
                group_compute_seconds / len(group)
                if group else 0.0
            ),
            "max_compute_seconds": max(
                (float(run["compute_seconds"]) for run in group),
                default=0.0,
            ),
            "cases_per_second": (
                len(group) / group_compute_seconds
                if group_compute_seconds > 0 else 0.0
            ),
            "phase_counts": phase_counts,
            "dominant_phase": _mode_label(phase_counts),
            "selected_model_counts": model_counts,
            "selected_model": _mode_label(model_counts),
        })

    scan_compute_seconds = max(0.0, time.perf_counter() - scan_started_at)
    return {
        "grid_size": plan.grid_size,
        "spawn_mode": spawn_mode,
        "counts": counts,
        "seeds": seeds,
        "max_steps": max_steps,
        "runs": runs,
        "aggregates": aggregates,
        "stats": {
            "cases": len(runs),
            "counts": len(counts),
            "seeds": len(seeds),
            "completed_cases": sum(1 for run in runs if run["completed"]),
        },
        "timing": {
            "compute_seconds": scan_compute_seconds,
            "compute_ms": scan_compute_seconds * 1000.0,
            "avg_case_compute_seconds": (
                sum(float(run["compute_seconds"]) for run in runs) / len(runs)
                if runs else 0.0
            ),
            "max_case_compute_seconds": max(
                (float(run["compute_seconds"]) for run in runs),
                default=0.0,
            ),
            "cases_per_second": (
                len(runs) / scan_compute_seconds
                if scan_compute_seconds > 0 else 0.0
            ),
        },
    }
