from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from api import server
from ntca_evac_desktop.algorithm.scenario import compile_scenario_file, load_scenario_file


MULTIZ = Path(__file__).resolve().parents[2] / "data" / "cases" / "yijiao-multiz.txt"


@pytest.fixture(autouse=True)
def isolated_annotations(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(server, "ANNOTATION_DIR", tmp_path)
    server._sessions.clear()
    yield
    server._sessions.clear()


def _load_reference(client: TestClient) -> tuple[str, dict]:
    response = client.post("/api/load-reference")
    assert response.status_code == 200
    return response.json()["session_id"], response.json()


def test_legacy_annotation_is_exposed_as_formal_v2_without_losing_topology() -> None:
    client = TestClient(server.app)
    session_id, loaded = _load_reference(client)

    response = client.get("/api/annotations/formal", params={"session": session_id})

    assert response.status_code == 200
    body = response.json()
    annotation = body["annotation"]
    assert body["filename"] == "一教一层0616.ntca.json"
    assert body["source_sha256"] == loaded["source_sha256"]
    assert annotation["schema"] == "ntca.annotation"
    assert annotation["version"] == "2.0.0"
    assert annotation["migrated_from"]["version"] == "1.1.0"
    assert annotation["spatial"]["regions"] == []
    assert annotation["spatial"]["topology"]["nodes"]
    assert annotation["spatial"]["topology"]["edges"]


def test_formal_import_round_trips_unknown_fields() -> None:
    client = TestClient(server.app)
    session_id, _loaded = _load_reference(client)
    original = client.get(
        "/api/annotations/formal", params={"session": session_id}
    ).json()["annotation"]
    original["desktop_private"] = {"plan_editor_state": {"keep": True}}
    original["extensions"] = {"desktop_owned": {"keep": True}}
    imported = client.post(
        "/api/annotations/formal/import",
        data={"session": session_id},
        files={"file": ("一教一层0616.ntca.json", json.dumps(original), "application/json")},
    )
    assert imported.status_code == 200

    saved = client.post("/api/annotations/save", json={"session_id": session_id})
    assert saved.status_code == 200
    reloaded = client.get("/api/annotations/formal", params={"session": session_id})
    assert reloaded.status_code == 200
    assert reloaded.json()["annotation"]["extensions"] == original["extensions"]
    assert reloaded.json()["annotation"]["desktop_private"] == original["desktop_private"]


def test_formal_import_rejects_source_hash_mismatch() -> None:
    client = TestClient(server.app)
    session_id, _loaded = _load_reference(client)
    annotation = client.get(
        "/api/annotations/formal", params={"session": session_id}
    ).json()["annotation"]
    mismatched = deepcopy(annotation)
    mismatched["source"]["sha256"] = "0" * 64

    response = client.post(
        "/api/annotations/formal/import",
        data={"session": session_id},
        files={"file": ("一教一层0616.ntca.json", json.dumps(mismatched), "application/json")},
    )

    assert response.status_code == 400
    assert "source hash" in response.json()["detail"]


def test_formal_annotation_export_uses_three_file_name() -> None:
    client = TestClient(server.app)
    session_id, _loaded = _load_reference(client)

    response = client.get("/api/exports/annotation", params={"session": session_id})

    assert response.status_code == 200
    assert quote("一教一层0616.ntca.json") in response.headers["content-disposition"]
    assert response.json()["schema"] == "ntca.annotation"
    assert (server.ANNOTATION_DIR / "一教一层0616.ntca.json").is_file()


def test_single_txt_export_loads_and_compiles_in_desktop(tmp_path: Path) -> None:
    client = TestClient(server.app)
    session_id, loaded_response = _load_reference(client)

    response = client.get(
        "/api/exports/scenario-txt",
        params={"session": session_id, "size": 0.5},
    )

    assert response.status_code == 200, response.text
    assert quote("一教一层0616.txt") in response.headers["content-disposition"]
    target = tmp_path / "一教一层0616.txt"
    target.write_bytes(response.content)
    scenario_file = load_scenario_file(target)
    compiled = compile_scenario_file(target)
    assert scenario_file.map_name == target.name
    assert scenario_file.manifest["map"]["sha256"] == loaded_response["source_sha256"]
    assert scenario_file.parameters["grid"]["flat_cell_size_m"] == 0.5
    assert scenario_file.annotation["schema"] == "ntca.annotation"
    assert compiled.compiled["ok"] is True
    assert compiled.compiled["ntca_model"]["paper_mode_ok"] is True


def test_legacy_annotation_export_remains_available() -> None:
    client = TestClient(server.app)
    session_id, _loaded = _load_reference(client)

    response = client.get(
        "/api/exports/legacy-annotation",
        params={"session": session_id},
    )

    assert response.status_code == 200
    assert quote("一教一层0616.annotations.json") in response.headers["content-disposition"]
    assert response.json()["version"] == "1.1.0"
    assert response.json()["topology"]["nodes"]


def test_formal_compile_calls_shared_offline_compiler() -> None:
    client = TestClient(server.app)
    session_id, _loaded = _load_reference(client)

    response = client.post("/api/formal/compile", json={"session_id": session_id})

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["schema"] == "ntca.runtime-scenario"
    assert payload["version"] == "3.0.0"
    assert payload["compiled"]["ok"] is True
    assert payload["compiled"]["ntca_model"]["paper_mode_ok"] is True
    assert payload["source"]["scenario_ir_sha256"]


def test_txt_stair_needs_no_manual_mechanism_binding() -> None:
    client = TestClient(server.app)
    with MULTIZ.open("rb") as stream:
        loaded = client.post(
            "/api/load",
            files={"file": (MULTIZ.name, stream, "text/plain")},
        )
    assert loaded.status_code == 200
    assert loaded.json()["stair_specs"] == [{
        "id": 0,
        "node_id": 182,
        "riser": 0.19,
        "tread": 0.22,
    }]

    compiled = client.post(
        "/api/formal/compile",
        json={"session_id": loaded.json()["session_id"]},
    )

    assert compiled.status_code == 200, compiled.text
    model = compiled.json()["compiled"]["ntca_model"]
    assert model["paper_mode_ok"] is True
    assert model["diagnostics"] == []
    assert model["stairs"][0]["source_node_id"] == 182
    assert model["stairs"][0]["block_id"] == "room:182"
