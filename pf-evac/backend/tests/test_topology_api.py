from __future__ import annotations

from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api import server
from pf_evac.network_construction.binding import (
    _node_grid_cell,
    _node_region_cells,
    _validate_other_node_binding,
)
from pf_evac.network_construction.compiler import _compile_regions
from pf_evac.network_construction.pathing import (
    _build_manual_topology_edge,
    _calculate_topology_path,
)
from pf_evac.network_construction.projection import _cell_at_world
from pf_core import (
    Division,
    GridCell,
    GridResult,
    Point,
    SubRegion,
    build_grid,
    parse_file,
    split_room_by_grid,
)


DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"


@pytest.fixture(autouse=True)
def isolated_annotations(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "ANNOTATION_DIR", tmp_path)
    server._sessions.clear()
    yield
    server._sessions.clear()


def _load_reference(client: TestClient) -> str:
    resp = client.post("/api/load-reference")
    assert resp.status_code == 200
    return resp.json()["session_id"]


def _first_grid_cell(client: TestClient, session_id: str) -> dict:
    resp = client.get("/api/grid", params={"session": session_id, "size": 1.0})
    assert resp.status_code == 200
    cells = resp.json()["cells"]
    assert cells
    return cells[0]


def _room_bounds(client: TestClient, session_id: str, room_id: int) -> dict:
    resp = client.get("/api/grid", params={"session": session_id, "size": 1.0})
    assert resp.status_code == 200
    room_cells = [
        cell for cell in resp.json()["cells"]
        if cell["room_id"] == room_id
    ]
    assert room_cells
    return {
        "min_c": min(cell["c"] for cell in room_cells),
        "max_c": max(cell["c"] for cell in room_cells),
    }


def _manual_l_shape_cells(client: TestClient, session_id: str) -> tuple[dict, dict, dict]:
    resp = client.get("/api/grid", params={"session": session_id, "size": 1.0})
    assert resp.status_code == 200
    by_room: dict[int, dict[tuple[int, int], dict]] = {}
    for cell in resp.json()["cells"]:
        by_room.setdefault(cell["room_id"], {})[(cell["c"], cell["r"])] = cell

    for room_cells in by_room.values():
        ordered = sorted(room_cells.values(), key=lambda item: (item["r"], item["c"]))
        for start in ordered:
            for end in reversed(ordered):
                if start["c"] == end["c"] or start["r"] == end["r"]:
                    continue
                corner = room_cells.get((end["c"], start["r"]))
                if corner is None:
                    continue
                h_range = range(
                    min(start["c"], corner["c"]),
                    max(start["c"], corner["c"]) + 1,
                )
                v_range = range(
                    min(corner["r"], end["r"]),
                    max(corner["r"], end["r"]) + 1,
                )
                has_horizontal = all((c, start["r"]) in room_cells for c in h_range)
                has_vertical = all((end["c"], r) in room_cells for r in v_range)
                if has_horizontal and has_vertical:
                    return start, end, corner
    raise AssertionError("no L-shape grid cells found")


def _create_other_node(
    client: TestClient,
    session_id: str,
    cell: dict,
    dx: float = 0.0,
    dy: float = 0.0,
    grid_size: float = 1.0,
) -> dict:
    resp = client.post(
        "/api/topology/nodes",
        json={
            "session_id": session_id,
            "grid_size": grid_size,
            "type": "other",
            "x": cell["cx"] + dx,
            "y": cell["cy"] + dy,
            "binding": {"kind": "room", "room_id": cell["room_id"]},
        },
    )
    assert resp.status_code == 200
    return resp.json()


def _cell_key_parts(key: str) -> tuple[int, int, int]:
    c, r, room_id = key.split(",")
    return int(c), int(r), int(room_id)


def _assert_axis_aligned_points(points: list[dict]) -> None:
    for a, b in zip(points, points[1:]):
        assert a["x"] == pytest.approx(b["x"]) or a["y"] == pytest.approx(b["y"])


