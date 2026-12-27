from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from .result_models import (
    ComponentSeries,
    CurveSeries,
    EvacRunData,
    EvacRunSummary,
    initial_count_from_series,
    source_color,
    source_label,
    source_style,
    total_evac_time,
)


REQUIRED_GLOBAL_COLUMNS = ("time(s)", "Remaining (Total)", "Exited (Total)")


@dataclass(frozen=True)
class PathfinderResultFiles:
    directory: Path
    rooms_csv: Path | None
    occupants_csv: Path | None
    doors_csv: Path | None
    summary_txt: Path | None


@dataclass(frozen=True)
class OccupantStats:
    count: int
    average_exit_time: float | None
    max_exit_time: float | None


def find_pathfinder_result_files(directory: Path) -> PathfinderResultFiles:
    directory = Path(directory)
    if not directory.exists() or not directory.is_dir():
        raise FileNotFoundError(f"Pathfinder result directory not found: {directory}")
    return PathfinderResultFiles(
        directory=directory,
        rooms_csv=_preferred_file(directory, "_rooms.csv"),
        occupants_csv=_preferred_file(directory, "_occupants.csv"),
        doors_csv=_preferred_file(directory, "_doors.csv"),
        summary_txt=_preferred_file(directory, "_summary.txt"),
    )


def _preferred_file(directory: Path, suffix: str) -> Path | None:
    exact = directory / f"{directory.name}{suffix}"
    if exact.exists():
        return exact
    matches = sorted(path for path in directory.glob(f"*{suffix}") if path.is_file())
    return matches[0] if matches else None


def _header_lookup(fieldnames: list[str] | None) -> dict[str, str]:
    if not fieldnames:
        return {}
    lookup: dict[str, str] = {}
    for field in fieldnames:
        key = field.strip().lstrip("\ufeff")
        lookup[key] = field
    return lookup


def _normalized_header(value: str) -> str:
    return str(value or "").strip().lstrip("\ufeff")


def _required_index(header: list[str], column: str, path: Path) -> int:
    try:
        return header.index(column)
    except ValueError as exc:
        raise ValueError(f"{path.name} is missing required column: {column}") from exc


def _required_value(row: dict[str, str], lookup: dict[str, str], column: str, path: Path) -> str:
    raw_key = lookup.get(column)
    if raw_key is None:
        raise ValueError(f"{path.name} is missing required column: {column}")
    return str(row.get(raw_key, "")).strip()


def _parse_float(value: str, column: str, path: Path) -> float:
    try:
        return float(value.strip())
    except ValueError as exc:
        raise ValueError(f"{path.name} column {column} contains non-numeric value: {value!r}") from exc


def _parse_count(value: str, column: str, path: Path) -> int:
    return int(round(_parse_float(value, column, path)))


def load_global_rooms_csv(
    path: Path,
    *,
    source: str,
    name: str | None = None,
    label: str | None = None,
) -> EvacRunData:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"rooms CSV not found: {path}")

    times: list[float] = []
    remaining: list[float] = []
    exited: list[float] = []
    components: dict[str, ComponentSeries] = {}
    component_values: dict[str, list[float]] = {}
    component_times: dict[str, list[float]] = {}
    component_meta: dict[str, dict[str, str]] = {}
    density_values: dict[str, list[float]] = {}
    density_times: dict[str, list[float]] = {}

    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        raw_header = next(reader, None)
        if not raw_header:
            raise ValueError(f"{path.name} has no header row")
        header = [_normalized_header(field) for field in raw_header]
        required_indices = {
            column: _required_index(header, column, path)
            for column in REQUIRED_GLOBAL_COLUMNS
        }
        component_columns = _component_columns(header, source)
        for row in reader:
            if not row:
                continue
            time_text = _row_value(row, required_indices["time(s)"])
            if not time_text:
                continue
            times.append(_parse_float(time_text, "time(s)", path))
            remaining.append(_parse_count(_row_value(row, required_indices["Remaining (Total)"]), "Remaining (Total)", path))
            exited.append(_parse_count(_row_value(row, required_indices["Exited (Total)"]), "Exited (Total)", path))
            time_value = times[-1]
            for column in component_columns:
                value_text = _row_value(row, int(column["index"]))
                if not value_text:
                    continue
                try:
                    parsed = _parse_float(value_text, str(column["label"]), path)
                except ValueError:
                    continue
                if column["metric"] == "density":
                    density_values.setdefault(str(column["base_key"]), []).append(parsed)
                    density_times.setdefault(str(column["base_key"]), []).append(time_value)
                else:
                    key = str(column["key"])
                    component_meta[key] = column
                    component_values.setdefault(key, []).append(parsed)
                    component_times.setdefault(key, []).append(time_value)

    if not times:
        raise ValueError(f"{path.name} has no time data rows")
    initial_count = initial_count_from_series(exited, remaining)
    total_time = total_evac_time(times, exited, initial_count)
    warnings: list[str] = []
    if total_time is None:
        warnings.append(f"{source_label(source)} did not reach initial count")
    run_label = label or source_label(source)
    color = source_color(source)
    style = source_style(source)
    summary = EvacRunSummary(
        source=source,
        initial_count=initial_count,
        total_evac_time=total_time,
        warnings=warnings,
    )
    for key, values in component_values.items():
        meta = component_meta[key]
        density_series = None
        if key in density_values:
            density_series = CurveSeries(
                str(meta["label"]),
                source,
                "density",
                density_times.get(key, []),
                density_values[key],
                color,
                style,
            )
        components[key] = ComponentSeries(
            key=key,
            label=str(meta["label"]),
            component_type=str(meta["component_type"]),
            source=source,
            occupancy=CurveSeries(
                str(meta["label"]),
                source,
                "occupancy",
                component_times.get(key, []),
                values,
                color,
                style,
            ),
            density=density_series,
        )
    return EvacRunData(
        name=name or path.stem,
        source=source,
        rooms_csv=path,
        occupants_csv=None,
        doors_csv=None,
        summary=summary,
        exited=CurveSeries(run_label, source, "exited", times, exited, color, style),
        remaining=CurveSeries(run_label, source, "remaining", times, remaining, color, style),
        components=components,
    )


