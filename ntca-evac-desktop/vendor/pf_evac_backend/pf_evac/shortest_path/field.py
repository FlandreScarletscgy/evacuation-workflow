"""Build weighted static distance fields and ordered move options for each block."""

from __future__ import annotations

import heapq
import math

from pf_evac.data_structure import CellAction


def _build_static_fields(
    cell_keys_by_block: dict[str, list[str]],
    neighbors: dict[str, list[tuple[str, float]]],
    cell_actions: dict[str, CellAction],
) -> dict[str, dict[str, float]]:
    targets_by_block: dict[str, list[str]] = {}
    for action in cell_actions.values():
        targets_by_block.setdefault(action.block_id, []).append(action.target_cell_key)

    fields: dict[str, dict[str, float]] = {}
    for block_id, cell_keys in cell_keys_by_block.items():
        targets = targets_by_block.get(block_id, [])
        field = {key: float("inf") for key in cell_keys}
        heap: list[tuple[float, str]] = []
        for key in targets:
            if key not in field:
                continue
            field[key] = 0.0
            heapq.heappush(heap, (0.0, key))
        while heap:
            dist, key = heapq.heappop(heap)
            if dist > field[key]:
                continue
            for nkey, step in neighbors.get(key, []):
                ndist = dist + step
                if ndist >= field.get(nkey, float("inf")):
                    continue
                field[nkey] = ndist
                heapq.heappush(heap, (ndist, nkey))
        fields[block_id] = field
    return fields

def _build_move_options(
    cell_keys_by_block: dict[str, list[str]],
    neighbors: dict[str, list[tuple[str, float]]],
    fields: dict[str, dict[str, float]],
) -> dict[str, tuple[tuple[str, ...], ...]]:
    options: dict[str, tuple[tuple[str, ...], ...]] = {}
    for block_id, cell_keys in cell_keys_by_block.items():
        field = fields.get(block_id, {})
        for key in cell_keys:
            current_dist = field.get(key, float("inf"))
            if math.isinf(current_dist):
                options[key] = ()
                continue
            grouped: dict[float, list[str]] = {}
            for nkey, _step_cost in neighbors.get(key, []):
                ndist = field.get(nkey, float("inf"))
                if ndist < current_dist:
                    grouped.setdefault(ndist, []).append(nkey)
            options[key] = tuple(
                tuple(grouped[dist]) for dist in sorted(grouped)
            )
    return options


_build_region_distance_fields = _build_static_fields
