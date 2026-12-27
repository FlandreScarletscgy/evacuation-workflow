from __future__ import annotations

from pathlib import Path

from ntca_evac_desktop.package_check import (
    PackageCheckResult,
    check_windows_package_root,
)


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


def test_check_windows_package_root_accepts_minimal_suite(tmp_path: Path) -> None:
    _minimal_package(tmp_path)

    result = check_windows_package_root(tmp_path)

    assert isinstance(result, PackageCheckResult)
    assert result.ok is True
    assert result.missing_paths == ()
    assert result.forbidden_paths == ()


def test_check_windows_package_root_reports_missing_required_files(tmp_path: Path) -> None:
    _minimal_package(tmp_path)
    (tmp_path / "run.bat").unlink()
    (tmp_path / "c_engine/bin/ntca_c_engine.exe").unlink()
    (tmp_path / "runtime/python.exe").unlink()
    (tmp_path / "tools/package_self_check.py").unlink()
    (tmp_path / "references/maps/一教1000.txt").unlink()

    result = check_windows_package_root(tmp_path)

    assert result.ok is False
    assert "run.bat" in result.missing_paths
    assert "c_engine/bin/ntca_c_engine.exe" in result.missing_paths
    assert "runtime/python.exe" in result.missing_paths
    assert "tools/package_self_check.py" in result.missing_paths
    assert "references/maps/一教1000.txt" in result.missing_paths


def test_check_windows_package_root_rejects_old_loading_artifacts(tmp_path: Path) -> None:
    _minimal_package(tmp_path)
    _touch(tmp_path, "references/compiled/old.compiled.json")
    _touch(tmp_path, "references/annotations/old.ntca.json")
    _touch(tmp_path, "defaults/parameters.json")

    result = check_windows_package_root(tmp_path)

    assert result.ok is False
    assert "references/compiled" in result.forbidden_paths
    assert "references/annotations" in result.forbidden_paths
    assert "defaults/parameters.json" in result.forbidden_paths


def test_check_windows_package_root_reports_forbidden_runtime_dirs(tmp_path: Path) -> None:
    _minimal_package(tmp_path)
    _touch(tmp_path, ".venv/Scripts/python.exe")
    _touch(tmp_path, ".python/python.exe")
    _touch(tmp_path, "ntca_evac_desktop/__pycache__/module.pyc")
    _touch(tmp_path, ".pytest_cache/v/cache/nodeids")

    result = check_windows_package_root(tmp_path)

    assert result.ok is False
    assert ".venv" in result.forbidden_paths
    assert ".python" in result.forbidden_paths
    assert "ntca_evac_desktop/__pycache__" in result.forbidden_paths
    assert ".pytest_cache" in result.forbidden_paths


def test_check_windows_package_root_can_allow_runtime_dirs_for_installed_package(tmp_path: Path) -> None:
    _minimal_package(tmp_path)
    _touch(tmp_path, ".venv/Scripts/python.exe")

    result = check_windows_package_root(tmp_path, forbid_runtime_dirs=False)

    assert result.ok is True
    assert result.forbidden_paths == ()
