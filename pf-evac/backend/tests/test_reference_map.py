from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from api import server
from pf_core import build_distance_field, build_grid, parse_file
from pf_core.simulation import simulate, spawn_random


DATA = Path(__file__).resolve().parent.parent.parent / "data" / "一教一层0616.txt"
MULTIZ_DATA = Path(__file__).resolve().parent.parent.parent / "data" / "cases" / "yijiao-multiz.txt"


def test_reference_map_loads_and_is_reachable():
    model = parse_file(str(DATA))

    assert model.stats()["nodes"] == 209
    assert model.stats()["doors"] == 69
    assert len(model.exit_doors()) == 10
    assert len(model.interior_doors()) == 59
    assert len(model.door_centers) == 69

    grid = build_grid(model, 1.0)
    distance = build_distance_field(model, grid)

    assert len(grid.cells) > 0
    assert 0 < len(distance.field) <= len(grid.cells)
    assert distance.max_distance > 30

    agents = spawn_random(grid, distance, count=20, seed=7)
    result = simulate(model, grid, distance, agents, max_steps=300, seed=7)

    assert result.initial_count == 20
    assert result.evac_time > 0
    assert result.compute_seconds >= 0.0


def test_reference_map_api_endpoint(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "ANNOTATION_DIR", tmp_path)
    client = TestClient(server.app)
    server._sessions.clear()
    try:
        resp = client.post("/api/load-reference")
        assert resp.status_code == 200
        body = resp.json()
        assert body["stats"]["doors"] == 69
        assert body["stats"]["occupants"] == 0

        session_id = body["session_id"]
        nodes = client.get("/api/topology/nodes", params={"session": session_id})
        assert nodes.status_code == 200
        counts = {}
        for node in nodes.json()["nodes"]:
            counts[node["type"]] = counts.get(node["type"], 0) + 1
        assert counts == {"exit": 10, "transition": 59, "other": 61}

        edges = client.get("/api/topology/edges", params={"session": session_id})
        assert edges.status_code == 200
        body = edges.json()
        assert len(body["edges"]) == 142
        assert all(edge["cell_keys"] for edge in body["edges"])

        scenario = client.get(
            "/api/exports/scenario",
            params={"session": session_id, "size": 1.0},
        )
        assert scenario.status_code == 200
        assert quote("一教一层0616.json") in scenario.headers["content-disposition"]
        scenario_payload = scenario.json()
        assert scenario_payload["schema"] == "pf-evac.ntca-compiled-scenario"
        assert scenario_payload["grid_size"] == 1.0
        assert scenario_payload["source"]["occupant_count"] == 0
        assert scenario_payload["source_occupants"] == []
        assert scenario_payload["spawn"] == {
            "mode": "random",
            "count": 0,
            "seed": None,
            "block_overrides": {},
        }
        assert scenario_payload["compiled"]["ok"] is True

        compiled = client.post(
            "/api/topology/compile",
            json={"session_id": session_id, "grid_size": 1.0},
        )
        assert compiled.status_code == 200
        graph = compiled.json()
        assert graph["ok"] is True
        assert graph["stats"]["regions"] == 50
        assert graph["stats"]["region_runtimes"] == 50
        assert graph["stats"]["nodes"] == 130
        assert graph["stats"]["edges"] == 142
        assert graph["stats"]["connectors"] == 189
        assert graph["stats"]["connector_links"] == 142
        assert graph["stats"]["obstacle_overlays"] == 86
        assert graph["stats"]["obstacle_cells"] == 659
        assert graph["stats"]["obstacle_mapped_cells"] == 185
        assert graph["stats"]["exits"] == 10
        assert graph["stats"]["errors"] == 0
        assert graph["stats"]["warnings"] == 70
        assert len([
            issue
            for issue in graph["issues"]
            if issue["code"] == "OBSTACLE_TOPOLOGY_CELL_CONFLICT"
        ]) == 9
        assert graph["display_layers"]
        assert "z" in graph["region_runtimes"][0]["cells"][0]
        type_counts = {}
        for node in graph["nodes"]:
            type_counts[node["type"]] = type_counts.get(node["type"], 0) + 1
        assert type_counts == {"exit": 10, "shared": 59, "other": 61}
        assert all(edge["segments"] for edge in graph["edges"])
        assert sum(runtime["cell_count"] for runtime in graph["region_runtimes"]) == 1566
        assert all(runtime["cells"] for runtime in graph["region_runtimes"])
        assert sum(
            len(overlay["cells"])
            for overlay in graph["obstacle_overlays"]
        ) == graph["stats"]["obstacle_cells"]
        assert all(
            len(overlay["cells"]) == overlay["cell_count"]
            for overlay in graph["obstacle_overlays"]
        )
        assert all(
            {"key", "c", "r", "z"}.issubset(cell)
            for overlay in graph["obstacle_overlays"]
            for cell in overlay["cells"]
        )
        overlays = {
            overlay["region_id"]: overlay
            for overlay in graph["obstacle_overlays"]
        }
        assert "room:177" not in {region["id"] for region in graph["regions"]}
        assert "room:186" not in {region["id"] for region in graph["regions"]}
        assert overlays["room:177"]["parent_region_id"] == "room:175"
        assert overlays["room:177"]["mapped_parent_cell_keys"] == ["49,5,175"]
        assert overlays["room:186"]["parent_region_id"] == "room:175"
        assert overlays["room:186"]["mapped_parent_cell_keys"] == ["42,5,175"]
        room_175 = next(
            runtime for runtime in graph["region_runtimes"]
            if runtime["region_id"] == "room:175"
        )
        assert "42,5,175" not in room_175["cell_keys"]
        assert "49,5,175" not in room_175["cell_keys"]
        for c, r in [(42, 5), (49, 5)]:
            local_c = c - room_175["origin_c"]
            local_r = r - room_175["origin_r"]
            assert room_175["walkable_matrix"][local_r][local_c] == 1
            assert room_175["cell_key_matrix"][local_r][local_c] is None
        for runtime in graph["region_runtimes"]:
            assert len(runtime["walkable_matrix"]) == runtime["rows"]
            assert all(len(row) == runtime["cols"] for row in runtime["walkable_matrix"])
            assert len(runtime["cell_key_matrix"]) == runtime["rows"]
            assert all(len(row) == runtime["cols"] for row in runtime["cell_key_matrix"])
            walkable_count = sum(
                1
                for row in runtime["walkable_matrix"]
                for value in row
                if value == 0
            )
            keyed_count = sum(
                1
                for row in runtime["cell_key_matrix"]
                for value in row
                if value is not None
            )
            assert walkable_count == runtime["cell_count"]
            assert keyed_count == runtime["cell_count"]
        connector_roles = {}
        for connector in graph["connectors"]:
            connector_roles[connector["role"]] = connector_roles.get(connector["role"], 0) + 1
            assert connector["cell_keys"]
            assert connector["capacity_per_step"] >= 1
        assert connector_roles == {"sink": 10, "transfer": 118, "internal": 61}
        door_zero_connectors = {
            connector["region_id"]: connector
            for connector in graph["connectors"]
            if connector.get("door_id") == 0
        }
        assert set(door_zero_connectors) == {"room:38", "room:182"}
        assert door_zero_connectors["room:38"]["cell_keys"] == ["0,5,38", "1,5,38"]
        assert door_zero_connectors["room:182"]["cell_keys"] == ["0,6,182", "1,6,182"]
        assert all(link["from_connector_id"] and link["to_connector_id"] for link in graph["connector_links"])

        parallel = client.post(
            "/api/simulate-parallel",
            json={
                "session_id": session_id,
                "grid_size": 1.0,
                "spawn_mode": "random",
                "count": 20,
                "max_steps": 200,
                "seed": 3,
            },
        )
        assert parallel.status_code == 200
        sim = parallel.json()
        assert sim["initial_count"] == 20
        assert sim["directed_edges"] == 142
        assert sim["buffer_transfers"] > 0
        assert sim["evac_time"] > 0
        assert sim["compute_seconds"] >= 0.0
        assert sim["per_step"][-1]["evacuated"] == 20
        assert len(sim["region_series"]) == sim["steps"]
        assert len(sim["connector_series"]) == sim["steps"]
        schedules = sim["shared_node_schedules"]
        assert len(schedules) == 59
        distances = [item["distance_to_exit"] for item in schedules]
        assert distances == sorted(distances)
        assert all(item["downstream_edge_ids"] for item in schedules)
        assert all("upstream_region_ids" in item for item in schedules)
        assert all("downstream_region_ids" in item for item in schedules)
        assert any(item["upstream_edge_ids"] for item in schedules)
        assert any(item["transfer_action_ids"] for item in schedules)
        assert sim["summary"]["total_transfers"] == sim["buffer_transfers"]
        assert sim["summary"]["peak_region_density"] > 0
        assert sim["summary"]["compute_seconds"] == sim["compute_seconds"]
        assert sim["summary"]["compute_ms"] >= 0.0
        assert sim["state_matrix_series"] == []
        assert sim["phase_analysis"]["phase"] in {"free_flow", "critical", "blocked"}
        assert sim["phase_analysis"]["selected_model"] in {
            "topology_parallel_ca",
            "congestion_aware_parallel_ca",
            "capacity_queue_parallel_ca",
        }
        assert sim["phase_analysis"]["metrics"]["move_attempts"] >= sim["summary"]["total_moves"]
        assert any(
            connector["entered"] > 0
            for step in sim["connector_series"]
            for connector in step.values()
        )

        matrix_parallel = client.post(
            "/api/simulate-parallel",
            json={
                "session_id": session_id,
                "grid_size": 1.0,
                "spawn_mode": "random",
                "count": 5,
                "max_steps": 100,
                "seed": 3,
                "include_state_matrices": True,
            },
        )
        assert matrix_parallel.status_code == 200
        matrix_sim = matrix_parallel.json()
        assert matrix_sim["steps"] > 0
        assert len(matrix_sim["state_matrix_series"]) == matrix_sim["steps"]
        assert any(
            value == 2
            for step in matrix_sim["state_matrix_series"]
            for region_matrix in step.values()
            for row in region_matrix
            for value in row
        )

        scan = client.post(
            "/api/simulate-parallel/scan",
            json={
                "session_id": session_id,
                "grid_size": 1.0,
                "spawn_mode": "random",
                "counts": [10, 20],
                "seeds": [1, 2],
                "max_steps": 200,
            },
        )
        assert scan.status_code == 200
        scan_body = scan.json()
        assert scan_body["stats"]["cases"] == 4
        assert scan_body["stats"]["counts"] == 2
        assert scan_body["stats"]["seeds"] == 2
        assert scan_body["timing"]["compute_seconds"] >= 0.0
        assert scan_body["timing"]["avg_case_compute_seconds"] >= 0.0
        assert len(scan_body["runs"]) == 4
        assert all(run["compute_seconds"] >= 0.0 for run in scan_body["runs"])
        assert [item["count"] for item in scan_body["aggregates"]] == [10, 20]
        assert all(item["avg_compute_seconds"] >= 0.0 for item in scan_body["aggregates"])
        assert all(
            item["dominant_phase"] in {"free_flow", "critical", "blocked"}
            for item in scan_body["aggregates"]
        )
    finally:
        server._sessions.clear()


