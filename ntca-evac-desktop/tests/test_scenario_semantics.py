from __future__ import annotations

from hashlib import sha256
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from ntca_evac_desktop.algorithm.scenario import DEFAULT_PARAMETERS, create_annotation, load_pathfinder_source
from ntca_evac_desktop.algorithm.scenario.semantics import compile_model_metadata
from ntca_evac_desktop.algorithm.scenario.topology import _display_layers


def _stair_map(tmp_path: Path) -> Path:
    path = tmp_path / "stair.txt"
    path.write_text(
        """[version]
8
[nodes]
10: "Stair" 10, -1
[verts]
0: 0 0 0
1: 1 0 0
2: 0 3 1.8
3: 1 3 1.8
[stairs]
0: 10 0.18 0.30
[navmesh]
0: 10 stair 0 1 2
1: 10 stair 1 3 2
""",
        encoding="utf-8",
    )
    return path


def _metadata(map_path: Path, regions: list[dict]) -> dict:
    source = load_pathfinder_source(map_path)
    return compile_model_metadata(
        source,
        create_annotation(map_path),
        DEFAULT_PARAMETERS,
        sha256(b"parameters").hexdigest(),
        {"regions": regions, "nodes": []},
    )


def test_stair_facts_are_derived_into_the_existing_block(tmp_path: Path) -> None:
    metadata = _metadata(
        _stair_map(tmp_path),
        [{"id": "room:10", "room_id": 10}],
    )

    assert metadata["paper_mode_ok"] is True
    assert metadata["diagnostics"] == []
    stair = metadata["stairs"][0]
    assert stair["block_id"] == "room:10"
    assert stair["tread_count"] == 10
    assert stair["lane_count"] == 2
    assert stair["lower_point"] == {"x": 0.5, "y": 0.0, "z": 0.0}
    assert stair["upper_point"] == {"x": 0.5, "y": 3.0, "z": 1.8}
    assert math.isclose(
        stair["up_interval_s"],
        0.30 / (0.8 * math.cos(math.atan2(0.18, 0.30))),
    )


def test_display_layers_keep_physical_floors_and_fold_stair_z_values() -> None:
    model = SimpleNamespace(
        floors=[
            SimpleNamespace(id=0, name="Floor 0.0 m", z=0.0),
            SimpleNamespace(id=1, name="Floor 3.84 m", z=3.84),
        ],
        verts={
            0: SimpleNamespace(z=0.0),
            1: SimpleNamespace(z=0.0),
            2: SimpleNamespace(z=0.0),
            3: SimpleNamespace(z=0.96),
            4: SimpleNamespace(z=1.92),
            5: SimpleNamespace(z=2.88),
            6: SimpleNamespace(z=3.84),
            7: SimpleNamespace(z=3.84),
            8: SimpleNamespace(z=3.84),
        },
        navmesh=[
            SimpleNamespace(v1=0, v2=1, v3=2),
            SimpleNamespace(v1=1, v2=3, v3=4),
            SimpleNamespace(v1=4, v2=5, v3=6),
            SimpleNamespace(v1=6, v2=7, v3=8),
        ],
    )

    layers = _display_layers(model)

    assert [(item["id"], item["name"]) for item in layers] == [
        ("layer:z0", "Floor 0.0 m"),
        ("layer:z3p84", "Floor 3.84 m"),
    ]
    assert layers[0]["z_max"] == 1.92
    assert layers[1]["z_min"] == 1.92


@pytest.mark.skipif(not Path("references/example.txt").is_file(), reason="full TXT fixture is external")
def test_full_yijiao_txt_derives_all_40_stair_blocks() -> None:
    source = load_pathfinder_source("references/example.txt")
    regions = [
        {"id": f"room:{room_id}", "room_id": room_id}
        for room_id in sorted(source.model.stairs)
    ]
    metadata = compile_model_metadata(
        source,
        create_annotation("references/example.txt"),
        DEFAULT_PARAMETERS,
        sha256(b"parameters").hexdigest(),
        {"regions": regions, "nodes": []},
    )

    assert metadata["paper_mode_ok"] is True
    assert len(metadata["stairs"]) == 40
    assert {item["block_id"] for item in metadata["stairs"]} == {
        f"room:{room_id}" for room_id in source.model.stairs
    }
