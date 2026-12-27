"""Agent and buffer-item domain models."""

from __future__ import annotations

from dataclasses import dataclass


PathPoint = tuple[float | None, float | None]


@dataclass(slots=True)
class ParallelAgent:
    id: int
    cell_key: str | None
    region_id: str | None
    x: float
    y: float
    active: bool = True
    buffer_id: str | None = None


@dataclass(frozen=True, slots=True)
class ParallelBufferItem:
    agent_id: int
    slot_index: int
