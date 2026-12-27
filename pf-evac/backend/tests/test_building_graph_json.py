import asyncio
import json

from fastapi.testclient import TestClient

from api import server
from pf_evac.map_sources.building_graph_json import (
    building_graph_to_map_model,
    looks_like_building_graph_json,
    parse_building_graph_json,
)


def _sample_payload() -> str:
    return """
{
  "building": {
    "buildingID": "sample",
    "buildingName": "sample building",
    "buildingPosition": "",
    "floorList": [
      {
        "floorID": "floor01",
        "floorName": "F1",
        "floorHeight": 3,
        "floorOutline": [[0, 0], [4, 0], [4, 4], [0, 4]],
        "blockList": [
          {
            "blockID": "F1B1",
            "blockName": "F1 west room",
            "blockOutline": [[0, 0], [2, 0], [2, 4], [0, 4]],
            "blockRGB": 9498256,
            "blockOpacity": 0.6,
            "linkEdgeList": []
          },
          {
            "blockID": "F1B2",
            "blockName": "F1 east room",
            "blockOutline": [[2, 0], [4, 0], [4, 4], [2, 4]],
            "blockRGB": 9498256,
            "blockOpacity": 0.6,
            "linkEdgeList": []
          }
        ],
        "nodeList": [
          {
            "nodeID": "F1V1",
            "nodeName": "F1V1",
            "nodePosition": [1, 1],
            "nodeType": {"type1": "出口节点"},
            "nodeVisible": true
          },
          {
            "nodeID": "F1V2",
            "nodeName": "F1V2",
            "nodePosition": [3, 1],
            "nodeType": {"type1": "通道节点"},
            "nodeVisible": true
          }
        ],
        "edgeList": [
          {
            "edgeID": "edgef01001",
            "startNodeID": "F1V2",
            "endNodeID": "F1V1",
            "edgeType": "普通边",
            "edgeLength": 2
          }
        ],
        "deviceList": {},
        "pathList": [],
        "gridList": [],
        "areaList": []
      },
      {
        "floorID": "floor02",
        "floorName": "F2",
        "floorHeight": 6,
        "floorOutline": [[0, 0], [4, 0], [4, 4], [0, 4]],
        "blockList": [
          {
            "blockID": "F2B1",
            "blockName": "F2 room",
            "blockOutline": [[0, 0], [4, 0], [4, 4], [0, 4]],
            "blockRGB": 9109504,
            "blockOpacity": 0.6,
            "linkEdgeList": []
          }
        ],
        "nodeList": [
          {
            "nodeID": "F2V1",
            "nodeName": "F2V1",
            "nodePosition": [3, 1],
            "nodeType": {"type1": "通道节点"},
            "nodeVisible": true
          }
        ],
        "edgeList": [],
        "deviceList": {},
        "pathList": [],
        "gridList": [],
        "areaList": []
      }
    ],
    "passageList": [
      {
        "passageID": "passage001",
        "startNodeID": "F2V1",
        "endNodeID": "F1V2",
        "passageType": "stair",
        "passageLength": 3
      }
    ]
  }
}
"""


def _asymmetric_door_payload() -> str:
    return """
{
  "building": {
    "buildingID": "asymmetric",
    "buildingName": "asymmetric door building",
    "buildingPosition": "",
    "floorList": [
      {
        "floorID": "floor01",
        "floorName": "F1",
        "floorHeight": 3,
        "floorOutline": [[-4, -1], [0, -1], [0, 1], [-4, 1]],
        "blockList": [
          {
            "blockID": "F1B1",
            "blockName": "south room",
            "blockOutline": [[-4, -1], [0, -1], [0, 0], [-4, 0]],
            "blockRGB": 9498256,
            "blockOpacity": 0.6,
            "linkEdgeList": []
          },
          {
            "blockID": "F1B2",
            "blockName": "north room",
            "blockOutline": [[-3, 0], [-1, 0], [-1, 1], [-3, 1]],
            "blockRGB": 9109504,
            "blockOpacity": 0.6,
            "linkEdgeList": []
          }
        ],
        "nodeList": [
          {
            "nodeID": "F1V1",
            "nodeName": "Exit",
            "nodePosition": [-2.7808437843661804, -0.5],
            "nodeType": {"type1": "出口节点"},
            "nodeVisible": true
          },
          {
            "nodeID": "F1V2",
            "nodeName": "Transition",
            "nodePosition": [-2.7808437843661804, 0.5],
            "nodeType": {"type1": "通道节点"},
            "nodeVisible": true
          }
        ],
        "edgeList": [
          {
            "edgeID": "edge001",
            "startNodeID": "F1V1",
            "endNodeID": "F1V2",
            "edgeType": "普通边",
            "edgeLength": 1
          }
        ],
        "deviceList": {},
        "pathList": [],
        "gridList": [],
        "areaList": []
      }
    ],
    "passageList": []
  }
}
"""


