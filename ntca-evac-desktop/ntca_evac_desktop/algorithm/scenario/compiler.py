from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
from typing import Any

from .annotation import load_annotation
from .contracts import ContractError, canonical_hash
from .discovery import discover_scenario_files
from .ir import ScenarioIR, build_scenario_ir
from .topology import compile_legacy_topology, display_geometry, source_occupants
from .parameters import load_parameters
from .semantics import compile_model_metadata
from .source import PathfinderSource, load_pathfinder_source


@dataclass(frozen=True)
class CompiledScenarioState:
    map_path: Path
    annotation_path: Path | None
    parameters_path: Path | None
    source: PathfinderSource
    annotation: dict[str, Any]
    parameters: dict[str, Any]
    ir: ScenarioIR
    payload: dict[str, Any]

    @property
    def compiled(self) -> dict[str, Any]:
        return self.payload["compiled"]


def compile_three_file_scenario(
    map_path: str | Path,
    annotation_path: str | Path,
    parameters_path: str | Path,
    *,
    backend_root: str | Path | None = None,
) -> CompiledScenarioState:
    files = discover_scenario_files(
        map_path,
        annotation_path=annotation_path,
        parameters_path=parameters_path,
    )
    map_source = files.map_path
    annotation_source = files.annotation_path
    parameter_source = files.parameters_path
    source = load_pathfinder_source(map_source, backend_root=backend_root)
    errors = [item for item in source.diagnostics if item.severity == "error"]
    if errors:
        first = errors[0]
        location = f" line {first.line}" if first.line is not None else ""
        raise ContractError(f"Pathfinder TXT parse error{location}: {first.message}")
    annotation = load_annotation(annotation_source, map_source)
    parameters = load_parameters(parameter_source)
    return compile_loaded_scenario(
        state_path=map_source,
        map_name=map_source.name,
        source=source,
        annotation=annotation,
        parameters=parameters,
        annotation_path=annotation_source,
        parameters_path=parameter_source,
        source_kind="pathfinder_txt",
        compiler_name="ntca_scenario.compile_three_file_scenario",
        backend_root=backend_root,
    )


def compile_loaded_scenario(
    *,
    state_path: str | Path,
    map_name: str,
    source: PathfinderSource,
    annotation: dict[str, Any],
    parameters: dict[str, Any],
    annotation_path: Path | None,
    parameters_path: Path | None,
    source_kind: str,
    compiler_name: str,
    backend_root: str | Path | None = None,
) -> CompiledScenarioState:
    """Compile validated inputs; shared by three-file regression and scenario TXT."""

    map_source = Path(state_path)
    grid_size = float(parameters["grid"]["flat_cell_size_m"])
    backend = Path(backend_root) if backend_root is not None else _vendored_backend_root()
    compiled = compile_legacy_topology(
        model=source.model,
        map_name=map_name,
        map_text=source.text,
        spatial=annotation["spatial"],
        grid_size=grid_size,
        backend_root=backend,
    )
    occupants = source_occupants(source.model)
    population = parameters["run"]["population"]
    active_occupants, spawn_count, spawn_mode = _select_population(occupants, population)
    delta_t = float(parameters["clock"]["delta_t_s"])
    payload: dict[str, Any] = {
        "schema": "ntca.runtime-scenario",
        "version": "3.0.0",
        "map_name": map_name,
        "name": Path(map_name).stem,
        "grid_size": grid_size,
        "seconds_per_step": delta_t,
        "max_steps": int(math.ceil(float(parameters["run"]["max_time_s"]) / delta_t)),
        "source_occupants": active_occupants,
        "spawn": {
            "mode": spawn_mode,
            "count": spawn_count,
            "seed": parameters["random"]["seed"],
            "block_overrides": dict(population["block_overrides"]),
        },
        "compiled": compiled,
    }
    geometry = display_geometry(source.model)
    if geometry is not None:
        payload["display_geometry"] = geometry

    annotation_hash = canonical_hash(annotation)
    parameters_hash = canonical_hash(parameters)
    payload["source"] = {
        "map": map_name,
        "map_sha256": source.raw_sha256,
        "annotation": annotation_path.name if annotation_path is not None else "embedded",
        "annotation_sha256": annotation_hash,
        "parameters": parameters_path.name if parameters_path is not None else "embedded",
        "parameters_sha256": parameters_hash,
        "compiler": compiler_name,
        "compiler_version": "1.0.0",
        "source_kind": source_kind,
        "occupant_count": len(occupants),
    }
    payload["parameters"] = parameters
    payload["compiled"]["ntca_model"] = compile_model_metadata(
        source,
        annotation,
        parameters,
        parameters_hash,
        payload["compiled"],
    )
    ir = build_scenario_ir(source, annotation, parameters, payload["compiled"])
    payload["source"]["scenario_ir_sha256"] = ir.sha256
    payload["compiler"] = {
        "scenario_ir_schema": "ntca.scenario-ir/1.0.0",
        "scenario_ir_sha256": ir.sha256,
        "plan_schema": "ntca.plan/3",
    }
    return CompiledScenarioState(
        map_path=map_source,
        annotation_path=annotation_path,
        parameters_path=parameters_path,
        source=source,
        annotation=annotation,
        parameters=parameters,
        ir=ir,
        payload=payload,
    )


def _select_population(
    occupants: list[dict[str, Any]],
    population: dict[str, Any],
) -> tuple[list[dict[str, Any]], int, str]:
    mode = str(population["mode"])
    use_source = mode == "pathfinder" or (mode == "pathfinder_or_random" and bool(occupants))
    if use_source:
        return list(occupants), len(occupants), "pathfinder_with_block_overrides"
    return [], int(population["random_count"]), "random"


def _vendored_backend_root() -> Path:
    return Path(__file__).resolve().parents[3] / "vendor" / "pf_evac_backend"