def test_reference_load_seeds_default_topology_nodes():
    client = TestClient(server.app)
    session_id = _load_reference(client)

    resp = client.get("/api/topology/nodes", params={"session": session_id})

    assert resp.status_code == 200
    nodes = resp.json()["nodes"]
    counts = Counter(node["type"] for node in nodes)
    assert counts == {"transition": 59, "exit": 10, "other": 61}
    assert all(node["auto"] for node in nodes if node["type"] != "other")


def test_manual_other_node_persists_and_can_be_deleted():
    client = TestClient(server.app)
    session_id = _load_reference(client)
    cell = _first_grid_cell(client, session_id)

    create = client.post(
        "/api/topology/nodes",
        json={
            "session_id": session_id,
            "grid_size": 1.0,
            "x": cell["cx"],
            "y": cell["cy"],
            "binding": {"kind": "room", "room_id": cell["room_id"]},
        },
    )
    assert create.status_code == 200
    node = create.json()
    assert node["type"] == "other"
    assert node["auto"] is False
    assert node["binding"]["grid_size"] == 1.0

    reload_session_id = _load_reference(client)
    reloaded = client.get("/api/topology/nodes", params={"session": reload_session_id})
    assert reloaded.status_code == 200
    assert any(item["id"] == node["id"] for item in reloaded.json()["nodes"])

    delete = client.delete(
        f"/api/topology/nodes/{node['id']}",
        params={"session": reload_session_id},
    )
    assert delete.status_code == 200

    after = client.get("/api/topology/nodes", params={"session": reload_session_id})
    assert after.status_code == 200
    assert not any(item["id"] == node["id"] for item in after.json()["nodes"])


def test_other_node_on_sub_region_boundary_uses_binding_candidate_cell():
    sess = server._Session(SimpleNamespace(nodes={}), "boundary-map")
    sess.grid_cache[1.0] = GridResult(
        cells=[
            GridCell(c=0, r=0, cx=0.5, cy=0.5, z=0.0, room_id=5),
            GridCell(c=1, r=0, cx=1.5, cy=0.5, z=0.0, room_id=5),
        ],
        grid_size=1.0,
    )
    sess.divisions["div-boundary"] = Division(
        id="div-boundary",
        room_id=5,
        grid_size=1.0,
        axis="vertical",
        position=1.0,
        line_start=Point(x=1.0, y=0.0),
        line_end=Point(x=1.0, y=1.0),
        sub_regions=[
            SubRegion(id="A", label="A", cell_keys=["0,0,5"], color=(0.1, 0.6, 0.4)),
            SubRegion(id="B", label="B", cell_keys=["1,0,5"], color=(0.9, 0.4, 0.2)),
        ],
        parent_region_id="room:5",
        parent_cell_keys=["0,0,5", "1,0,5"],
    )
    binding = {
        "kind": "sub_region",
        "room_id": 5,
        "division_id": "div-boundary",
        "sub_region_id": "B",
        "region_id": "sub:div-boundary:B",
    }

    _validate_other_node_binding(sess, 1.0, 1.0, 0.5, binding)
    _regions, cell_region = _compile_regions(sess, 1.0, [])
    node = {
        "id": "other-boundary",
        "type": "other",
        "label": "Other",
        "x": 1.0,
        "y": 0.5,
        "binding": binding,
    }

    assert [
        cell.key
        for cell in _node_region_cells(sess, sess.grid_cache[1.0], node, cell_region)
    ] == ["1,0,5"]


