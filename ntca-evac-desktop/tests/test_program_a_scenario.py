from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from ntca_evac_desktop.simulation_ui.control_spec import ControlDefaults
from ntca_evac_desktop.simulation_ui.scenario import (
    ProgramAScenarioState,
    control_defaults_for_scenario,
    display_floor_options,
    load_program_a_scenario,
    normalize_block_overrides,
)
from ntca_evac_desktop.algorithm.scenario import ContractError, ScenarioFile


@dataclass(frozen=True)
class FakeScenario:
    name: str = "case"
    spawn_count: int = 20
    seed: int | None = 7
    max_steps: int = 5000
    seconds_per_step: float = 1.0
    grid_size: float = 0.5
    compiled: dict | None = None


def test_load_program_a_scenario_loads_only_embedded_txt(tmp_path: Path) -> None:
    path = tmp_path / "case.txt"
    path.write_text("placeholder", encoding="utf-8")
    annotation = {"schema": "ntca.annotation"}
    parameters = {"schema": "ntca.parameters"}
    bundle = ScenarioFile(path, path.name, b"map", annotation, parameters, {})
    payload = {
        "source_occupants": [{"id": 1}],
        "spawn": {"block_overrides": {"room:a": 4}},
        "compiled": {
            "ntca_model": {
                "paper_mode_ok": False,
                "diagnostics": [{
                    "severity": "error",
                    "code": "STAIR_BINDING_MISSING",
                    "message": "missing stair",
                }],
            }
        },
    }
    calls: list[Path] = []

    def compile_func(source: Path):
        calls.append(Path(source))
        return SimpleNamespace(
            payload=payload,
            compiled=payload["compiled"],
            annotation=annotation,
            parameters=parameters,
            ir=SimpleNamespace(sha256="ir-hash"),
        )

    state = load_program_a_scenario(
        path,
        bundle_load_func=lambda source: bundle,
        compile_func=compile_func,
        scenario_from_payload_func=lambda wrapper, name: FakeScenario(
            name=name,
            spawn_count=20,
            compiled=wrapper["compiled"],
        ),
    )

    assert calls == [path]
    assert state.is_formal is True
    assert state.mode == "scenario_txt"
    assert state.scenario_file is bundle
    assert state.annotation == annotation
    assert state.parameters == parameters
    assert state.scenario_ir_sha256 == "ir-hash"
    assert state.initial_count == 1
    assert state.source_occupants_origin == "pathfinder_txt"
    assert state.spawn_block_overrides == {"room:a": 4}
    assert state.paper_mode_ok is False
    assert state.validation_diagnostics[0]["code"] == "STAIR_BINDING_MISSING"


@pytest.mark.parametrize("name", ["case.json", "case.compiled.json", "parameters.json"])
def test_load_program_a_scenario_rejects_old_json_modes(tmp_path: Path, name: str) -> None:
    path = tmp_path / name
    path.write_text("{}", encoding="utf-8")

    with pytest.raises(ValueError, match=".txt extension"):
        load_program_a_scenario(path)


def test_plain_pathfinder_txt_is_not_accepted_as_complete_scenario(tmp_path: Path) -> None:
    path = tmp_path / "case.txt"
    path.write_text("[version]\n8\n", encoding="utf-8")

    with pytest.raises(ContractError, match="complete NTCA scenario block"):
        load_program_a_scenario(path)


def test_control_defaults_for_scenario_uses_initial_count() -> None:
    state = ProgramAScenarioState(
        path=Path("case.txt"),
        scenario=FakeScenario(
            spawn_count=99,
            seed=3,
            max_steps=12,
            seconds_per_step=0.5,
            grid_size=1.0,
            compiled={},
        ),
        source_occupants=[{"id": 1}],
        initial_count=1,
    )

    defaults = control_defaults_for_scenario(state, engine="C-传统CA")

    assert isinstance(defaults, ControlDefaults)
    assert defaults.as_text_values() == {
        "count": "1",
        "seed": "3",
        "max_steps": "12",
        "seconds_per_step": "0.5",
        "grid_size": "1.0",
        "fps": "8",
        "workers": "Auto",
        "engine": "C-传统CA",
    }


def test_display_floor_options_uses_compiled_layers_without_duplicates() -> None:
    compiled = {
        "display_layers": [
            {"id": "layer:a", "name": "Floor"},
            {"id": "layer:b", "name": "Floor"},
            {"id": "layer:c", "name": ""},
        ]
    }

    assert display_floor_options(compiled) == [
        ("all", "全部"),
        ("layer:a", "Floor"),
        ("layer:b", "Floor (layer:b)"),
        ("layer:c", "layer:c"),
    ]


def test_normalize_block_overrides_accepts_simple_counts_and_count_objects() -> None:
    assert normalize_block_overrides({
        "room:a": "3",
        "room:b": {"count": 0},
        "room:c": -5,
        "room:d": {"value": 9},
    }) == {
        "room:a": 3,
        "room:b": 0,
        "room:c": 0,
    }
