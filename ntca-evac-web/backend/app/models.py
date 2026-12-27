from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class SimulationRequest(BaseModel):
    count: int = Field(default=160, ge=1, le=1500)
    seed: int = Field(default=17, ge=0, le=2_147_483_647)
    max_steps: int = Field(default=800, ge=20, le=5000)
    seconds_per_step: float = Field(default=0.71, gt=0.0, le=10.0)
    parallel_workers: int = Field(default=2, ge=1, le=16)


class RunCreated(BaseModel):
    id: str
    status: Literal["queued", "running", "completed", "failed"]


class RunStatus(BaseModel):
    id: str
    status: Literal["queued", "running", "completed", "failed"]
    created_at: str
    started_at: str | None = None
    completed_at: str | None = None
    error: str | None = None
    result_url: str | None = None