def test_topology_edge_uses_grid_path_and_persists():
    client = TestClient(server.app)
    session_id = _load_reference(client)
    nodes = client.get("/api/topology/nodes", params={"session": session_id}).json()["nodes"]
    start = next(node for node in nodes if node["type"] == "transition")
    end = next(node for node in nodes if node["type"] == "exit")

    preview = client.post(
        "/api/topology/edges/preview",
        json={
            "session_id": session_id,
            "grid_size": 1.0,
            "from_node_id": start["id"],
            "to_node_id": end["id"],
        },
    )
    assert preview.status_code == 200
    preview_edge = preview.json()
    assert preview_edge["id"] == "preview"
    assert len(preview_edge["points"]) >= 2
    assert preview_edge["cell_keys"]

    create = client.post(
        "/api/topology/edges",
        json={
            "session_id": session_id,
            "grid_size": 1.0,
            "from_node_id": start["id"],
            "to_node_id": end["id"],
        },
    )
    assert create.status_code == 200
    edge = create.json()
    assert edge["id"].startswith("edge-")
    assert edge["from_node_id"] == start["id"]
    assert edge["to_node_id"] == end["id"]
    assert edge["distance"] > 0

    reload_session_id = _load_reference(client)
    reloaded = client.get("/api/topology/edges", params={"session": reload_session_id})
    assert reloaded.status_code == 200
    assert any(item["id"] == edge["id"] for item in reloaded.json()["edges"])

    delete = client.delete(
        f"/api/topology/edges/{edge['id']}",
        params={"session": reload_session_id},
    )
    assert delete.status_code == 200

    after = client.get("/api/topology/edges", params={"session": reload_session_id})
    assert after.status_code == 200
    assert not any(item["id"] == edge["id"] for item in after.json()["edges"])


def test_auto_topology_edge_uses_four_neighbor_orthogonal_path():
    client = TestClient(server.app)
    session_id = _load_reference(client)
    start_cell, end_cell, _ = _manual_l_shape_cells(client, session_id)
    start = _create_other_node(client, session_id, start_cell)
    end = _create_other_node(client, session_id, end_cell)

    preview = client.post(
        "/api/topology/edges/preview",
        json={
            "session_id": session_id,
            "grid_size": 1.0,
            "from_node_id": start["id"],
            "to_node_id": end["id"],
        },
    )

    assert preview.status_code == 200
    edge = preview.json()
    assert edge["routing"] == "auto"
    assert len(edge["points"]) <= 3
    _assert_axis_aligned_points(edge["points"])
    for previous, current in zip(edge["cell_keys"], edge["cell_keys"][1:]):
        prev_c, prev_r, prev_room = _cell_key_parts(previous)
        cur_c, cur_r, cur_room = _cell_key_parts(current)
        assert cur_room == prev_room
        assert abs(cur_c - prev_c) + abs(cur_r - prev_r) == 1


def test_direct_topology_edge_compiles_as_adjacency():
    client = TestClient(server.app)
    session_id = _load_reference(client)
    nodes = client.get("/api/topology/nodes", params={"session": session_id}).json()["nodes"]
    start = next(node for node in nodes if node["type"] == "transition")
    end = next(node for node in nodes if node["type"] == "exit")

    preview = client.post(
        "/api/topology/edges/preview",
        json={
            "session_id": session_id,
            "grid_size": 1.0,
            "from_node_id": start["id"],
            "to_node_id": end["id"],
            "routing": "direct",
        },
    )
    assert preview.status_code == 200
    preview_edge = preview.json()
    assert preview_edge["routing"] == "direct"
    assert preview_edge["cell_keys"] == []
    assert len(preview_edge["points"]) == 2

    create = client.post(
        "/api/topology/edges",
        json={
            "session_id": session_id,
            "grid_size": 1.0,
            "from_node_id": start["id"],
            "to_node_id": end["id"],
            "routing": "direct",
        },
    )
    assert create.status_code == 200
    edge = create.json()
    assert edge["routing"] == "direct"
    assert edge["cell_keys"] == []

    sess = server._sessions[session_id]
    server._remove_invalid_topology_edges(sess)
    assert edge["id"] in sess.topology_edges

    compiled = client.post(
        "/api/topology/compile",
        json={"session_id": session_id, "grid_size": 1.0},
    )
    assert compiled.status_code == 200
    graph = compiled.json()
    compiled_edge = next(item for item in graph["edges"] if item["id"] == edge["id"])
    assert compiled_edge["cell_keys_count"] == 0
    assert end["id"] in graph["adjacency"][start["id"]]
    assert start["id"] in graph["adjacency"][end["id"]]


