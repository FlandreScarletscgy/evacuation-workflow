from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

from .contracts import (
    PARAMETERS_SCHEMA,
    PARAMETERS_VERSION,
    ContractError,
    merge_defaults,
    read_json_object,
    write_json_object,
)


DEFAULT_PARAMETERS: dict[str, Any] = {
    "schema": PARAMETERS_SCHEMA,
    "version": PARAMETERS_VERSION,
    "provenance": {
        "document": "并行元胞自动机框架-2026-07-20.pdf",
        "document_sha256": "604cca97c5c8d1d3d4dd5710869c184fbb61d1377a34f235f7f5701d0c2c8fc5",
        "interpretation": "paper-body-reset-v2",
    },
    "units": {
        "length": "m",
        "time": "s",
        "specific_flow": "person/(m*s)",
    },
    "model": {"mode": "paper_2026_07_20"},
    "grid": {"flat_cell_size_m": 0.5},
    "clock": {"delta_t_s": 0.1},
    "movement": {
        "static_field_sensitivity": 1.0,
        "flat_speed_m_s": 1.2,
        "stair": {
            "up_horizontal_speed": {
                "coefficient_m_s": 0.8,
                "slope_factor": "cos_theta",
            },
            "down_horizontal_speed": {
                "coefficient_m_s": 1.0,
                "slope_factor": "cos_theta",
            },
            "right_preference_alpha": 0.3,
        },
    },
    "capacity": {
        "specific_flow_person_m_s": {
            "door": 1.30,
            "stair_down": 1.10,
            "stair_up": 0.88,
        }
    },
    "merging": {"floor_priority": 0.5, "stair_priority": 0.5},
    "random": {"seed": 7},
    "run": {
        "max_time_s": 3600.0,
        "parallel_workers": 0,
        "result_frame_interval_s": 0.1,
        "population": {
            "mode": "pathfinder_or_random",
            "random_count": 80,
            "block_overrides": {},
        },
    },
}


def load_parameters(path: str | Path) -> dict[str, Any]:
    payload = read_json_object(path, label="parameters")
    normalized = merge_defaults(DEFAULT_PARAMETERS, payload)
    validate_parameters(normalized)
    return normalized


def save_parameters(path: str | Path, payload: dict[str, Any]) -> Path:
    normalized = merge_defaults(DEFAULT_PARAMETERS, payload)
    validate_parameters(normalized)
    return write_json_object(path, normalized)


def validate_parameters(payload: dict[str, Any]) -> None:
    if payload.get("schema") != PARAMETERS_SCHEMA:
        raise ContractError(f"parameters.schema must be {PARAMETERS_SCHEMA!r}")
    if payload.get("version") != PARAMETERS_VERSION:
        raise ContractError(f"unsupported parameters version: {payload.get('version')!r}")

    units = payload.get("units")
    if units != {
        "length": "m",
        "time": "s",
        "specific_flow": "person/(m*s)",
    }:
        raise ContractError("parameters.units must use m, s, and person/(m*s)")
    model = payload.get("model")
    if not isinstance(model, dict) or model.get("mode") != "paper_2026_07_20":
        raise ContractError("parameters.model.mode must be paper_2026_07_20")
    _positive(payload, ("grid", "flat_cell_size_m"))
    _positive(payload, ("clock", "delta_t_s"))
    _positive(payload, ("movement", "flat_speed_m_s"))
    _positive(payload, ("movement", "stair", "up_horizontal_speed", "coefficient_m_s"))
    _positive(payload, ("movement", "stair", "down_horizontal_speed", "coefficient_m_s"))
    _nonnegative(payload, ("movement", "static_field_sensitivity"))

    alpha = _number(payload, ("movement", "stair", "right_preference_alpha"))
    if not 0.0 <= alpha <= 1.0 / 3.0:
        raise ContractError("right_preference_alpha must be in [0, 1/3]")

    capacity = payload["capacity"].get("specific_flow_person_m_s")
    if not isinstance(capacity, dict):
        raise ContractError("capacity.specific_flow_person_m_s must be an object")
    for key in ("door", "stair_down", "stair_up"):
        _nonnegative(payload, ("capacity", "specific_flow_person_m_s", key))
    floor_priority = _number(payload, ("merging", "floor_priority"))
    stair_priority = _number(payload, ("merging", "stair_priority"))
    if not 0.0 <= floor_priority <= 1.0 or not 0.0 <= stair_priority <= 1.0:
        raise ContractError("merge priorities must be in [0, 1]")
    if abs((floor_priority + stair_priority) - 1.0) > 1e-9:
        raise ContractError("floor_priority + stair_priority must equal 1")

    seed = payload.get("random", {}).get("seed")
    if seed is not None and (isinstance(seed, bool) or not isinstance(seed, int)):
        raise ContractError("random.seed must be an integer or null")
    _positive(payload, ("run", "max_time_s"))
    _positive(payload, ("run", "result_frame_interval_s"))
    workers = payload.get("run", {}).get("parallel_workers")
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 0:
        raise ContractError("run.parallel_workers must be a nonnegative integer")
    population = payload.get("run", {}).get("population")
    if not isinstance(population, dict):
        raise ContractError("run.population must be an object")
    if population.get("mode") not in {"pathfinder_or_random", "random", "pathfinder"}:
        raise ContractError("unsupported run.population.mode")
    count = population.get("random_count")
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ContractError("run.population.random_count must be a nonnegative integer")
    overrides = population.get("block_overrides")
    if not isinstance(overrides, dict):
        raise ContractError("run.population.block_overrides must be an object")
    for block_id, value in overrides.items():
        if not isinstance(block_id, str) or not block_id:
            raise ContractError("run.population.block_overrides keys must be nonempty strings")
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ContractError("run.population.block_overrides values must be nonnegative integers")


def parameter_template() -> dict[str, Any]:
    return deepcopy(DEFAULT_PARAMETERS)


def _value(payload: dict[str, Any], path: tuple[str, ...]) -> Any:
    value: Any = payload
    for key in path:
        if not isinstance(value, dict) or key not in value:
            raise ContractError(f"missing parameter: {'.'.join(path)}")
        value = value[key]
    return value


def _number(payload: dict[str, Any], path: tuple[str, ...]) -> float:
    value = _value(payload, path)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContractError(f"{'.'.join(path)} must be numeric")
    return float(value)


def _positive(payload: dict[str, Any], path: tuple[str, ...]) -> float:
    value = _number(payload, path)
    if value <= 0.0:
        raise ContractError(f"{'.'.join(path)} must be greater than zero")
    return value


def _nonnegative(payload: dict[str, Any], path: tuple[str, ...]) -> float:
    value = _number(payload, path)
    if value < 0.0:
        raise ContractError(f"{'.'.join(path)} must be nonnegative")
    return value
