from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys
from types import SimpleNamespace
import tkinter as tk

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
for path in (PROJECT_ROOT / "algorithm_core", PROJECT_ROOT / "gui_frontend"):
    text = str(path)
    if text not in sys.path:
        sys.path.insert(0, text)


@dataclass(frozen=True)
class FakeCell:
    key: str
    c: int
    r: int
    block_id: str
    region_id: str
    cx: float
    cy: float


@dataclass(frozen=True)
class FakeBlockGrid:
    origin_c: int
    origin_r: int
    rows: int
    cols: int
    walkable_matrix: list[list[int]]
    cell_key_matrix: list[list[str | None]]


def _root() -> tk.Tk:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk is not available: {exc}")
    root.withdraw()
    return root


def _plan():
    return SimpleNamespace(
        blocks={},
        buffer_grids={},
        connect_grids={},
        directed_links=[],
        exit_node_ids=[],
        network=SimpleNamespace(nodes={}, edges={}),
        cells={
            "a1": FakeCell("a1", 0, 1, "room:a", "room:a", 0.5, 1.5),
            "a2": FakeCell("a2", 1, 1, "room:a", "room:a", 1.5, 1.5),
            "a3": FakeCell("a3", 1, 0, "room:a", "room:a", 1.5, 0.5),
        },
        block_grids={
            "room:a": FakeBlockGrid(
                origin_c=0,
                origin_r=0,
                rows=2,
                cols=2,
                walkable_matrix=[[0, 0], [1, 0]],
                cell_key_matrix=[["a1", "a2"], [None, "a3"]],
            )
        },
    )


def _plan_with_internal_obstacle():
    cells = {}
    cell_key_matrix = []
    for row_index in range(3):
        row = []
        for col_index in range(3):
            if row_index == 1 and col_index == 1:
                row.append(None)
                continue
            key = f"cell-{row_index}-{col_index}"
            row.append(key)
            cells[key] = FakeCell(
                key,
                col_index,
                row_index,
                "room:a",
                "room:a",
                col_index + 0.5,
                row_index + 0.5,
            )
        cell_key_matrix.append(row)

    return SimpleNamespace(
        blocks={},
        buffer_grids={},
        connect_grids={},
        directed_links=[],
        exit_node_ids=[],
        network=SimpleNamespace(nodes={}, edges={}),
        cells=cells,
        block_grids={
            "room:a": FakeBlockGrid(
                origin_c=0,
                origin_r=0,
                rows=3,
                cols=3,
                walkable_matrix=[
                    [0, 0, 0],
                    [0, 1, 0],
                    [0, 0, 0],
                ],
                cell_key_matrix=cell_key_matrix,
            )
        },
    )


def _plan_with_large_internal_obstacle():
    cells = {}
    cell_key_matrix = []
    walkable_matrix = []
    for row_index in range(5):
        key_row = []
        walkable_row = []
        for col_index in range(5):
            if 1 <= row_index <= 3 and 1 <= col_index <= 3:
                key_row.append(None)
                walkable_row.append(1)
                continue
            key = f"cell-{row_index}-{col_index}"
            key_row.append(key)
            walkable_row.append(0)
            cells[key] = FakeCell(
                key,
                col_index,
                row_index,
                "room:a",
                "room:a",
                col_index + 0.5,
                row_index + 0.5,
            )
        cell_key_matrix.append(key_row)
        walkable_matrix.append(walkable_row)

    return SimpleNamespace(
        blocks={},
        buffer_grids={},
        connect_grids={},
        directed_links=[],
        exit_node_ids=[],
        network=SimpleNamespace(nodes={}, edges={}),
        cells=cells,
        block_grids={
            "room:a": FakeBlockGrid(
                origin_c=0,
                origin_r=0,
                rows=5,
                cols=5,
                walkable_matrix=walkable_matrix,
                cell_key_matrix=cell_key_matrix,
            )
        },
    )