def test_manual_topology_edge_requires_orthogonal_segments_and_compiles():
    client = TestClient(server.app)
    session_id = _load_reference(client)
    start_cell, end_cell, _ = _manual_l_shape_cells(client, session_id)
    start = _create_other_node(client, session_id, start_cell, dx=0.1, dy=-0.1)
    end = _create_other_node(client, session_id, end_cell, dx=-0.1, dy=0.1)

    diagonal = client.post(
        "/api/topology/edges/manual-preview",
        json={
            "session_id": session_id,
            "grid_size": 1.0,
            "from_node_id": start["id"],
            "to_node_id": end["id"],
            "waypoints": [],
        },
    )
    assert diagonal.status_code == 400
    assert "水平或垂直" in diagonal.json()["detail"]

    create = client.post(
        "/api/topology/edges/manual",
        json={
            "session_id": session_id,
            "grid_size": 1.0,
            "from_node_id": start["id"],
            "to_node_id": end["id"],
            "waypoints": [{"x": end["x"], "y": start["y"]}],
        },
    )
    assert create.status_code == 200
    edge = create.json()
    assert edge["routing"] == "manual"
    assert edge["manual_waypoints"] == [{"x": end["x"], "y": start["y"]}]
    assert edge["points"][0] == {"x": start["x"], "y": start["y"]}
    assert edge["points"][-1] == {"x": end["x"], "y": end["y"]}
    assert edge["cell_keys"]
    assert all(
        a["x"] == b["x"] or a["y"] == b["y"]
        for a, b in zip(edge["points"], edge["points"][1:])
    )

    compile_resp = client.post(
        "/api/topology/compile",
        json={"session_id": session_id, "grid_size": 1.0},
    )
    assert compile_resp.status_code == 200
    graph = compile_resp.json()
    assert any(item["id"] == edge["id"] for item in graph["edges"])


def test_manual_topology_edge_can_end_at_exit_outside_exact_grid_cell():
    client = TestClient(server.app)
    session_id = _load_reference(client)
    sess = server._sessions[session_id]
    grid = server._grid_for_session(sess, 0.5)
    exit_node = next(
        node for node in sess.topology_nodes.values()
        if node.get("type") == "exit" and _cell_at_world(grid, float(node["x"]), float(node["y"])) is None
    )
    exit_cell = _node_grid_cell(grid, exit_node)
    assert exit_cell is not None

    same_row = [
        cell for cell in grid.cells
        if cell.room_id == exit_cell.room_id and cell.r == exit_cell.r and cell.key != exit_cell.key
    ]
    start_cell = min(
        same_row or [exit_cell],
        key=lambda cell: (cell.cx - exit_cell.cx) ** 2 + (cell.cy - exit_cell.cy) ** 2,
    )
    start = _create_other_node(
        client,
        session_id,
        {
            "cx": start_cell.cx,
            "cy": start_cell.cy,
            "room_id": start_cell.room_id,
        },
        grid_size=0.5,
    )

    create = client.post(
        "/api/topology/edges/manual",
        json={
            "session_id": session_id,
            "grid_size": 0.5,
            "from_node_id": start["id"],
            "to_node_id": exit_node["id"],
            "waypoints": [{"x": float(exit_node["x"]), "y": start["y"]}],
        },
    )
    assert create.status_code == 200
    edge = create.json()
    assert edge["routing"] == "manual"
    assert exit_cell.key in edge["cell_keys"]


def test_manual_topology_edge_uses_bound_floor_cells_when_floors_overlap():
    sess = server._Session(SimpleNamespace(nodes={}), "overlap-map")
    cells = []
    for c in range(4):
        cells.append(GridCell(c=c, r=0, cx=c + 0.5, cy=0.5, z=3.84, room_id=291))
        cells.append(GridCell(c=c, r=0, cx=c + 0.5, cy=0.5, z=0.0, room_id=88))
    sess.grid_cache[1.0] = GridResult(cells=cells, grid_size=1.0)
    sess.topology_nodes = {
        "other-start": {
            "id": "other-start",
            "type": "other",
            "label": "其他节点",
            "x": 0.5,
            "y": 0.5,
            "binding": {
                "kind": "room",
                "room_id": 88,
                "cell_keys": ["0,0,88", "1,0,88", "2,0,88", "3,0,88"],
            },
        },
        "exit-end": {
            "id": "exit-end",
            "type": "exit",
            "label": "出口",
            "x": 3.5,
            "y": 0.5,
            "binding": {"kind": "door", "room_id": 88},
        },
    }

    edge = _build_manual_topology_edge(
        sess,
        1.0,
        "other-start",
        "exit-end",
        [],
    )

    assert edge["cell_keys"] == ["0,0,88", "1,0,88", "2,0,88", "3,0,88"]


