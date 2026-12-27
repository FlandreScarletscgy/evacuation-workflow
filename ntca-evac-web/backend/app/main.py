from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

from .config import Settings
from .jobs import SimulationJobManager
from .models import RunCreated, RunStatus, SimulationRequest
from .ntca_adapter import NtcaPlaybackAdapter


settings = Settings.from_environment()
adapter = NtcaPlaybackAdapter(settings)
jobs = SimulationJobManager(adapter)

app = FastAPI(
    title="NTCA Evacuation Digital Twin",
    version="0.1.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)
app.add_middleware(GZipMiddleware, minimum_size=512)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict:
    return {
        "ok": True,
        "service": "ntca-evac-web",
        "scenario": adapter.scene["name"],
        "engine": "C-NTCA",
        "tracking_mode": "engine-native",
        "c_frame_protocol": 2,
        "c_native_agent_ids": True,
        "c_engine_threads": adapter.max_c_threads,
        "online_cpu_count": adapter.online_cpu_count,
        "cells": len(adapter.cells),
        "floors": len(adapter.layers),
        "elevators": "disabled",
        "disabled_elevator_edges": len(adapter.disabled_elevator_edge_ids),
    }


@app.get("/api/scene")
def scene() -> dict:
    return adapter.scene


@app.post("/api/runs", response_model=RunCreated, status_code=202)
def create_run(request: SimulationRequest) -> RunCreated:
    if request.count > settings.max_agents:
        raise HTTPException(
            status_code=422,
            detail=f"count must be at most {settings.max_agents}",
        )
    job = jobs.create(request)
    return RunCreated(id=job.id, status=job.status)


@app.get("/api/runs/{job_id}", response_model=RunStatus)
def run_status(job_id: str) -> RunStatus:
    try:
        job = jobs.snapshot(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="run not found") from exc
    return RunStatus(
        id=job.id,
        status=job.status,
        created_at=job.created_at,
        started_at=job.started_at,
        completed_at=job.completed_at,
        error=job.error,
        result_url=f"/api/runs/{job.id}/result" if job.status == "completed" else None,
    )


@app.get("/api/runs/{job_id}/result")
def run_result(job_id: str) -> dict:
    try:
        job = jobs.snapshot(job_id)
        result = jobs.result(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="run not found") from exc
    if job.status == "failed":
        raise HTTPException(status_code=500, detail=job.error or "simulation failed")
    if result is None:
        raise HTTPException(status_code=409, detail=f"run is {job.status}")
    return result


if settings.frontend_dist.is_dir():
    app.mount(
        "/",
        StaticFiles(directory=settings.frontend_dist, html=True),
        name="frontend",
    )
