from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ntca_evac_desktop.algorithm.simulation import (
    ProgramASimulationState,
    run_program_a_simulation,
)


@dataclass
class FakeScenario:
    compiled: dict


def test_run_program_a_simulation_uses_source_occupants_before_random() -> None:
    calls = []

    def build_plan(compiled):
        calls.append(("build", compiled))
        return "plan"

    def spawn_source(plan, compiled, points, limit):
        calls.append(("spawn_source", plan, compiled, points, limit))
        return ["agent:source"]

    def spawn_random(plan, count, seed):
        calls.append(("spawn_random", plan, count, seed))
        return ["agent:random"]

    def run_c(**kwargs):
        calls.append(("run_c", kwargs))
        return "result"

    state = run_program_a_simulation(
        scenario=FakeScenario(compiled={"ok": True}),
        source_occupants=[{"id": 1, "x": 1.0, "y": 2.0, "z": 0.0}],
        settings={"count": 1, "seed": 7, "max_steps": 12, "workers": None, "engine": "C-NTCA"},
        project_root=Path("/tmp/ntca"),
        build_plan_func=build_plan,
        spawn_source_func=spawn_source,
        spawn_random_func=spawn_random,
        run_c_func=run_c,
    )

    assert isinstance(state, ProgramASimulationState)
    assert state.plan == "plan"
    assert state.agents == ["agent:source"]
    assert state.result == "result"
    assert calls == [
        ("build", {"ok": True}),
        ("spawn_source", "plan", {"ok": True}, [(1.0, 2.0, 0.0)], 1),
        (
            "run_c",
            {
                "plan": "plan",
                "agents": ["agent:source"],
                "engine": "C-NTCA",
                "settings": {"count": 1, "seed": 7, "max_steps": 12, "workers": None, "engine": "C-NTCA"},
                "project_root": Path("/tmp/ntca"),
            },
        ),
    ]


def test_run_program_a_simulation_falls_back_to_random_when_no_source_agents() -> None:
    calls = []

    def spawn_source(plan, compiled, points, limit):
        calls.append(("spawn_source", points))
        return []

    def spawn_random(plan, count, seed):
        calls.append(("spawn_random", count, seed))
        return ["agent:random"]

    state = run_program_a_simulation(
        scenario=FakeScenario(compiled={}),
        source_occupants=[],
        settings={"count": 3, "seed": 9, "max_steps": 12, "workers": None, "engine": "C-传统CA"},
        project_root=Path("/tmp/ntca"),
        build_plan_func=lambda compiled: "plan",
        spawn_source_func=spawn_source,
        spawn_random_func=spawn_random,
        run_c_func=lambda **kwargs: kwargs,
    )

    assert state.agents == ["agent:random"]
    assert calls == [("spawn_random", 3, 9)]
    assert state.result["engine"] == "C-传统CA"


def test_traditional_engine_builds_legacy_plan_without_paper_metadata() -> None:
    built = []
    compiled = {"ok": True, "ntca_model": {"paper_mode_ok": True}}

    state = run_program_a_simulation(
        scenario=FakeScenario(compiled=compiled),
        source_occupants=[],
        settings={"count": 1, "seed": 9, "max_steps": 12, "workers": None, "engine": "C-传统CA"},
        project_root=Path("/tmp/ntca"),
        build_plan_func=lambda payload: built.append(payload) or "legacy-plan",
        spawn_random_func=lambda *_args: ["agent"],
        run_c_func=lambda **kwargs: kwargs,
    )

    assert built == [{"ok": True}]
    assert state.plan == "legacy-plan"
    assert compiled["ntca_model"] == {"paper_mode_ok": True}


def test_traditional_engine_does_not_reuse_paper_preview() -> None:
    class PaperPreview:
        paper_mode = True

    built = []
    state = run_program_a_simulation(
        scenario=FakeScenario(compiled={"ok": True, "ntca_model": {"paper_mode_ok": True}}),
        source_occupants=[],
        settings={"count": 1, "seed": 9, "max_steps": 12, "workers": None, "engine": "C-传统CA"},
        project_root=Path("/tmp/ntca"),
        prebuilt_plan=PaperPreview(),
        prebuilt_agents=["paper-agent"],
        build_plan_func=lambda payload: built.append(payload) or "legacy-plan",
        spawn_random_func=lambda *_args: ["legacy-agent"],
        run_c_func=lambda **kwargs: kwargs,
    )

    assert built == [{"ok": True}]
    assert state.plan == "legacy-plan"
    assert state.agents == ["legacy-agent"]