def test_complete_scene_export_embeds_pathfinder_occupants(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "ANNOTATION_DIR", tmp_path)
    client = TestClient(server.app)
    server._sessions.clear()
    try:
        with MULTIZ_DATA.open("rb") as fh:
            resp = client.post(
                "/api/load",
                files={"file": ("yijiao-multiz.txt", fh, "text/plain")},
            )
        assert resp.status_code == 200
        session_id = resp.json()["session_id"]

        scenario = client.get(
            "/api/exports/scenario",
            params={"session": session_id, "size": 1.0},
        )
        assert scenario.status_code == 200
        assert 'filename="yijiao-multiz.json"' in scenario.headers["content-disposition"]
        payload = scenario.json()
        assert payload["schema"] == "pf-evac.ntca-compiled-scenario"
        assert payload["grid_size"] == 1.0
        assert payload["source"]["occupant_count"] == 792
        assert len(payload["source_occupants"]) == 792
        assert payload["source_occupants"][0] == {
            "id": 0,
            "x": pytest.approx(67.35902455554212),
            "y": pytest.approx(9.332608692055882),
            "z": pytest.approx(0.0),
        }
        assert payload["spawn"] == {
            "mode": "pathfinder_with_block_overrides",
            "count": 792,
            "seed": None,
            "block_overrides": {},
        }
        assert payload["compiled"]["ok"] is True
        assert {
            "ok",
            "grid_size",
            "regions",
            "region_runtimes",
            "nodes",
            "edges",
            "connectors",
            "adjacency",
            "exit_node_ids",
        }.issubset(payload["compiled"])
    finally:
        server._sessions.clear()


def test_multiz_map_load_uses_geometry_display_layers(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "ANNOTATION_DIR", tmp_path)
    client = TestClient(server.app)
    server._sessions.clear()
    try:
        with MULTIZ_DATA.open("rb") as fh:
            resp = client.post(
                "/api/load",
                files={"file": ("yijiao-multiz.txt", fh, "text/plain")},
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["stats"]["floors"] == 4
        assert [floor["z"] for floor in body["raw_floors"]] == [-15.0, -3.0, 0.0, 3.84]
        assert [floor["z"] for floor in body["floors"]] == [0.0]
        assert body["stairs"] == [182]

        layers = body["display_layers"]
        assert layers
        assert layers[0]["z"] == pytest.approx(0.0)
        assert layers[0]["source"] == "raw_floor_geometry"
        assert layers[0]["z_tolerance"] >= 1.92
        assert all(layer["z"] not in {-15.0, -3.0} for layer in layers)

        bounds = body["bounds"]
        assert bounds["maxX"] > bounds["minX"]
        assert bounds["maxY"] > bounds["minY"]
    finally:
        server._sessions.clear()
