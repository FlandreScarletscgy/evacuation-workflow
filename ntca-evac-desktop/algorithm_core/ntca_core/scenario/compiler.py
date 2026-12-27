from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys
import tempfile
from typing import Any

from .loader import Scenario, scenario_from_payload


GRID_SIZE_MIN = 0.2
GRID_SIZE_MAX = 5.0


def compile_scenario_payload_from_sources(
    map_path: str | Path,
    annotations_path: str | Path,
    grid_size: float,
    *,
    name: str = "yijiao_1f",
    spawn_count: int = 80,
    seed: int | None = 7,
    seconds_per_step: float = 1.0,
    max_steps: int = 5000,
    source_map: str | None = None,
    source_annotations: str | None = None,
    pf_evac_root: str | Path | None = None,
) -> dict[str, Any]:
    """调用 pf-evac 编译器，把地图和标注按指定网格尺寸编译成场景包装。"""
    resolved_grid_size = _validate_grid_size(grid_size)
    map_source = Path(map_path).resolve()
    annotation_source = Path(annotations_path).resolve()
    if not map_source.exists():
        raise FileNotFoundError(map_source)
    if not annotation_source.exists():
        raise FileNotFoundError(annotation_source)

    compiled_payload = _compile_topology_payload(
        map_source,
        annotation_source,
        resolved_grid_size,
        pf_evac_root,
    )
    return {
        "schema_version": "1.0",
        "name": name,
        "source": {
            "map": source_map or str(map_source),
            "annotations": source_annotations or str(annotation_source),
        },
        "grid_size": resolved_grid_size,
        "seconds_per_step": max(0.0, float(seconds_per_step)),
        "max_steps": max(0, int(max_steps)),
        "spawn": {
            "count": max(0, int(spawn_count)),
            "seed": seed,
        },
        "compiled": compiled_payload,
    }


def compile_scenario_from_sources(
    map_path: str | Path,
    annotations_path: str | Path,
    grid_size: float,
    **kwargs: Any,
) -> Scenario:
    """编译并返回 GUI/仿真可直接使用的 Scenario。"""
    payload = compile_scenario_payload_from_sources(
        map_path,
        annotations_path,
        grid_size,
        **kwargs,
    )
    return scenario_from_payload(payload, str(payload.get("name") or "scenario"))


def _compile_topology_payload(
    map_path: Path,
    annotations_path: Path,
    grid_size: float,
    pf_evac_root: str | Path | None,
) -> dict[str, Any]:
    backend = _pf_evac_backend(pf_evac_root)
    if not backend.exists():
        raise FileNotFoundError(
            f"未找到 pf-evac backend，请设置 PF_EVAC_ROOT: {backend}"
        )
    backend_text = str(backend)
    if backend_text not in sys.path:
        sys.path.insert(0, backend_text)

    try:
        from fastapi.testclient import TestClient
        from api import server
    except ImportError as exc:
        raise RuntimeError("重新编译网格尺寸需要 pf-evac 后端依赖") from exc

    with tempfile.TemporaryDirectory(prefix="ntca-annotations-") as temp_dir:
        annotation_dir = Path(temp_dir)
        annotation_name = f"{_annotation_slug(map_path.name)}.annotations.json"
        shutil.copy2(annotations_path, annotation_dir / annotation_name)

        server.REFERENCE_MAP = map_path
        server.ANNOTATION_DIR = annotation_dir
        server.DEFAULT_ANNOTATION_DIR = annotation_dir
        server._sessions.clear()
        client = TestClient(server.app)

        loaded = client.post("/api/load-reference")
        loaded.raise_for_status()
        session_id = loaded.json()["session_id"]

        compiled = client.post(
            "/api/topology/compile",
            json={"session_id": session_id, "grid_size": grid_size},
        )
        compiled.raise_for_status()
        return compiled.json()


def _pf_evac_backend(pf_evac_root: str | Path | None) -> Path:
    root = (
        Path(pf_evac_root)
        if pf_evac_root is not None
        else Path(os.environ.get("PF_EVAC_ROOT", Path(__file__).resolve().parents[4] / "pf-evac"))
    )
    return root / "backend"


def _validate_grid_size(grid_size: float) -> float:
    value = float(grid_size)
    if not (GRID_SIZE_MIN <= value <= GRID_SIZE_MAX):
        raise ValueError(f"格子尺寸需在 {GRID_SIZE_MIN} 到 {GRID_SIZE_MAX} 之间")
    return value


def _annotation_slug(map_name: str) -> str:
    stem = Path(map_name).stem or "current"
    return "".join(ch if ch.isalnum() or ch in ("-", "_", ".") else "_" for ch in stem)
