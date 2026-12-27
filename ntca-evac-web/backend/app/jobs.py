from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import Lock
from typing import Any
from uuid import uuid4

from .models import SimulationRequest
from .ntca_adapter import NtcaPlaybackAdapter


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class _RunJob:
    id: str
    status: str
    created_at: str
    started_at: str | None = None
    completed_at: str | None = None
    error: str | None = None
    result: dict[str, Any] | None = None


class SimulationJobManager:
    def __init__(self, adapter: NtcaPlaybackAdapter) -> None:
        self.adapter = adapter
        self._jobs: dict[str, _RunJob] = {}
        self._lock = Lock()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ntca-web")

    def create(self, request: SimulationRequest) -> _RunJob:
        job = _RunJob(id=uuid4().hex, status="queued", created_at=_now())
        with self._lock:
            self._jobs[job.id] = job
            self._trim_jobs()
        self._executor.submit(self._run, job.id, request)
        return self.snapshot(job.id)

    def snapshot(self, job_id: str) -> _RunJob:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise KeyError(job_id)
            return _RunJob(**job.__dict__)

    def result(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise KeyError(job_id)
            return job.result

    def _run(self, job_id: str, request: SimulationRequest) -> None:
        with self._lock:
            job = self._jobs[job_id]
            job.status = "running"
            job.started_at = _now()
        try:
            result = self.adapter.run(**request.model_dump())
        except Exception as exc:  # pragma: no cover - guarded by API integration tests
            with self._lock:
                job = self._jobs[job_id]
                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}"
                job.completed_at = _now()
            return
        with self._lock:
            job = self._jobs[job_id]
            job.status = "completed"
            job.result = result
            job.completed_at = _now()

    def _trim_jobs(self) -> None:
        if len(self._jobs) <= 24:
            return
        completed = [
            job for job in self._jobs.values()
            if job.status in {"completed", "failed"}
        ]
        for job in sorted(completed, key=lambda item: item.created_at)[: len(self._jobs) - 24]:
            self._jobs.pop(job.id, None)
