from __future__ import annotations

from copy import deepcopy

import pytest

from ntca_evac_desktop.simulation_ui.parameters import (
    parameter_text_values,
    updated_parameters_from_text_values,
)
from ntca_evac_desktop.algorithm.scenario import DEFAULT_PARAMETERS


def test_parameter_editor_round_trip_updates_paper_and_run_fields() -> None:
    values = parameter_text_values(DEFAULT_PARAMETERS)
    values.update({
        "cell_size": "0.4",
        "delta_t": "0.05",
        "right_alpha": "0.25",
        "floor_priority": "0.7",
        "seed": "",
        "workers": "8",
        "random_count": "1000",
    })

    updated = updated_parameters_from_text_values(DEFAULT_PARAMETERS, values)

    assert updated["grid"]["flat_cell_size_m"] == 0.4
    assert updated["clock"]["delta_t_s"] == 0.05
    assert updated["movement"]["stair"]["right_preference_alpha"] == 0.25
    assert updated["merging"] == {"floor_priority": 0.7, "stair_priority": pytest.approx(0.3)}
    assert updated["random"]["seed"] is None
    assert updated["run"]["parallel_workers"] == 8
    assert updated["run"]["population"]["random_count"] == 1000
    assert DEFAULT_PARAMETERS["grid"]["flat_cell_size_m"] == 0.5


def test_parameter_editor_rejects_invalid_right_preference() -> None:
    values = parameter_text_values(deepcopy(DEFAULT_PARAMETERS))
    values["right_alpha"] = "0.5"

    with pytest.raises(ValueError, match="right_preference_alpha"):
        updated_parameters_from_text_values(DEFAULT_PARAMETERS, values)
