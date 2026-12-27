from __future__ import annotations

from dataclasses import dataclass

from ntca_evac_desktop.simulation_ui.canvas_hit import (
    cell_keys_at_canvas_point,
    cell_keys_from_canvas_view,
)


@dataclass(frozen=True)
class FakeCell:
    c: int
    r: int


class FakePlan:
    cells = {
        "0,2,1": FakeCell(0, 2),
        "1,1,1": FakeCell(1, 1),
        "1,1,2": FakeCell(1, 1),
        "2,0,1": FakeCell(2, 0),
    }


def test_cell_keys_at_canvas_point_returns_keys_for_grid_position() -> None:
    viewport = (10.0, 20.0, 0, 2, 10.0)

    assert cell_keys_at_canvas_point(FakePlan(), 25.0, 35.0, viewport) == [
        "1,1,1",
        "1,1,2",
    ]


def test_cell_keys_at_canvas_point_rejects_points_outside_cells() -> None:
    viewport = (10.0, 20.0, 0, 2, 10.0)

    assert cell_keys_at_canvas_point(FakePlan(), 9.9, 35.0, viewport) == []
    assert cell_keys_at_canvas_point(FakePlan(), 25.0, 50.1, viewport) == []


def test_cell_keys_at_canvas_point_respects_visible_filter() -> None:
    viewport = (10.0, 20.0, 0, 2, 10.0)

    assert cell_keys_at_canvas_point(
        FakePlan(),
        25.0,
        35.0,
        viewport,
        visible_cell_keys={"1,1,2"},
    ) == ["1,1,2"]


def test_cell_keys_from_canvas_view_reuses_existing_viewport_and_visibility() -> None:
    class FakeCanvasView:
        plan = FakePlan()

        def _viewport(self):
            return (10.0, 20.0, 0, 2, 10.0)

        def _cell_visible(self, cell_key):
            return cell_key == "1,1,2"

    assert cell_keys_from_canvas_view(FakeCanvasView(), 25.0, 35.0) == ["1,1,2"]


def test_cell_keys_from_canvas_view_returns_empty_without_plan_or_viewport() -> None:
    class FakeCanvasView:
        plan = None

        def _viewport(self):
            return None

    assert cell_keys_from_canvas_view(FakeCanvasView(), 25.0, 35.0) == []