def _compiled_with_obstacle_overlays():
    return {
        "display_layers": [
            {
                "id": "floor:1",
                "name": "F1",
                "z": 0.0,
                "z_min": -0.1,
                "z_max": 0.1,
            },
            {
                "id": "floor:2",
                "name": "F2",
                "z": 3.0,
                "z_min": 2.9,
                "z_max": 3.1,
            },
        ],
        "region_runtimes": [
            {
                "region_id": "room:a",
                "cells": [
                    {"key": "a1", "c": 0, "r": 1, "z": 0.0},
                    {"key": "a2", "c": 1, "r": 1, "z": 0.0},
                    {"key": "a3", "c": 1, "r": 1, "z": 0.0},
                ],
            }
        ],
        "obstacle_overlays": [
            {
                "region_id": "room:blocked-f1",
                "cells": [
                    {"key": "2,2,blocked-f1", "c": 2, "r": 2, "z": 0.0},
                ],
            },
            {
                "region_id": "room:protected-f1",
                "cells": [
                    {"key": "1,1,protected-f1", "c": 1, "r": 1, "z": 0.0},
                ],
            },
            {
                "region_id": "room:blocked-f2",
                "cells": [
                    {"key": "3,3,blocked-f2", "c": 3, "r": 3, "z": 3.0},
                ],
            },
        ],
    }


def _draw_view(plan, compiled=None):
    from ntca_evac_desktop.simulation_ui.canvas import ProgramACanvasView

    root = _root()
    view = ProgramACanvasView(root)
    view.pack(fill="both", expand=True)
    view.canvas.configure(width=240, height=180)
    view.set_simulation(plan, SimpleNamespace(state_matrix_series=[]), compiled or {})
    root.update_idletasks()
    return root, view


def _view_without_tk():
    from ntca_evac_desktop.simulation_ui.canvas import ProgramACanvasView

    view = object.__new__(ProgramACanvasView)
    view.floor_id = "all"
    view.cell_floor = {}
    view.obstacle_overlay_cells = ()
    view._obstacle_display_layers = ()
    return view


def test_canvas_view_matrix_mask_treats_border_null_as_exterior_padding() -> None:
    view = _view_without_tk()
    block_grid = _plan().block_grids["room:a"]

    assert view._exterior_empty_positions(block_grid) == {(1, 0)}
    assert view._drawable_positions(block_grid) == {(0, 0), (0, 1), (1, 1)}


def test_canvas_view_matrix_mask_keeps_enclosed_null_as_internal_obstacle() -> None:
    view = _view_without_tk()
    block_grid = _plan_with_internal_obstacle().block_grids["room:a"]

    assert (1, 1) not in view._exterior_empty_positions(block_grid)
    assert (1, 1) in view._drawable_positions(block_grid)


def test_canvas_view_matrix_mask_keeps_whole_internal_obstacle_component_on_floor() -> None:
    view = _view_without_tk()
    view.floor_id = "floor:1"
    block_grid = _plan_with_large_internal_obstacle().block_grids["room:a"]
    view.cell_floor = {
        cell_key: "floor:1"
        for row in block_grid.cell_key_matrix
        for cell_key in row
        if cell_key is not None
    }

    assert {
        (row_index, col_index)
        for row_index in range(1, 4)
        for col_index in range(1, 4)
    } <= view._drawable_positions(block_grid)


def test_canvas_view_builds_floor_aware_obstacle_cells() -> None:
    view = _view_without_tk()
    compiled = _compiled_with_obstacle_overlays()
    view._obstacle_display_layers = view._compiled_display_layers(compiled)

    cells = view._build_obstacle_overlay_cells(compiled)

    assert {
        (cell.c, cell.r, cell.floor_id)
        for cell in cells
    } == {
        (1, 1, "floor:1"),
        (2, 2, "floor:1"),
        (3, 3, "floor:2"),
    }
    view.floor_id = "floor:1"
    assert [(cell.c, cell.r) for cell in cells if view._obstacle_cell_visible(cell)] == [
        (1, 1),
        (2, 2),
    ]
    view.floor_id = "floor:2"
    assert [(cell.c, cell.r) for cell in cells if view._obstacle_cell_visible(cell)] == [(3, 3)]


def test_canvas_view_supports_legacy_overlay_keys_on_single_floor() -> None:
    view = _view_without_tk()
    compiled = {
        "display_layers": [{"id": "floor:1", "name": "F1", "z": 0.0}],
        "region_runtimes": [],
        "obstacle_overlays": [{"cell_keys": ["4,5,99"]}],
    }
    view._obstacle_display_layers = view._compiled_display_layers(compiled)

    cells = view._build_obstacle_overlay_cells(compiled)

    assert [(cell.key, cell.c, cell.r, cell.floor_id) for cell in cells] == [
        ("4,5,99", 4, 5, "floor:1"),
    ]


