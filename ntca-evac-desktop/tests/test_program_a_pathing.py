from __future__ import annotations

import pytest

from ntca_evac_desktop.simulation_ui.pathing import extend_orthogonal_route, same_block_shortest_path


def _compiled_with_line() -> dict:
    cells = [
        {"key": f"{c},0,1", "c": c, "r": 0, "local_c": c, "local_r": 0}
        for c in range(4)
    ]
    return {
        "region_runtimes": [
            {
                "region_id": "room:1",
                "cells": cells,
                "cell_keys": [cell["key"] for cell in cells],
            }
        ]
    }


def _compiled_with_square() -> dict:
    cells = [
        {"key": f"{c},{r},1", "c": c, "r": r, "local_c": c, "local_r": r}
        for r in range(2)
        for c in range(2)
    ]
    return {
        "region_runtimes": [
            {
                "region_id": "room:1",
                "cells": cells,
                "cell_keys": [cell["key"] for cell in cells],
            }
        ]
    }


def test_same_block_shortest_path_uses_compiled_region_cells() -> None:
    assert same_block_shortest_path(_compiled_with_line(), "1,0,1", "3,0,1", "room:1") == [
        "1,0,1",
        "2,0,1",
        "3,0,1",
    ]


def test_same_block_shortest_path_does_not_use_diagonal_steps() -> None:
    path = same_block_shortest_path(_compiled_with_square(), "0,0,1", "1,1,1", "room:1")

    assert path in (["0,0,1", "0,1,1", "1,1,1"], ["0,0,1", "1,0,1", "1,1,1"])
    for first, second in zip(path, path[1:]):
        c1, r1, *_ = first.split(",")
        c2, r2, *_ = second.split(",")
        assert abs(int(c2) - int(c1)) + abs(int(r2) - int(r1)) == 1


def test_extend_orthogonal_route_adds_l_shaped_segment() -> None:
    assert extend_orthogonal_route(
        _compiled_with_square(),
        ["0,0,1"],
        "1,1,1",
        "room:1",
    ) == ["0,0,1", "1,0,1", "1,1,1"]


def test_extend_orthogonal_route_backtracks_to_existing_cell() -> None:
    assert extend_orthogonal_route(
        _compiled_with_square(),
        ["0,0,1", "1,0,1", "1,1,1"],
        "1,0,1",
        "room:1",
    ) == ["0,0,1", "1,0,1"]


def test_same_block_shortest_path_rejects_missing_path() -> None:
    compiled = {
        "region_runtimes": [
            {
                "region_id": "room:1",
                "cells": [
                    {"key": "1,0,1", "c": 1, "r": 0},
                    {"key": "3,0,1", "c": 3, "r": 0},
                ],
            }
        ]
    }

    with pytest.raises(ValueError, match="No same-block path"):
        same_block_shortest_path(compiled, "1,0,1", "3,0,1", "room:1")


def test_same_block_shortest_path_rejects_cross_region_cell() -> None:
    with pytest.raises(ValueError, match="same block"):
        same_block_shortest_path(_compiled_with_line(), "1,0,1", "3,0,2", "room:1")
