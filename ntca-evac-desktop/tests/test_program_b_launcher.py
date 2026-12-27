from __future__ import annotations

from pathlib import Path

from ntca_evac_desktop.results_ui.launcher import (
    ProgramBShellSpec,
    build_program_b_shell_spec,
    launch_program_b,
)
from ntca_evac_desktop.runtime_config import ProgramBConfig


def _config(tmp_path: Path) -> ProgramBConfig:
    root = tmp_path / "ntca"
    return ProgramBConfig.from_project_root(root)


def test_program_b_shell_spec_is_compare_only(tmp_path: Path) -> None:
    config = _config(tmp_path)

    spec = build_program_b_shell_spec(config)

    assert isinstance(spec, ProgramBShellSpec)
    assert spec.title == "NTCA 结果对比"
    assert spec.project_root == config.project_root
    assert spec.enable_simulation_run is False


def test_launch_program_b_builds_native_compare_shell_without_source_path_setup(tmp_path: Path) -> None:
    config = _config(tmp_path)
    received = []

    def fake_app_factory(spec: ProgramBShellSpec) -> int:
        received.append(spec)
        return 11

    result = launch_program_b(config, app_factory=fake_app_factory)

    assert result == 11
    assert received == [build_program_b_shell_spec(config)]
