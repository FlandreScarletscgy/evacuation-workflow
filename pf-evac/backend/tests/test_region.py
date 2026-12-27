from __future__ import annotations

import pytest

from pf_core.grid import GridCell, GridResult
from pf_core.region import RegionSplitError, split_room_by_grid


def _rect_grid(cols: int, rows: int, room_id: int = 5, size: float = 1.0) -> GridResult:
    cells = [
        GridCell(
            c=c,
            r=r,
            cx=c * size + size / 2,
            cy=r * size + size / 2,
            z=0.0,
            room_id=room_id,
        )
        for r in range(rows)
        for c in range(cols)
    ]
    return GridResult(cells=cells, grid_size=size)


def test_vertical_split_snaps_to_balanced_grid_boundary():
    grid = _rect_grid(4, 4)

    div = split_room_by_grid(
        grid=grid,
        room_id=5,
        axis="vertical",
        position=2.2,
        division_id="div1",
    )

    assert div.axis == "vertical"
    assert div.position == pytest.approx(2.0)
    assert div.line_start.x == pytest.approx(2.0)
    assert div.line_start.y == pytest.approx(0.0)
    assert div.line_end.y == pytest.approx(4.0)
    assert [sr.cell_count for sr in div.sub_regions] == [8, 8]
    assert div.balance_delta == 0
    assert div.snapped_to_balance is True


def test_horizontal_split_has_cell_keys_for_rendering():
    grid = _rect_grid(4, 4)

    div = split_room_by_grid(
        grid=grid,
        room_id=5,
        axis="horizontal",
        position=2.0,
        division_id="div1",
    )

    assert div.axis == "horizontal"
    assert div.line_start.x == pytest.approx(0.0)
    assert div.line_end.x == pytest.approx(4.0)
    assert div.sub_regions[0].cell_count == 8
    assert "0,0,5" in div.sub_regions[0].cell_keys
    assert "0,3,5" in div.sub_regions[1].cell_keys


def test_unbalanced_reference_can_pick_non_center_boundary():
    grid = _rect_grid(5, 4)

    div = split_room_by_grid(
        grid=grid,
        room_id=5,
        axis="vertical",
        position=1.0,
        division_id="div1",
    )

    assert div.position == pytest.approx(1.0)
    assert [sr.cell_count for sr in div.sub_regions] == [4, 16]


def test_single_column_room_cannot_be_split_vertically():
    grid = _rect_grid(1, 4)

    with pytest.raises(RegionSplitError):
        split_room_by_grid(
            grid=grid,
            room_id=5,
            axis="vertical",
            position=0.5,
            division_id="div1",
        )


def test_missing_room_is_rejected():
    grid = _rect_grid(4, 4, room_id=5)

    with pytest.raises(RegionSplitError, match="房间 9"):
        split_room_by_grid(
            grid=grid,
            room_id=9,
            axis="horizontal",
            position=2.0,
            division_id="div1",
        )
