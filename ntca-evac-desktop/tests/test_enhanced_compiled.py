from __future__ import annotations

import json
from pathlib import Path

from ntca_evac_desktop.enhanced_compiled import (
    embed_source_occupants,
    load_pathfinder_source_occupants,
    write_enhanced_compiled,
)


def test_load_pathfinder_source_occupants_reads_occupants_section(tmp_path: Path) -> None:
    path = tmp_path / "map.txt"
    path.write_text(
        "\n".join(
            [
                "[verts]",
                "0: 1 2 3",
                "[occupants]",
                '7: {"loc": "1.5 2.5 0.0", "name": "a"}',
                '8: {"loc": "3.0 4.0 1.2"}',
                "[doors]",
                '9: {"loc": "100 100 0"}',
            ]
        ),
        encoding="utf-8",
    )

    assert load_pathfinder_source_occupants(path) == [
        {"id": 7, "x": 1.5, "y": 2.5, "z": 0.0},
        {"id": 8, "x": 3.0, "y": 4.0, "z": 1.2},
    ]


def test_embed_source_occupants_preserves_compiled_object() -> None:
    compiled = {
        "ok": True,
        "grid_size": 0.5,
        "regions": [],
        "region_runtimes": [],
        "nodes": [],
        "edges": [],
        "connectors": [],
        "adjacency": {},
        "exit_node_ids": [],
    }
    payload = {
        "name": "case",
        "spawn": {"count": 1, "seed": 7},
        "compiled": compiled,
    }
    compiled_before = json.loads(json.dumps(compiled, sort_keys=True))

    enhanced = embed_source_occupants(
        payload,
        [{"id": 3, "x": 10.0, "y": 20.0, "z": 0.0}],
    )

    assert payload["compiled"] == compiled_before
    assert enhanced["compiled"] == compiled_before
    assert enhanced["source_occupants"] == [{"id": 3, "x": 10.0, "y": 20.0, "z": 0.0}]
    assert enhanced["spawn"] == {
        "mode": "pathfinder_with_block_overrides",
        "count": 1,
        "seed": 7,
        "block_overrides": {},
    }


def test_write_enhanced_compiled_writes_new_file_without_overwriting_source(tmp_path: Path) -> None:
    source = tmp_path / "case.compiled.json"
    output = tmp_path / "case.embedded-occupants.compiled.json"
    occupants_txt = tmp_path / "case.txt"
    source.write_text(
        json.dumps(
            {
                "name": "case",
                "spawn": {"count": 2, "seed": 9},
                "compiled": {"ok": True, "grid_size": 0.5},
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    original_source_text = source.read_text(encoding="utf-8")
    occupants_txt.write_text(
        "\n".join(
            [
                "[occupants]",
                '0: {"loc": "0 0 0"}',
                '1: {"loc": "1 1 0"}',
            ]
        ),
        encoding="utf-8",
    )

    write_enhanced_compiled(source, occupants_txt, output)

    assert source.read_text(encoding="utf-8") == original_source_text
    written = json.loads(output.read_text(encoding="utf-8"))
    assert written["source_occupants"] == [
        {"id": 0, "x": 0.0, "y": 0.0, "z": 0.0},
        {"id": 1, "x": 1.0, "y": 1.0, "z": 0.0},
    ]
    assert written["spawn"]["count"] == 2
    assert written["spawn"]["block_overrides"] == {}
