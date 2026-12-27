from __future__ import annotations

import csv
from dataclasses import dataclass, field
import json
import math
from pathlib import Path
import re
from typing import Iterable


PROGRAM_B_SOURCE_ORDER = ("pathfinder", "c_ntca", "c_traditional_ca")
NTCA_SOURCES = ("c_ntca", "c_traditional_ca")
REQUIRED_GLOBAL_COLUMNS = ("time(s)", "Remaining (Total)", "Exited (Total)")

SOURCE_CONFIG = {
    "pathfinder": ("Pathfinder", "#1f77b4", "solid"),
    "c_ntca": ("C-NTCA", "#ff7f0e", "solid"),
    "c_traditional_ca": ("C-传统CA", "#555555", "dash"),
}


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
    room_label: str | None = None


@dataclass
class EvacRunSummary:
    source: str
    initial_count: int
    total_evac_time: float | None


@dataclass
class EvacRunData:
    source: str
    summary: EvacRunSummary
    exited: CurveSeries
    remaining: CurveSeries
    components: dict[str, ComponentSeries] = field(default_factory=dict)


def source_label(source: str) -> str:
    return SOURCE_CONFIG.get(source, (source, "#333333", "solid"))[0]


def source_color(source: str) -> str:
    return SOURCE_CONFIG.get(source, (source, "#333333", "solid"))[1]


def source_style(source: str) -> str:
    return SOURCE_CONFIG.get(source, (source, "#333333", "solid"))[2]


def load_pathfinder_run(directory: str | Path) -> EvacRunData:
    root = Path(directory)
    if not root.is_dir():
        raise FileNotFoundError(f"Pathfinder result directory not found: {root}")
    rooms_csv = _preferred_file(root, "_rooms.csv")
    doors_csv = _preferred_file(root, "_doors.csv")
    source_csv = rooms_csv or doors_csv
    if source_csv is None:
        raise FileNotFoundError(f"No *_rooms.csv or *_doors.csv found in {root}")

    run = load_global_rooms_csv(
        source_csv,
        source="pathfinder",
        include_components=rooms_csv is not None,
    )
    return run


def load_ntca_result_directory(directory: str | Path) -> EvacRunData:
    root = Path(directory)
    if not root.is_dir():
        raise FileNotFoundError(f"NTCA result directory not found: {root}")
    rooms_csv = root / "ntca_rooms.csv"
    if not rooms_csv.exists():
        candidates = _ntca_run_directories(root)
        if candidates:
            names = ", ".join(path.name for path in candidates[:5])
            raise FileNotFoundError(
                "Please choose one timestamped NTCA result directory, not the results root. "
                f"Available runs: {names}"
            )
        raise FileNotFoundError(f"No ntca_rooms.csv found in {root}")
    summary_path = root / "ntca_summary.json"
    if not summary_path.exists():
        raise FileNotFoundError(f"No ntca_summary.json found in {root}")

    payload = json.loads(summary_path.read_text(encoding="utf-8"))
    source = str(payload.get("source") or "")
    if source not in NTCA_SOURCES:
        raise ValueError(f"Unsupported NTCA result source: {source or '-'}")
    run = load_global_rooms_csv(
        rooms_csv,
        source=source,
        label=source_label(source),
    )
    _apply_component_metadata(run, payload)
    return run


def load_global_rooms_csv(
    path: str | Path,
    *,
    source: str,
    label: str | None = None,
    include_components: bool = True,
) -> EvacRunData:
    source = _validate_source(source)
    csv_path = Path(path)
    if not csv_path.exists():
        raise FileNotFoundError(f"rooms CSV not found: {csv_path}")

    times: list[float] = []
    remaining: list[float] = []
    exited: list[float] = []
    component_values: dict[str, list[float]] = {}
    component_times: dict[str, list[float]] = {}
    component_meta: dict[str, dict[str, str]] = {}

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        raw_header = next(reader, None)
        if not raw_header:
            raise ValueError(f"{csv_path.name} has no header row")
        header = [_normalized_header(field) for field in raw_header]
        required = {
            column: _required_index(header, column, csv_path)
            for column in REQUIRED_GLOBAL_COLUMNS
        }
        component_columns = _component_columns(header, source) if include_components else []
        for row in reader:
            if not row:
                continue
            time_text = _row_value(row, required["time(s)"])
            if not time_text:
                continue
            time_value = _parse_float(time_text, "time(s)", csv_path)
            times.append(time_value)
            remaining.append(_parse_count(_row_value(row, required["Remaining (Total)"]), "Remaining (Total)", csv_path))
            exited.append(_parse_count(_row_value(row, required["Exited (Total)"]), "Exited (Total)", csv_path))
            for column in component_columns:
                value_text = _row_value(row, int(column["index"]))
                if not value_text:
                    continue
                try:
                    value = _parse_float(value_text, str(column["label"]), csv_path)
                except ValueError:
                    continue
                key = str(column["key"])
                component_meta[key] = column
                component_values.setdefault(key, []).append(value)
                component_times.setdefault(key, []).append(time_value)

    if not times:
        raise ValueError(f"{csv_path.name} has no time data rows")

    run_label = label or source_label(source)
    initial_count = initial_count_from_series(exited, remaining)
    summary = EvacRunSummary(
        source=source,
        initial_count=initial_count,
        total_evac_time=total_evac_time(times, exited, initial_count),
    )
    components = _build_components(
        source=source,
        component_meta=component_meta,
        component_values=component_values,
        component_times=component_times,
    )
    return EvacRunData(
        source=source,
        summary=summary,
        exited=CurveSeries(run_label, source, "exited", times, exited, source_color(source), source_style(source)),
        remaining=CurveSeries(run_label, source, "remaining", times, remaining, source_color(source), source_style(source)),
        components=components,
    )