def test_auto_edge_between_doors_stays_in_their_shared_room_when_floors_overlap():
    model = SimpleNamespace(doors=[], door_centers={}, nodes={})
    sess = server._Session(model, "overlapping-stair-map")
    cells = []
    for c in range(4):
        # Put overlapping non-shared rooms first to reproduce the ambiguous
        # nearest-cell ordering seen in multi-floor Pathfinder maps.
        cells.append(GridCell(c=c, r=0, cx=c + 0.5, cy=0.5, z=3.0, room_id=20))
        cells.append(GridCell(c=c, r=0, cx=c + 0.5, cy=0.5, z=0.0, room_id=30))
        cells.append(GridCell(c=c, r=0, cx=c + 0.5, cy=0.5, z=1.5, room_id=10))
    sess.grid_cache[1.0] = GridResult(cells=cells, grid_size=1.0)
    sess.topology_nodes = {
        "door-a": {
            "id": "door-a",
            "type": "transition",
            "x": 0.5,
            "y": 0.5,
            "binding": {"kind": "door", "from_room": 20, "to_room": 10},
        },
        "door-b": {
            "id": "door-b",
            "type": "transition",
            "x": 3.5,
            "y": 0.5,
            "binding": {"kind": "door", "from_room": 30, "to_room": 10},
        },
    }

    edge = _calculate_topology_path(sess, 1.0, "door-a", "door-b")

    assert edge["cell_keys"] == ["0,0,10", "1,0,10", "2,0,10", "3,0,10"]


@pytest.mark.parametrize("grid_size", [0.5, 1.0])
def test_reference_topology_reprojects_when_grid_size_changes(grid_size: float):
    client = TestClient(server.app)
    session_id = _load_reference(client)

    annotations = client.get(
        "/api/annotations",
        params={"session": session_id, "size": grid_size},
    )
    assert annotations.status_code == 200
    assert annotations.json()["topology_edges"]
    assert all(
        edge["grid_size"] == pytest.approx(grid_size)
        for edge in annotations.json()["topology_edges"]
    )

    compiled = client.post(
        "/api/topology/compile",
        json={"session_id": session_id, "grid_size": grid_size},
    )
    assert compiled.status_code == 200
    graph = compiled.json()
    assert graph["ok"] is True
    assert graph["stats"]["edges"] > 0
    assert graph["stats"]["connector_links"] > 0
    assert graph["stats"]["exits"] > 0
    assert all(edge["grid_size"] == pytest.approx(grid_size) for edge in graph["edges"])


def test_compile_uses_split_sub_regions_as_region_granularity():
    model = parse_file(str(DATA_DIR / "一教一层0616.txt"))
    sess = server._Session(model, "一教一层0616.txt")
    server._seed_topology_nodes(sess)
    grid = build_grid(model, 1.0)
    room_id = 0
    room_cells = [cell for cell in grid.cells if cell.room_id == room_id]
    bounds = {
        "min_c": min(cell.c for cell in room_cells),
        "max_c": max(cell.c for cell in room_cells),
    }
    position = (bounds["min_c"] + bounds["max_c"] + 1) / 2

    division = split_room_by_grid(
        grid=grid,
        room_id=room_id,
        axis="vertical",
        position=position,
        division_id="test-division",
    )
    sess.divisions[division.id] = division

    graph = server._compile_topology(sess, 1.0).model_dump()
    room_regions = [
        region for region in graph["regions"]
        if region["room_id"] == room_id
    ]
    assert [region["source"] for region in room_regions] == ["sub_region", "sub_region"]
    assert sum(region["cell_count"] for region in room_regions) > 0
    assert graph["region_granularity"] == "split_region_or_room"
    runtime_regions = [
        runtime for runtime in graph["region_runtimes"]
        if runtime["room_id"] == room_id
    ]
    assert len(runtime_regions) == 2
    assert all(runtime["cols"] > 0 and runtime["rows"] > 0 for runtime in runtime_regions)
    assert all(runtime["cells"] for runtime in runtime_regions)
    for runtime in runtime_regions:
        assert len(runtime["walkable_matrix"]) == runtime["rows"]
        assert all(len(row) == runtime["cols"] for row in runtime["walkable_matrix"])
        assert len(runtime["cell_key_matrix"]) == runtime["rows"]
        assert all(len(row) == runtime["cols"] for row in runtime["cell_key_matrix"])
        assert sum(
            1
            for row in runtime["walkable_matrix"]
            for value in row
            if value == 0
        ) == runtime["cell_count"]
        assert sum(
            1
            for row in runtime["cell_key_matrix"]
            for value in row
            if value is not None
        ) == runtime["cell_count"]


