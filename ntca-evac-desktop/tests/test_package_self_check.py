from __future__ import annotations

from pathlib import Path
import sys

from ntca_evac_desktop.package_self_check import (
    PackageSelfCheckResult,
    _check_scenario_txt,
    format_package_self_check_result,
    run_package_self_check,
)
from ntca_evac_desktop.simulation_ui.scenario import ProgramAScenarioState


def _touch(root: Path, relative: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")


def _minimal_package(root: Path) -> None:
    for relative in (
        "run.bat",
        "check_runtime.bat",
        "run_windows.bat",
        "run_windows.ps1",
        "run_program_a.py",
        "run_program_b.py",
        "README.md",
        "results/.keep",
        "tools/package_self_check.py",
        "ntca_evac_desktop/algorithm/scenario/compiler.py",
        "ntca_evac_desktop/algorithm/scenario/scenario_file.py",
        "ntca_evac_desktop/simulation_ui/app.py",
        "ntca_evac_desktop/results_ui/app.py",
        "ntca_evac_desktop/results_ui/results.py",
        "vendor/pf_evac_backend/pf_evac/__init__.py",
        "runtime/python.exe",
        "runtime/python312.dll",
        "runtime/DLLs/_tkinter.pyd",
        "runtime/DLLs/tcl86t.dll",
        "runtime/DLLs/tk86t.dll",
        "runtime/Lib/tkinter/__init__.py",
        "runtime/Lib/site-packages/jsonschema/__init__.py",
        "runtime/Lib/site-packages/numpy/__init__.py",
        "runtime/Lib/site-packages/pydantic/__init__.py",
        "runtime/runtime-manifest.json",
        "algorithm_core/ntca_core/__init__.py",
        "gui_frontend/ntca_gui/__init__.py",
        "c_engine/bin/ntca_c_engine.exe",
        "c_engine/bin/ntca_traditional_ca.exe",
        "references/maps/一教1000.txt",
    ):
        _touch(root, relative)


class FakeScenario:
    compiled = {"ok": True}
    grid_size = 0.5
    seed = 7
    max_steps = 5000
    seconds_per_step = 1.0


def test_single_txt_package_check_compiles_without_server() -> None:
    root = Path(__file__).resolve().parents[1]

    ok, detail = _check_scenario_txt(root)

    assert ok is True, detail
    assert detail.startswith("IR=")


def _scenario_loader(path: Path, _package_root: Path) -> ProgramAScenarioState:
    return ProgramAScenarioState(
        path=path,
        scenario=FakeScenario(),
        source_occupants=[{"id": 1, "x": 1, "y": 2, "z": 0}],
        initial_count=1,
        payload={"compiled": {"ok": True}},
        source_occupants_origin="pathfinder_txt",
    )


def test_run_package_self_check_accepts_installed_package_with_venv(tmp_path: Path) -> None:
    _minimal_package(tmp_path)
    _touch(tmp_path, ".venv/Scripts/python.exe")
    original_sys_path = list(sys.path)

    result = run_package_self_check(
        tmp_path,
        scenario_loader=_scenario_loader,
        scenario_compile_checker=lambda _root: (True, "IR=abc"),
    )

    assert isinstance(result, PackageSelfCheckResult)
    assert result.ok is True
    assert all(item.ok for item in result.items)
    assert "OK: package self-check passed" in format_package_self_check_result(result)
    assert sys.path == original_sys_path


def test_run_package_self_check_reports_wrong_default_scenario(tmp_path: Path) -> None:
    _minimal_package(tmp_path)
    (tmp_path / "references/maps/一教1000.txt").unlink()

    result = run_package_self_check(
        tmp_path,
        scenario_loader=_scenario_loader,
        scenario_compile_checker=lambda _root: (True, "IR=abc"),
    )

    assert result.ok is False
    assert any(item.name == "package contents" and not item.ok for item in result.items)
    assert any(item.name == "default scenario" and not item.ok for item in result.items)


def test_run_package_self_check_requires_embedded_occupants(tmp_path: Path) -> None:
    _minimal_package(tmp_path)

    def no_occupants(path: Path, _package_root: Path) -> ProgramAScenarioState:
        return ProgramAScenarioState(
            path=path,
            scenario=FakeScenario(),
            source_occupants=[],
            initial_count=0,
            payload={"compiled": {"ok": True}},
            source_occupants_origin="none",
        )

    result = run_package_self_check(
        tmp_path,
        scenario_loader=no_occupants,
        scenario_compile_checker=lambda _root: (True, "IR=abc"),
    )

    assert result.ok is False
    assert any(item.name == "Pathfinder occupants" and not item.ok for item in result.items)
