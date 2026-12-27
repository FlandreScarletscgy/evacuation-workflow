from __future__ import annotations

from collections import defaultdict
import math
import time

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import adapter, app, settings
from app.ntca_adapter import NtcaPlaybackAdapter


client = TestClient(app)


def assert_native_transitions_follow_c_plan(result: dict) -> None:
    entries_by_source: dict[str, set[str]] = defaultdict(set)
    for buffer_grid in adapter.plan.buffer_grids.values():
        for slot in buffer_grid.slots:
            entries_by_source[slot.upstream_cell_key].add(
                slot.downstream_cell_key
            )

    for previous_frame, current_frame in zip(
        result["frames"], result["frames"][1:]
    ):
        previous_by_id = {
            record[0]: record for record in previous_frame["agentCells"]
        }
        for agent_id, physical_index, visual_index in current_frame["agentCells"]:
            assert agent_id in previous_by_id
            _, previous_physical_index, previous_visual_index = previous_by_id[
                agent_id
            ]
            previous_key = adapter.cells[previous_visual_index].key
            current_key = adapter.cells[visual_index].key

            if previous_physical_index is None:
                allowed = (
                    {previous_key}
                    if physical_index is None
                    else entries_by_source[previous_key]
                )
            else:
                reachable = {previous_key}
                for group in adapter.plan.move_options.get(previous_key, ()):
                    reachable.update(group)
                if physical_index is None:
                    action = adapter.plan.cell_actions.get(current_key)
                    assert action is not None and action.kind == "transfer"
                    allowed = reachable
                else:
                    entries = {
                        entry
                        for source_key in reachable
                        for entry in entries_by_source[source_key]
                    }
                    allowed = reachable | entries
            assert current_key in allowed, (
                current_frame["step"],
                agent_id,
                previous_key,
                current_key,
            )


def test_health_and_scene_use_guanyuan12_pathfinder_scenario() -> None:
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["ok"] is True
    assert health.json()["engine"] == "C-NTCA"
    assert health.json()["tracking_mode"] == "engine-native"
    assert health.json()["c_frame_protocol"] == 2
    assert health.json()["c_native_agent_ids"] is True
    assert health.json()["c_engine_threads"] >= 1
    assert health.json()["floors"] == 2
    assert health.json()["elevators"] == "disabled"
    assert health.json()["disabled_elevator_edges"] == 0

    response = client.get("/api/scene")
    assert response.status_code == 200
    scene = response.json()
    assert scene["schema"] == "ntca.web-scene"
    assert scene["name"].startswith("管院12")
    assert [floor["name"] for floor in scene["floors"]] == [
        "Floor 0.0 m",
        "Floor 3.0 m",
    ]
    assert scene["stats"]["cells"] == 14016
    assert scene["stats"]["obstacles"] == 488
    assert scene["stats"]["doors"] == 69
    assert scene["stats"]["stairSegments"] == 6
    assert scene["stats"]["stairRoutes"] == 3
    assert scene["stats"]["stairFlights"] == 6
    assert scene["stats"]["stairLandings"] == 3
    assert scene["stats"]["disabledElevators"] == 0
    assert scene["stairGeometry"] == "pathfinder-source"
    assert len(scene["doors"]) == 69
    assert sum(door["isExit"] for door in scene["doors"]) == 4
    assert all(
        math.isclose(
            math.dist(
                tuple(door["endpoints"][0][axis] for axis in ("x", "y", "z")),
                tuple(door["endpoints"][1][axis] for axis in ("x", "y", "z")),
            ),
            door["width"],
            abs_tol=1e-5,
        )
        for door in scene["doors"]
    )
    assert len(scene["stairFlights"]) == 6
    assert len(scene["stairLandings"]) == 3
    assert all(flight["stepCount"] == 9 for flight in scene["stairFlights"])
    assert len(scene["stairRoutes"]) == 3
    assert all(
        round(route["points"][0]["z"], 1) == 0.0
        and round(route["points"][-1]["z"], 1) == 3.0
        and len(route["flightIds"]) == 2
        and route["landingId"] is not None
        for route in scene["stairRoutes"]
    )
    assert scene["evacuationPolicy"] == {
        "elevators": "disabled",
        "disabledEdgeCount": 0,
    }
    assert adapter.disabled_elevator_edge_ids == ()
    assert {cell["z"] for cell in scene["cells"]} >= {
        0.0,
        0.5,
        1.0,
        1.5,
        2.0,
        2.5,
        3.0,
    }
    assert any(cell["isStair"] and cell["z"] == 1.5 for cell in scene["cells"])
    assert any(
        cell["isStair"]
        and cell["displayZ"] not in {0.5, 1.0, 1.5, 2.0, 2.5}
        for cell in scene["cells"]
    )
    assert {cell["floorId"] for cell in scene["cells"]} == {
        floor["id"] for floor in scene["floors"]
    }
    assert adapter.compiled["stats"]["obstacle_mapped_cells"] == 0