def _axis_and_position_for_keys(keys: list[str]) -> tuple[str, float]:
    coords = []
    for key in keys:
        c, r, _room_id = key.split(",")
        coords.append((int(c), int(r)))
    min_c = min(c for c, _r in coords)
    max_c = max(c for c, _r in coords)
    min_r = min(r for _c, r in coords)
    max_r = max(r for _c, r in coords)
    if max_c > min_c:
        return "vertical", (min_c + max_c + 1) / 2
    return "horizontal", (min_r + max_r + 1) / 2


def test_region_can_be_split_again_and_auto_transition_is_added():
    client = TestClient(server.app)
    session_id = _load_reference(client)
    grid = client.get("/api/grid", params={"session": session_id, "size": 1.0}).json()["cells"]
    room_counts = Counter(cell["room_id"] for cell in grid)
    room_id = max(room_counts, key=room_counts.get)
    room_keys = [
        f"{cell['c']},{cell['r']},{cell['room_id']}"
        for cell in grid
        if cell["room_id"] == room_id
    ]
    axis, position = _axis_and_position_for_keys(room_keys)

    first = client.post(
        "/api/regions/divide",
        json={
            "session_id": session_id,
            "grid_size": 1.0,
            "room_id": room_id,
            "axis": axis,
            "position": position,
            "parent_region_id": f"room:{room_id}",
        },
    )
    assert first.status_code == 200
    first_div = first.json()["division"]
    assert first_div["parent_region_id"] == f"room:{room_id}"

    child = max(first_div["sub_regions"], key=lambda item: item["cell_count"])
    child_axis, child_position = _axis_and_position_for_keys(child["cell_keys"])
    parent_region_id = f"sub:{first_div['id']}:{child['id']}"
    second = client.post(
        "/api/regions/divide",
        json={
            "session_id": session_id,
            "grid_size": 1.0,
            "room_id": room_id,
            "axis": child_axis,
            "position": child_position,
            "parent_region_id": parent_region_id,
            "target_cell_keys": child["cell_keys"],
        },
    )
    assert second.status_code == 200
    second_div = second.json()["division"]
    assert second_div["parent_region_id"] == parent_region_id

    nodes = client.get("/api/topology/nodes", params={"session": session_id}).json()["nodes"]
    split_transitions = [
        node for node in nodes
        if node["type"] == "transition" and node["id"].startswith("transition-split-")
    ]
    assert len(split_transitions) == 2
    assert all(node["binding"]["kind"] == "region_boundary" for node in split_transitions)

    compiled = client.post(
        "/api/topology/compile",
        json={"session_id": session_id, "grid_size": 1.0},
    )
    assert compiled.status_code == 200
    graph = compiled.json()
    room_regions = [region for region in graph["regions"] if region["room_id"] == room_id]
    assert len(room_regions) == 3
    compiled_split_nodes = [
        node for node in graph["nodes"]
        if node["id"].startswith("transition-split-")
    ]
    assert len(compiled_split_nodes) == 2
    assert all(node["type"] == "shared" for node in compiled_split_nodes)
    assert all(len(node["region_ids"]) == 2 for node in compiled_split_nodes)


