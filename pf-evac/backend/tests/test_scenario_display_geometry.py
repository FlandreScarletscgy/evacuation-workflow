from __future__ import annotations

from api import server
from pf_core import parse_pathfinder


def test_pathfinder_stair_parameters_are_preserved_for_scenario_display_geometry() -> None:
    model = parse_pathfinder(
        """
[floors]
0: "F1" 0.0
1: "F2" 3.0
[verts]
0: 0 0 0
1: 1 0 0
2: 0 1 1.5
[doors]
0: 19 1.0 70 18 - - -
[edges]
0: door 19 0 1
[stairs]
0: 18 0.1778 0.2794
[navmesh]
0: 18 stair 0 1 2
""".strip()
    )
    sess = server._Session(model, "stairs.txt")

    payload = server._scenario_display_geometry_payload(sess)

    assert model.stairs == {18}
    assert model.stair_specs[18].riser == 0.1778
    assert model.stair_specs[18].tread == 0.2794
    assert payload is not None
    assert payload["schema"] == "pf-evac.pathfinder-display-geometry"
    assert payload["floor_elevations"] == [0.0, 3.0]
    assert payload["stairs"] == [{
        "id": 0,
        "node_id": 18,
        "riser": 0.1778,
        "tread": 0.2794,
    }]
    assert payload["triangles"] == [{
        "id": 0,
        "node_id": 18,
        "type": "stair",
        "vertex_ids": [0, 1, 2],
    }]
    assert payload["doors"] == [{
        "id": 0,
        "node_id": 19,
        "width": 1.0,
        "from_room": 70,
        "to_room": 18,
        "center": {"x": 0.5, "y": 0.0, "z": 0.0},
        "endpoints": [
            {"x": 0.0, "y": 0.0, "z": 0.0},
            {"x": 1.0, "y": 0.0, "z": 0.0},
        ],
    }]
