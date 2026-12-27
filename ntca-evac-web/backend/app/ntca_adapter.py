from __future__ import annotations

from collections import Counter, defaultdict
import copy
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import sys
import time
from typing import Any

from .c_playback_runner import simulate_with_native_playback_engine
from .config import Settings


@dataclass(frozen=True)
class _CellRecord:
    index: int
    key: str
    region_id: str
    region_index: int
    floor_id: str
    c: int
    r: int
    x: float
    y: float
    z: float
    display_z: float
    is_stair: bool


class NtcaPlaybackAdapter:
    """Translate a compiled scenario and frozen NTCA output into web playback data."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._install_ntca_paths(settings.ntca_root)
        self.c_engine_path = self._c_engine_executable(settings.project_root)
        self.online_cpu_count = self._online_cpu_count()
        self.max_c_threads = max(1, self.online_cpu_count - 1)

        from ntca_core.scenario import load_scenario
        from ntca_core.shortest_path import build_plan

        if not settings.scenario_path.is_file():
            raise FileNotFoundError(settings.scenario_path)
        self.wrapper = json.loads(settings.scenario_path.read_text(encoding="utf-8"))
        self.scenario = load_scenario(settings.scenario_path)
        self.compiled = self._apply_fire_evacuation_policy(
            copy.deepcopy(self.scenario.compiled)
        )
        self.plan = build_plan(self.compiled)
        self.layers = self._display_layers()
        self.pathfinder_stair_geometry = self._pathfinder_stair_geometry()
        self.regions = self._regions()
        self.region_index = {
            region["id"]: index for index, region in enumerate(self.regions)
        }
        self.cells = self._cells()
        self.cell_by_key = {cell.key: cell for cell in self.cells}
        self.matrix_indices = self._matrix_indices()
        self.scene = self._scene_payload()

    def _apply_fire_evacuation_policy(
        self,
        compiled: dict[str, Any],
    ) -> dict[str, Any]:
        """Remove non-stair cross-floor links before NTCA plan construction."""
        cells = {
            str(cell.get("key")): cell
            for runtime in compiled.get("region_runtimes", [])
            if isinstance(runtime, dict)
            for cell in (runtime.get("cells", []) or [])
            if isinstance(cell, dict) and cell.get("key") is not None
        }
        nodes = {
            str(node.get("id")): node
            for node in compiled.get("nodes", [])
            if isinstance(node, dict) and node.get("id") is not None
        }
        room_id_by_region = {
            str(region.get("id")): int(region.get("room_id"))
            for region in compiled.get("regions", [])
            if isinstance(region, dict) and region.get("room_id") is not None
        }
        stair_room_ids = {
            int(room_id) for room_id in compiled.get("stairs", []) or []
        }
        allow_stair_landing_endpoint = (
            self.wrapper.get("source", {}).get("source_kind") == "pathfinder_txt"
        )

        disabled: set[str] = set()
        disabled_pairs: list[tuple[str, str]] = []
        minimum_vertical_delta = max(0.5, float(compiled.get("grid_size", 0.5)))
        for edge in compiled.get("edges", []) or []:
            if not isinstance(edge, dict):
                continue
            first_id = str(edge.get("from_node_id") or "")
            second_id = str(edge.get("to_node_id") or "")
            first_node = nodes.get(first_id, {})
            second_node = nodes.get(second_id, {})
            first_cell = cells.get(str(first_node.get("cell_key") or ""))
            second_cell = cells.get(str(second_node.get("cell_key") or ""))
            if first_cell is None or second_cell is None:
                continue
            if abs(float(first_cell.get("z", 0.0)) - float(second_cell.get("z", 0.0))) <= minimum_vertical_delta:
                continue
            endpoint_room_ids = [
                {
                    room_id_by_region[region_id]
                    for region_id in (node.get("region_ids", []) or [])
                    if region_id in room_id_by_region
                }
                for node in (first_node, second_node)
            ]
            endpoint_matches = [
                bool(room_ids & stair_room_ids) for room_ids in endpoint_room_ids
            ]
            is_stair_link = (
                any(endpoint_matches)
                if allow_stair_landing_endpoint
                else all(endpoint_matches)
            )
            if is_stair_link:
                continue
            edge_id = str(edge.get("id") or "")
            if not edge_id:
                raise ValueError(
                    "Fire evacuation policy cannot disable an unidentified "
                    "cross-floor edge"
                )
            disabled.add(edge_id)
            disabled_pairs.append((first_id, second_id))

        compiled["edges"] = [
            edge
            for edge in compiled.get("edges", []) or []
            if str(edge.get("id") or "") not in disabled
        ]
        compiled["connector_links"] = [
            link
            for link in compiled.get("connector_links", []) or []
            if str(link.get("edge_id") or "") not in disabled
        ]
        adjacency = {
            str(node_id): [str(neighbor) for neighbor in neighbors]
            for node_id, neighbors in (compiled.get("adjacency", {}) or {}).items()
        }
        for first_id, second_id in disabled_pairs:
            adjacency[first_id] = [
                neighbor for neighbor in adjacency.get(first_id, [])
                if neighbor != second_id
            ]
            adjacency[second_id] = [
                neighbor for neighbor in adjacency.get(second_id, [])
                if neighbor != first_id
            ]
        compiled["adjacency"] = adjacency
        stats = dict(compiled.get("stats", {}) or {})
        stats["edges"] = len(compiled["edges"])
        stats["connector_links"] = len(compiled["connector_links"])
        stats["disabled_elevator_edges"] = len(disabled)
        compiled["stats"] = stats
        self.disabled_elevator_edge_ids = tuple(sorted(disabled))
        return compiled

    @staticmethod
    def _install_ntca_paths(ntca_root: Path) -> None:
        required = ntca_root / "algorithm_core"
        if not required.is_dir():
            raise FileNotFoundError(required)
        text = str(required)
        if text not in sys.path:
            sys.path.insert(0, text)

    @staticmethod
    def _c_engine_executable(project_root: Path) -> Path:
        name = (
            "ntca_c_playback_engine.exe"
            if sys.platform.startswith("win")
            else "ntca_c_playback_engine_linux"
        )
        executable = (
            project_root / "native" / "ntca_playback_engine" / "bin" / name
        )
        if not executable.is_file():
            raise FileNotFoundError(executable)
        if not sys.platform.startswith("win") and not os.access(executable, os.X_OK):
            raise PermissionError(
                f"C-NTCA playback engine is not executable: {executable}"
            )
        return executable

    @staticmethod
    def _online_cpu_count() -> int:
        try:
            return max(1, len(os.sched_getaffinity(0)))
        except AttributeError:
            return max(1, os.cpu_count() or 1)

    def _display_layers(self) -> list[dict[str, Any]]:
        layers = [
            dict(layer)
            for layer in self.compiled.get("display_layers", [])
            if isinstance(layer, dict) and layer.get("id") is not None
        ]
        if layers:
            return sorted(layers, key=lambda layer: float(layer.get("z", 0.0)))
        return [{
            "id": "floor:default",
            "name": "F1",
            "z": 0.0,
            "z_min": -0.25,
            "z_max": 0.25,
        }]

    def _regions(self) -> list[dict[str, Any]]:
        return [
            {
                "id": str(region.get("id")),
                "label": str(region.get("label") or region.get("id")),
                "roomId": region.get("room_id"),
                "cellCount": int(region.get("cell_count") or 0),
            }
            for region in self.compiled.get("regions", [])
            if isinstance(region, dict) and region.get("id") is not None
        ]

    def _floor_for_z(self, z: float) -> str:
        nearest = min(
            self.layers,
            key=lambda layer: abs(z - float(layer.get("z", 0.0))),
        )
        in_band = [
            layer
            for layer in self.layers
            if float(layer.get("z_min", layer.get("z", 0.0))) - 1e-5
            <= z
            <= float(layer.get("z_max", layer.get("z", 0.0))) + 1e-5
        ]
        chosen = min(
            in_band,
            key=lambda layer: abs(z - float(layer.get("z", 0.0))),
        ) if in_band else nearest
        return str(chosen["id"])

    @staticmethod
    def _point_payload(vertex: dict[str, Any]) -> dict[str, float]:
        return {
            "x": float(vertex["x"]),
            "y": float(vertex["y"]),
            "z": float(vertex["z"]),
        }

    @staticmethod
    def _point_distance_xy(first: dict[str, Any], second: dict[str, Any]) -> float:
        return math.hypot(
            float(first["x"]) - float(second["x"]),
            float(first["y"]) - float(second["y"]),
        )

    @staticmethod
    def _edge_center(points: list[dict[str, Any]]) -> dict[str, float]:
        return {
            "x": sum(float(point["x"]) for point in points) / len(points),
            "y": sum(float(point["y"]) for point in points) / len(points),
            "z": sum(float(point["z"]) for point in points) / len(points),
        }

    def _pathfinder_stair_geometry(self) -> dict[str, Any] | None:
        source = self.wrapper.get("display_geometry")
        if not isinstance(source, dict):
            return None
        if source.get("schema") != "pf-evac.pathfinder-display-geometry":
            return None

        vertices = {
            int(vertex["id"]): vertex
            for vertex in source.get("vertices", []) or []
            if isinstance(vertex, dict) and vertex.get("id") is not None
        }
        specs = {
            int(spec["node_id"]): spec
            for spec in source.get("stairs", []) or []
            if isinstance(spec, dict) and spec.get("node_id") is not None
        }
        triangles = [
            triangle
            for triangle in source.get("triangles", []) or []
            if isinstance(triangle, dict)
            and len(triangle.get("vertex_ids", []) or []) == 3
            and all(int(vertex_id) in vertices for vertex_id in triangle["vertex_ids"])
        ]
        if not vertices or not specs or not triangles:
            return None

        stair_triangles: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for triangle in triangles:
            node_id = int(triangle.get("node_id", -1))
            if node_id in specs or str(triangle.get("type")) == "stair":
                stair_triangles[node_id].append(triangle)

        flights: list[dict[str, Any]] = []
        for node_id, items in sorted(stair_triangles.items()):
            vertex_ids = sorted({
                int(vertex_id)
                for triangle in items
                for vertex_id in triangle["vertex_ids"]
            })
            flight_vertices = [vertices[vertex_id] for vertex_id in vertex_ids]
            if len(flight_vertices) < 4:
                continue
            minimum_z = min(float(vertex["z"]) for vertex in flight_vertices)
            maximum_z = max(float(vertex["z"]) for vertex in flight_vertices)
            if maximum_z - minimum_z <= 1e-5:
                continue
            low_ids = [
                vertex_id for vertex_id in vertex_ids
                if abs(float(vertices[vertex_id]["z"]) - minimum_z) <= 1e-5
            ]
            high_ids = [
                vertex_id for vertex_id in vertex_ids
                if abs(float(vertices[vertex_id]["z"]) - maximum_z) <= 1e-5
            ]
            if len(low_ids) != 2 or len(high_ids) != 2:
                continue
            low_points = [self._point_payload(vertices[vertex_id]) for vertex_id in low_ids]
            high_points = [self._point_payload(vertices[vertex_id]) for vertex_id in high_ids]
            straight_score = sum(
                self._point_distance_xy(low_points[index], high_points[index])
                for index in range(2)
            )
            crossed_score = sum(
                self._point_distance_xy(low_points[index], high_points[1 - index])
                for index in range(2)
            )
            if crossed_score < straight_score:
                high_ids.reverse()
                high_points.reverse()

            low_center = self._edge_center(low_points)
            high_center = self._edge_center(high_points)
            run = self._point_distance_xy(low_center, high_center)
            rise = maximum_z - minimum_z
            spec = specs.get(node_id, {})
            nominal_riser = spec.get("riser")
            nominal_tread = spec.get("tread")
            try:
                riser = float(nominal_riser)
            except (TypeError, ValueError):
                riser = 0.18
            step_count = max(1, min(64, math.ceil(rise / max(0.05, riser) - 1e-9)))
            flights.append({
                "id": f"stair-flight-{node_id}",
                "label": f"梯段 {node_id}",
                "nodeId": node_id,
                "zMin": minimum_z,
                "zMax": maximum_z,
                "lowEdge": low_points,
                "highEdge": high_points,
                "stepCount": step_count,
                "nominalRiser": (
                    None if nominal_riser is None else float(nominal_riser)
                ),
                "nominalTread": (
                    None if nominal_tread is None else float(nominal_tread)
                ),
                "resolvedRiser": rise / step_count,
                "resolvedTread": run / step_count,
                "_lowVertexIds": low_ids,
                "_highVertexIds": high_ids,
                "_lowCenter": low_center,
                "_highCenter": high_center,
            })

        if not flights:
            return None

        floor_elevations = [
            float(value)
            for value in source.get("floor_elevations", []) or []
        ] or [float(layer.get("z", 0.0)) for layer in self.layers]
        landing_triangles = []
        for triangle in triangles:
            triangle_vertices = [vertices[int(value)] for value in triangle["vertex_ids"]]
            z_values = [float(vertex["z"]) for vertex in triangle_vertices]
            if max(z_values) - min(z_values) > 1e-5:
                continue
            z = sum(z_values) / 3.0
            if any(abs(z - floor_z) <= 1e-5 for floor_z in floor_elevations):
                continue
            landing_triangles.append(triangle)

        by_vertex: dict[int, list[int]] = defaultdict(list)
        for index, triangle in enumerate(landing_triangles):
            for vertex_id in triangle["vertex_ids"]:
                by_vertex[int(vertex_id)].append(index)
        seen_landing_triangles: set[int] = set()
        landings: list[dict[str, Any]] = []
        for seed in range(len(landing_triangles)):
            if seed in seen_landing_triangles:
                continue
            pending = [seed]
            seen_landing_triangles.add(seed)
            component: list[dict[str, Any]] = []
            while pending:
                index = pending.pop()
                triangle = landing_triangles[index]
                component.append(triangle)
                for vertex_id in triangle["vertex_ids"]:
                    for neighbor in by_vertex[int(vertex_id)]:
                        if neighbor not in seen_landing_triangles:
                            seen_landing_triangles.add(neighbor)
                            pending.append(neighbor)
            component_vertex_ids = sorted({
                int(vertex_id)
                for triangle in component
                for vertex_id in triangle["vertex_ids"]
            })
            node_ids = sorted({int(triangle["node_id"]) for triangle in component})
            z = sum(float(vertices[vertex_id]["z"]) for vertex_id in component_vertex_ids) / len(component_vertex_ids)
            landings.append({
                "id": f"stair-landing-{len(landings) + 1}",
                "label": f"楼梯平台 {len(landings) + 1:02d}",
                "nodeIds": node_ids,
                "z": z,
                "triangles": [
                    [
                        self._point_payload(vertices[int(vertex_id)])
                        for vertex_id in triangle["vertex_ids"]
                    ]
                    for triangle in component
                ],
                "_vertexIds": component_vertex_ids,
            })

        routes: list[dict[str, Any]] = []
        used_flights: set[str] = set()
        for landing in sorted(
            landings,
            key=lambda item: (
                min(point["x"] for triangle in item["triangles"] for point in triangle),
                min(point["y"] for triangle in item["triangles"] for point in triangle),
            ),
        ):
            landing_vertices = set(landing["_vertexIds"])
            lower_candidates = [
                flight for flight in flights
                if abs(float(flight["zMax"]) - float(landing["z"])) <= 1e-5
                and landing_vertices & set(flight["_highVertexIds"])
            ]
            upper_candidates = [
                flight for flight in flights
                if abs(float(flight["zMin"]) - float(landing["z"])) <= 1e-5
                and landing_vertices & set(flight["_lowVertexIds"])
            ]
            if not lower_candidates or not upper_candidates:
                continue
            lower = lower_candidates[0]
            upper = upper_candidates[0]
            used_flights.update((lower["id"], upper["id"]))
            points = self._flight_route_points(lower)
            points.extend((lower["_highCenter"], upper["_lowCenter"]))
            points.extend(self._flight_route_points(upper))
            deduplicated: list[dict[str, float]] = []
            for point in points:
                clean = {
                    "x": float(point["x"]),
                    "y": float(point["y"]),
                    "z": float(point["z"]),
                }
                if deduplicated and all(
                    abs(clean[axis] - deduplicated[-1][axis]) <= 1e-6
                    for axis in ("x", "y", "z")
                ):
                    continue
                deduplicated.append(clean)
            routes.append({
                "id": f"stair-route-{len(routes) + 1}",
                "label": f"楼梯路径 {len(routes) + 1:02d}",
                "points": deduplicated,
                "flightIds": [lower["id"], upper["id"]],
                "landingId": landing["id"],
                "roomIds": [
                    int(lower["nodeId"]),
                    *[int(value) for value in landing["nodeIds"]],
                    int(upper["nodeId"]),
                ],
            })

        for flight in flights:
            if flight["id"] in used_flights:
                continue
            routes.append({
                "id": f"stair-route-{len(routes) + 1}",
                "label": f"楼梯路径 {len(routes) + 1:02d}",
                "points": self._flight_route_points(flight),
                "flightIds": [flight["id"]],
                "landingId": None,
                "roomIds": [int(flight["nodeId"])],
            })

        return {
            "flights": flights,
            "landings": landings,
            "routes": routes,
            "flightByRoomId": {
                int(flight["nodeId"]): flight for flight in flights
            },
        }

    def _flight_route_points(self, flight: dict[str, Any]) -> list[dict[str, float]]:
        low = flight["_lowCenter"]
        high = flight["_highCenter"]
        count = int(flight["stepCount"])
        points = [dict(low)]
        for index in range(1, count + 1):
            progress = (index - 0.5) / count
            points.append({
                "x": float(low["x"]) + (float(high["x"]) - float(low["x"])) * progress,
                "y": float(low["y"]) + (float(high["y"]) - float(low["y"])) * progress,
                "z": float(low["z"]) + (float(high["z"]) - float(low["z"])) * index / count,
            })
        points.append(dict(high))
        return points

    def _cell_display_z(self, room_id: int, x: float, y: float, z: float) -> float:
        geometry = self.pathfinder_stair_geometry
        if geometry is None:
            return z
        flight = geometry["flightByRoomId"].get(room_id)
        if flight is None:
            return z
        low = flight["_lowCenter"]
        high = flight["_highCenter"]
        dx = float(high["x"]) - float(low["x"])
        dy = float(high["y"]) - float(low["y"])
        length_squared = dx * dx + dy * dy
        if length_squared <= 1e-9:
            return z
        progress = max(0.0, min(1.0, (
            (x - float(low["x"])) * dx + (y - float(low["y"])) * dy
        ) / length_squared))
        count = int(flight["stepCount"])
        step_index = max(0, min(count, math.ceil(progress * count - 1e-9)))
        return float(flight["zMin"]) + (
            float(flight["zMax"]) - float(flight["zMin"])
        ) * step_index / count

    def _cells(self) -> list[_CellRecord]:
        records: list[_CellRecord] = []
        stair_room_ids = {
            int(room_id) for room_id in self.compiled.get("stairs", []) or []
        }
        floor_elevations = [float(layer.get("z", 0.0)) for layer in self.layers]
        for runtime in self.compiled.get("region_runtimes", []):
            if not isinstance(runtime, dict):
                continue
            region_id = str(runtime.get("region_id"))
            region_index = self.region_index.get(region_id, -1)
            room_id = int(runtime.get("room_id", -1))
            for cell in runtime.get("cells", []):
                if not isinstance(cell, dict):
                    continue
                z = float(cell.get("z", 0.0))
                x = float(cell.get("cx", 0.0))
                y = float(cell.get("cy", 0.0))
                records.append(_CellRecord(
                    index=len(records),
                    key=str(cell["key"]),
                    region_id=region_id,
                    region_index=region_index,
                    floor_id=self._floor_for_z(z),
                    c=int(cell["c"]),
                    r=int(cell["r"]),
                    x=x,
                    y=y,
                    z=z,
                    display_z=self._cell_display_z(room_id, x, y, z),
                    is_stair=(
                        room_id in stair_room_ids
                        or all(abs(z - elevation) > 1e-4 for elevation in floor_elevations)
                    ),
                ))
        return records

    def _matrix_indices(self) -> dict[str, list[list[int]]]:
        out: dict[str, list[list[int]]] = {}
        for block_id, block_grid in self.plan.block_grids.items():
            matrix: list[list[int]] = []
            for row in block_grid.cell_key_matrix:
                matrix.append([
                    self.cell_by_key[key].index
                    if key is not None and key in self.cell_by_key
                    else -1
                    for key in row
                ])
            out[str(block_id)] = matrix
        return out

    def _obstacles(self) -> list[dict[str, Any]]:
        seen: set[tuple[int, int, str]] = set()
        obstacles: list[dict[str, Any]] = []
        for overlay in self.compiled.get("obstacle_overlays", []) or []:
            if not isinstance(overlay, dict):
                continue
            for cell in overlay.get("cells", []) or []:
                if not isinstance(cell, dict):
                    continue
                z = float(cell.get("z", 0.0))
                floor_id = self._floor_for_z(z)
                position = (int(cell["c"]), int(cell["r"]), floor_id)
                if position in seen:
                    continue
                seen.add(position)
                obstacles.append({
                    "key": str(cell.get("key") or ""),
                    "x": float(cell.get("cx", 0.0)),
                    "y": float(cell.get("cy", 0.0)),
                    "z": z,
                    "c": position[0],
                    "r": position[1],
                    "floorId": floor_id,
                    "regionId": str(overlay.get("region_id") or ""),
                })
        return obstacles

    def _doors(self) -> list[dict[str, Any]]:
        source = self.wrapper.get("display_geometry")
        if not isinstance(source, dict):
            return []
        doors: list[dict[str, Any]] = []
        for item in source.get("doors", []) or []:
            if not isinstance(item, dict):
                continue
            raw_endpoints = item.get("endpoints")
            if not isinstance(raw_endpoints, list) or len(raw_endpoints) != 2:
                continue
            try:
                endpoints = [
                    {
                        "x": float(point["x"]),
                        "y": float(point["y"]),
                        "z": float(point["z"]),
                    }
                    for point in raw_endpoints
                    if isinstance(point, dict)
                ]
            except (KeyError, TypeError, ValueError):
                continue
            if len(endpoints) != 2:
                continue
            raw_center = item.get("center")
            if isinstance(raw_center, dict):
                try:
                    center = {
                        "x": float(raw_center["x"]),
                        "y": float(raw_center["y"]),
                        "z": float(raw_center["z"]),
                    }
                except (KeyError, TypeError, ValueError):
                    center = self._edge_center(endpoints)
            else:
                center = self._edge_center(endpoints)
            try:
                door_id = int(item["id"])
                node_id = int(item["node_id"])
                width = float(item["width"])
                from_room = int(item["from_room"])
                to_room = (
                    None if item.get("to_room") is None
                    else int(item["to_room"])
                )
            except (KeyError, TypeError, ValueError):
                continue
            doors.append({
                "id": door_id,
                "nodeId": node_id,
                "width": width,
                "fromRoom": from_room,
                "toRoom": to_room,
                "isExit": to_room is None,
                "floorId": self._floor_for_z(float(center["z"])),
                "center": center,
                "endpoints": endpoints,
            })
        return doors

    def _nodes(self) -> list[dict[str, Any]]:
        nodes: list[dict[str, Any]] = []
        for node in self.compiled.get("nodes", []):
            if not isinstance(node, dict):
                continue
            cell = self.cell_by_key.get(str(node.get("cell_key") or ""))
            z = cell.z if cell is not None else self._node_region_z(node)
            nodes.append({
                "id": str(node.get("id") or ""),
                "label": str(node.get("label") or node.get("id") or ""),
                "type": str(node.get("type") or "other"),
                "x": float(node.get("x", cell.x if cell else 0.0)),
                "y": float(node.get("y", cell.y if cell else 0.0)),
                "z": z,
                "floorId": self._floor_for_z(z),
                "cellIndex": cell.index if cell is not None else None,
            })
        return nodes

    def _node_region_z(self, node: dict[str, Any]) -> float:
        region_ids = {str(item) for item in node.get("region_ids", []) or []}
        for cell in self.cells:
            if cell.region_id in region_ids:
                return cell.z
        return float(self.layers[0].get("z", 0.0))

    def _vertical_connectors(self, scene_nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
        scene_node_by_id = {node["id"]: node for node in scene_nodes}
        source_node_by_id = {
            str(node.get("id")): node
            for node in self.compiled.get("nodes", [])
            if isinstance(node, dict)
        }
        room_id_by_region = {
            str(region.get("id")): int(region.get("room_id"))
            for region in self.compiled.get("regions", [])
            if isinstance(region, dict) and region.get("room_id") is not None
        }
        stair_room_ids = {
            int(room_id) for room_id in self.compiled.get("stairs", []) or []
        }
        allow_stair_landing_endpoint = (
            self.wrapper.get("source", {}).get("source_kind") == "pathfinder_txt"
        )
        connectors: list[dict[str, Any]] = []
        stair_number = 0
        for edge in self.compiled.get("edges", []):
            if not isinstance(edge, dict):
                continue
            first = scene_node_by_id.get(str(edge.get("from_node_id")))
            second = scene_node_by_id.get(str(edge.get("to_node_id")))
            if first is None or second is None or first["floorId"] == second["floorId"]:
                continue
            source_nodes = [
                source_node_by_id.get(str(edge.get("from_node_id")), {}),
                source_node_by_id.get(str(edge.get("to_node_id")), {}),
            ]
            endpoint_room_ids = [
                {
                    room_id_by_region[region_id]
                    for region_id in (node.get("region_ids", []) or [])
                    if region_id in room_id_by_region
                }
                for node in source_nodes
            ]
            endpoint_matches = [
                bool(room_ids & stair_room_ids) for room_ids in endpoint_room_ids
            ]
            is_stair_link = (
                any(endpoint_matches)
                if allow_stair_landing_endpoint
                else all(endpoint_matches)
            )
            if not is_stair_link:
                continue
            stair_number += 1
            label = f"楼梯 {stair_number:02d}"
            lower, upper = sorted(
                (first, second),
                key=lambda node: float(node["z"]),
            )
            connectors.append({
                "id": str(edge.get("id") or f"vertical-{len(connectors) + 1}"),
                "label": label,
                "type": "stair",
                "distance": float(edge.get("distance") or 0.0),
                "from": {
                    "nodeId": lower["id"],
                    "floorId": lower["floorId"],
                    "x": lower["x"],
                    "y": lower["y"],
                    "z": lower["z"],
                },
                "to": {
                    "nodeId": upper["id"],
                    "floorId": upper["floorId"],
                    "x": upper["x"],
                    "y": upper["y"],
                    "z": upper["z"],
                },
            })
        return connectors

    def _stair_routes(self) -> list[dict[str, Any]]:
        if self.wrapper.get("source", {}).get("source_kind") != "pathfinder_txt":
            return []
        if self.pathfinder_stair_geometry is not None:
            routes = []
            for route in self.pathfinder_stair_geometry["routes"]:
                room_ids = set(route["roomIds"])
                routes.append({
                    "id": route["id"],
                    "label": route["label"],
                    "points": route["points"],
                    "flightIds": route["flightIds"],
                    "landingId": route["landingId"],
                    "cellIndices": sorted(
                        cell.index
                        for cell in self.cells
                        if any(
                            region["id"] == cell.region_id
                            and region.get("roomId") in room_ids
                            for region in self.regions
                        )
                    ),
                })
            return routes
        stair_cells = [cell for cell in self.cells if cell.is_stair]
        if not stair_cells:
            return []

        cells_by_position: dict[tuple[int, int], list[_CellRecord]] = defaultdict(list)
        all_cells_by_position: dict[tuple[int, int], list[_CellRecord]] = defaultdict(list)
        for cell in self.cells:
            all_cells_by_position[(cell.c, cell.r)].append(cell)
            if cell.is_stair:
                cells_by_position[(cell.c, cell.r)].append(cell)

        by_index = {cell.index: cell for cell in stair_cells}
        maximum_step = float(self.plan.grid_size) + 1e-5
        seen: set[int] = set()
        components: list[list[_CellRecord]] = []
        for seed in stair_cells:
            if seed.index in seen:
                continue
            stack = [seed]
            seen.add(seed.index)
            component: list[_CellRecord] = []
            while stack:
                current = stack.pop()
                component.append(current)
                for dc in (-1, 0, 1):
                    for dr in (-1, 0, 1):
                        for neighbor in cells_by_position.get(
                            (current.c + dc, current.r + dr),
                            [],
                        ):
                            if neighbor.index == current.index:
                                continue
                            if abs(neighbor.z - current.z) > maximum_step:
                                continue
                            if neighbor.index not in seen:
                                seen.add(neighbor.index)
                                stack.append(by_index[neighbor.index])
            components.append(component)

        floor_elevations = sorted(float(layer.get("z", 0.0)) for layer in self.layers)

        def endpoint_cells(
            component: list[_CellRecord],
            component_z: float,
            floor_z: float,
        ) -> list[_CellRecord]:
            candidates: dict[int, _CellRecord] = {}
            edge_cells = [
                cell for cell in component if abs(cell.z - component_z) <= 1e-5
            ]
            for edge_cell in edge_cells:
                for dc in (-1, 0, 1):
                    for dr in (-1, 0, 1):
                        for candidate in all_cells_by_position.get(
                            (edge_cell.c + dc, edge_cell.r + dr),
                            [],
                        ):
                            if candidate.is_stair:
                                continue
                            if abs(candidate.z - floor_z) <= 1e-4:
                                candidates[candidate.index] = candidate
            return list(candidates.values())

        routes: list[dict[str, Any]] = []
        ordered_components = sorted(
            components,
            key=lambda component: (
                sum(cell.x for cell in component) / len(component),
                sum(cell.y for cell in component) / len(component),
            ),
        )
        for route_index, component in enumerate(ordered_components, start=1):
            by_z: dict[float, list[_CellRecord]] = defaultdict(list)
            for cell in component:
                by_z[round(cell.z, 6)].append(cell)
            points = [
                {
                    "x": sum(cell.x for cell in cells) / len(cells),
                    "y": sum(cell.y for cell in cells) / len(cells),
                    "z": sum(cell.z for cell in cells) / len(cells),
                }
                for _, cells in sorted(by_z.items())
            ]
            minimum_z = min(cell.z for cell in component)
            maximum_z = max(cell.z for cell in component)
            lower_floor = max(
                (z for z in floor_elevations if z < minimum_z - 1e-5),
                default=minimum_z,
            )
            upper_floor = min(
                (z for z in floor_elevations if z > maximum_z + 1e-5),
                default=maximum_z,
            )
            for floor_z, component_z, at_start in (
                (lower_floor, minimum_z, True),
                (upper_floor, maximum_z, False),
            ):
                if abs(floor_z - component_z) <= 1e-5:
                    continue
                candidates = endpoint_cells(component, component_z, floor_z)
                edge = points[0] if at_start else points[-1]
                endpoint = {
                    "x": (
                        sum(cell.x for cell in candidates) / len(candidates)
                        if candidates else edge["x"]
                    ),
                    "y": (
                        sum(cell.y for cell in candidates) / len(candidates)
                        if candidates else edge["y"]
                    ),
                    "z": floor_z,
                }
                if at_start:
                    points.insert(0, endpoint)
                else:
                    points.append(endpoint)
            routes.append({
                "id": f"stair-route-{route_index}",
                "label": f"楼梯路径 {route_index:02d}",
                "points": points,
                "cellIndices": sorted(cell.index for cell in component),
            })
        return routes

    def _scene_payload(self) -> dict[str, Any]:
        cells = [
            {
                "index": cell.index,
                "key": cell.key,
                "regionId": cell.region_id,
                "regionIndex": cell.region_index,
                "floorId": cell.floor_id,
                "c": cell.c,
                "r": cell.r,
                "x": cell.x,
                "y": cell.y,
                "z": cell.z,
                "displayZ": cell.display_z,
                "isStair": cell.is_stair,
            }
            for cell in self.cells
        ]
        obstacles = self._obstacles()
        xs = [cell.x for cell in self.cells]
        ys = [cell.y for cell in self.cells]
        zs = [cell.z for cell in self.cells]
        floors = [
            {
                "id": str(layer["id"]),
                "name": str(layer.get("name") or layer["id"]),
                "z": float(layer.get("z", 0.0)),
            }
            for layer in self.layers
        ]
        nodes = self._nodes()
        doors = self._doors()
        vertical_connectors = self._vertical_connectors(nodes)
        stair_routes = self._stair_routes()
        source_grid_stair_geometry = (
            self.wrapper.get("source", {}).get("source_kind") == "pathfinder_txt"
            and any(cell.is_stair for cell in self.cells)
        )
        pathfinder_stair_geometry = self.pathfinder_stair_geometry is not None
        stair_flights = []
        stair_landings = []
        if self.pathfinder_stair_geometry is not None:
            stair_flights = [
                {
                    key: value
                    for key, value in flight.items()
                    if not key.startswith("_")
                }
                for flight in self.pathfinder_stair_geometry["flights"]
            ]
            stair_landings = [
                {
                    key: value
                    for key, value in landing.items()
                    if not key.startswith("_")
                }
                for landing in self.pathfinder_stair_geometry["landings"]
            ]
        map_name = Path(str(self.wrapper.get("map_name") or self.scenario.name)).stem
        display_name = f"{map_name} · {' / '.join(floor['name'] for floor in floors)}"
        return {
            "schema": "ntca.web-scene",
            "version": "1.0.0",
            "name": display_name,
            "gridSize": float(self.plan.grid_size),
            "floors": floors,
            "regions": self.regions,
            "cells": cells,
            "obstacles": obstacles,
            "nodes": nodes,
            "doors": doors,
            "verticalConnectors": vertical_connectors,
            "stairRoutes": stair_routes,
            "stairFlights": stair_flights,
            "stairLandings": stair_landings,
            "stairGeometry": (
                "pathfinder-source"
                if pathfinder_stair_geometry
                else "source-grid" if source_grid_stair_geometry else "synthetic"
            ),
            "bounds": {
                "minX": min(xs, default=0.0),
                "maxX": max(xs, default=0.0),
                "minY": min(ys, default=0.0),
                "maxY": max(ys, default=0.0),
                "minZ": min(zs, default=0.0),
                "maxZ": max(zs, default=0.0),
            },
            "stats": {
                "floors": len(floors),
                "regions": len(self.regions),
                "cells": len(cells),
                "obstacles": len(obstacles),
                "nodes": len(self.compiled.get("nodes", [])),
                "doors": len(doors),
                "edges": len(self.compiled.get("edges", [])),
                "verticalConnectors": len(vertical_connectors),
                "stairs": sum(
                    1 for connector in vertical_connectors
                    if connector["type"] == "stair"
                ),
                "stairSegments": len(self.compiled.get("stairs", []) or []),
                "stairRoutes": len(stair_routes),
                "stairFlights": len(stair_flights),
                "stairLandings": len(stair_landings),
                "disabledElevators": len(self.disabled_elevator_edge_ids),
            },
            "evacuationPolicy": {
                "elevators": "disabled",
                "disabledEdgeCount": len(self.disabled_elevator_edge_ids),
            },
        }

    def run(
        self,
        *,
        count: int,
        seed: int,
        max_steps: int,
        seconds_per_step: float,
        parallel_workers: int,
    ) -> dict[str, Any]:
        from ntca_core.ca_simulation import spawn_parallel_random

        run_started = time.perf_counter()
        count = min(max(1, int(count)), self.settings.max_agents)
        agents = spawn_parallel_random(self.plan, count, seed)
        initial_index_by_agent = {
            int(agent.id): self.cell_by_key[agent.cell_key].index
            for agent in agents
            if agent.cell_key in self.cell_by_key
        }
        initial_indices = sorted(
            initial_index_by_agent.values()
        )
        initial_region_counts = Counter(
            self.cell_by_key[agent.cell_key].region_index
            for agent in agents
            if agent.cell_key in self.cell_by_key
        )
        requested_threads = max(1, int(parallel_workers))
        c_threads = min(requested_threads, self.max_c_threads)
        started = time.perf_counter()
        result = simulate_with_native_playback_engine(
            self.plan,
            agents,
            max_steps=max_steps,
            threads=c_threads,
            executable=self.c_engine_path,
        )
        adapter_seconds = max(0.0, time.perf_counter() - started)

        frames = [{
            "step": 0,
            "occupied": initial_indices,
            "active": len(agents),
            "evacuated": 0,
            "buffered": 0,
            "transfers": 0,
            "exits": 0,
            "regionOccupancy": self._compact_counts(initial_region_counts),
            "agentCells": [
                [agent_id, cell_index, cell_index]
                for agent_id, cell_index in sorted(initial_index_by_agent.items())
            ],
        }]
        previous_visual_index_by_agent = dict(initial_index_by_agent)
        max_native_step_distance = 0.0
        for native_frame in result.frames:
            occupied = sorted(
                self.cell_by_key[key].index
                for key in native_frame.occupied_cell_keys
                if key in self.cell_by_key
            )
            if len(occupied) != len(native_frame.occupied_cell_keys):
                raise ValueError(
                    f"C-v2 frame {native_frame.step} references an unknown cell"
                )

            agent_cells: list[list[int | None]] = []
            current_visual_index_by_agent: dict[int, int] = {}
            for state in native_frame.agents:
                if state.cell_key is not None:
                    cell = self.cell_by_key.get(state.cell_key)
                    if cell is None:
                        raise ValueError(
                            f"C-v2 frame {native_frame.step} agent "
                            f"{state.agent_id} references unknown cell {state.cell_key}"
                        )
                    physical_index: int | None = cell.index
                    visual_index = cell.index
                else:
                    source_key = state.buffer_source_cell_key
                    source = self.cell_by_key.get(source_key or "")
                    if source is None:
                        raise ValueError(
                            f"C-v2 frame {native_frame.step} buffered agent "
                            f"{state.agent_id} has no source-cell anchor"
                        )
                    physical_index = None
                    visual_index = source.index

                previous_visual_index = previous_visual_index_by_agent.get(
                    state.agent_id
                )
                if previous_visual_index is not None:
                    previous_cell = self.cells[previous_visual_index]
                    current_cell = self.cells[visual_index]
                    max_native_step_distance = max(
                        max_native_step_distance,
                        math.dist(
                            (
                                previous_cell.x,
                                previous_cell.y,
                                previous_cell.display_z,
                            ),
                            (
                                current_cell.x,
                                current_cell.y,
                                current_cell.display_z,
                            ),
                        ),
                    )
                current_visual_index_by_agent[state.agent_id] = visual_index
                agent_cells.append([
                    state.agent_id,
                    physical_index,
                    visual_index,
                ])

            frames.append({
                "step": native_frame.step,
                "occupied": occupied,
                "active": native_frame.active,
                "evacuated": native_frame.evacuated,
                "buffered": native_frame.buffered,
                "transfers": native_frame.transfers,
                "exits": native_frame.exits,
                "regionOccupancy": self._region_counts_from_occupied(occupied),
                "agentCells": agent_cells,
            })
            previous_visual_index_by_agent = current_visual_index_by_agent

        events = self._events(frames)
        payload = {
            "schema": "ntca.playback",
            "version": "1.0.0",
            "sceneVersion": self.scene["version"],
            "engine": "C-NTCA",
            "trackingMode": "engine-native",
            "seed": seed,
            "secondsPerStep": float(seconds_per_step),
            "initialCount": len(agents),
            "steps": int(result.steps),
            "evacTimeSteps": int(result.evac_time),
            "evacTimeSeconds": (
                None
                if int(result.evac_time) < 0
                else int(result.evac_time) * float(seconds_per_step)
            ),
            "complete": bool(frames and frames[-1]["active"] == 0),
            "frames": frames,
            "events": events,
            "summary": {
                **copy.deepcopy(result.summary),
                "adapterSeconds": adapter_seconds,
                "requestedCThreads": requested_threads,
                "availableCThreads": self.max_c_threads,
                "onlineCpuCount": self.online_cpu_count,
                "displayTrackingFallbackMatches": 0,
                "displayTrackingRespawnedTracks": 0,
                "displayTrackingAdjacentHandoffs": 0,
                "displayTrackingMaxStepMeters": max_native_step_distance,
            },
        }
        payload["summary"]["totalRunSeconds"] = max(
            0.0, time.perf_counter() - run_started
        )
        return payload

    def _region_counts_from_occupied(
        self,
        occupied_indices: list[int],
    ) -> list[list[int]]:
        return self._compact_counts(Counter(
            self.cells[index].region_index
            for index in occupied_indices
            if 0 <= index < len(self.cells)
        ))

    @staticmethod
    def _compact_counts(counts: Counter[int]) -> list[list[int]]:
        return sorted([
            [int(region_index), int(count)]
            for region_index, count in counts.items()
            if region_index >= 0 and count > 0
        ])

    def _events(self, frames: list[dict[str, Any]]) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        first_exit = next((frame for frame in frames if frame["evacuated"] > 0), None)
        if first_exit is not None:
            events.append({
                "type": "first-exit",
                "step": first_exit["step"],
                "label": "首人疏散",
            })
        peak_buffer = max(frames, key=lambda frame: frame["buffered"], default=None)
        if peak_buffer is not None and peak_buffer["buffered"] > 0:
            events.append({
                "type": "peak-buffer",
                "step": peak_buffer["step"],
                "label": f"缓存峰值 {peak_buffer['buffered']} 人",
            })
        complete = next((frame for frame in frames if frame["active"] == 0), None)
        if complete is not None:
            events.append({
                "type": "complete",
                "step": complete["step"],
                "label": "疏散完成",
            })
        return sorted(events, key=lambda event: int(event["step"]))
