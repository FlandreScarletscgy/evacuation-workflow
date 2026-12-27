from __future__ import annotations

import importlib.util
from pathlib import Path


def _load_entry_module():
    path = Path(__file__).resolve().parents[1] / "tools" / "stage_windows_package.py"
    spec = importlib.util.spec_from_file_location("stage_windows_package_under_test", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_stage_windows_package_entrypoint_delegates_to_stager(tmp_path: Path, capsys) -> None:
    module = _load_entry_module()

    class StageResult:
        package_root = tmp_path / "package"
        copied_paths = ("run.bat",)

    class CheckResult:
        ok = True

    calls = []
    module.stage_windows_package = lambda **kwargs: calls.append(kwargs) or StageResult()
    module.check_windows_package_root = lambda root: CheckResult()
    module.format_package_check_result = lambda _result: "ok"

    result = module.main([
        "--editor-root",
        str(tmp_path / "editor"),
        "--ntca-source-root",
        str(tmp_path / "ntca"),
        "--package-root",
        str(tmp_path / "package"),
    ])

    assert result == 0
    assert calls == [{
        "editor_root": tmp_path / "editor",
        "ntca_source_root": tmp_path / "ntca",
        "package_root": tmp_path / "package",
    }]
    assert "ok" in capsys.readouterr().out


def test_stage_windows_package_entrypoint_can_create_archive(tmp_path: Path, capsys) -> None:
    module = _load_entry_module()

    class StageResult:
        package_root = tmp_path / "package"
        copied_paths = ("run.bat",)

    class CheckResult:
        ok = True

    class ArchiveResult:
        archive_path = tmp_path / "out.zip"
        archived_paths = ("ntca-evac-local-suite/run.bat",)

    archive_calls = []
    module.stage_windows_package = lambda **_kwargs: StageResult()
    module.check_windows_package_root = lambda _root: CheckResult()
    module.format_package_check_result = lambda _result: "ok"
    module.create_windows_package_archive = (
        lambda **kwargs: archive_calls.append(kwargs) or ArchiveResult()
    )

    result = module.main([
        "--editor-root",
        str(tmp_path / "editor"),
        "--ntca-source-root",
        str(tmp_path / "ntca"),
        "--package-root",
        str(tmp_path / "package"),
        "--archive-path",
        str(tmp_path / "out.zip"),
    ])

    assert result == 0
    assert archive_calls == [{
        "package_root": tmp_path / "package",
        "archive_path": tmp_path / "out.zip",
    }]
    assert "Archive:" in capsys.readouterr().out