def test_program_a_canvas_view_does_not_draw_exterior_matrix_padding() -> None:
    root, view = _draw_view(_plan())
    try:
        view.set_layers({**view.layers, "block_bounds": True})
        cell_items = view.canvas.find_withtag("map-cell")
        boundary_items = view.canvas.find_withtag("block-boundary")

        assert len(cell_items) == 3
        assert len(boundary_items) == 8
        assert {
            view.canvas.itemcget(item, "fill")
            for item in cell_items
        } == {"#ffffff"}
    finally:
        root.destroy()


def test_program_a_canvas_view_keeps_internal_obstacle_cells_black() -> None:
    root, view = _draw_view(_plan_with_internal_obstacle())
    try:
        cell_items = view.canvas.find_withtag("map-cell")
        fills = [view.canvas.itemcget(item, "fill") for item in cell_items]

        assert len(cell_items) == 9
        assert fills.count("#151515") == 1
        assert fills.count("#ffffff") == 8
    finally:
        root.destroy()


def test_program_a_canvas_view_draws_obstacle_overlays_and_keeps_active_cells_walkable() -> None:
    root, view = _draw_view(_plan(), _compiled_with_obstacle_overlays())
    try:
        overlay_items = view.canvas.find_withtag("obstacle-overlay")

        assert len(overlay_items) == 3
        assert {
            view.canvas.itemcget(item, "fill")
            for item in overlay_items
        } == {"#151515"}
        assert {
            (cell.c, cell.r, cell.floor_id)
            for cell in view.obstacle_overlay_cells
        } == {
            (1, 1, "floor:1"),
            (2, 2, "floor:1"),
            (3, 3, "floor:2"),
        }
        offset_x, offset_y, min_c, max_r, cell_size = view._viewport()
        x0, y0, x1, y1 = view._cell_rect(
            offset_x,
            offset_y,
            min_c,
            max_r,
            cell_size,
            1,
            1,
        )
        rectangles = [
            item
            for item in view.canvas.find_overlapping(
                (x0 + x1) / 2,
                (y0 + y1) / 2,
                (x0 + x1) / 2,
                (y0 + y1) / 2,
            )
            if view.canvas.type(item) == "rectangle"
        ]
        assert view.canvas.itemcget(rectangles[-1], "fill") == "#ffffff"
        assert view._bounds() == (0, 0, 3, 3)
    finally:
        root.destroy()


def test_program_a_canvas_view_filters_obstacle_overlays_by_floor() -> None:
    root, view = _draw_view(_plan(), _compiled_with_obstacle_overlays())
    try:
        view.set_floor("floor:1")
        root.update_idletasks()
        assert len(view.canvas.find_withtag("obstacle-overlay")) == 2
        assert len(view.canvas.find_withtag("map-cell")) == 3
        assert view._bounds() == (0, 0, 2, 2)

        view.set_floor("floor:2")
        root.update_idletasks()
        assert len(view.canvas.find_withtag("obstacle-overlay")) == 1
        assert len(view.canvas.find_withtag("map-cell")) == 0
        assert view._bounds() == (3, 3, 3, 3)
    finally:
        root.destroy()


def test_program_a_canvas_view_reuses_static_items_when_stepping_frames() -> None:
    from ntca_evac_desktop.simulation_ui.canvas import ProgramACanvasView

    root = _root()
    try:
        view = ProgramACanvasView(root)
        view.pack(fill="both", expand=True)
        view.canvas.configure(width=240, height=180)
        result = SimpleNamespace(
            state_matrix_series=[
                {"room:a": [[0, 2], [1, 0]]},
                {"room:a": [[0, 0], [1, 2]]},
            ]
        )

        view.set_simulation(_plan(), result, {})
        root.update_idletasks()
        static_ids = tuple(
            item
            for item in view.canvas.find_all()
            if item not in set(view.canvas.find_withtag("people"))
        )
        people_ids = tuple(view.canvas.find_withtag("people"))

        view.set_current_index(1)
        root.update_idletasks()

        assert tuple(
            item
            for item in view.canvas.find_all()
            if item not in set(view.canvas.find_withtag("people"))
        ) == static_ids
        assert tuple(view.canvas.find_withtag("people")) != people_ids
        assert len(view.canvas.find_withtag("people")) == 1
    finally:
        root.destroy()