def _near_duplicate_transition_payload() -> str:
    return """
{
  "building": {
    "buildingID": "near-duplicate",
    "buildingName": "near duplicate transition building",
    "buildingPosition": "",
    "floorList": [
      {
        "floorID": "floor01",
        "floorName": "F1",
        "floorHeight": 3,
        "floorOutline": [[-2, 0], [2, 0], [2, 3], [-2, 3]],
        "blockList": [
          {
            "blockID": "F1B1",
            "blockName": "west room",
            "blockOutline": [[-2, 0], [0, 0], [0, 3], [-2, 3]],
            "blockRGB": 9498256,
            "blockOpacity": 0.6,
            "linkEdgeList": []
          },
          {
            "blockID": "F1B2",
            "blockName": "east room",
            "blockOutline": [[0, 0], [2, 0], [2, 3], [0, 3]],
            "blockRGB": 9109504,
            "blockOpacity": 0.6,
            "linkEdgeList": []
          }
        ],
        "nodeList": [
          {
            "nodeID": "A1",
            "nodeName": "A1",
            "nodePosition": [-1, 0.5],
            "nodeType": {"type1": "通道节点"},
            "nodeVisible": true
          },
          {
            "nodeID": "B1",
            "nodeName": "B1",
            "nodePosition": [1, 0.5],
            "nodeType": {"type1": "通道节点"},
            "nodeVisible": true
          },
          {
            "nodeID": "A2",
            "nodeName": "A2",
            "nodePosition": [-1, 1.1],
            "nodeType": {"type1": "通道节点"},
            "nodeVisible": true
          },
          {
            "nodeID": "B2",
            "nodeName": "B2",
            "nodePosition": [1, 1.1],
            "nodeType": {"type1": "通道节点"},
            "nodeVisible": true
          }
        ],
        "edgeList": [
          {
            "edgeID": "edge001",
            "startNodeID": "A1",
            "endNodeID": "B1",
            "edgeType": "普通边",
            "edgeLength": 2
          },
          {
            "edgeID": "edge002",
            "startNodeID": "A2",
            "endNodeID": "B2",
            "edgeType": "普通边",
            "edgeLength": 2
          }
        ],
        "deviceList": {},
        "pathList": [],
        "gridList": [],
        "areaList": []
      }
    ],
    "passageList": []
  }
}
"""


def _three_floor_payload() -> str:
    payload = json.loads(_sample_payload())
    f3 = json.loads(json.dumps(payload["building"]["floorList"][1]))
    f3["floorID"] = "floor03"
    f3["floorName"] = "F3"
    f3["floorHeight"] = 9
    for block in f3["blockList"]:
        block["blockID"] = block["blockID"].replace("F2", "F3")
        block["blockName"] = block["blockName"].replace("F2", "F3")
    for node in f3["nodeList"]:
        node["nodeID"] = node["nodeID"].replace("F2", "F3")
        node["nodeName"] = node["nodeName"].replace("F2", "F3")
    payload["building"]["floorList"].append(f3)
    return json.dumps(payload)


def test_parse_building_graph_json_loads_all_floors_by_default():
    text = _sample_payload()
    assert looks_like_building_graph_json(text)

    source = parse_building_graph_json(text)

    assert [floor.name for floor in source.floors] == ["F1", "F2"]
    assert [floor.z for floor in source.floors] == [0.0, 3.0]
    assert len(source.passages) == 1


def test_parse_building_graph_json_can_filter_floors():
    source = parse_building_graph_json(_sample_payload(), floor_names=("F1",))

    assert [floor.name for floor in source.floors] == ["F1"]
    assert source.passages == []


def test_building_graph_json_display_adapter_builds_pathfinder_shaped_model():
    source = parse_building_graph_json(_sample_payload())

    model = building_graph_to_map_model(source)

    assert model.params["_source_kind"] == "building_graph_json"
    assert len(model.floors) == 2
    assert len(model.navmesh) == 6
    assert model.params["_virtual_transition_door_count"] == "1"
    assert model.params["_virtual_exit_door_count"] == "1"
    assert len(model.doors) == 2
    assert {door.width for door in model.doors} == {1.0}
    assert len(model.interior_doors()) == 1
    assert len(model.exit_doors()) == 1
    assert len(model.door_centers) == 2
    source_nodes = json.loads(model.params["_source_nodes_json"])
    assert [(node["id"], node["type"], node["z"]) for node in source_nodes] == [
        ("F1V1", "exit", 0.0),
        ("F1V2", "transition", 0.0),
        ("F2V1", "transition", 3.0),
    ]
    assert not any(edge.type.startswith("building_") and edge.type.endswith("_node") for edge in model.edges)
    assert model.stairs
    assert model.stats()["navmesh"] == 6


