from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

from .validator import validate_compiled_scenario


@dataclass(frozen=True)
class Scenario:
    """运行一次仿真所需的场景包装信息。"""

    name: str
    compiled: dict[str, Any]
    spawn_count: int
    seed: int | None
    seconds_per_step: float
    max_steps: int
    grid_size: float = 0.5
    source: dict[str, Any] | None = None
    spawn: dict[str, Any] | None = None
    source_occupants: tuple[dict[str, Any], ...] = ()


def scenario_from_payload(payload: dict[str, Any], fallback_name: str = "scenario") -> Scenario:
    """把场景包装 JSON 转成运行对象。"""
    validate_compiled_scenario(payload)

    # 顶层 JSON 保存界面和运行参数；真正的拓扑数据在 compiled 字段中。
    spawn = payload.get("spawn", {})
    compiled = dict(payload["compiled"])
    source = payload.get("source", {})
    source_occupants = payload.get("source_occupants", [])
    raw_name = payload.get("name") or payload.get("map_name") or fallback_name
    return Scenario(
        name=Path(str(raw_name)).stem,
        compiled=compiled,
        spawn_count=max(0, int(spawn.get("count", 20))),
        seed=spawn.get("seed"),
        seconds_per_step=max(0.0, float(payload.get("seconds_per_step", 1.0))),
        max_steps=max(0, int(payload.get("max_steps", 5000))),
        grid_size=float(payload.get("grid_size", compiled.get("grid_size", 0.5))),
        source=dict(source) if isinstance(source, dict) else None,
        spawn=dict(spawn) if isinstance(spawn, dict) else None,
        source_occupants=tuple(
            dict(item)
            for item in source_occupants
            if isinstance(item, dict)
        ) if isinstance(source_occupants, list) else (),
    )


def load_scenario(path: str | Path) -> Scenario:
    """读取场景 JSON，并只把已编译拓扑对象交给算法核心。"""
    source = Path(path)
    payload = json.loads(source.read_text(encoding="utf-8"))
    return scenario_from_payload(payload, source.stem)
