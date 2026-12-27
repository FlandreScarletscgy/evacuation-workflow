from __future__ import annotations

import csv
import json
from pathlib import Path
import re
from datetime import datetime

from .pathfinder_results import load_global_rooms_csv
from .result_models import (
    ComponentSeries,
    CurveSeries,
    EvacRunData,
    EvacRunSummary,
    source_color,
    source_label,
    source_style,
)


RESULT_EXPORT_SCHEMA = "pf-evac.ntca-result-csv"
RESULT_EXPORT_VERSION = "1.0.0"


def source_id_for_engine(engine: str) -> str:
    normalized = str(engine or "Python").strip()
    if normalized in {"C", "C-NTCA"}:
        return "c_ntca"
    if normalized in {"C-传统CA", "C-traditional", "C-Traditional"}:
        return "c_traditional_ca"
    return "python_ntca"


def engine_label(engine: str) -> str:
    return source_label(source_id_for_engine(engine))


def _validate_seconds_per_step(seconds_per_step: float) -> float:
    seconds = float(seconds_per_step)
    if seconds <= 0:
        raise ValueError("seconds_per_step must be greater than 0")
    return seconds


def ntca_global_rows(result, seconds_per_step: float) -> list[dict[str, float | int | str]]:
    seconds = _validate_seconds_per_step(seconds_per_step)
    initial_count = int(getattr(result, "initial_count", 0))
    rows: list[dict[str, float | int | str]] = [{
        "time(s)": 0.0,
        "Remaining (Total)": initial_count,
        "Exited (Total)": 0,
    }]
    for index, step in enumerate(getattr(result, "per_step", []) or [], start=1):
        evacuated = int(step.get("evacuated", 0))
        rows.append({
            "time(s)": index * seconds,
            "Remaining (Total)": max(0, initial_count - evacuated),
            "Exited (Total)": evacuated,
        })
    return rows


def _block_metadata(plan=None, compiled: dict | None = None) -> dict[str, dict[str, object]]:
    metadata: dict[str, dict[str, object]] = {}
    if compiled:
        for region in compiled.get("regions", []) or []:
            block_id = str(region.get("id") or "")
            if not block_id:
                continue
            metadata[block_id] = {
                "room_id": region.get("room_id"),
                "label": str(region.get("label") or block_id),
                "cells": int(region.get("cell_count") or 0),
            }
    if plan is not None:
        for block_id, block in getattr(plan, "blocks", {}).items():
            item = metadata.setdefault(str(block_id), {})
            item.setdefault("room_id", getattr(block, "room_id", None))
            item.setdefault("label", getattr(block, "label", str(block_id)))
            item["cells"] = int(getattr(block, "cell_count", 0) or len(getattr(block, "cell_keys", ()) or ()))
        for block_id, cell_keys in getattr(plan, "cell_keys_by_block", {}).items():
            item = metadata.setdefault(str(block_id), {})
            item.setdefault("label", str(block_id))
            item["cells"] = int(len(cell_keys))
    grid_size = float(getattr(plan, "grid_size", 0.0) or (compiled or {}).get("grid_size", 0.0) or 0.0)
    for item in metadata.values():
        cells = int(item.get("cells") or 0)
        item["area_m2"] = cells * grid_size * grid_size if grid_size > 0 else None
    return metadata


def _counts_from_region_series(result) -> list[dict[str, int]]:
    out: list[dict[str, int]] = []
    for step in getattr(result, "region_series", []) or []:
        counts: dict[str, int] = {}
        for block_id, payload in step.items():
            if isinstance(payload, dict):
                counts[str(block_id)] = int(payload.get("occupied", 0) or 0)
        out.append(counts)
    return out


def _counts_from_state_matrices(result) -> list[dict[str, int]]:
    out: list[dict[str, int]] = []
    for snapshot in getattr(result, "state_matrix_series", []) or []:
        counts: dict[str, int] = {}
        for block_id, matrix in snapshot.items():
            occupied = 0
            for row in matrix:
                occupied += sum(1 for value in row if int(value) == 2)
            counts[str(block_id)] = occupied
        out.append(counts)
    return out


def _region_counts_by_step(result) -> list[dict[str, int]]:
    counts = _counts_from_region_series(result)
    if counts:
        return counts
    return _counts_from_state_matrices(result)