def test_building_graph_json_load_response_includes_source_nodes(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "ANNOTATION_DIR", tmp_path)
    client = TestClient(server.app)
    server._sessions.clear()
    try:
        resp = client.post(
            "/api/load",
            files={"file": ("sample.json", _sample_payload(), "application/json")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert [floor["name"] for floor in body["floors"]] == ["F1", "F2"]
        assert len(body["doors"]) == 2
        assert {door["is_exit"] for door in body["doors"]} == {False, True}
        assert [(node["id"], node["type"], node["z"]) for node in body["source_nodes"]] == [
            ("F1V1", "exit", 0.0),
            ("F1V2", "transition", 0.0),
            ("F2V1", "transition", 3.0),
        ]
        assert not any(
            edge["type"].startswith("building_") and edge["type"].endswith("_node")
            for edge in body["edges"]
        )
    finally:
        server._sessions.clear()


def test_building_graph_json_load_endpoint_keeps_only_active_floors(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "ANNOTATION_DIR", tmp_path)
    client = TestClient(server.app)
    server._sessions.clear()
    try:
        resp = client.post(
            "/api/load",
            files={"file": ("three-floor.json", _three_floor_payload(), "application/json")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert [floor["name"] for floor in body["raw_floors"]] == ["F1", "F2"]
        assert [layer["name"] for layer in body["display_layers"]] == ["F1", "F2"]
        assert {node["floor_name"] for node in body["source_nodes"]} == {"F1", "F2"}

        sess = server._sessions[body["session_id"]]
        assert sess.model.params["_source_floor_count"] == "3"
    finally:
        server._sessions.clear()


def test_building_graph_json_auto_edges_export_scenario(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "ANNOTATION_DIR", tmp_path)
    client = TestClient(server.app)
    server._sessions.clear()
    try:
        resp = client.post(
            "/api/load",
            files={"file": ("sample.json", _sample_payload(), "application/json")},
        )
        assert resp.status_code == 200
        session_id = resp.json()["session_id"]

        scenario = client.get(
            "/api/exports/scenario",
            params={"session": session_id, "size": 0.5},
        )

        assert scenario.status_code == 200
        payload = scenario.json()
        assert payload["compiled"]["ok"] is True
        assert payload["compiled"]["stats"]["edges"] > 0
        assert payload["compiled"]["stats"]["connector_links"] > 0
    finally:
        server._sessions.clear()


def test_building_graph_json_ignores_saved_auto_source_edges(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "ANNOTATION_DIR", tmp_path)
    annotation = {
        "version": "1.1.0",
        "map_name": "sample.json",
        "regions": [],
        "topology": {
            "nodes": [],
            "edges": [
                {
                    "id": "bg-edge-edgef01001-1",
                    "routing": "auto",
                    "from_node_id": "source-node-floor01-F1V2",
                    "to_node_id": "transition-door-1",
                    "grid_size": 0.5,
                    "points": [{"x": 3, "y": 1}, {"x": 2, "y": 1}],
                    "cell_keys": ["stale"],
                    "distance": 1.0,
                }
            ],
        },
    }
    (tmp_path / "sample.annotations.json").write_text(
        json.dumps(annotation),
        encoding="utf-8",
    )
    server._sessions.clear()
    try:
        source = parse_building_graph_json(_sample_payload())
        model = building_graph_to_map_model(source)

        response = server._build_load_response(model, "sample.json", _sample_payload())
        sess = server._sessions[response.session_id]

        edge = sess.topology_edges["bg-edge-edgef01001-1"]
        assert edge["auto"] is True
        assert edge["cell_keys"] != ["stale"]
        assert len(sess.topology_edges) == 3
    finally:
        server._sessions.clear()


def test_building_graph_json_auto_virtual_doors_use_two_aligned_slots(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "ANNOTATION_DIR", tmp_path)
    client = TestClient(server.app)
    server._sessions.clear()
    try:
        resp = client.post(
            "/api/load",
            files={"file": ("asymmetric.json", _asymmetric_door_payload(), "application/json")},
        )
        assert resp.status_code == 200
        session_id = resp.json()["session_id"]

        compiled = client.post(
            "/api/topology/compile",
            json={"session_id": session_id, "grid_size": 0.5},
        )
        assert compiled.status_code == 200
        graph = compiled.json()
        assert [
            issue for issue in graph["issues"]
            if issue["code"] == "CONNECTOR_SLOT_COUNT_MISMATCH"
        ] == []

        transition_node = next(node for node in graph["nodes"] if node["source_type"] == "transition")
        connectors = [
            connector for connector in graph["connectors"]
            if connector["node_id"] == transition_node["id"]
        ]
        assert len(connectors) == 2
        assert {connector["cell_count"] for connector in connectors} == {2}

        first, second = sorted(connectors, key=lambda item: item["region_id"])
        first_cr = [tuple(int(part) for part in key.split(",")[:2]) for key in first["cell_keys"]]
        second_cr = [tuple(int(part) for part in key.split(",")[:2]) for key in second["cell_keys"]]
        assert [c for c, _r in first_cr] == [c for c, _r in second_cr]
        assert all(abs(first_r - second_r) == 1 for (_c, first_r), (_c2, second_r) in zip(first_cr, second_cr))
    finally:
        server._sessions.clear()


def test_building_graph_json_merges_near_duplicate_transition_doors():
    source = parse_building_graph_json(_near_duplicate_transition_payload())

    model = building_graph_to_map_model(source)

    assert model.params["_virtual_door_candidate_count"] == "2"
    assert model.params["_virtual_transition_door_count"] == "1"
    assert len(model.interior_doors()) == 1

    topology_edges = json.loads(model.params["_building_graph_topology_edges_json"])
    assert len(topology_edges) == 2
    assert {
        tuple(edge["node_ids"]) for edge in topology_edges
    } == {
        ("source-node-floor01-A1", "transition-door-1", "source-node-floor01-B1"),
        ("source-node-floor01-A2", "transition-door-1", "source-node-floor01-B2"),
    }


def test_delete_topology_node_allows_auto_nodes(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "ANNOTATION_DIR", tmp_path)
    server._sessions.clear()
    try:
        source = parse_building_graph_json(_sample_payload())
        model = building_graph_to_map_model(source)
        sess = server._Session(model, "sample.json", _sample_payload())
        server._seed_topology_nodes(sess)
        server._seed_building_graph_source_nodes(sess)
        server._seed_building_graph_topology_edges(sess)
        session_id = "test-session"
        server._sessions[session_id] = sess
        transition_node = next(
            node for node in sess.topology_nodes.values()
            if node["type"] == "transition"
        )

        deleted = asyncio.run(
            server.delete_topology_node(transition_node["id"], session=session_id)
        )

        assert deleted == {"success": True, "node_id": transition_node["id"]}
        assert transition_node["id"] not in sess.topology_nodes
        assert all(
            transition_node["id"] not in {edge["from_node_id"], edge["to_node_id"]}
            for edge in sess.topology_edges.values()
        )
    finally:
        server._sessions.clear()


def test_building_graph_json_manual_edge_persists_and_exports_scenario(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "ANNOTATION_DIR", tmp_path)
    client = TestClient(server.app)
    server._sessions.clear()
    try:
        resp = client.post(
            "/api/load",
            files={"file": ("sample.json", _sample_payload(), "application/json")},
        )
        assert resp.status_code == 200
        session_id = resp.json()["session_id"]
        nodes = client.get("/api/topology/nodes", params={"session": session_id}).json()["nodes"]
        exit_node = next(node for node in nodes if node["type"] == "exit")
        transition_node = next(node for node in nodes if node["type"] == "transition")

        edge = client.post(
            "/api/topology/edges",
            json={
                "session_id": session_id,
                "grid_size": 0.5,
                "from_node_id": exit_node["id"],
                "to_node_id": transition_node["id"],
                "routing": "auto",
            },
        )
        assert edge.status_code == 200
        created_edge = edge.json()
        assert created_edge["cell_keys"]

        reloaded = client.post(
            "/api/load",
            files={"file": ("sample.json", _sample_payload(), "application/json")},
        )
        assert reloaded.status_code == 200
        reload_session_id = reloaded.json()["session_id"]
        persisted_edges = client.get(
            "/api/topology/edges",
            params={"session": reload_session_id, "size": 0.5},
        )
        assert persisted_edges.status_code == 200
        persisted = persisted_edges.json()["edges"]
        assert any(item["id"] == created_edge["id"] for item in persisted)
        assert len(persisted) >= 3

        scenario = client.get(
            "/api/exports/scenario",
            params={"session": reload_session_id, "size": 0.5},
        )
        assert scenario.status_code == 200
        payload = scenario.json()
        assert payload["schema"] == "pf-evac.ntca-compiled-scenario"
        assert payload["grid_size"] == 0.5
        assert payload["source"]["source_kind"] == "building_graph_json"
        assert payload["source"]["occupant_count"] == 0
        assert payload["source"]["virtual_transition_count"] == 1
        assert payload["source"]["virtual_exit_count"] == 1
        assert payload["source_occupants"] == []
        assert payload["spawn"] == {
            "mode": "random",
            "count": server.BUILDING_GRAPH_DEFAULT_SPAWN_COUNT,
            "seed": None,
            "block_overrides": {},
        }
        assert payload["compiled"]["ok"] is True
        assert payload["compiled"]["stats"]["edges"] >= 3
        assert payload["compiled"]["stats"]["connector_links"] >= 3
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