def test_run_program_a_simulation_reuses_prebuilt_plan_and_agents() -> None:
    calls = []

    state = run_program_a_simulation(
        scenario=FakeScenario(compiled={"ok": True}),
        source_occupants=[{"id": 1, "x": 1.0, "y": 2.0, "z": 0.0}],
        settings={"count": 1, "seed": 7, "max_steps": 12, "workers": None, "engine": "C-NTCA"},
        project_root=Path("/tmp/ntca"),
        prebuilt_plan="plan:preview",
        prebuilt_agents=["agent:preview"],
        prebuilt_source_agents=["agent:source-preview"],
        build_plan_func=lambda _compiled: (_ for _ in ()).throw(AssertionError("should not rebuild plan")),
        spawn_source_func=lambda *_args: (_ for _ in ()).throw(AssertionError("should not snap source occupants")),
        spawn_random_func=lambda *_args: (_ for _ in ()).throw(AssertionError("should not random spawn")),
        run_c_func=lambda **kwargs: calls.append(kwargs) or "result",
    )

    assert state.plan == "plan:preview"
    assert state.agents == ["agent:preview"]
    assert state.source_agents == ["agent:source-preview"]
    assert state.result == "result"
    assert calls == [
        {
            "plan": "plan:preview",
            "agents": ["agent:preview"],
            "engine": "C-NTCA",
            "settings": {"count": 1, "seed": 7, "max_steps": 12, "workers": None, "engine": "C-NTCA"},
            "project_root": Path("/tmp/ntca"),
        }
    ]


def test_run_program_a_simulation_applies_block_overrides_before_c_engine() -> None:
    calls = []

    def spawn_with_overrides(**kwargs):
        calls.append(("spawn_with_overrides", kwargs))
        return ["agent:override"]

    def spawn_source(*_args):
        return ["agent:source"]

    state = run_program_a_simulation(
        scenario=FakeScenario(compiled={"ok": True}),
        source_occupants=[{"id": 1, "x": 1.0, "y": 2.0, "z": 0.0}],
        settings={"count": 1, "seed": 7, "max_steps": 12, "workers": None, "engine": "C-NTCA"},
        project_root=Path("/tmp/ntca"),
        spawn_block_overrides={"room:a": 2},
        build_plan_func=lambda compiled: "plan",
        spawn_source_func=spawn_source,
        spawn_random_func=lambda *_args: ["agent:random"],
        spawn_block_overrides_func=spawn_with_overrides,
        run_c_func=lambda **kwargs: calls.append(("run_c", kwargs)) or "result",
    )

    assert state.agents == ["agent:override"]
    assert state.source_agents == ["agent:source"]
    assert calls == [
        (
            "spawn_with_overrides",
            {
                "plan": "plan",
                "compiled": {"ok": True},
                "source_points": [(1.0, 2.0, 0.0)],
                "count": 1,
                "block_overrides": {"room:a": 2},
                "seed": 7,
                "spawn_source_func": spawn_source,
                "source_agents": ["agent:source"],
            },
        ),
        (
            "run_c",
            {
                "plan": "plan",
                "agents": ["agent:override"],
                "engine": "C-NTCA",
                "settings": {"count": 1, "seed": 7, "max_steps": 12, "workers": None, "engine": "C-NTCA"},
                "project_root": Path("/tmp/ntca"),
            },
        ),
    ]


def test_run_program_a_simulation_rejects_python_engine_before_running() -> None:
    try:
        run_program_a_simulation(
            scenario=FakeScenario(compiled={}),
            source_occupants=[],
            settings={"count": 1, "seed": 1, "max_steps": 1, "workers": None, "engine": "Python"},
            project_root=Path("/tmp/ntca"),
            build_plan_func=lambda compiled: "plan",
            spawn_source_func=lambda *args: [],
            spawn_random_func=lambda *args: [],
            run_c_func=lambda **kwargs: "should-not-run",
        )
    except ValueError as exc:
        assert "Unsupported simulation engine" in str(exc)
    else:
        raise AssertionError("Python engine should be rejected")
