from __future__ import annotations


def test_program_a_info_panel_contains_only_operational_summary_fields() -> None:
    from ntca_evac_desktop.simulation_ui.info_panel import ProgramAInfoPanel

    keys = [
        key
        for _title, fields in ProgramAInfoPanel.GROUPS
        for key, _label in fields
    ]

    assert keys == [
        "scenario",
        "grid_size",
        "initial",
        "step",
        "evacuated",
        "active",
        "buffered",
        "evac_seconds",
        "engine",
        "workers",
        "compute",
    ]


def test_program_a_info_panel_hides_internal_identity_and_editing_fields() -> None:
    from ntca_evac_desktop.simulation_ui.info_panel import ProgramAInfoPanel

    keys = {
        key
        for _title, fields in ProgramAInfoPanel.GROUPS
        for key, _label in fields
    }

    assert not keys.intersection({
        "input_mode",
        "source_hash",
        "annotation_hash",
        "parameters_hash",
        "scenario_ir",
        "plan_version",
        "selected_kind",
        "selected_id",
        "selected_label",
        "selected_cell",
        "selected_block",
        "block_count_block",
        "block_original_count",
        "block_effective_count",
        "block_override_count",
    })
    assert not hasattr(ProgramAInfoPanel, "set_block_count_callbacks")
