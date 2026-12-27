"""Derive the few paper-mechanism facts not present in compiled topology."""

from __future__ import annotations

from itertools import combinations
import math
from typing import Any

from .source import PathfinderSource


def compile_model_metadata(
    source: PathfinderSource,
    annotation: dict[str, Any],
    parameters: dict[str, Any],
    parameters_hash: str,
    compiled: dict[str, Any],
) -> dict[str, Any]:
    """Attach parameters and automatically derived stair facts to a scenario."""

    diagnostics: list[dict[str, Any]] = []
    stairs = [
        _stair_facts(source.model, node_id, spec, compiled, parameters, diagnostics)
        for node_id, spec in sorted(source.model.stair_specs.items())
    ]
    _validate_guidance(annotation, compiled, diagnostics)
    cell_size = float(parameters["grid"]["flat_cell_size_m"])
    flat_speed = float(parameters["movement"]["flat_speed_m_s"])
    return {
        "schema": "ntca.model-inputs",
        "version": "1.0.0",
        "parameters_sha256": parameters_hash,
        "paper_mode_ok": not any(item["severity"] == "error" for item in diagnostics),
        "clock": parameters["clock"],
        "movement": parameters["movement"],
        "capacity": parameters["capacity"],
        "merging": parameters["merging"],
        "random": parameters["random"],
        "flat": {
            "cell_size_m": cell_size,
            "free_speed_m_s": flat_speed,
            "movement_interval_s": cell_size / flat_speed,
        },
        "stairs": stairs,
        "guidance_outlets": list(annotation["spatial"]["guidance_outlets"]),
        "diagnostics": diagnostics,
    }


def _stair_facts(
    model: Any,
    source_node_id: int,
    source_spec: Any,
    compiled: dict[str, Any],
    parameters: dict[str, Any],
    diagnostics: list[dict[str, Any]],
) -> dict[str, Any]:
    object_id = f"stair:{source_node_id}"
    vertex_ids = {
        int(vertex_id)
        for triangle in model.navmesh
        if int(triangle.node_id) == int(source_node_id)
        for vertex_id in (triangle.v1, triangle.v2, triangle.v3)
    }
    vertices = [model.verts[key] for key in sorted(vertex_ids) if key in model.verts]
    lower_edge, upper_edge = _flight_end_edges(vertices)
    if lower_edge is None or upper_edge is None:
        _issue(diagnostics, "STAIR_GEOMETRY_MISSING", object_id)
        lower = upper = {"x": 0.0, "y": 0.0, "z": 0.0}
        width = 0.0
    else:
        lower, upper = _center(lower_edge), _center(upper_edge)
        width = (_length(lower_edge) + _length(upper_edge)) / 2.0

    tread = _positive(source_spec.tread, "tread", object_id, diagnostics)
    riser = _positive(source_spec.riser, "riser", object_id, diagnostics)
    width = _positive(width, "clear_width", object_id, diagnostics)
    block_id = _block_id(source_node_id, compiled, diagnostics)
    elevation = upper["z"] - lower["z"]
    planar_run = math.hypot(upper["x"] - lower["x"], upper["y"] - lower["y"])
    if elevation <= 0.0 or planar_run <= 0.0:
        _issue(diagnostics, "STAIR_DIRECTION_MISSING", object_id)

    rows = max(1, int(round(elevation / riser))) if riser and elevation > 0.0 else 0
    d = float(parameters["grid"]["flat_cell_size_m"])
    lanes = max(1, int(math.floor(width / d + 1e-12))) if width else 0
    theta = math.atan2(riser, tread) if tread and riser else None
    cos_theta = math.cos(theta) if theta is not None else None
    up_interval = _stair_interval(parameters, "up", tread, cos_theta)
    down_interval = _stair_interval(parameters, "down", tread, cos_theta)
    return {
        "id": object_id,
        "source_node_id": int(source_node_id),
        "block_id": block_id,
        "tread_m": tread,
        "riser_m": riser,
        "clear_width_m": width,
        "tread_count": rows,
        "lane_count": lanes,
        "lower_point": lower,
        "upper_point": upper,
        "up_interval_s": up_interval,
        "down_interval_s": down_interval,
    }


def _flight_end_edges(vertices: list[Any]) -> tuple[tuple[Any, Any] | None, tuple[Any, Any] | None]:
    if len(vertices) < 4:
        return None, None
    min_z = min(float(vertex.z) for vertex in vertices)
    max_z = max(float(vertex.z) for vertex in vertices)
    if max_z <= min_z:
        return None, None
    return _widest_at_z(vertices, min_z), _widest_at_z(vertices, max_z)


def _widest_at_z(vertices: list[Any], z: float) -> tuple[Any, Any] | None:
    level = [vertex for vertex in vertices if math.isclose(float(vertex.z), z, abs_tol=1e-6)]
    return max(combinations(level, 2), key=_length, default=None)


def _length(edge: tuple[Any, Any]) -> float:
    return math.hypot(float(edge[0].x) - float(edge[1].x), float(edge[0].y) - float(edge[1].y))


def _center(edge: tuple[Any, Any]) -> dict[str, float]:
    return {
        axis: (float(getattr(edge[0], axis)) + float(getattr(edge[1], axis))) / 2.0
        for axis in ("x", "y", "z")
    }


def _positive(
    value: Any,
    name: str,
    object_id: str,
    diagnostics: list[dict[str, Any]],
) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = math.nan
    if not math.isfinite(number) or number <= 0.0:
        _issue(diagnostics, f"STAIR_{name.upper()}_MISSING", object_id)
        return None
    return number


def _block_id(
    room_id: int,
    compiled: dict[str, Any],
    diagnostics: list[dict[str, Any]],
) -> str:
    candidates = [
        str(region["id"])
        for region in compiled.get("regions", [])
        if int(region.get("room_id", -1)) == int(room_id)
    ]
    exact = f"room:{room_id}"
    if exact in candidates:
        return exact
    if len(candidates) == 1:
        return candidates[0]
    _issue(diagnostics, "STAIR_BLOCK_MISSING", f"stair:{room_id}")
    return exact


def _stair_interval(
    parameters: dict[str, Any],
    direction: str,
    tread: float | None,
    cos_theta: float | None,
) -> float | None:
    if tread is None or cos_theta is None:
        return None
    coefficient = float(
        parameters["movement"]["stair"][f"{direction}_horizontal_speed"]["coefficient_m_s"]
    )
    return tread / (coefficient * cos_theta)


def _validate_guidance(
    annotation: dict[str, Any],
    compiled: dict[str, Any],
    diagnostics: list[dict[str, Any]],
) -> None:
    block_ids = {str(item["id"]) for item in compiled.get("regions", [])}
    node_ids = {str(item["id"]) for item in compiled.get("nodes", [])}
    for guide in annotation["spatial"]["guidance_outlets"]:
        if str(guide["block_id"]) not in block_ids:
            _issue(diagnostics, "GUIDANCE_BLOCK_MISSING", str(guide["id"]))
        if any(str(node_id) not in node_ids for node_id in guide["outlet_node_ids"]):
            _issue(diagnostics, "GUIDANCE_OUTLET_MISSING", str(guide["id"]))


def _issue(diagnostics: list[dict[str, Any]], code: str, object_id: str) -> None:
    diagnostics.append({
        "severity": "error",
        "code": code,
        "message": f"{object_id}: {code.lower().replace('_', ' ')}",
        "object_id": object_id,
    })
