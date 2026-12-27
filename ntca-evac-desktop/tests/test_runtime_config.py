from __future__ import annotations

from pathlib import Path

from ntca_evac_desktop.runtime_config import (
    ProgramAConfig,
    ProgramBConfig,
    default_project_root,
    preferred_scenario_path,
    source_path_entries,
)


def test_source_path_entries_reuse_existing_ntca_project_layout(tmp_path: Path) -> None:
    root = tmp_path / "ntca"
    assert source_path_entries(root) == (
        root / "algorithm_core",
        root / "gui_frontend",
    )


def test_preferred_scenario_is_single_annotated_txt(tmp_path: Path) -> None:
    root = tmp_path / "ntca"
    expected = root / "references" / "maps" / "一教1000.txt"

    assert preferred_scenario_path(root) == expected


def test_program_a_config_is_c_only(tmp_path: Path) -> None:
    root = tmp_path / "ntca"
    (root / "references" / "maps").mkdir(parents=True)
    scenario = root / "references" / "maps" / "一教1000.txt"
    scenario.write_text("scenario", encoding="utf-8")

    config = ProgramAConfig.from_project_root(root)

    assert config.visible_engines == ("C-NTCA", "C-传统CA")
    assert config.default_engine == "C-NTCA"
    assert config.default_scenario == scenario


def test_default_project_root_prefers_packaged_local_layout(tmp_path: Path, monkeypatch) -> None:
    package_root = tmp_path / "suite"
    (package_root / "algorithm_core").mkdir(parents=True)
    (package_root / "gui_frontend").mkdir()

    monkeypatch.delenv("NTCA_PROJECT_ROOT", raising=False)

    assert default_project_root(package_root=package_root) == package_root


def test_default_project_root_allows_environment_override(tmp_path: Path, monkeypatch) -> None:
    configured = tmp_path / "configured"
    monkeypatch.setenv("NTCA_PROJECT_ROOT", str(configured))

    assert default_project_root(package_root=tmp_path / "suite") == configured


def test_program_b_config_uses_same_default_project_root(tmp_path: Path, monkeypatch) -> None:
    package_root = tmp_path / "suite"
    (package_root / "algorithm_core").mkdir(parents=True)
    (package_root / "gui_frontend").mkdir()
    monkeypatch.delenv("NTCA_PROJECT_ROOT", raising=False)

    config = ProgramBConfig.from_project_root(None, package_root=package_root)

    assert config.project_root == package_root
    assert config.enable_simulation_run is False
