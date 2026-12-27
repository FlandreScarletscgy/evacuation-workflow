from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import tkinter as tk

from ntca_gui.canvas_view import CanvasView

from .block_labels import format_block_label


@dataclass(frozen=True)
class _ObstacleOverlayCell:
    key: str
    c: int
    r: int
    z: float | None
    floor_id: str | None


class ProgramACanvasView(CanvasView):
    """CanvasView adapter with lightweight editor selection feedback."""

    SELECTED_OUTLINE = "#ffbf00"
    PENDING_OUTLINE = "#2f80ed"
    INVALID_OUTLINE = "#c62828"

    def __init__(self, master: tk.Misc) -> None:
        self.editor_selected_cell_key: str | None = None
        self.editor_selected_kind: str | None = None
        self.editor_selected_id: str | None = None
        self.editor_pending_node_id: str | None = None
        self.editor_pending_route_cell_keys: list[str] = []
        self.editor_pending_route_valid = True
        self.obstacle_overlay_cells: tuple[_ObstacleOverlayCell, ...] = ()
        self._obstacle_display_layers: tuple[dict, ...] = ()
        self._static_signature = None
        super().__init__(master)

    def set_layers(self, layers: dict[str, bool]) -> None:
        self.layers.update(layers)
        self._static_signature = None
        self.redraw()

    def set_floor(self, floor_id: str) -> None:
        self.floor_id = floor_id or "all"
        self._static_signature = None
        self.redraw()

    def set_simulation(self, plan, result, compiled: dict | None = None) -> None:
        self.plan = plan
        self.result = result
        self.current_index = 0
        self.cell_floor = self._build_cell_floor_index(compiled)
        self._obstacle_display_layers = self._compiled_display_layers(compiled)
        self.obstacle_overlay_cells = self._build_obstacle_overlay_cells(compiled)
        self._static_signature = None
        self.redraw()

    def set_current_index(self, index: int) -> None:
        self.current_index = index
        if self._can_redraw_dynamic_layers():
            self._draw_dynamic_layers()
            return
        self.redraw()

    def set_editor_selection(
        self,
        *,
        cell_key: str | None,
        object_kind: str | None,
        object_id: str | None,
        pending_node_id: str | None,
        pending_route_cell_keys: list[str] | tuple[str, ...] | None = None,
        pending_route_valid: bool = True,
    ) -> None:
        self.editor_selected_cell_key = str(cell_key) if cell_key else None
        self.editor_selected_kind = str(object_kind) if object_kind else None
        self.editor_selected_id = str(object_id) if object_id else None
        self.editor_pending_node_id = str(pending_node_id) if pending_node_id else None
        self.editor_pending_route_cell_keys = [
            str(key) for key in (pending_route_cell_keys or []) if key is not None
        ]
        self.editor_pending_route_valid = bool(pending_route_valid)
        if self._can_redraw_dynamic_layers():
            self._draw_editor_feedback()
            return
        self.redraw()

    def redraw(self) -> None:
        self.canvas.delete("all")
        if self.plan is None:
            self._static_signature = None
            self.canvas.create_text(240, 160, text="加载场景后开始仿真", fill="#777777")
            return

        viewport = self._viewport()
        if viewport is None:
            self._static_signature = None
            self.canvas.create_text(240, 160, text="当前楼层没有可显示格子", fill="#777777")
            return

        self._draw_static_map(viewport)
        self._static_signature = self._current_static_signature()
        self._draw_dynamic_layers()

    def _can_redraw_dynamic_layers(self) -> bool:
        return self.plan is not None and self._static_signature == self._current_static_signature()

    def _current_static_signature(self):
        layers = tuple(
            sorted(
                (key, bool(value))
                for key, value in self.layers.items()
                if key != "people"
            )
        )
        return (
            id(self.plan),
            self.floor_id,
            self.canvas.winfo_width(),
            self.canvas.winfo_height(),
            layers,
        )

    def _draw_static_map(self, viewport) -> None:
        offset_x, offset_y, min_c, max_r, cell_size = viewport

        # Active cells are drawn afterwards, so protected/walkable cells at the
        # same floor and grid position remain visible above obstacle overlays.
        self._draw_obstacle_overlays(offset_x, offset_y, min_c, max_r, cell_size)
        for _block_id, block_grid in self.plan.block_grids.items():
            if not self._block_visible(block_grid):
                continue
            exterior_empty = self._exterior_empty_positions(block_grid)
            visible_empty = self._visible_empty_positions(block_grid, exterior_empty)
            rows, cols = self._matrix_dimensions(block_grid)
            for row_index in range(rows):
                for col_index in range(cols):
                    cell_key = self._matrix_cell_key(block_grid, row_index, col_index)
                    if cell_key is None and (row_index, col_index) not in visible_empty:
                        continue
                    if cell_key is not None and not self._cell_visible(cell_key):
                        continue
                    value = self._matrix_value(
                        block_grid,
                        row_index,
                        col_index,
                        default=0 if cell_key is not None else 1,
                    )
                    c = block_grid.origin_c + col_index
                    r = block_grid.origin_r + row_index
                    x0, y0, x1, y1 = self._cell_rect(offset_x, offset_y, min_c, max_r, cell_size, c, r)
                    if value == 1 and self.layers.get("obstacles", True):
                        fill = self.OBSTACLE
                    else:
                        fill = self.WALKABLE
                    outline = self.GRID if self.layers.get("grid", False) else fill
                    self.canvas.create_rectangle(
                        x0,
                        y0,
                        x1,
                        y1,
                        fill=fill,
                        outline=outline,
                        tags=("static", "map-cell"),
                    )

        if self.layers.get("block_bounds", True):
            self._draw_block_bounds(offset_x, offset_y, min_c, max_r, cell_size)
        if self.layers.get("connectors", True):
            self._draw_connect_grids(offset_x, offset_y, min_c, max_r, cell_size)
        if self.layers.get("edges", False):
            self._draw_topology_edges(offset_x, offset_y, min_c, max_r, cell_size)
        if self.layers.get("nodes", False):
            self._draw_topology_nodes(offset_x, offset_y, min_c, max_r, cell_size)

    def _draw_obstacle_overlays(
        self,
        offset_x: float,
        offset_y: float,
        min_c: int,
        max_r: int,
        cell_size: float,
    ) -> None:
        fill = self.OBSTACLE if self.layers.get("obstacles", True) else self.WALKABLE
        outline = self.GRID if self.layers.get("grid", False) else fill
        for cell in self.obstacle_overlay_cells:
            if not self._obstacle_cell_visible(cell):
                continue
            x0, y0, x1, y1 = self._cell_rect(
                offset_x,
                offset_y,
                min_c,
                max_r,
                cell_size,
                cell.c,
                cell.r,
            )
            self.canvas.create_rectangle(
                x0,
                y0,
                x1,
                y1,
                fill=fill,
                outline=outline,
                tags=("static", "obstacle-overlay"),
            )

    def _compiled_display_layers(self, compiled: dict | None) -> tuple[dict, ...]:
        if not isinstance(compiled, dict):
            return ()
        return tuple(
            layer
            for layer in (compiled.get("display_layers", []) or [])
            if isinstance(layer, dict) and layer.get("id") is not None
        )

    def _build_obstacle_overlay_cells(
        self,
        compiled: dict | None,
    ) -> tuple[_ObstacleOverlayCell, ...]:
        if not isinstance(compiled, dict):
            return ()

        cells: list[_ObstacleOverlayCell] = []
        seen_positions: set[tuple[int, int, tuple[str, object]]] = set()
        for overlay in (compiled.get("obstacle_overlays", []) or []):
            if not isinstance(overlay, dict):
                continue
            raw_cells = [
                cell
                for cell in (overlay.get("cells", []) or [])
                if isinstance(cell, dict)
            ]
            if not raw_cells:
                raw_cells = self._legacy_overlay_cells(overlay)
            for raw_cell in raw_cells:
                cell = self._normalize_obstacle_cell(raw_cell)
                if cell is None:
                    continue
                position = (cell.c, cell.r, self._obstacle_level_key(cell))
                if position in seen_positions:
                    continue
                seen_positions.add(position)
                cells.append(cell)

        return tuple(sorted(
            cells,
            key=lambda cell: (cell.floor_id or "", cell.r, cell.c, cell.key),
        ))

    def _legacy_overlay_cells(self, overlay: dict) -> list[dict[str, object]]:
        keys = (
            overlay.get("cell_keys", [])
            or overlay.get("mapped_parent_cell_keys", [])
            or []
        )
        out: list[dict[str, object]] = []
        for raw_key in keys:
            key = str(raw_key)
            position = self._grid_position_from_key(key)
            if position is None:
                continue
            c, r = position
            out.append({"key": key, "c": c, "r": r})
        return out

    def _normalize_obstacle_cell(self, raw_cell: dict) -> _ObstacleOverlayCell | None:
        key = str(raw_cell.get("key") or "")
        try:
            c = int(raw_cell["c"])
            r = int(raw_cell["r"])
        except (KeyError, TypeError, ValueError):
            position = self._grid_position_from_key(key)
            if position is None:
                return None
            c, r = position

        z: float | None = None
        if raw_cell.get("z") is not None:
            try:
                z = float(raw_cell["z"])
            except (TypeError, ValueError):
                z = None

        floor_id: str | None = None
        if z is not None and self._obstacle_display_layers:
            floor_id = self._floor_for_z(z, list(self._obstacle_display_layers))
        elif len(self._obstacle_display_layers) == 1:
            floor_id = str(self._obstacle_display_layers[0]["id"])
        return _ObstacleOverlayCell(
            key=key or f"{c},{r},obstacle",
            c=c,
            r=r,
            z=z,
            floor_id=floor_id,
        )

    def _obstacle_level_key(self, cell: _ObstacleOverlayCell) -> tuple[str, object]:
        if cell.floor_id is not None:
            return "floor", cell.floor_id
        if cell.z is not None:
            return "z", round(cell.z, 6)
        return "unknown", ""

    def _grid_position_from_key(self, cell_key: str) -> tuple[int, int] | None:
        parts = cell_key.split(",", 2)
        if len(parts) < 2:
            return None
        try:
            return int(parts[0]), int(parts[1])
        except ValueError:
            return None

    def _obstacle_cell_visible(self, cell: _ObstacleOverlayCell) -> bool:
        if self.floor_id == "all":
            return True
        if cell.floor_id is not None:
            return cell.floor_id == self.floor_id
        return not self._obstacle_display_layers

    def _bounds(self) -> tuple[int, int, int, int] | None:
        base_bounds = super()._bounds()
        visible_cells = [
            cell
            for cell in self.obstacle_overlay_cells
            if self._obstacle_cell_visible(cell)
        ]
        if not visible_cells:
            return base_bounds

        min_c = min(cell.c for cell in visible_cells)
        min_r = min(cell.r for cell in visible_cells)
        max_c = max(cell.c for cell in visible_cells)
        max_r = max(cell.r for cell in visible_cells)
        if base_bounds is None:
            return min_c, min_r, max_c, max_r
        return (
            min(base_bounds[0], min_c),
            min(base_bounds[1], min_r),
            max(base_bounds[2], max_c),
            max(base_bounds[3], max_r),
        )

    def _draw_dynamic_layers(self) -> None:
        self._draw_people_layer()
        self._draw_editor_feedback()

    def _draw_block_bounds(
        self,
        offset_x: float,
        offset_y: float,
        min_c: int,
        max_r: int,
        cell_size: float,
    ) -> None:
        for block_id, block_grid in self.plan.block_grids.items():
            if not self._block_visible(block_grid):
                continue
            positions = self._drawable_positions(block_grid)
            if not positions:
                continue
            label_x: float | None = None
            label_y: float | None = None
            for row_index, col_index in sorted(positions):
                c = block_grid.origin_c + col_index
                r = block_grid.origin_r + row_index
                x0, y0, x1, y1 = self._cell_rect(offset_x, offset_y, min_c, max_r, cell_size, c, r)
                label_x = x0 if label_x is None else min(label_x, x0)
                label_y = y0 if label_y is None else min(label_y, y0)
                if (row_index, col_index - 1) not in positions:
                    self._draw_boundary_line(x0, y0, x0, y1)
                if (row_index, col_index + 1) not in positions:
                    self._draw_boundary_line(x1, y0, x1, y1)
                if (row_index + 1, col_index) not in positions:
                    self._draw_boundary_line(x0, y0, x1, y0)
                if (row_index - 1, col_index) not in positions:
                    self._draw_boundary_line(x0, y1, x1, y1)
            if self.layers.get("block_labels", False):
                block = self.plan.blocks.get(block_id)
                label = format_block_label(block_id, getattr(block, "label", None))
                self.canvas.create_text(
                    (label_x or 0) + 4,
                    (label_y or 0) + 4,
                    text=label,
                    anchor="nw",
                    fill="#2e3b45",
                    font=("TkDefaultFont", 8, "bold"),
                    tags=("static", "block-label"),
                )

    def _draw_people_layer(self) -> None:
        self.canvas.delete("people")
        if not self.layers.get("people", True):
            return
        viewport = self._viewport()
        if viewport is None:
            return
        offset_x, offset_y, min_c, max_r, cell_size = viewport
        radius = max(2.5, min(6.5, cell_size * 0.32))
        matrices = self._current_matrices()
        for block_id, block_grid in self.plan.block_grids.items():
            if not self._block_visible(block_grid):
                continue
            matrix = matrices.get(block_id)
            if matrix is None:
                continue
            for row_index, row in enumerate(matrix):
                for col_index, raw_value in enumerate(row):
                    if int(raw_value) != 2:
                        continue
                    cell_key = self._matrix_cell_key(block_grid, row_index, col_index)
                    if cell_key is None or not self._cell_visible(cell_key):
                        continue
                    c = block_grid.origin_c + col_index
                    r = block_grid.origin_r + row_index
                    x, y = self._cell_center(offset_x, offset_y, min_c, max_r, cell_size, c, r)
                    self.canvas.create_oval(
                        x - radius,
                        y - radius,
                        x + radius,
                        y + radius,
                        fill=self.PERSON,
                        outline="#8f2118",
                        width=1,
                        tags=("people",),
                    )

    def _draw_editor_feedback(self) -> None:
        self.canvas.delete("editor")
        if self.plan is None:
            return
        viewport = self._viewport()
        if viewport is None:
            return
        offset_x, offset_y, min_c, max_r, cell_size = viewport
        self._draw_pending_edge_route(offset_x, offset_y, min_c, max_r, cell_size)
        self._draw_selected_edge(offset_x, offset_y, min_c, max_r, cell_size)
        self._draw_selected_cell(offset_x, offset_y, min_c, max_r, cell_size)
        self._draw_pending_node(offset_x, offset_y, min_c, max_r, cell_size)

    def _draw_pending_edge_route(
        self,
        offset_x: float,
        offset_y: float,
        min_c: int,
        max_r: int,
        cell_size: float,
    ) -> None:
        points = []
        for key in self.editor_pending_route_cell_keys:
            cell = self.plan.cells.get(key)
            if cell is None or not self._cell_visible(key):
                continue
            points.append(self._cell_center(offset_x, offset_y, min_c, max_r, cell_size, cell.c, cell.r))
        if len(points) < 2:
            return
        flat = [coord for point in points for coord in point]
        self.canvas.create_line(
            *flat,
            fill=self.PENDING_OUTLINE if self.editor_pending_route_valid else self.INVALID_OUTLINE,
            width=max(2, min(5, int(cell_size * 0.16))),
            dash=() if self.editor_pending_route_valid else (4, 3),
            smooth=False,
            tags=("editor",),
        )

    def _draw_selected_cell(
        self,
        offset_x: float,
        offset_y: float,
        min_c: int,
        max_r: int,
        cell_size: float,
    ) -> None:
        if not self.editor_selected_cell_key:
            return
        cell = self.plan.cells.get(self.editor_selected_cell_key)
        if cell is None or not self._cell_visible(self.editor_selected_cell_key):
            return
        x0, y0, x1, y1 = self._cell_rect(offset_x, offset_y, min_c, max_r, cell_size, cell.c, cell.r)
        inset = max(1.0, cell_size * 0.08)
        self.canvas.create_rectangle(
            x0 + inset,
            y0 + inset,
            x1 - inset,
            y1 - inset,
            outline=self.SELECTED_OUTLINE,
            width=max(2, min(5, int(cell_size * 0.18))),
            tags=("editor",),
        )

    def _draw_selected_edge(
        self,
        offset_x: float,
        offset_y: float,
        min_c: int,
        max_r: int,
        cell_size: float,
    ) -> None:
        if self.editor_selected_kind != "edge" or not self.editor_selected_id:
            return
        network = getattr(self.plan, "network", None)
        edge = getattr(getattr(network, "edges", {}), "get", lambda _key: None)(self.editor_selected_id)
        if edge is None:
            return
        directed = {link.edge_id: link for link in getattr(self.plan, "directed_links", [])}
        points = self._edge_points(
            edge,
            directed.get(edge.id),
            offset_x,
            offset_y,
            min_c,
            max_r,
            cell_size,
        )
        if len(points) < 2:
            return
        flat = [coord for point in points for coord in point]
        self.canvas.create_line(
            *flat,
            fill=self.SELECTED_OUTLINE,
            width=max(2, min(5, int(cell_size * 0.18))),
            smooth=False,
            tags=("editor",),
        )

    def _draw_pending_node(
        self,
        offset_x: float,
        offset_y: float,
        min_c: int,
        max_r: int,
        cell_size: float,
    ) -> None:
        if not self.editor_pending_node_id:
            return
        network = getattr(self.plan, "network", None)
        node = getattr(getattr(network, "nodes", {}), "get", lambda _key: None)(self.editor_pending_node_id)
        if node is None:
            return
        position = self._node_position(node)
        if position is None:
            return
        c, r = position
        x, y = self._cell_center(offset_x, offset_y, min_c, max_r, cell_size, c, r)
        radius = max(6.0, min(11.0, cell_size * 0.48))
        self.canvas.create_oval(
            x - radius,
            y - radius,
            x + radius,
            y + radius,
            outline=self.PENDING_OUTLINE,
            width=max(2, min(4, int(cell_size * 0.15))),
            dash=(4, 2),
            tags=("editor",),
        )

    def _draw_boundary_line(self, x0: float, y0: float, x1: float, y1: float) -> None:
        self.canvas.create_line(
            x0,
            y0,
            x1,
            y1,
            fill=self.BLOCK,
            width=2,
            tags=("static", "block-boundary"),
        )

    def _matrix_dimensions(self, block_grid) -> tuple[int, int]:
        matrix = getattr(block_grid, "walkable_matrix", ()) or ()
        rows = int(getattr(block_grid, "rows", 0) or len(matrix))
        cols = int(getattr(block_grid, "cols", 0) or 0)
        if cols <= 0:
            cols = max((len(row) for row in matrix), default=0)
        return max(rows, 0), max(cols, 0)

    def _matrix_cell_key(self, block_grid, row_index: int, col_index: int) -> str | None:
        if row_index < 0 or col_index < 0:
            return None
        return super()._matrix_cell_key(block_grid, row_index, col_index)

    def _matrix_value(self, block_grid, row_index: int, col_index: int, *, default: int) -> int:
        try:
            return int(block_grid.walkable_matrix[row_index][col_index])
        except (IndexError, TypeError, ValueError):
            return default

    def _exterior_empty_positions(self, block_grid) -> set[tuple[int, int]]:
        rows, cols = self._matrix_dimensions(block_grid)
        if rows <= 0 or cols <= 0:
            return set()

        seen: set[tuple[int, int]] = set()
        queue: deque[tuple[int, int]] = deque()

        def add_if_empty(row_index: int, col_index: int) -> None:
            position = (row_index, col_index)
            if position in seen:
                return
            if self._matrix_cell_key(block_grid, row_index, col_index) is not None:
                return
            seen.add(position)
            queue.append(position)

        for row_index in range(rows):
            add_if_empty(row_index, 0)
            add_if_empty(row_index, cols - 1)
        for col_index in range(cols):
            add_if_empty(0, col_index)
            add_if_empty(rows - 1, col_index)

        while queue:
            row_index, col_index = queue.popleft()
            for next_row, next_col in (
                (row_index - 1, col_index),
                (row_index + 1, col_index),
                (row_index, col_index - 1),
                (row_index, col_index + 1),
            ):
                if 0 <= next_row < rows and 0 <= next_col < cols:
                    add_if_empty(next_row, next_col)

        return seen

    def _visible_empty_positions(
        self,
        block_grid,
        exterior_empty: set[tuple[int, int]],
    ) -> set[tuple[int, int]]:
        rows, cols = self._matrix_dimensions(block_grid)
        empty_positions = {
            (row_index, col_index)
            for row_index in range(rows)
            for col_index in range(cols)
            if self._matrix_cell_key(block_grid, row_index, col_index) is None
            and (row_index, col_index) not in exterior_empty
        }
        if self.floor_id == "all" or not self.cell_floor:
            return empty_positions

        visible: set[tuple[int, int]] = set()
        seen: set[tuple[int, int]] = set()
        for position in empty_positions:
            if position in seen:
                continue
            component, touches_visible_cell = self._empty_component(block_grid, position, empty_positions)
            seen.update(component)
            if touches_visible_cell:
                visible.update(component)
        return visible

    def _empty_component(
        self,
        block_grid,
        start: tuple[int, int],
        empty_positions: set[tuple[int, int]],
    ) -> tuple[set[tuple[int, int]], bool]:
        component: set[tuple[int, int]] = set()
        queue: deque[tuple[int, int]] = deque([start])
        touches_visible_cell = False
        while queue:
            row_index, col_index = queue.popleft()
            if (row_index, col_index) in component:
                continue
            component.add((row_index, col_index))
            for next_row, next_col in (
                (row_index - 1, col_index),
                (row_index + 1, col_index),
                (row_index, col_index - 1),
                (row_index, col_index + 1),
            ):
                next_position = (next_row, next_col)
                if next_position in empty_positions and next_position not in component:
                    queue.append(next_position)
                    continue
                cell_key = self._matrix_cell_key(block_grid, next_row, next_col)
                if cell_key is not None and self._cell_visible(cell_key):
                    touches_visible_cell = True
        return component, touches_visible_cell

    def _drawable_positions(self, block_grid) -> set[tuple[int, int]]:
        exterior_empty = self._exterior_empty_positions(block_grid)
        visible_empty = self._visible_empty_positions(block_grid, exterior_empty)
        rows, cols = self._matrix_dimensions(block_grid)
        positions: set[tuple[int, int]] = set()
        for row_index in range(rows):
            for col_index in range(cols):
                cell_key = self._matrix_cell_key(block_grid, row_index, col_index)
                if cell_key is None:
                    if (row_index, col_index) in visible_empty:
                        positions.add((row_index, col_index))
                elif self._cell_visible(cell_key):
                    positions.add((row_index, col_index))
        return positions
