from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ntca_evac_desktop.algorithm.scenario import CompiledScenarioState, ScenarioFile, compile_scenario_file, load_scenario_file

from .control_spec import ControlDefaults


@dataclass(frozen=True)
class ProgramAScenarioState:
    path: Path
    scenario: Any
    source_occupants: list[dict[str, object]]
    initial_count: int
    payload: dict[str, Any] | None = None
    source_occupants_origin: str = "none"
    spawn_block_overrides: dict[str, int] | None = None
    mode: str = "scenario_txt"
    scenario_file: ScenarioFile | None = None
    annotation: dict[str, Any] | None = None
    parameters: dict[str, Any] | None = None
    scenario_ir_sha256: str | None = None
    paper_mode_ok: bool = True
    validation_diagnostics: tuple[dict[str, Any], ...] = ()

    @property
    def is_formal(self) -> bool:
        return self.mode == "scenario_txt"


def load_program_a_scenario(
    path: str | Path,
    *,
    compile_func: Callable[[Path], CompiledScenarioState] | None = None,
    bundle_load_func: Callable[[Path], ScenarioFile] | None = None,
    scenario_from_payload_func: Callable[[dict[str, Any], str], Any] | None = None,
) -> ProgramAScenarioState:
    source = Path(path)
    if source.suffix.lower() != ".txt":
        raise ValueError("NTCA scene file must use the .txt extension")
    bundle = (bundle_load_func or load_scenario_file)(source)
    compiled_state = (compile_func or compile_scenario_file)(source)
    scenario_factory = scenario_from_payload_func or _default_scenario_from_payload_func()
    scenario = scenario_factory(compiled_state.payload, Path(bundle.map_name).stem)
    occupants = _source_occupants(compiled_state.payload)
    model = compiled_state.compiled.get("ntca_model") or {}
    diagnostics = tuple(
        dict(item)
        for item in model.get("diagnostics", [])
        if isinstance(item, dict)
    )
    spawn_count = max(0, int(getattr(scenario, "spawn_count", 0) or 0))
    return ProgramAScenarioState(
        path=source,
        scenario=scenario,
        source_occupants=occupants,
        initial_count=len(occupants) or spawn_count,
        payload=compiled_state.payload,
        source_occupants_origin="pathfinder_txt" if occupants else "none",
        spawn_block_overrides=normalize_block_overrides(
            _spawn_value(compiled_state.payload, "block_overrides")
        ),
        mode="scenario_txt",
        scenario_file=bundle,
        annotation=compiled_state.annotation,
        parameters=compiled_state.parameters,
        scenario_ir_sha256=compiled_state.ir.sha256,
        paper_mode_ok=bool(model.get("paper_mode_ok", False)),
        validation_diagnostics=diagnostics,
    )


def control_defaults_for_scenario(
    state: ProgramAScenarioState,
    *,
    engine: str,
) -> ControlDefaults:
    scenario = state.scenario
    return ControlDefaults.from_scenario(
        count=state.initial_count,
        seed=getattr(scenario, "seed", None),
        max_steps=int(getattr(scenario, "max_steps", 5000)),
        seconds_per_step=float(getattr(scenario, "seconds_per_step", 1.0)),
        grid_size=float(getattr(scenario, "grid_size", 0.5)),
        engine=engine,
    )


def display_floor_options(compiled: dict[str, Any]) -> list[tuple[str, str]]:
    options = [("all", "全部")]
    seen_labels = {"全部"}
    for index, layer in enumerate(compiled.get("display_layers", [])):
        if not isinstance(layer, dict):
            continue
        floor_id = str(layer.get("id") or f"layer_{index}")
        label = str(layer.get("name") or floor_id)
        if label in seen_labels:
            label = f"{label} ({floor_id})"
        seen_labels.add(label)
        options.append((floor_id, label))
    return options


def _source_occupants(payload: dict[str, Any]) -> list[dict[str, object]]:
    raw = payload.get("source_occupants")
    if not isinstance(raw, list):
        return []
    return _normalize_source_occupants(raw)


def _normalize_source_occupants(raw: list[Any]) -> list[dict[str, object]]:
    occupants: list[dict[str, object]] = []
    for item in raw:
        if isinstance(item, dict):
            occupants.append(dict(item))
        elif isinstance(item, (list, tuple)) and len(item) >= 3:
            try:
                occupants.append({
                    "id": len(occupants),
                    "x": float(item[0]),
                    "y": float(item[1]),
                    "z": float(item[2]),
                })
            except (TypeError, ValueError):
                continue
    return occupants


def normalize_block_overrides(raw: Any) -> dict[str, int]:
    if not isinstance(raw, dict):
        return {}
    overrides: dict[str, int] = {}
    for block_id, value in raw.items():
        if block_id is None:
            continue
        raw_count = value.get("count") if isinstance(value, dict) else value
        try:
            overrides[str(block_id)] = max(0, int(raw_count))
        except (TypeError, ValueError):
            continue
    return overrides


def _spawn_value(payload: dict[str, Any], key: str) -> Any:
    spawn = payload.get("spawn")
    if not isinstance(spawn, dict):
        return None
    return spawn.get(key)


def _default_scenario_from_payload_func():
    from ntca_core.scenario.loader import scenario_from_payload

    return scenario_from_payload
