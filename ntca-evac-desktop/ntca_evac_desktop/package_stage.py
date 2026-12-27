from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil
from zipfile import ZIP_DEFLATED, ZipFile


EDITOR_FILES = (
    "run.bat",
    "check_runtime.bat",
    "run_windows.bat",
    "run_windows.ps1",
    "run_program_a.py",
    "run_program_b.py",
    "README.md",
)

EDITOR_DIRS = (
    "ntca_evac_desktop",
    "vendor",
    "runtime",
)

NTCA_DIRS = (
    "algorithm_core",
    "gui_frontend",
)

SELECTED_FILES = (
    ("tools/package_self_check.py", "tools/package_self_check.py"),
    ("c_engine/bin/ntca_c_engine.exe", "c_engine/bin/ntca_c_engine.exe"),
    ("c_engine/bin/ntca_traditional_ca.exe", "c_engine/bin/ntca_traditional_ca.exe"),
    ("references/maps/一教1000.txt", "references/maps/一教1000.txt"),
)

EXCLUDED_NAMES = {
    ".git",
    ".venv",
    ".python",
    "__pycache__",
    ".pytest_cache",
    "ntca_c_engine_v3.exe",
    "ntca_c_engine_v3_linux",
    "ntca_c_engine_linux",
    "ntca_traditional_ca_linux",
    "enhanced_compiled.py",
    "package_stage.py",
}


@dataclass(frozen=True)
class PackageStageResult:
    package_root: Path
    copied_paths: tuple[str, ...]


@dataclass(frozen=True)
class PackageArchiveResult:
    archive_path: Path
    archived_paths: tuple[str, ...]


def stage_windows_package(
    *,
    editor_root: str | Path,
    ntca_source_root: str | Path,
    package_root: str | Path,
) -> PackageStageResult:
    editor = Path(editor_root)
    ntca = Path(ntca_source_root)
    output = Path(package_root)
    _ensure_safe_output(editor, ntca, output)

    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)
    (output / "results").mkdir()

    copied: list[str] = ["results"]
    for relative in EDITOR_FILES:
        _copy_file(editor / relative, output / relative)
        copied.append(relative)
    for relative in EDITOR_DIRS:
        source = editor / relative
        if source.exists():
            _copy_tree(source, output / relative)
            copied.append(relative)
    for relative in NTCA_DIRS:
        _copy_tree(ntca / relative, output / relative)
        copied.append(relative)
    for source_relative, target_relative in SELECTED_FILES:
        source_root = editor if (editor / source_relative).exists() else ntca
        _copy_file(source_root / source_relative, output / target_relative)
        copied.append(target_relative)

    return PackageStageResult(
        package_root=output,
        copied_paths=tuple(copied),
    )


def create_windows_package_archive(
    *,
    package_root: str | Path,
    archive_path: str | Path,
) -> PackageArchiveResult:
    root = Path(package_root)
    requested_archive = Path(archive_path)
    if not root.is_dir():
        raise FileNotFoundError(root)

    requested_archive.parent.mkdir(parents=True, exist_ok=True)
    archive = _available_archive_path(requested_archive)

    archived: list[str] = []
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as zip_file:
        for path in sorted(root.rglob("*")):
            if _is_excluded_path(path):
                continue
            arcname = (Path(root.name) / path.relative_to(root)).as_posix()
            if path.is_dir():
                zip_file.write(path, f"{arcname}/")
                archived.append(f"{arcname}/")
            elif path.is_file():
                zip_file.write(path, arcname)
                archived.append(arcname)

    return PackageArchiveResult(
        archive_path=archive,
        archived_paths=tuple(archived),
    )


def _ensure_safe_output(editor: Path, ntca: Path, output: Path) -> None:
    resolved_output = output.resolve()
    if resolved_output in {editor.resolve(), ntca.resolve()}:
        raise ValueError("package_root must not be a source root")


def _available_archive_path(archive: Path) -> Path:
    if not archive.exists():
        return archive
    for index in range(1, 1000):
        candidate = archive.with_name(f"{archive.stem}-{index:03d}{archive.suffix}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(f"no available archive filename near {archive}")


def _copy_file(source: Path, target: Path) -> None:
    if not source.exists():
        raise FileNotFoundError(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)


def _copy_tree(source: Path, target: Path) -> None:
    if not source.exists():
        raise FileNotFoundError(source)
    shutil.copytree(
        source,
        target,
        ignore=_copy_ignore,
    )


def _copy_ignore(_directory: str, names: list[str]) -> set[str]:
    ignored = set()
    if Path(_directory).name == "vendor":
        ignored.update({"python", "wheels"} & set(names))
    if Path(_directory).name == "references" and "ntca-runs" in names:
        ignored.add("ntca-runs")
    for name in names:
        if name in EXCLUDED_NAMES or name.endswith(".pyc"):
            ignored.add(name)
    return ignored


def _is_excluded_path(path: Path) -> bool:
    return any(part in EXCLUDED_NAMES for part in path.parts) or path.name.endswith(".pyc")
