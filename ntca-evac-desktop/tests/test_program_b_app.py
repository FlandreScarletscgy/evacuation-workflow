from __future__ import annotations

import inspect
from pathlib import Path

from ntca_evac_desktop.results_ui.launcher import ProgramBShellSpec


def _shell_spec() -> ProgramBShellSpec:
    return ProgramBShellSpec(
        title="test compare",
        project_root=Path("/tmp/ntca"),
        enable_simulation_run=False,
    )


def test_program_b_app_is_comparison_only_shell() -> None:
    from ntca_evac_desktop.results_ui import app as program_b_app

    source = inspect.getsource(program_b_app)

    assert "ProgramBResultComparePanel" in source
    assert "ProgramAControlPanel" not in source
    assert "run_program_a_simulation" not in source
    assert "simulate_parallel" not in source


def test_program_b_app_factory_passes_shell_spec_to_app_class() -> None:
    from ntca_evac_desktop.results_ui.app import create_program_b_app

    received = []

    class FakeApp:
        def __init__(self, shell_spec, panel_factory=None):
            received.append((shell_spec, panel_factory))

    app = create_program_b_app(_shell_spec(), app_class=FakeApp, panel_factory="panel")

    assert isinstance(app, FakeApp)
    assert received == [(_shell_spec(), "panel")]


def test_program_b_window_width_matches_native_compare_panel_request() -> None:
    from ntca_evac_desktop.results_ui.app import PROGRAM_B_DEFAULT_GEOMETRY, PROGRAM_B_MIN_SIZE

    default_width = int(PROGRAM_B_DEFAULT_GEOMETRY.split("x", 1)[0])

    assert PROGRAM_B_MIN_SIZE[0] >= 1495
    assert default_width >= PROGRAM_B_MIN_SIZE[0]
