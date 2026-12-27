from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
from pathlib import Path

from ntca_evac_desktop.simulation_ui.save import save_scenario_txt
from ntca_evac_desktop.algorithm.scenario import DEFAULT_PARAMETERS, create_annotation_for_source, load_scenario_file


def test_save_scenario_txt_preserves_map_and_creates_backup(tmp_path: Path) -> None:
    path = tmp_path / "case.txt"
    map_bytes = b"[version]\n8\n"
    annotation = _annotation(path.name, map_bytes)
    first = save_scenario_txt(
        path,
        map_bytes=map_bytes,
        annotation=annotation,
        parameters=DEFAULT_PARAMETERS,
        require_existing=False,
        now=lambda: datetime(2026, 7, 29, 15, 30, tzinfo=timezone.utc),
    )
    original = path.read_bytes()
    parameters = deepcopy(DEFAULT_PARAMETERS)
    parameters["clock"]["delta_t_s"] = 0.2

    second = save_scenario_txt(
        path,
        map_bytes=map_bytes,
        annotation=annotation,
        parameters=parameters,
        now=lambda: datetime(2026, 7, 29, 15, 31, tzinfo=timezone.utc),
    )
    loaded = load_scenario_file(path)

    assert first.backup_path is None
    assert second.backup_path == tmp_path / "case.20260729-153100.txt.bak"
    assert second.backup_path.read_bytes() == original
    assert loaded.map_bytes == map_bytes
    assert loaded.parameters["clock"]["delta_t_s"] == 0.2


def test_save_as_rebinds_embedded_annotation_filename(tmp_path: Path) -> None:
    map_bytes = b"[version]\n8\n"
    annotation = _annotation("old.txt", map_bytes)
    target = tmp_path / "友好名称.txt"

    result = save_scenario_txt(
        target,
        map_bytes=map_bytes,
        annotation=annotation,
        parameters=DEFAULT_PARAMETERS,
        require_existing=False,
    )
    loaded = load_scenario_file(target)

    assert result.annotation["source"]["file"] == target.name
    assert loaded.map_name == target.name
    assert loaded.annotation["source"]["file"] == target.name


def test_save_scenario_txt_uses_unique_backup_name(tmp_path: Path) -> None:
    path = tmp_path / "case.txt"
    map_bytes = b"[version]\n8\n"
    annotation = _annotation(path.name, map_bytes)
    save_scenario_txt(
        path,
        map_bytes=map_bytes,
        annotation=annotation,
        parameters=DEFAULT_PARAMETERS,
        require_existing=False,
    )
    first_backup = tmp_path / "case.20260729-153000.txt.bak"
    first_backup.write_text("already here", encoding="utf-8")

    result = save_scenario_txt(
        path,
        map_bytes=map_bytes,
        annotation=annotation,
        parameters=DEFAULT_PARAMETERS,
        now=lambda: datetime(2026, 7, 29, 15, 30, tzinfo=timezone.utc),
    )

    assert result.backup_path == tmp_path / "case.20260729-153000-1.txt.bak"


def _annotation(name: str, map_bytes: bytes) -> dict:
    return create_annotation_for_source(name, hashlib.sha256(map_bytes).hexdigest())
