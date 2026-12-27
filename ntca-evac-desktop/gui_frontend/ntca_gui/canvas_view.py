from __future__ import annotations

import tkinter as tk
from tkinter import ttk


DEFAULT_LAYERS = {
    "people": True,
    "obstacles": True,
    "connectors": False,
    "nodes": False,
    "edges": False,
    "block_bounds": False,
    "block_labels": False,
    "grid": False,
}


class CanvasView(ttk.Frame):
    WALKABLE = "#ffffff"
    OBSTACLE = "#151515"
    GRID = "#c8c8c8"
    BLOCK = "#303030"
    PERSON = "#ff0000"
    CONNECT_GRID = "#b7d6a3"
    CONNECT_NODE = "#ed7d31"
    EXIT_NODE = "#00b050"
    OTHER_NODE = "#0000ff"
    TOPOLOGY_EDGE = "#6d7680"
    TOPOLOGY_ARROW = "#303840"

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master)
        self.canvas = tk.Canvas(self, background="#f7f8f9", highlightthickness=1, highlightbackground="#ccd2d8")
        self.canvas.pack(fill="both", expand=True)
        self.plan = None
        self.result = None
        self.current_index = 0
        self.layers = dict(DEFAULT_LAYERS)
        self.floor_id = "all"
        self.cell_floor: dict[str, str] = {}
        self.obstacle_cells: list[tuple[int, int, str | None]] = []
        self.canvas.bind("<Configure>", lambda _event: self.redraw())

    def set_layers(self, layers: dict[str, bool]) -> None:
        self.layers.update(layers)
        self.redraw()

    def set_floor(self, floor_id: str) -> None:
        self.floor_id = floor_id or "all"
        self.redraw()

    def set_simulation(self, plan, result, compiled: dict | None = None) -> None:
        self.plan = plan
        self.result = result
        self.current_index = 0
        self.cell_floor = self._build_cell_floor_index(compiled)
        self.obstacle_cells = self._build_obstacle_cells(compiled)
        self.redraw()

    def set_current_index(self, index: int) -> None:
        self.current_index = index
        self.redraw()

    def redraw(self) -> None:
        self.canvas.delete("all")
        if self.plan is None:
            self.canvas.create_text(240, 160, text="加载场景后开始仿真", fill="#777777")
            return

        viewport = self._viewport()
        if viewport is None:
            self.canvas.create_text(240, 160, text="当前楼层没有可显示格子", fill="#777777")
            return
        offset_x, offset_y, min_c, max_r, cell_size = viewport

        people: list[tuple[float, float]] = []
        matrices = self._current_matrices()
        for block_id, block_grid in self.plan.block_grids.items():
            if not self._block_visible(block_grid):
                continue
            matrix = matrices.get(block_id) or block_grid.walkable_matrix
            for row_index, row in enumerate(matrix):
                for col_index, raw_value in enumerate(row):
                    cell_key = self._matrix_cell_key(block_grid, row_index, col_index)
                    if cell_key is not None and not self._cell_visible(cell_key):
                        continue
                    value = int(raw_value)
                    c = block_grid.origin_c + col_index
                    r = block_grid.origin_r + row_index
                    x0, y0, x1, y1 = self._cell_rect(offset_x, offset_y, min_c, max_r, cell_size, c, r)
                    if value == 1 and self.layers.get("obstacles", True):
                        fill = self.OBSTACLE
                    else:
                        fill = self.WALKABLE
                    outline = self.GRID if self.layers.get("grid", False) else fill
                    self.canvas.create_rectangle(x0, y0, x1, y1, fill=fill, outline=outline)
                    if value == 2:
                        people.append(((x0 + x1) / 2, (y0 + y1) / 2))

        if self.layers.get("obstacles", True):
            self._draw_obstacle_overlays(offset_x, offset_y, min_c, max_r, cell_size)
        if self.layers.get("block_bounds", True):
            self._draw_block_bounds(offset_x, offset_y, min_c, max_r, cell_size)
        if self.layers.get("connectors", True):
            self._draw_connect_grids(offset_x, offset_y, min_c, max_r, cell_size)
        if self.layers.get("edges", False):
            self._draw_topology_edges(offset_x, offset_y, min_c, max_r, cell_size)
        if self.layers.get("nodes", False):
            self._draw_topology_nodes(offset_x, offset_y, min_c, max_r, cell_size)
        if self.layers.get("people", True):
            self._draw_people(people, cell_size)

    def _viewport(self) -> tuple[float, float, int, int, float] | None:
        bounds = self._bounds()
        if bounds is None:
            return None
        width = max(500, self.canvas.winfo_width())
        height = max(360, self.canvas.winfo_height())
        min_c, min_r, max_c, max_r = bounds
        cols = max_c - min_c + 1
        rows = max_r - min_r + 1
        cell_size = max(5, min((width - 48) / cols, (height - 48) / rows))
        offset_x = (width - cols * cell_size) / 2
        offset_y = (height - rows * cell_size) / 2
        return offset_x, offset_y, min_c, max_r, cell_size

    def _cell_rect(
        self,
        offset_x: float,
        offset_y: float,
        min_c: int,
        max_r: int,
        cell_size: float,
        c: int,
        r: int,
    ) -> tuple[float, float, float, float]:
        x0 = offset_x + (c - min_c) * cell_size
        y0 = offset_y + (max_r - r) * cell_size
        return x0, y0, x0 + cell_size, y0 + cell_size

    def _cell_center(
        self,
        offset_x: float,
        offset_y: float,
        min_c: int,
        max_r: int,
        cell_size: float,
        c: float,
        r: float,
    ) -> tuple[float, float]:
        x = offset_x + (c - min_c + 0.5) * cell_size
        y = offset_y + (max_r - r + 0.5) * cell_size
        return x, y

    def _draw_people(self, people: list[tuple[float, float]], cell_size: float) -> None:
        radius = max(2.5, min(6.5, cell_size * 0.32))
        for x, y in people:
            self.canvas.create_oval(
                x - radius,
                y - radius,
                x + radius,
                y + radius,
                fill=self.PERSON,
                outline="#8f2118",
                width=1,
            )

    def _draw_obstacle_overlays(
        self,
        offset_x: float,
        offset_y: float,
        min_c: int,
        max_r: int,
        cell_size: float,
    ) -> None:
        for c, r, floor_id in self.obstacle_cells:
            if not self._obstacle_visible(floor_id):
                continue
            x0, y0, x1, y1 = self._cell_rect(
                offset_x,
                offset_y,
                min_c,
                max_r,
                cell_size,
                c,
                r,
            )
            outline = self.GRID if self.layers.get("grid", False) else self.OBSTACLE
            self.canvas.create_rectangle(x0, y0, x1, y1, fill=self.OBSTACLE, outline=outline)

    def _draw_connect_grids(
        self,
        offset_x: float,
        offset_y: float,
        min_c: int,
        max_r: int,
        cell_size: float,
    ) -> None:
        for connect_grid in self.plan.connect_grids.values():
            for cell_key in connect_grid.cell_keys:
                cell = self.plan.cells.get(cell_key)
                if cell is None or not self._cell_visible(cell_key):
                    continue
                x0, y0, x1, y1 = self._cell_rect(offset_x, offset_y, min_c, max_r, cell_size, cell.c, cell.r)
                inset = max(1.0, cell_size * 0.08)
                self.canvas.create_rectangle(
                    x0 + inset,
                    y0 + inset,
                    x1 - inset,
                    y1 - inset,
                    fill=self.CONNECT_GRID,
                    outline="#5f7f50",
                )

    def _draw_topology_edges(
        self,
        offset_x: float,
        offset_y: float,
        min_c: int,
        max_r: int,
        cell_size: float,
    ) -> None:
        directed = {link.edge_id: link for link in self.plan.directed_links}
        for edge in self.plan.network.edges.values():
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
                continue
            flat = [coord for point in points for coord in point]
            width = max(1, min(3, int(cell_size * 0.14)))
            self.canvas.create_line(*flat, fill=self.TOPOLOGY_EDGE, width=width, smooth=False)
            start, end = self._arrow_segment(points)
            if start is None or end is None:
                continue
            self.canvas.create_line(
                start[0],
                start[1],
                end[0],
                end[1],
                fill=self.TOPOLOGY_ARROW,
                width=width,
                arrow=tk.LAST,
                arrowshape=(8, 10, 4),
            )

    def _edge_points(
        self,
        edge,
        directed_link,
        offset_x: float,
        offset_y: float,
        min_c: int,
        max_r: int,
        cell_size: float,
    ) -> list[tuple[float, float]]:
        segments = list(edge.segments)
        reverse = (
            directed_link is not None
            and directed_link.upstream_node_id == edge.to_node_id
            and directed_link.downstream_node_id == edge.from_node_id
        )
        if reverse:
            segments = list(reversed(segments))

        cell_keys: list[str] = []
        for segment in segments:
            keys = list(segment.cell_keys)
            if reverse:
                keys = list(reversed(keys))
            for key in keys:
                if not cell_keys or cell_keys[-1] != key:
                    cell_keys.append(key)

        points: list[tuple[float, float]] = []
        for key in cell_keys:
            cell = self.plan.cells.get(key)
            if cell is None or not self._cell_visible(key):
                continue
            points.append(
                self._cell_center(offset_x, offset_y, min_c, max_r, cell_size, cell.c, cell.r)
            )
        return points

    def _arrow_segment(
        self,
        points: list[tuple[float, float]],
    ) -> tuple[tuple[float, float] | None, tuple[float, float] | None]:
        if len(points) < 2:
            return None, None
        end = points[-1]
        for start in reversed(points[:-1]):
            if abs(start[0] - end[0]) > 0.1 or abs(start[1] - end[1]) > 0.1:
                return start, end
        return None, None

    def _draw_topology_nodes(
        self,
        offset_x: float,
        offset_y: float,
        min_c: int,
        max_r: int,
        cell_size: float,
    ) -> None:
        radius = max(3.5, min(7.0, cell_size * 0.33))
        for node in self.plan.network.nodes.values():
            position = self._node_position(node)
            if position is None:
                continue
            c, r = position
            x, y = self._cell_center(offset_x, offset_y, min_c, max_r, cell_size, c, r)
            self.canvas.create_oval(
                x - radius,
                y - radius,
                x + radius,
                y + radius,
                fill=self._node_color(node),
                outline="#000000",
                width=1,
            )

    def _node_position(self, node) -> tuple[float, float] | None:
        if node.cell_key is not None:
            cell = self.plan.cells.get(node.cell_key)
            if cell is not None and self._cell_visible(node.cell_key):
                return float(cell.c), float(cell.r)
        coords: list[tuple[int, int]] = []
        for connect_grid in self.plan.connect_grids.values():
            if connect_grid.node_id != node.id:
                continue
            for cell_key in connect_grid.cell_keys:
                cell = self.plan.cells.get(cell_key)
                if cell is not None and self._cell_visible(cell_key):
                    coords.append((cell.c, cell.r))
        if not coords:
            return None
        return (
            sum(c for c, _r in coords) / len(coords),
            sum(r for _c, r in coords) / len(coords),
        )

    def _node_color(self, node) -> str:
        if node.type == "exit" or node.id in self.plan.exit_node_ids:
            return self.EXIT_NODE
        if node.type in {"shared", "transition", "connecting"}:
            return self.CONNECT_NODE
        return self.OTHER_NODE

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
            top_r = block_grid.origin_r + block_grid.rows - 1
            x0, y0, _, _ = self._cell_rect(offset_x, offset_y, min_c, max_r, cell_size, block_grid.origin_c, top_r)
            x1 = x0 + block_grid.cols * cell_size
            y1 = y0 + block_grid.rows * cell_size
            self.canvas.create_rectangle(x0, y0, x1, y1, outline=self.BLOCK, width=2)
            if self.layers.get("block_labels", False):
                block = self.plan.blocks.get(block_id)
                label = block.label if block is not None else block_id
                self.canvas.create_text(
                    x0 + 4,
                    y0 + 4,
                    text=label,
                    anchor="nw",
                    fill="#2e3b45",
                    font=("TkDefaultFont", 8, "bold"),
                )

    def _current_matrices(self) -> dict[str, list[list[int]]]:
        if self.result is None or not self.result.state_matrix_series:
            return {}
        index = min(self.current_index, len(self.result.state_matrix_series) - 1)
        return self.result.state_matrix_series[index]

    def _bounds(self) -> tuple[int, int, int, int] | None:
        grids = [
            grid
            for grid in self.plan.block_grids.values()
            if self._block_visible(grid)
        ]
        obstacles = [
            (c, r)
            for c, r, floor_id in self.obstacle_cells
            if self._obstacle_visible(floor_id)
        ]
        if not grids and not obstacles:
            return None
        min_c = min(
            [grid.origin_c for grid in grids] + [c for c, _r in obstacles]
        )
        min_r = min(
            [grid.origin_r for grid in grids] + [r for _c, r in obstacles]
        )
        max_c = max(
            [grid.origin_c + grid.cols - 1 for grid in grids]
            + [c for c, _r in obstacles]
        )
        max_r = max(
            [grid.origin_r + grid.rows - 1 for grid in grids]
            + [r for _c, r in obstacles]
        )
        return min_c, min_r, max_c, max_r

    def _matrix_cell_key(self, block_grid, row_index: int, col_index: int) -> str | None:
        try:
            return block_grid.cell_key_matrix[row_index][col_index]
        except (IndexError, TypeError):
            return None

    def _block_visible(self, block_grid) -> bool:
        if self.floor_id == "all" or not self.cell_floor:
            return True
        for row in block_grid.cell_key_matrix:
            for cell_key in row:
                if cell_key is not None and self._cell_visible(cell_key):
                    return True
        return False

    def _cell_visible(self, cell_key: str) -> bool:
        if self.floor_id == "all" or not self.cell_floor:
            return True
        return self.cell_floor.get(cell_key) == self.floor_id

    def _obstacle_visible(self, floor_id: str | None) -> bool:
        return self.floor_id == "all" or floor_id is None or floor_id == self.floor_id

    def _compiled_display_layers(self, compiled: dict | None) -> list[dict]:
        if not isinstance(compiled, dict):
            return []
        return [
            layer
            for layer in compiled.get("display_layers", [])
            if isinstance(layer, dict) and layer.get("id") is not None
        ]

    def _build_cell_floor_index(self, compiled: dict | None) -> dict[str, str]:
        if not isinstance(compiled, dict):
            return {}
        layers = self._compiled_display_layers(compiled)
        if not layers:
            return {}

        index: dict[str, str] = {}
        for runtime in compiled.get("region_runtimes", []):
            if not isinstance(runtime, dict):
                continue
            for cell in runtime.get("cells", []):
                if not isinstance(cell, dict) or "key" not in cell or "z" not in cell:
                    continue
                try:
                    z = float(cell["z"])
                except (TypeError, ValueError):
                    continue
                floor_id = self._floor_for_z(z, layers)
                if floor_id is not None:
                    index[str(cell["key"])] = floor_id
        return index

    def _build_obstacle_cells(
        self,
        compiled: dict | None,
    ) -> list[tuple[int, int, str | None]]:
        if not isinstance(compiled, dict):
            return []
        layers = self._compiled_display_layers(compiled)
        seen: set[tuple[int, int, str | None]] = set()
        cells: list[tuple[int, int, str | None]] = []
        for overlay in compiled.get("obstacle_overlays", []):
            if not isinstance(overlay, dict):
                continue
            for cell in overlay.get("cells", []):
                if not isinstance(cell, dict):
                    continue
                try:
                    c = int(cell["c"])
                    r = int(cell["r"])
                    z = float(cell.get("z", 0.0))
                except (KeyError, TypeError, ValueError):
                    continue
                floor_id = self._floor_for_z(z, layers) if layers else None
                position = (c, r, floor_id)
                if position in seen:
                    continue
                seen.add(position)
                cells.append(position)
        return cells

    def _floor_for_z(self, z: float, layers: list[dict]) -> str | None:
        best: tuple[float, str] | None = None
        nearest: tuple[float, str] | None = None
        for layer in layers:
            floor_id = str(layer.get("id"))
            center = self._float_or(layer.get("z"), z)
            delta = abs(z - center)
            if nearest is None or delta < nearest[0]:
                nearest = (delta, floor_id)
            if "z_min" in layer and "z_max" in layer:
                z_min = self._float_or(layer.get("z_min"), center)
                z_max = self._float_or(layer.get("z_max"), center)
                in_band = z_min - 1e-5 <= z <= z_max + 1e-5
            else:
                tolerance = max(self._float_or(layer.get("z_tolerance"), 0.0), 0.0)
                in_band = abs(z - center) <= tolerance + 1e-5
            if not in_band:
                continue
            if best is None or delta < best[0]:
                best = (delta, floor_id)
        if best is not None:
            return best[1]
        return nearest[1] if nearest is not None else None

    def _float_or(self, value, fallback: float) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return fallback
