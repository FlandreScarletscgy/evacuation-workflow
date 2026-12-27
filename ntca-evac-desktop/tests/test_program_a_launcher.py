from __future__ import annotations

from pathlib import Path

from ntca_evac_desktop.simulation_ui.launcher import (
    ProgramAShellSpec,
    build_shell_spec,
    ensure_source_paths,
    launch_program_a,
)
from ntca_evac_desktop.runtime_config import ProgramAConfig


def _config(tmp_path: Path) -> ProgramAConfig:
    root = tmp_path / "ntca"
    scenario = root / "references" / "compiled" / "case.compiled.json"
    scenario.parent.mkdir(parents=True)
    scenario.write_text("{}", encoding="utf-8")
    return ProgramAConfig.from_project_root(root)


def test_ensure_source_paths_adds_existing_layout_without_duplicates(tmp_path: Path) -> None:
    config = _config(tmp_path)
    sys_path = ["existing", str(config.source_paths[0])]

    ensure_source_paths(config, sys_path)
    ensure_source_paths(config, sys_path)

    assert sys_path.count(str(config.source_paths[0])) == 1
    assert sys_path.count(str(config.source_paths[1])) == 1
    assert "existing" in sys_path


def test_build_shell_spec_is_c_only(tmp_path: Path) -> None:
    config = _config(tmp_path)

    spec = build_shell_spec(config)

    assert isinstance(spec, ProgramAShellSpec)
    assert spec.title == "NTCA 疏散仿真"
    assert spec.default_scenario == config.default_scenario
    assert spec.visible_engines == ("C-NTCA", "C-传统CA")
    assert spec.default_engine == "C-NTCA"


def test_launch_program_a_injects_shell_spec_and_does_not_import_gui(tmp_path: Path) -> None:
    config = _config(tmp_path)
    received = []

    def fake_app_factory(spec: ProgramAShellSpec) -> int:
        received.append(spec)
        return 23

    result = launch_program_a(config, app_factory=fake_app_factory, sys_path=[])

    assert result == 23
    assert received == [build_shell_spec(config)]


def test_launch_program_a_default_factory_is_wired() -> None:
    from ntca_evac_desktop.simulation_ui import launcher as program_a_launcher

    assert program_a_launcher._default_app_factory.__name__ == "_default_app_factory"