def component_labels(runs: Iterable[EvacRunData], mode: str) -> list[str]:
    labels: set[str] = set()
    for run in runs:
        if run.source not in NTCA_SOURCES:
            continue
        for component in run.components.values():
            if mode == "block":
                if component.component_type == "ntca_block":
                    labels.add(component.label)
            elif component.component_type == "ntca_room":
                labels.add(component.label)
    return sorted(labels)


def selected_component_series(
    runs: Iterable[EvacRunData],
    *,
    selected_label: str,
    mode: str,
) -> list[CurveSeries]:
    if not selected_label:
        return []
    if mode == "block":
        return _selected_block_series(list(runs), selected_label)
    return _selected_room_series(list(runs), selected_label)


def _selected_room_series(runs: list[EvacRunData], selected_label: str) -> list[CurveSeries]:
    out: list[CurveSeries] = []
    for source in NTCA_SOURCES:
        run = _run_for_source(runs, source)
        component = _matching_component(run, "ntca_room", selected_label) if run is not None else None
        if component is not None:
            out.append(_display_component_series(run.source, component.label, component.occupancy))
    if not out:
        return out
    reference = _pathfinder_reference_series(runs, selected_label)
    if reference is not None:
        out.append(reference)
    return out


def _selected_block_series(runs: list[EvacRunData], selected_label: str) -> list[CurveSeries]:
    out: list[CurveSeries] = []
    room_label = _room_label_for_selected_block(runs, selected_label)
    for source in NTCA_SOURCES:
        run = _run_for_source(runs, source)
        if run is None:
            continue
        room = _matching_room_component(run, room_label)
        if room is not None:
            out.append(_display_component_series(run.source, room.label, room.occupancy))
        block = _matching_component(run, "ntca_block", selected_label)
        if block is not None:
            out.append(_display_component_series(run.source, block.label, block.occupancy))
    if not out:
        return out
    reference = _pathfinder_reference_series(runs, room_label)
    if reference is not None:
        out.append(reference)
    return out


def _run_for_source(runs: list[EvacRunData], source: str) -> EvacRunData | None:
    for run in runs:
        if run.source == source:
            return run
    return None


def _matching_component(run: EvacRunData, component_type: str, label: str) -> ComponentSeries | None:
    for component in run.components.values():
        if component.component_type == component_type and component.label == label:
            return component
    return None


def _matching_room_component(run: EvacRunData, room_label: str) -> ComponentSeries | None:
    for component in run.components.values():
        if component.component_type == "ntca_room" and _same_room_label(component.label, room_label):
            return component
    return None


def _pathfinder_reference_series(runs: list[EvacRunData], room_label: str) -> CurveSeries | None:
    run = _run_for_source(runs, "pathfinder")
    if run is None:
        return None
    out: list[CurveSeries] = []
    for component in run.components.values():
        if component.component_type == "pathfinder_room" and _same_room_label(component.label, room_label):
            out.append(_display_component_series(run.source, component.label, component.occupancy))
    return out[0] if out else None


def series_for_metric(run: EvacRunData, metric: str) -> CurveSeries:
    if metric == "remaining":
        return run.remaining
    return run.exited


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


def _room_label_for_selected_block(runs: list[EvacRunData], selected_label: str) -> str:
    for run in runs:
        if run.source == "pathfinder":
            continue
        for component in run.components.values():
            if component.component_type == "ntca_block" and component.label == selected_label:
                return component.room_label or _parent_label_from_block_label(component.label)
    return _parent_label_from_block_label(selected_label)


def _display_component_series(source: str, label: str, series: CurveSeries) -> CurveSeries:
    prefix = source_label(source)
    return CurveSeries(
        label=f"{prefix} {label}",
        source=series.source,
        metric=series.metric,
        times=list(series.times),
        values=list(series.values),
        color=series.color,
        style=series.style,
    )


def _preferred_file(directory: Path, suffix: str) -> Path | None:
    exact = directory / f"{directory.name}{suffix}"
    if exact.exists():
        return exact
    matches = sorted(path for path in directory.glob(f"*{suffix}") if path.is_file())
    return matches[0] if matches else None


def _ntca_run_directories(directory: Path) -> list[Path]:
    return sorted(
        (
            path for path in directory.iterdir()
            if path.is_dir()
            and (path / "ntca_rooms.csv").exists()
            and (path / "ntca_summary.json").exists()
        ),
        key=lambda path: path.name,
        reverse=True,
    )