def _row_value(row: list[str], index: int) -> str:
    if index >= len(row):
        return ""
    return str(row[index]).strip()


def _component_columns(header: list[str], source: str) -> list[dict[str, str | int]]:
    out: list[dict[str, str | int]] = []
    seen: dict[str, int] = {}
    required = set(REQUIRED_GLOBAL_COLUMNS)
    for index, name in enumerate(header):
        if name in required or not name:
            continue
        if name.startswith("density:block:"):
            block_id = name.removeprefix("density:block:")
            out.append({
                "index": index,
                "key": f"{source}:density:block:{block_id}",
                "base_key": f"{source}:block:{block_id}",
                "label": f"block:{block_id}",
                "component_type": "ntca_block",
                "metric": "density",
            })
            continue
        if name.startswith("density:room:"):
            room_id = name.removeprefix("density:room:")
            out.append({
                "index": index,
                "key": f"{source}:density:room:{room_id}",
                "base_key": f"{source}:room:{room_id}",
                "label": f"room:{room_id}",
                "component_type": "ntca_room",
                "metric": "density",
            })
            continue
        if name.startswith("block:"):
            block_id = name.removeprefix("block:")
            out.append({
                "index": index,
                "key": f"{source}:block:{block_id}",
                "label": f"block:{block_id}",
                "component_type": "ntca_block",
                "metric": "occupancy",
            })
            continue
        if name.startswith("room:"):
            room_id = name.removeprefix("room:")
            out.append({
                "index": index,
                "key": f"{source}:room:{room_id}",
                "label": f"room:{room_id}",
                "component_type": "ntca_room",
                "metric": "occupancy",
            })
            continue
        if source == "pathfinder":
            seen[name] = seen.get(name, 0) + 1
            suffix = "" if seen[name] == 1 else f" #{seen[name]}"
            out.append({
                "index": index,
                "key": f"pathfinder:room:{name}#{index}",
                "label": f"{name}{suffix}",
                "component_type": "pathfinder_room",
                "metric": "occupancy",
            })
    return out


def load_pathfinder_occupants(path: Path) -> OccupantStats:
    path = Path(path)
    if not path.exists():
        return OccupantStats(0, None, None)
    exit_times: list[float] = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        lookup = _header_lookup(reader.fieldnames)
        column = lookup.get("exit time(s)")
        if column is None:
            return OccupantStats(0, None, None)
        for row in reader:
            value = str(row.get(column, "")).strip()
            if not value:
                continue
            exit_times.append(_parse_float(value, "exit time(s)", path))
    if not exit_times:
        return OccupantStats(0, None, None)
    return OccupantStats(
        count=len(exit_times),
        average_exit_time=sum(exit_times) / len(exit_times),
        max_exit_time=max(exit_times),
    )


def load_pathfinder_run(directory: Path) -> EvacRunData:
    files = find_pathfinder_result_files(directory)
    source_csv = files.rooms_csv or files.doors_csv
    if source_csv is None:
        raise FileNotFoundError(f"No *_rooms.csv or *_doors.csv found in {directory}")
    run = load_global_rooms_csv(source_csv, source="pathfinder", name=files.directory.name)
    occupant_stats = load_pathfinder_occupants(files.occupants_csv) if files.occupants_csv else OccupantStats(0, None, None)
    run.rooms_csv = files.rooms_csv
    run.occupants_csv = files.occupants_csv
    run.doors_csv = files.doors_csv
    run.summary.average_exit_time = occupant_stats.average_exit_time
    run.summary.max_exit_time = occupant_stats.max_exit_time
    return run
