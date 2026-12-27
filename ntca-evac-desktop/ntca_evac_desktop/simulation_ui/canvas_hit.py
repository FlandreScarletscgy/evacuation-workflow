from __future__ import annotations

import math
from typing import Any, Iterable


Viewport = tuple[float, float, int, int, float]


def cell_keys_from_canvas_view(canvas_view: Any, x: float, y: float) -> list[str]:
    plan = getattr(canvas_view, "plan", None)
    viewport_func = getattr(canvas_view, "_viewport", None)
    if plan is None or viewport_func is None:
        return []
    viewport = viewport_func()
    if viewport is None:
        return []
    visible = _visible_cell_keys(canvas_view, plan)
    return cell_keys_at_canvas_point(
        plan,
        x,
        y,
        viewport,
        visible_cell_keys=visible,
    )


def cell_keys_at_canvas_point(
    plan: Any,
    x: float,
    y: float,
    viewport: Viewport,
    *,
    visible_cell_keys: Iterable[str] | None = None,
) -> list[str]:
    offset_x, offset_y, min_c, max_r, cell_size = viewport
    if cell_size <= 0:
        return []

    local_x = float(x) - offset_x
    local_y = float(y) - offset_y
    if local_x < 0 or local_y < 0:
        return []

    col_offset = math.floor(local_x / cell_size)
    row_offset = math.floor(local_y / cell_size)
    if local_x >= (col_offset + 1) * cell_size or local_y >= (row_offset + 1) * cell_size:
        return []

    c = int(min_c + col_offset)
    r = int(max_r - row_offset)
    visible = {str(item) for item in visible_cell_keys} if visible_cell_keys is not None else None

    keys: list[str] = []
    for key, cell in (getattr(plan, "cells", {}) or {}).items():
        if int(getattr(cell, "c")) != c or int(getattr(cell, "r")) != r:
            continue
        text = str(key)
        if visible is not None and text not in visible:
            continue
        keys.append(text)
    return keys


def _visible_cell_keys(canvas_view: Any, plan: Any) -> set[str] | None:
    visible_func = getattr(canvas_view, "_cell_visible", None)
    if visible_func is None:
        return None
    return {
        str(key)
        for key in (getattr(plan, "cells", {}) or {})
        if visible_func(key)
    }
