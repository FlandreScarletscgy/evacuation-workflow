from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from ..algorithm.policy import DEFAULT_ENGINE, normalize_engine
from .launcher import ProgramAShellSpec


@dataclass(frozen=True)
class ControlFieldSpec:
    key: str
    label: str
    kind: str


@dataclass(frozen=True)
class ControlPanelSpec:
    fields: tuple[ControlFieldSpec, ...]
    worker_values: tuple[str, ...]
    engine_values: tuple[str, ...]
    default_engine: str


@dataclass(frozen=True)
class ControlDefaults:
    count: int = 80
    seed: int | None = 7
    max_steps: int = 5000
    grid_size: float = 0.5
    seconds_per_step: float = 1.0
    fps: int = 8
    workers: str = "Auto"
    engine: str = DEFAULT_ENGINE

    @classmethod
    def from_scenario(
        cls,
        *,
        count: int | None = None,
        seed: int | None = 7,
        max_steps: int = 5000,
        seconds_per_step: float = 1.0,
        grid_size: float = 0.5,
        engine: str = DEFAULT_ENGINE,
    ) -> "ControlDefaults":
        return cls(
            count=80 if count is None else int(count),
            seed=seed,
            max_steps=int(max_steps),
            grid_size=float(grid_size),
            seconds_per_step=float(seconds_per_step),
            engine=normalize_engine(engine),
        )

    def as_text_values(self) -> dict[str, str]:
        return {
            "count": str(self.count),
            "seed": "" if self.seed is None else str(self.seed),
            "max_steps": str(self.max_steps),
            "grid_size": str(self.grid_size),
            "seconds_per_step": str(self.seconds_per_step),
            "fps": str(self.fps),
            "workers": self.workers,
            "engine": self.engine,
        }


def build_control_spec(shell_spec: ProgramAShellSpec, cpu_count: int) -> ControlPanelSpec:
    worker_limit = min(max(1, int(cpu_count or 1)), 32)
    return ControlPanelSpec(
        fields=(
            ControlFieldSpec("count", "人数", "entry"),
            ControlFieldSpec("seed", "种子", "entry"),
            ControlFieldSpec("max_steps", "最大步数", "entry"),
            ControlFieldSpec("grid_size", "格子(m)", "entry"),
            ControlFieldSpec("seconds_per_step", "秒/步", "entry"),
            ControlFieldSpec("fps", "FPS", "entry"),
            ControlFieldSpec("workers", f"线程 ({max(1, int(cpu_count or 1))})", "combo"),
            ControlFieldSpec("engine", "引擎", "combo"),
        ),
        worker_values=("Auto", *tuple(str(n) for n in range(1, worker_limit + 1))),
        engine_values=shell_spec.visible_engines,
        default_engine=shell_spec.default_engine,
    )


def parse_control_settings(values: Mapping[str, object]) -> dict[str, object]:
    grid_size = float(values.get("grid_size") or 0.5)
    if not (0.2 <= grid_size <= 5.0):
        raise ValueError("格子尺寸需在 0.2 到 5.0 之间")

    worker_text = str(values.get("workers") or "Auto").strip()
    return {
        "count": max(0, int(float(str(values.get("count") or 0)))),
        "seed": _optional_int(values.get("seed")),
        "max_steps": max(0, int(float(str(values.get("max_steps") or 0)))),
        "grid_size": grid_size,
        "seconds_per_step": max(0.0, float(str(values.get("seconds_per_step") or 0.0))),
        "fps": max(1, int(float(str(values.get("fps") or 1)))),
        "workers": None if worker_text == "Auto" else int(worker_text),
        "engine": normalize_engine(values.get("engine")),
    }


def _optional_int(value: object) -> int | None:
    text = str(value or "").strip()
    return int(float(text)) if text else None