def _validate_source(source: str) -> str:
    if source not in PROGRAM_B_SOURCE_ORDER:
        raise ValueError(f"Unsupported Program B source: {source or '-'}")
    return source


def _build_components(
    *,
    source: str,
    component_meta: dict[str, dict[str, str]],
    component_values: dict[str, list[float]],
    component_times: dict[str, list[float]],
) -> dict[str, ComponentSeries]:
    components: dict[str, ComponentSeries] = {}
    color = source_color(source)
    style = source_style(source)
    for key, values in component_values.items():
        meta = component_meta[key]
        label = str(meta["label"])
        components[key] = ComponentSeries(
            key=key,
            label=label,
            component_type=str(meta["component_type"]),
            source=source,
            occupancy=CurveSeries(
                label,
                source,
                "occupancy",
                component_times.get(key, []),
                values,
                color,
                style,
            ),
            room_label=meta.get("room_label"),
        )
    return components


def _apply_component_metadata(run: EvacRunData, payload: dict) -> None:
    components = payload.get("components") if isinstance(payload, dict) else None
    if not isinstance(components, dict):
        return
    room_meta = components.get("rooms", {}) if isinstance(components.get("rooms"), dict) else {}
    block_meta = components.get("blocks", {}) if isinstance(components.get("blocks"), dict) else {}
    for component in run.components.values():
        meta = None
        component_id = None
        if component.component_type == "ntca_room":
            component_id = _component_id(component.key, "room:")
            meta = room_meta.get(component_id or "")
        elif component.component_type == "ntca_block":
            component_id = _component_id(component.key, "block:")
            meta = block_meta.get(component_id or "")
        if not isinstance(meta, dict):
            continue
        base_label = str(meta.get("label") or component.label)
        label = base_label
        if component.component_type == "ntca_block" and component_id and component_id not in base_label:
            label = f"{base_label} [{component_id}]"
        component.label = label
        component.occupancy.label = label
        component.room_label = str(
            meta.get("room_label")
            or meta.get("label")
            or _parent_label_from_block_label(label)
        )


def _component_columns(header: list[str], source: str) -> list[dict[str, str | int]]:
    out: list[dict[str, str | int]] = []
    seen: dict[str, int] = {}
    required = set(REQUIRED_GLOBAL_COLUMNS)
    for index, name in enumerate(header):
        if name in required or not name:
            continue
        if name.startswith("block:"):
            block_id = name.removeprefix("block:")
            out.append(_component_column(index, source, f"block:{block_id}", f"block:{block_id}", "ntca_block"))
        elif name.startswith("room:"):
            room_key = name.removeprefix("room:")
            out.append(_component_column(index, source, f"room:{room_key}", f"room:{room_key}", "ntca_room"))
        elif source == "pathfinder":
            seen[name] = seen.get(name, 0) + 1
            suffix = "" if seen[name] == 1 else f" #{seen[name]}"
            out.append(_component_column(index, source, f"room:{name}#{index}", f"{name}{suffix}", "pathfinder_room", room_label=name))
    return out


def _component_column(
    index: int,
    source: str,
    suffix: str,
    label: str,
    component_type: str,
    *,
    room_label: str | None = None,
) -> dict[str, str | int]:
    key = f"{source}:{suffix}"
    return {
        "index": index,
        "key": key,
        "label": label,
        "component_type": component_type,
        "room_label": room_label or label,
    }


def _same_room_label(left: object, right: object) -> bool:
    return _normalized_room_label(left) == _normalized_room_label(right)


def _normalized_room_label(label: object) -> str:
    text = _parent_label_from_block_label(label)
    text = re.sub(r"\s+#\d+$", "", text).strip()
    return text.casefold()


def _parent_label_from_block_label(label: object) -> str:
    text = str(label or "").strip()
    text = re.sub(r"\s*\[[^\]]+\]\s*$", "", text).strip()
    text = re.sub(r"\s*\([^)]*\)\s*$", "", text).strip()
    if " · " in text:
        text = text.split(" · ", 1)[0].strip()
    return text


def _component_id(key: object, marker: str) -> str | None:
    text = str(key or "")
    if marker not in text:
        return None
    return text.rsplit(marker, 1)[-1]


def _normalized_header(value: str) -> str:
    return str(value or "").strip().lstrip("\ufeff")


def _required_index(header: list[str], column: str, path: Path) -> int:
    try:
        return header.index(column)
    except ValueError as exc:
        raise ValueError(f"{path.name} is missing required column: {column}") from exc


def _row_value(row: list[str], index: int) -> str:
    if index >= len(row):
        return ""
    return str(row[index]).strip()


def _parse_float(value: str, column: str, path: Path) -> float:
    try:
        return float(str(value).strip())
    except ValueError as exc:
        raise ValueError(f"{path.name} column {column} contains non-numeric value: {value!r}") from exc


def _parse_count(value: str, column: str, path: Path) -> int:
    return int(round(_parse_float(value, column, path)))
