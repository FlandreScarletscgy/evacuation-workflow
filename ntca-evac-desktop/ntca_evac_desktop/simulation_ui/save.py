from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import shutil
from typing import Any, Callable

from ntca_evac_desktop.algorithm.scenario import build_scenario_file


@dataclass(frozen=True)
class ScenarioSaveResult:
    path: Path
    backup_path: Path | None
    annotation: dict[str, Any]
    parameters: dict[str, Any]


def save_scenario_txt(
    path: str | Path,
    *,
    map_bytes: bytes,
    annotation: dict[str, Any],
    parameters: dict[str, Any],
    require_existing: bool = True,
    now: Callable[[], datetime] | None = None,
) -> ScenarioSaveResult:
    target = Path(path)
    if require_existing and not target.exists():
        raise FileNotFoundError(target)

    instant = (now or _utc_now)()
    backup_path = None
    saved_annotation = deepcopy(annotation)
    saved_annotation["source"] = {
        "file": target.name,
        "sha256": hashlib.sha256(map_bytes).hexdigest(),
    }
    saved_parameters = deepcopy(parameters)
    payload = build_scenario_file(
        map_bytes,
        map_name=target.name,
        annotation=saved_annotation,
        parameters=saved_parameters,
        application="ntca-evac-desktop",
        created_at=instant.isoformat(),
    )

    if target.exists():
        backup_path = _unique_backup_path(target, instant.strftime("%Y%m%d-%H%M%S"))
        shutil.copy2(target, backup_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp")
    temporary.write_bytes(payload)
    temporary.replace(target)
    return ScenarioSaveResult(
        path=target,
        backup_path=backup_path,
        annotation=saved_annotation,
        parameters=saved_parameters,
    )


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _unique_backup_path(source: Path, stamp: str) -> Path:
    base = source.with_name(f"{source.stem}.{stamp}{source.suffix}.bak")
    if not base.exists():
        return base
    for index in range(1, 1000):
        candidate = source.with_name(f"{source.stem}.{stamp}-{index}{source.suffix}.bak")
        if not candidate.exists():
            return candidate
    raise FileExistsError(f"too many backup files for {source}")
