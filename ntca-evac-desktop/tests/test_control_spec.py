from __future__ import annotations

from pathlib import Path

import pytest

from ntca_evac_desktop.simulation_ui.control_spec import (
    ControlDefaults,
    build_control_spec,
    parse_control_settings,
)
from ntca_evac_desktop.simulation_ui.launcher import ProgramAShellSpec


def _shell_spec() -> ProgramAShellSpec:
    return ProgramAShellSpec(
        title="test",
        project_root=Path("/tmp/ntca"),
        default_scenario=Path("/tmp/ntca/references/compiled/case.json"),
        visible_engines=("C-NTCA", "C-传统CA"),
        default_engine="C-NTCA",
    )


def test_build_control_spec_is_c_only_and_keeps_existing_fields() -> None:
    spec = build_control_spec(_shell_spec(), cpu_count=64)

    assert spec.engine_values == ("C-NTCA", "C-传统CA")
    assert spec.default_engine == "C-NTCA"
    assert spec.worker_values == ("Auto", *tuple(str(n) for n in range(1, 33)))
    assert [field.key for field in spec.fields] == [
        "count",
        "seed",
        "max_steps",
        "grid_size",
        "seconds_per_step",
        "fps",
        "workers",
        "engine",
    ]


def test_control_defaults_from_scenario_values() -> None:
    defaults = ControlDefaults.from_scenario(
        count=1000,
        seed=7,
        max_steps=5000,
        seconds_per_step=1.0,
        grid_size=0.5,
        engine="C-传统CA",
    )

    assert defaults.as_text_values() == {
        "count": "1000",
        "seed": "7",
        "max_steps": "5000",
        "grid_size": "0.5",
        "seconds_per_step": "1.0",
        "fps": "8",
        "workers": "Auto",
        "engine": "C-传统CA",
    }


def test_parse_control_settings_matches_program_a_engine_policy() -> None:
    parsed = parse_control_settings({
        "count": "1000",
        "seed": "7",
        "max_steps": "5000",
        "grid_size": "0.5",
        "seconds_per_step": "1.0",
        "fps": "8",
        "workers": "Auto",
        "engine": "C-NTCA",
    })

    assert parsed == {
        "count": 1000,
        "seed": 7,
        "max_steps": 5000,
        "grid_size": 0.5,
        "seconds_per_step": 1.0,
        "fps": 8,
        "workers": None,
        "engine": "C-NTCA",
    }


def test_parse_control_settings_rejects_python_and_bad_grid() -> None:
    values = ControlDefaults.from_scenario().as_text_values()
    values["engine"] = "Python"
    with pytest.raises(ValueError, match="Unsupported simulation engine"):
        parse_control_settings(values)

    values = ControlDefaults.from_scenario().as_text_values()
    values["grid_size"] = "9"
    with pytest.raises(ValueError, match="格子尺寸"):
        parse_control_settings(values)
