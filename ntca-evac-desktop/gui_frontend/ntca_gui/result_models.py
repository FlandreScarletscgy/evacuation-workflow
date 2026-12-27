from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path


SOURCE_CONFIG = {
    "pathfinder": ("Pathfinder", "#1f77b4", "solid"),
    "python_ntca": ("Python-NTCA", "#d62728", "solid"),
    "c_ntca": ("C-NTCA", "#ff7f0e", "solid"),
    "c_traditional_ca": ("C-传统CA", "#555555", "dash"),
}

SOURCE_ORDER = ("pathfinder", "python_ntca", "c_ntca", "c_traditional_ca")


@dataclass
class CurveSeries:
    label: str
    source: str
    metric: str
    times: list[float]
    values: list[float]
    color: str
    style: str = "solid"


@dataclass
class ComponentSeries:
    key: str
    label: str
    component_type: str
    source: str
    occupancy: CurveSeries
    density: CurveSeries | None = None
    area_m2: float | None = None
    cells: int | None = None


@dataclass
class EvacRunSummary:
    source: str
    initial_count: int
    total_evac_time: float | None
    average_exit_time: float | None = None
    max_exit_time: float | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class EvacRunData:
    name: str
    source: str
    rooms_csv: Path | None
    occupants_csv: Path | None
    doors_csv: Path | None
    summary: EvacRunSummary
    exited: CurveSeries
    remaining: CurveSeries
    components: dict[str, ComponentSeries] = field(default_factory=dict)


@dataclass
class ComparisonMetrics:
    source: str
    reference_source: str
    metric: str
    total_time_diff: float | None
    total_time_diff_percent: float | None
    mae: float | None
    max_diff: float | None
    rmse: float | None
    compared_points: int
    warnings: list[str] = field(default_factory=list)


def source_label(source: str) -> str:
    return SOURCE_CONFIG.get(source, (source, "#333333", "solid"))[0]


def source_color(source: str) -> str:
    return SOURCE_CONFIG.get(source, (source, "#333333", "solid"))[1]


def source_style(source: str) -> str:
    return SOURCE_CONFIG.get(source, (source, "#333333", "solid"))[2]


def series_for_metric(run: EvacRunData, metric: str) -> CurveSeries:
    if metric == "remaining":
        return run.remaining
    if metric == "flow":
        return flow_series(run.exited)
    return run.exited


def component_series_for_metric(component: ComponentSeries, metric: str) -> CurveSeries | None:
    if metric == "density":
        return component.density
    return component.occupancy


def flow_series(series: CurveSeries) -> CurveSeries:
    times: list[float] = []
    values: list[float] = []
    for index in range(1, min(len(series.times), len(series.values))):
        left_t = series.times[index - 1]
        right_t = series.times[index]
        span = right_t - left_t
        if span <= 0:
            continue
        times.append(right_t)
        values.append((series.values[index] - series.values[index - 1]) / span)
    return CurveSeries(
        label=f"{series.label} flow",
        source=series.source,
        metric="flow",
        times=times,
        values=values,
        color=series.color,
        style=series.style,
    )


def peak_value(series: CurveSeries) -> tuple[float, float] | None:
    if not series.times or not series.values:
        return None
    best_index = max(range(len(series.values)), key=lambda index: series.values[index])
    return float(series.values[best_index]), float(series.times[best_index])


def clear_time(series: CurveSeries) -> float | None:
    if not series.times or not series.values or max(series.values, default=0) <= 0:
        return None
    seen_positive = False
    for time_value, value in zip(series.times, series.values):
        if value > 0:
            seen_positive = True
        elif seen_positive:
            return float(time_value)
    return None


def initial_count_from_series(exited: list[float], remaining: list[float]) -> int:
    totals = [
        int(round(e + r))
        for e, r in zip(exited, remaining)
        if math.isfinite(e) and math.isfinite(r)
    ]
    return max(totals) if totals else 0


def total_evac_time(times: list[float], exited: list[float], initial_count: int) -> float | None:
    if initial_count <= 0:
        return None
    for time_value, exited_value in zip(times, exited):
        if exited_value >= initial_count:
            return float(time_value)
    return None


def interpolate_value(times: list[float], values: list[float], target: float) -> float:
    if not times or not values:
        raise ValueError("cannot interpolate an empty series")
    if len(times) != len(values):
        raise ValueError("time and value series length mismatch")
    if target <= times[0]:
        return float(values[0])
    if target >= times[-1]:
        return float(values[-1])
    for index in range(1, len(times)):
        left_t = times[index - 1]
        right_t = times[index]
        if target > right_t:
            continue
        left_v = values[index - 1]
        right_v = values[index]
        span = right_t - left_t
        if span <= 0:
            return float(right_v)
        ratio = (target - left_t) / span
        return float(left_v + (right_v - left_v) * ratio)
    return float(values[-1])


def compare_runs(reference: EvacRunData, candidate: EvacRunData, metric: str) -> ComparisonMetrics:
    ref_series = series_for_metric(reference, metric)
    cand_series = series_for_metric(candidate, metric)
    warnings: list[str] = []
    if reference.summary.initial_count != candidate.summary.initial_count:
        warnings.append(
            f"initial count mismatch: Pathfinder {reference.summary.initial_count}, "
            f"{source_label(candidate.source)} {candidate.summary.initial_count}"
        )
    if len(ref_series.times) < 1 or len(cand_series.times) < 1:
        warnings.append("not enough time points for comparison")
        return ComparisonMetrics(
            source=candidate.source,
            reference_source=reference.source,
            metric=metric,
            total_time_diff=None,
            total_time_diff_percent=None,
            mae=None,
            max_diff=None,
            rmse=None,
            compared_points=0,
            warnings=warnings,
        )

    diffs: list[float] = []
    for ref_time, ref_value in zip(ref_series.times, ref_series.values):
        candidate_value = interpolate_value(cand_series.times, cand_series.values, ref_time)
        diffs.append(abs(candidate_value - ref_value))

    mae = sum(diffs) / len(diffs) if diffs else None
    max_diff = max(diffs) if diffs else None
    rmse = math.sqrt(sum(diff * diff for diff in diffs) / len(diffs)) if diffs else None

    total_diff = None
    total_percent = None
    if reference.summary.total_evac_time is not None and candidate.summary.total_evac_time is not None:
        total_diff = candidate.summary.total_evac_time - reference.summary.total_evac_time
        if reference.summary.total_evac_time > 0:
            total_percent = total_diff / reference.summary.total_evac_time

    warnings.extend(reference.summary.warnings)
    warnings.extend(candidate.summary.warnings)
    return ComparisonMetrics(
        source=candidate.source,
        reference_source=reference.source,
        metric=metric,
        total_time_diff=total_diff,
        total_time_diff_percent=total_percent,
        mae=mae,
        max_diff=max_diff,
        rmse=rmse,
        compared_points=len(diffs),
        warnings=warnings,
    )