def test_manual_transition_node_requires_region_boundary_binding():
    client = TestClient(server.app)
    session_id = _load_reference(client)
    grid = client.get("/api/grid", params={"session": session_id, "size": 1.0}).json()["cells"]
    room_id = max(Counter(cell["room_id"] for cell in grid), key=Counter(cell["room_id"] for cell in grid).get)
    room_keys = [
        f"{cell['c']},{cell['r']},{cell['room_id']}"
        for cell in grid
        if cell["room_id"] == room_id
    ]
    axis, position = _axis_and_position_for_keys(room_keys)
    created = client.post(
        "/api/regions/divide",
        json={
            "session_id": session_id,
            "grid_size": 1.0,
            "room_id": room_id,
            "axis": axis,
            "position": position,
            "parent_region_id": f"room:{room_id}",
        },
    )
    assert created.status_code == 200
    auto_node = next(
        node for node in client.get("/api/topology/nodes", params={"session": session_id}).json()["nodes"]
        if node["id"].startswith("transition-split-")
    )

    manual = client.post(
        "/api/topology/nodes",
        json={
            "session_id": session_id,
            "type": "transition",
            "grid_size": 1.0,
            "x": auto_node["x"],
            "y": auto_node["y"],
            "binding": auto_node["binding"],
        },
    )
    assert manual.status_code == 200
    node = manual.json()
    assert node["type"] == "transition"
    assert node["auto"] is False
    assert node["binding"]["kind"] == "region_boundary"

    compiled = client.post(
        "/api/topology/compile",
        json={"session_id": session_id, "grid_size": 1.0},
    )
    assert compiled.status_code == 200
    graph = compiled.json()
    connectors = [
        connector for connector in graph["connectors"]
        if connector["node_id"] == node["id"]
    ]
    assert len(connectors) == 2
    for connector in connectors:
        expected = node["binding"]["cell_keys_by_region"][connector["region_id"]]
        assert set(connector["cell_keys"]) == set(expected)

    bad = client.post(
        "/api/topology/nodes",
        json={
            "session_id": session_id,
            "type": "transition",
            "grid_size": 1.0,
            "x": auto_node["x"],
            "y": auto_node["y"],
            "binding": {"kind": "room", "room_id": room_id},
        },
    )
    assert bad.status_code == 400


def test_invalid_topology_edge_cell_keys_are_removed():
    model = parse_file(str(DATA_DIR / "一教一层0616.txt"))
    sess = server._Session(model, "一教一层0616.txt")
    server._seed_topology_nodes(sess)
    server._load_annotations(sess)
    edge_id = next(iter(sess.topology_edges))

    sess.topology_edges[edge_id]["cell_keys"] = ["999,999,999"]
    server._remove_invalid_topology_edges(sess)

    assert edge_id not in sess.topology_edges


def test_parallel_simulation_rejects_topology_without_edges():
    client = TestClient(server.app)
    session_id = _load_reference(client)
    sess = server._sessions[session_id]
    sess.topology_edges.clear()
    server._clear_parallel_plan_cache(sess)

    resp = client.post(
        "/api/simulate-parallel",
        json={
            "session_id": session_id,
            "grid_size": 1.0,
            "spawn_mode": "random",
            "count": 10,
            "max_steps": 50,
            "seed": 1,
        },
    )

    assert resp.status_code == 400
    assert "没有可用拓扑连线" in resp.json()["detail"]


@pytest.mark.parametrize("path", ["/api/simulate--parallel", "/simulate--parael"])
def test_parallel_simulation_legacy_typo_paths_reach_api(path: str):
    client = TestClient(server.app)
    session_id = _load_reference(client)
    sess = server._sessions[session_id]
    sess.topology_edges.clear()
    server._clear_parallel_plan_cache(sess)

    resp = client.post(
        path,
        json={
            "session_id": session_id,
            "grid_size": 1.0,
            "spawn_mode": "random",
            "count": 10,
            "max_steps": 50,
            "seed": 1,
        },
    )

    assert resp.status_code == 400
    assert "没有可用拓扑连线" in resp.json()["detail"]
    assert resp.json()["detail"] != "Method Not Allowed"


@pytest.mark.parametrize("path", ["/", "/js/api.js", "/css/style.css"])
def test_static_frontend_responses_are_not_cached(path: str):
    client = TestClient(server.app)

    resp = client.get(path)

    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-cache, no-store, must-revalidate"
