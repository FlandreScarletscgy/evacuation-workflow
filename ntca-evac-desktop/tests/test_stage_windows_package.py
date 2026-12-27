from __future__ import annotations

from pathlib import Path
from zipfile import ZipFile

from ntca_evac_desktop.package_check import check_windows_package_root
from ntca_evac_desktop.package_stage import (
    create_windows_package_archive,
    stage_windows_package,
)


def _touch(root: Path, relative: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")


def _minimal_editor_source(root: Path) -> None:
    for relative in (
        "run.bat",
        "check_runtime.bat",
        "run_windows.bat",
        "run_windows.ps1",
        "run_program_a.py",
        "run_program_b.py",
        "README.md",
        "requirements.txt",
        "tools/package_self_check.py",
        "ntca_evac_desktop/algorithm/scenario/compiler.py",
        "ntca_evac_desktop/algorithm/scenario/scenario_file.py",
        "ntca_evac_desktop/simulation_ui/app.py",
        "ntca_evac_desktop/results_ui/app.py",
        "ntca_evac_desktop/results_ui/results.py",
        "ntca_evac_desktop/package_check.py",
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
        "references/maps/一教1000.txt",
        "tools/check_windows_package.py",
        ".venv/Scripts/python.exe",
        "ntca_evac_desktop/__pycache__/stale.pyc",
    ):
        _touch(root, relative)


def _minimal_ntca_source(root: Path) -> None:
    for relative in (
        "algorithm_core/ntca_core/__init__.py",
        "gui_frontend/ntca_gui/__init__.py",
        "c_engine/bin/ntca_c_engine.exe",
        "c_engine/bin/ntca_c_engine_v3.exe",
        "c_engine/bin/ntca_c_engine_v3_linux",
        "c_engine/bin/ntca_c_engine_linux",
        "c_engine/bin/ntca_traditional_ca.exe",
        "c_engine/bin/ntca_traditional_ca_linux",
        "references/ntca-runs/old-python-run/ntca_summary.json",
        "gui_frontend/ntca_gui/__pycache__/stale.pyc",
        ".pytest_cache/v/cache/nodeids",
    ):
        _touch(root, relative)


def test_stage_windows_package_copies_required_roots_and_passes_check(tmp_path: Path) -> None:
    editor = tmp_path / "editor"
    ntca = tmp_path / "ntca"
    package = tmp_path / "package"
    _minimal_editor_source(editor)
    _minimal_ntca_source(ntca)

    result = stage_windows_package(
        editor_root=editor,
        ntca_source_root=ntca,
        package_root=package,
    )

    assert result.package_root == package
    assert (package / "run.bat").exists()
    assert (package / "check_runtime.bat").exists()
    assert not (package / "requirements.txt").exists()
    assert (package / "results").is_dir()
    assert (package / "tools/package_self_check.py").exists()
    assert (package / "ntca_evac_desktop/simulation_ui/app.py").exists()
    assert (package / "ntca_evac_desktop/results_ui/results.py").exists()
    assert (package / "ntca_evac_desktop/algorithm/scenario/compiler.py").exists()
    assert (package / "vendor/pf_evac_backend/pf_evac/__init__.py").exists()
    assert (package / "runtime/python.exe").exists()
    assert (package / "runtime/DLLs/_tkinter.pyd").exists()
    assert not (package / "vendor/python").exists()
    assert not (package / "vendor/wheels").exists()
    assert (package / "algorithm_core/ntca_core/__init__.py").exists()
    assert (package / "gui_frontend/ntca_gui/__init__.py").exists()
    assert (package / "c_engine/bin/ntca_c_engine.exe").exists()
    assert not (package / "c_engine/bin/ntca_c_engine_v3.exe").exists()
    assert not (package / "c_engine/bin/ntca_c_engine_v3_linux").exists()
    assert not (package / "c_engine/bin/ntca_c_engine_linux").exists()
    assert not (package / "c_engine/bin/ntca_traditional_ca_linux").exists()
    assert (package / "references/maps/一教1000.txt").exists()
    assert not (package / "references/compiled").exists()
    assert not (package / "defaults/parameters.json").exists()
    assert not (package / "references/ntca-runs").exists()
    assert check_windows_package_root(package).ok is True


def test_stage_windows_package_excludes_runtime_cache_dirs(tmp_path: Path) -> None:
    editor = tmp_path / "editor"
    ntca = tmp_path / "ntca"
    package = tmp_path / "package"
    _minimal_editor_source(editor)
    _minimal_ntca_source(ntca)

    stage_windows_package(editor_root=editor, ntca_source_root=ntca, package_root=package)

    assert not (package / ".venv").exists()
    assert not (package / ".pytest_cache").exists()
    assert not (package / "ntca_evac_desktop/__pycache__").exists()
    assert not (package / "gui_frontend/ntca_gui/__pycache__").exists()


def test_create_windows_package_archive_keeps_root_folder_and_excludes_cache(tmp_path: Path) -> None:
    editor = tmp_path / "editor"
    ntca = tmp_path / "ntca"
    package = tmp_path / "ntca-evac-local-suite"
    archive = tmp_path / "archives" / "ntca-evac-local-suite.zip"
    _minimal_editor_source(editor)
    _minimal_ntca_source(ntca)
    stage_windows_package(editor_root=editor, ntca_source_root=ntca, package_root=package)

    result = create_windows_package_archive(package_root=package, archive_path=archive)

    assert result.archive_path == archive
    with ZipFile(archive) as zip_file:
        names = set(zip_file.namelist())
    assert "ntca-evac-local-suite/run.bat" in names
    assert "ntca-evac-local-suite/check_runtime.bat" in names
    assert "ntca-evac-local-suite/requirements.txt" not in names
    assert "ntca-evac-local-suite/results/" in names
    assert "ntca-evac-local-suite/tools/package_self_check.py" in names
    assert "ntca-evac-local-suite/ntca_evac_desktop/results_ui/results.py" in names
    assert "ntca-evac-local-suite/ntca_evac_desktop/algorithm/scenario/compiler.py" in names
    assert "ntca-evac-local-suite/c_engine/bin/ntca_c_engine.exe" in names
    assert "ntca-evac-local-suite/runtime/python.exe" in names
    assert "ntca-evac-local-suite/runtime/DLLs/_tkinter.pyd" in names
    assert all("vendor/python" not in name for name in names)
    assert all("vendor/wheels" not in name for name in names)
    assert "ntca-evac-local-suite/references/maps/一教1000.txt" in names
    assert all("references/compiled" not in name for name in names)
    assert all("defaults/parameters.json" not in name for name in names)
    assert all("references/ntca-runs" not in name for name in names)
    assert all(".venv" not in name for name in names)
    assert all("__pycache__" not in name for name in names)
    assert all(".pytest_cache" not in name for name in names)


def test_create_windows_package_archive_does_not_overwrite_existing_zip(tmp_path: Path) -> None:
    editor = tmp_path / "editor"
    ntca = tmp_path / "ntca"
    package = tmp_path / "ntca-evac-local-suite"
    archive = tmp_path / "archives" / "ntca-evac-local-suite.zip"
    _minimal_editor_source(editor)
    _minimal_ntca_source(ntca)
    stage_windows_package(editor_root=editor, ntca_source_root=ntca, package_root=package)
    archive.parent.mkdir(parents=True)
    archive.write_text("previous build", encoding="utf-8")

    result = create_windows_package_archive(package_root=package, archive_path=archive)

    assert archive.read_text(encoding="utf-8") == "previous build"
    assert result.archive_path == archive.with_name("ntca-evac-local-suite-001.zip")
    with ZipFile(result.archive_path) as zip_file:
        names = set(zip_file.namelist())
    assert "ntca-evac-local-suite/run.bat" in names


def test_create_windows_package_archive_uses_next_available_suffix(tmp_path: Path) -> None:
    editor = tmp_path / "editor"
    ntca = tmp_path / "ntca"
    package = tmp_path / "ntca-evac-local-suite"
    archive = tmp_path / "archives" / "ntca-evac-local-suite.zip"
    _minimal_editor_source(editor)
    _minimal_ntca_source(ntca)
    stage_windows_package(editor_root=editor, ntca_source_root=ntca, package_root=package)
    archive.parent.mkdir(parents=True)
    archive.write_text("first build", encoding="utf-8")
    archive.with_name("ntca-evac-local-suite-001.zip").write_text("second build", encoding="utf-8")

    result = create_windows_package_archive(package_root=package, archive_path=archive)

    assert archive.read_text(encoding="utf-8") == "first build"
    assert (
        archive.with_name("ntca-evac-local-suite-001.zip").read_text(encoding="utf-8")
        == "second build"
    )
    assert result.archive_path == archive.with_name("ntca-evac-local-suite-002.zip")
