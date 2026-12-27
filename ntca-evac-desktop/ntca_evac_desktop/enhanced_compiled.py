from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from typing import Any, Iterable


SourceOccupant = dict[str, float | int]


def load_pathfinder_source_occupants(path: str | Path) -> list[SourceOccupant]:
    """Read Pathfinder [occupants] records as stable source coordinates."""
    source = Path(path)
    section = ""
    occupants: list[SourceOccupant] = []

    for raw in source.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line.lower()
            continue
        if section != "[occupants]" or ":" not in line:
            continue

        index_text, payload_text = line.split(":", 1)
        try:
            occupant_id = int(index_text.strip())
            payload = json.loads(payload_text.strip())
            coords = [float(value) for value in str(payload.get("loc", "")).split()]
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        if len(coords) < 3:
            continue
        occupants.append({
            "id": occupant_id,
            "x": coords[0],
            "y": coords[1],
            "z": coords[2],
        })

    return occupants


def embed_source_occupants(
    payload: dict[str, Any],
    source_occupants: Iterable[SourceOccupant],
) -> dict[str, Any]:
    """Return a scenario wrapper with embedded occupants, preserving compiled."""
    enhanced = deepcopy(payload)
    occupants = [dict(item) for item in source_occupants]
    spawn = dict(enhanced.get("spawn") or {})

    spawn["mode"] = "pathfinder_with_block_overrides"
    spawn["count"] = int(spawn.get("count", len(occupants)))
    spawn.setdefault("seed", None)
    spawn.setdefault("block_overrides", {})

    enhanced["source_occupants"] = occupants
    enhanced["spawn"] = spawn
    return enhanced


def write_enhanced_compiled(
    source_compiled_path: str | Path,
    occupants_map_path: str | Path,
    output_path: str | Path,
    *,
    overwrite: bool = False,
) -> Path:
    """Write a new compiled scenario wrapper with embedded source occupants."""
    source_path = Path(source_compiled_path)
    occupants_path = Path(occupants_map_path)
    target_path = Path(output_path)

    if source_path.resolve() == target_path.resolve():
        raise ValueError("output path must be different from source compiled path")
    if target_path.exists() and not overwrite:
        raise FileExistsError(target_path)

    payload = json.loads(source_path.read_text(encoding="utf-8"))
    occupants = load_pathfinder_source_occupants(occupants_path)
    enhanced = embed_source_occupants(payload, occupants)

    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(
        json.dumps(enhanced, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target_path