def test_building_graph_fixture_still_removes_elevator_edge() -> None:
    building_graph_adapter = NtcaPlaybackAdapter(Settings(
        project_root=settings.project_root,
        scenario_path=(
            settings.project_root / "fixtures" / "management-f1-f2.compiled.json"
        ),
        ntca_root=settings.ntca_root,
        frontend_dist=settings.frontend_dist,
        max_agents=settings.max_agents,
    ))
    assert building_graph_adapter.disabled_elevator_edge_ids == (
        "bg-edge-passage001-1",
    )
    assert "bg-edge-passage001-1" not in building_graph_adapter.plan.network.edges
    assert building_graph_adapter.scene["stairGeometry"] == "synthetic"
    assert building_graph_adapter.scene["stats"]["verticalConnectors"] == 3
    assert building_graph_adapter.scene["stairRoutes"] == []
    assert building_graph_adapter.scene["doors"] == []
    assert building_graph_adapter.compiled["stats"]["obstacle_mapped_cells"] == 0


def test_ntca_job_completes_and_returns_playback_frames() -> None:
    created = client.post(
        "/api/runs",
        json={
            "count": 24,
            "seed": 9,
            "max_steps": 500,
            "seconds_per_step": 0.71,
            "parallel_workers": 2,
        },
    )
    assert created.status_code == 202
    job_id = created.json()["id"]

    status = None
    for _ in range(200):
        status = client.get(f"/api/runs/{job_id}").json()
        if status["status"] in {"completed", "failed"}:
            break
        time.sleep(0.01)
    assert status is not None
    assert status["status"] == "completed", status

    response = client.get(f"/api/runs/{job_id}/result")
    assert response.status_code == 200
    result = response.json()
    assert result["schema"] == "ntca.playback"
    assert result["engine"] == "C-NTCA"
    assert result["trackingMode"] == "engine-native"
    assert result["summary"]["c_engine"] == 1
    assert result["summary"]["c_frame_protocol"] == 2
    assert result["summary"]["c_native_agent_ids"] == 1
    assert result["summary"]["displayTrackingFallbackMatches"] == 0
    assert result["summary"]["displayTrackingRespawnedTracks"] == 0
    assert result["summary"]["displayTrackingAdjacentHandoffs"] == 0
    assert result["summary"]["parallel_workers"] <= result["summary"]["availableCThreads"]
    assert result["initialCount"] == 24
    assert len(result["frames"][0]["occupied"]) == 24
    assert len(result["frames"][0]["agentCells"]) == 24
    assert result["frames"][0]["evacuated"] == 0
    assert result["frames"][-1]["evacuated"] == 24
    assert result["complete"] is True
    assert result["events"][-1]["type"] == "complete"
    assert all(
        len(frame["agentCells"]) == frame["active"]
        for frame in result["frames"]
    )
    assert all(
        sum(record[1] is None for record in frame["agentCells"])
        == frame["buffered"]
        for frame in result["frames"]
    )
    assert all(
        sorted(record[1] for record in frame["agentCells"] if record[1] is not None)
        == frame["occupied"]
        for frame in result["frames"]
    )
    assert all(
        {
            record[0] for record in result["frames"][index]["agentCells"]
        }.issubset({
            record[0] for record in result["frames"][index - 1]["agentCells"]
        })
        for index in range(1, len(result["frames"]))
    )


def test_web_runtime_does_not_call_python_simulator(monkeypatch) -> None:
    import ntca_core.ca_simulation as ca_simulation

    def fail_if_called(*args, **kwargs):
        raise AssertionError("Python NTCA simulator must remain disabled")

    monkeypatch.setattr(ca_simulation, "simulate_parallel", fail_if_called)
    result = adapter.run(
        count=8,
        seed=3,
        max_steps=500,
        seconds_per_step=0.71,
        parallel_workers=2,
    )

    assert result["engine"] == "C-NTCA"
    assert result["trackingMode"] == "engine-native"
    assert result["complete"] is True
    assert result["summary"]["c_engine"] == 1
    assert result["summary"]["c_native_agent_ids"] == 1


def test_full_reference_run_physically_occupies_stair_blocks_until_late_in_evacuation() -> None:
    result = adapter.run(
        count=493,
        seed=17,
        max_steps=500,
        seconds_per_step=0.71,
        parallel_workers=4,
    )
    stair_region_ids = {
        f"room:{room_id}" for room_id in adapter.compiled.get("stairs", [])
    }
    stair_indices = {
        cell.index for cell in adapter.cells
        if cell.region_id in stair_region_ids
    }
    occupied_stair_steps = [
        frame["step"]
        for frame in result["frames"]
        if stair_indices.intersection(frame["occupied"])
    ]

    assert result["complete"] is True
    assert result["frames"][-1]["active"] == 0
    assert result["engine"] == "C-NTCA"
    assert result["trackingMode"] == "engine-native"
    assert result["summary"]["requestedCThreads"] == 4
    assert result["summary"]["parallel_workers"] <= adapter.max_c_threads
    assert result["summary"]["displayTrackingFallbackMatches"] == 0
    assert result["summary"]["displayTrackingRespawnedTracks"] == 0
    assert result["summary"]["displayTrackingAdjacentHandoffs"] == 0
    assert result["summary"]["displayTrackingMaxStepMeters"] <= 1.6
    assert result["evacTimeSteps"] == 255
    assert math.isclose(result["evacTimeSeconds"], 255 * 0.71)
    assert max(occupied_stair_steps) >= 200
    assert_native_transitions_follow_c_plan(result)
