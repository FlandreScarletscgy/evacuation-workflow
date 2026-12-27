"""CA execution configuration models."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SynchronousCAConfig:
    max_steps: int = 500
    seed: int | None = None
    record_state_matrices: bool = False
    record_paths: bool = True
    record_region_series: bool = True
    record_connector_series: bool = True
    parallel_workers: int | None = None
