from __future__ import annotations

from pathlib import Path

import pytest

from ntca_evac_desktop.algorithm.engine import run_c_simulation


def test_run_c_simulation_delegates_to_existing_runner_with_ntca_id() -> None:
    calls = []

    def fake_simulate(*args, **kwargs):
        calls.append((args, kwargs))
        return "result"

    result = run_c_simulation(
        plan="plan",
        agents=["a"],
        engine="C-NTCA",
        settings={"max_steps": 12, "workers": 3},
        project_root=Path("/tmp/ntca"),
        simulate_func=fake_simulate,
        cpu_count_func=lambda: 8,
    )

    assert result == "result"
    assert calls == [
        (
            ("plan", ["a"]),
            {
                "max_steps": 12,
                "threads": 3,
                "project_root": Path("/tmp/ntca"),
                "engine": "ntca",
            },
        )
    ]


def test_run_c_simulation_uses_cpu_count_for_auto_workers() -> None:
    captured = {}

    def fake_simulate(*args, **kwargs):
        captured.update(kwargs)
        return object()

    run_c_simulation(
        plan="plan",
        agents=[],
        engine="C-传统CA",
        settings={"max_steps": 4, "workers": None},
        project_root=Path("/tmp/ntca"),
        simulate_func=fake_simulate,
        cpu_count_func=lambda: 6,
    )

    assert captured["threads"] == 6
    assert captured["engine"] == "traditional"


def test_run_c_simulation_rejects_python_engine() -> None:
    with pytest.raises(ValueError, match="Unsupported simulation engine"):
        run_c_simulation(
            plan="plan",
            agents=[],
            engine="Python",
            settings={"max_steps": 1, "workers": None},
            project_root=Path("/tmp/ntca"),
            simulate_func=lambda *args, **kwargs: None,
        )