def _room_id_value(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text == "-1":
        return None
    return text


def ntca_component_rows(
    result,
    seconds_per_step: float,
    *,
    plan=None,
    compiled: dict | None = None,
) -> tuple[list[dict[str, float | int | str]], list[str], dict[str, dict[str, object]]]:
    rows = ntca_global_rows(result, seconds_per_step)
    metadata = _block_metadata(plan, compiled)
    counts_by_step = _region_counts_by_step(result)
    if not metadata and counts_by_step:
        for counts in counts_by_step:
            for block_id in counts:
                metadata.setdefault(block_id, {"label": block_id, "cells": 0, "area_m2": None, "room_id": None})
    block_ids = sorted(metadata)
    room_ids = sorted({
        room_id
        for item in metadata.values()
        for room_id in [_room_id_value(item.get("room_id"))]
        if room_id is not None
    }, key=lambda value: (not value.isdigit(), int(value) if value.isdigit() else value))
    fieldnames = ["time(s)", "Remaining (Total)", "Exited (Total)"]
    fieldnames.extend(f"block:{block_id}" for block_id in block_ids)
    fieldnames.extend(f"room:{room_id}" for room_id in room_ids)

    for index, row in enumerate(rows):
        if index == 0:
            for field in fieldnames[3:]:
                row[field] = ""
            continue
        step_counts = counts_by_step[index - 1] if index - 1 < len(counts_by_step) else {}
        room_counts = {room_id: 0 for room_id in room_ids}
        for block_id in block_ids:
            count = int(step_counts.get(block_id, 0))
            row[f"block:{block_id}"] = count
            room_id = _room_id_value(metadata.get(block_id, {}).get("room_id"))
            if room_id in room_counts:
                room_counts[room_id] += count
        for room_id, count in room_counts.items():
            row[f"room:{room_id}"] = count
    return rows, fieldnames, metadata


def ntca_components_to_series(
    result,
    seconds_per_step: float,
    *,
    source: str,
    plan=None,
    compiled: dict | None = None,
) -> dict[str, ComponentSeries]:
    rows, fieldnames, metadata = ntca_component_rows(
        result,
        seconds_per_step,
        plan=plan,
        compiled=compiled,
    )
    times = [float(row["time(s)"]) for row in rows]
    components: dict[str, ComponentSeries] = {}
    room_areas: dict[str, float] = {}
    room_cells: dict[str, int] = {}
    room_labels: dict[str, str] = {}
    for block_id, item in metadata.items():
        room_id = _room_id_value(item.get("room_id"))
        if room_id is None:
            continue
        room_areas[room_id] = room_areas.get(room_id, 0.0) + float(item.get("area_m2") or 0.0)
        room_cells[room_id] = room_cells.get(room_id, 0) + int(item.get("cells") or 0)
        room_labels.setdefault(room_id, str(item.get("label") or f"room:{room_id}"))

    for field in fieldnames[3:]:
        values: list[float] = []
        value_times: list[float] = []
        for time_value, row in zip(times, rows):
            value = row.get(field, "")
            if value == "":
                continue
            values.append(float(value))
            value_times.append(time_value)
        if field.startswith("block:"):
            block_id = field.removeprefix("block:")
            item = metadata.get(block_id, {})
            area = item.get("area_m2")
            label = f"{item.get('label') or block_id} [{block_id}]"
            component_type = "ntca_block"
            cells = int(item.get("cells") or 0)
        elif field.startswith("room:"):
            room_id = field.removeprefix("room:")
            area = room_areas.get(room_id)
            label = room_labels.get(room_id, f"room:{room_id}")
            component_type = "ntca_room"
            cells = room_cells.get(room_id, 0)
        else:
            continue
        density = None
        if area and area > 0:
            density = CurveSeries(
                label,
                source,
                "density",
                value_times,
                [value / float(area) for value in values],
                source_color(source),
                source_style(source),
            )
        key = f"{source}:{field}"
        components[key] = ComponentSeries(
            key=key,
            label=label,
            component_type=component_type,
            source=source,
            occupancy=CurveSeries(
                label,
                source,
                "occupancy",
                value_times,
                values,
                source_color(source),
                source_style(source),
            ),
            density=density,
            area_m2=float(area) if area else None,
            cells=cells,
        )
    return components


def _component_metadata_payload(plan=None, compiled: dict | None = None) -> dict[str, dict[str, dict[str, object]]]:
    block_meta = _block_metadata(plan, compiled)
    rooms: dict[str, dict[str, object]] = {}
    blocks: dict[str, dict[str, object]] = {}
    for block_id, item in block_meta.items():
        room_id = _room_id_value(item.get("room_id"))
        block_payload = {
            "label": str(item.get("label") or block_id),
            "room_id": room_id,
            "cells": int(item.get("cells") or 0),
            "area_m2": item.get("area_m2"),
        }
        blocks[block_id] = block_payload
        if room_id is None:
            continue
        room_payload = rooms.setdefault(room_id, {
            "label": str(item.get("label") or f"room:{room_id}"),
            "cells": 0,
            "area_m2": 0.0,
        })
        room_payload["cells"] = int(room_payload.get("cells") or 0) + int(item.get("cells") or 0)
        room_payload["area_m2"] = float(room_payload.get("area_m2") or 0.0) + float(item.get("area_m2") or 0.0)
    return {"blocks": blocks, "rooms": rooms}


def ntca_result_to_run_data(
    result,
    seconds_per_step: float,
    *,
    engine: str = "Python",
    scenario_name: str = "NTCA",
    rooms_csv: Path | None = None,
    plan=None,
    compiled: dict | None = None,
) -> EvacRunData:
    source = source_id_for_engine(engine)
    label = source_label(source)
    rows = ntca_global_rows(result, seconds_per_step)
    times = [float(row["time(s)"]) for row in rows]
    remaining = [float(row["Remaining (Total)"]) for row in rows]
    exited = [float(row["Exited (Total)"]) for row in rows]
    evac_time = getattr(result, "evac_time", -1)
    total_time = float(evac_time) * float(seconds_per_step) if int(evac_time) >= 0 else None
    warnings: list[str] = []
    if total_time is None:
        warnings.append(f"{label} did not finish within max steps")
    summary = EvacRunSummary(
        source=source,
        initial_count=int(getattr(result, "initial_count", 0)),
        total_evac_time=total_time,
        warnings=warnings,
    )
    return EvacRunData(
        name=scenario_name,
        source=source,
        rooms_csv=rooms_csv,
        occupants_csv=None,
        doors_csv=None,
        summary=summary,
        exited=CurveSeries(label, source, "exited", times, exited, source_color(source), source_style(source)),
        remaining=CurveSeries(label, source, "remaining", times, remaining, source_color(source), source_style(source)),
        components=ntca_components_to_series(
            result,
            seconds_per_step,
            source=source,
            plan=plan,
            compiled=compiled,
        ),
    )


def write_ntca_rooms_csv(result, seconds_per_step: float, path: Path, *, plan=None, compiled: dict | None = None) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows, fieldnames, _metadata = ntca_component_rows(
        result,
        seconds_per_step,
        plan=plan,
        compiled=compiled,
    )
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            out = {
                "time(s)": f"{float(row['time(s)']):.2f}",
                "Remaining (Total)": int(row["Remaining (Total)"]),
                "Exited (Total)": int(row["Exited (Total)"]),
            }
            for field in fieldnames[3:]:
                value = row.get(field, "")
                out[field] = "" if value == "" else int(value)
            writer.writerow(out)


def write_ntca_summary_json(
    result,
    seconds_per_step: float,
    path: Path,
    *,
    engine: str,
    scenario_name: str,
    scenario_path: str | None = None,
    seed: int | None = None,
    max_steps: int | None = None,
    source_agents: str | None = None,
    plan=None,
    compiled: dict | None = None,
) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    evac_time = getattr(result, "evac_time", -1)
    payload = {
        "result_export_schema": RESULT_EXPORT_SCHEMA,
        "result_export_version": RESULT_EXPORT_VERSION,
        "scenario": scenario_path or scenario_name,
        "engine": engine_label(engine),
        "source": source_id_for_engine(engine),
        "grid_size": float(getattr(result, "grid_size", 0.0)),
        "seconds_per_step": float(seconds_per_step),
        "initial_count": int(getattr(result, "initial_count", 0)),
        "evac_time_steps": int(evac_time),
        "evac_time_seconds": None if int(evac_time) < 0 else float(evac_time) * float(seconds_per_step),
        "steps": int(getattr(result, "steps", len(getattr(result, "per_step", []) or []))),
        "max_steps": max_steps,
        "seed": seed,
        "source_agents": source_agents,
        "compute_seconds": float(getattr(result, "compute_seconds", 0.0)),
        "summary": dict(getattr(result, "summary", {}) or {}),
        "components": _component_metadata_payload(plan, compiled),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def export_ntca_result(
    result,
    seconds_per_step: float,
    *,
    scenario_name: str,
    engine: str,
    output_root: Path,
    scenario_path: str | None = None,
    seed: int | None = None,
    max_steps: int | None = None,
    source_agents: str | None = None,
    plan=None,
    compiled: dict | None = None,
) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    scenario_slug = _slug(scenario_name or "scenario")
    engine_slug = _slug(source_id_for_engine(engine))
    run_dir = Path(output_root) / scenario_slug / f"{timestamp}-{engine_slug}"
    write_ntca_rooms_csv(result, seconds_per_step, run_dir / "ntca_rooms.csv", plan=plan, compiled=compiled)
    write_ntca_summary_json(
        result,
        seconds_per_step,
        run_dir / "ntca_summary.json",
        engine=engine,
        scenario_name=scenario_name,
        scenario_path=scenario_path,
        seed=seed,
        max_steps=max_steps,
        source_agents=source_agents,
        plan=plan,
        compiled=compiled,
    )
    return run_dir


def _apply_component_metadata(run: EvacRunData, payload: dict) -> None:
    components = payload.get("components") if isinstance(payload, dict) else None
    if not isinstance(components, dict):
        return
    room_meta = components.get("rooms", {}) if isinstance(components.get("rooms"), dict) else {}
    block_meta = components.get("blocks", {}) if isinstance(components.get("blocks"), dict) else {}
    for component in run.components.values():
        meta = None
        if component.component_type == "ntca_room":
            room_id = component.key.rsplit("room:", 1)[-1]
            meta = room_meta.get(room_id)
        elif component.component_type == "ntca_block":
            block_id = component.key.rsplit("block:", 1)[-1]
            meta = block_meta.get(block_id)
        if not isinstance(meta, dict):
            continue
        label = str(meta.get("label") or component.label)
        area = meta.get("area_m2")
        cells = meta.get("cells")
        component.label = label
        component.occupancy.label = label
        if cells is not None:
            component.cells = int(cells)
        try:
            area_value = float(area)
        except (TypeError, ValueError):
            area_value = 0.0
        if area_value > 0:
            component.area_m2 = area_value
            if component.density is None:
                component.density = CurveSeries(
                    label,
                    component.source,
                    "density",
                    component.occupancy.times,
                    [value / area_value for value in component.occupancy.values],
                    component.occupancy.color,
                    component.occupancy.style,
                )
            else:
                component.density.label = label


def load_ntca_result_directory(directory: Path) -> EvacRunData:
    directory = Path(directory)
    rooms_csv = directory / "ntca_rooms.csv"
    if not rooms_csv.exists():
        matches = sorted(directory.glob("*rooms.csv"))
        if not matches:
            raise FileNotFoundError(f"No ntca_rooms.csv found in {directory}")
        rooms_csv = matches[0]

    source = "python_ntca"
    label = "Loaded NTCA"
    summary_path = directory / "ntca_summary.json"
    if summary_path.exists():
        try:
            payload = json.loads(summary_path.read_text(encoding="utf-8"))
            source = str(payload.get("source") or source)
            label = source_label(source)
        except Exception:
            pass
    run = load_global_rooms_csv(rooms_csv, source=source, name=directory.name, label=label)
    if summary_path.exists():
        try:
            payload = json.loads(summary_path.read_text(encoding="utf-8"))
            _apply_component_metadata(run, payload)
        except Exception:
            pass
    return run


def _slug(value: str) -> str:
    text = str(value).strip().replace(" ", "_")
    text = re.sub(r"[^\w.\-\u4e00-\u9fff]+", "_", text, flags=re.UNICODE)
    return text.strip("._") or "run"
