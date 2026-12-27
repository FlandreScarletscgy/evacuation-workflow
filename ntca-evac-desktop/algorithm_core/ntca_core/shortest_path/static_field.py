"""构建 Block 内静态距离场和候选移动序列。"""

from __future__ import annotations

import heapq
import math

from ntca_core.data_structure import CellAction, EvacBlock


def _build_static_fields(
    cell_keys_by_block: dict[str, list[str]],
    neighbors: dict[str, list[tuple[str, float]]],
    cell_actions: dict[str, CellAction],
) -> dict[str, dict[str, float]]:
    """从每个 Block 的动作格反向扩散，得到局部静态场。"""
    targets_by_block: dict[str, list[str]] = {}
    for action in cell_actions.values():
        targets_by_block.setdefault(action.block_id, []).append(action.target_cell_key)

    fields: dict[str, dict[str, float]] = {}
    for block_id, cell_keys in cell_keys_by_block.items():
        targets = targets_by_block.get(block_id, [])
        field = {key: float("inf") for key in cell_keys}
        heap: list[tuple[float, str]] = []
        # 从动作格点反向扩散，得到每个格点到下游目标的距离。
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
    """把静态场转换为移动候选，候选按更接近目标的距离分组。"""
    options: dict[str, tuple[tuple[str, ...], ...]] = {}
    for block_id, cell_keys in cell_keys_by_block.items():
        field = fields.get(block_id, {})
        for key in cell_keys:
            current_dist = field.get(key, float("inf"))
            if math.isinf(current_dist):
                options[key] = ()
                continue
            grouped: dict[float, list[str]] = {}
            # 只允许人员走向静态场值更小的邻居。
            for nkey, _step_cost in neighbors.get(key, []):
                ndist = field.get(nkey, float("inf"))
                if ndist < current_dist:
                    grouped.setdefault(ndist, []).append(nkey)
            options[key] = tuple(
                tuple(grouped[dist]) for dist in sorted(grouped)
            )
    return options


def _build_paper_move_options(
    blocks: dict[str, EvacBlock],
    neighbors: dict[str, list[tuple[str, float]]],
    fields: dict[str, dict[str, float]],
    sensitivity: float,
    stair_alpha: float,
) -> tuple[
    dict[str, tuple[tuple[str, ...], ...]],
    dict[str, tuple[tuple[float, ...], ...]],
]:
    """Build one weighted candidate group per cell for the paper rules."""

    options: dict[str, tuple[tuple[str, ...], ...]] = {}
    weights: dict[str, tuple[tuple[float, ...], ...]] = {}
    for block in blocks.values():
        field = fields.get(block.id, {})
        for key in block.cell_keys:
            candidates = [neighbor for neighbor, _step in neighbors.get(key, [])]
            if block.kind == "stair":
                cell = block.cells[key]
                candidates = [
                    neighbor
                    for neighbor in candidates
                    if block.cells[neighbor].local_r - cell.local_r == block.stair_direction
                ]
                raw = [
                    1.0 / 3.0 - stair_alpha * (block.cells[neighbor].local_c - cell.local_c) * block.stair_direction
                    for neighbor in candidates
                ]
            else:
                current = field.get(key, math.inf)
                candidates = [
                    neighbor
                    for neighbor in candidates
                    if field.get(neighbor, math.inf) < current
                ]
                if candidates:
                    minimum = min(field[neighbor] for neighbor in candidates)
                    raw = [math.exp(-sensitivity * (field[neighbor] - minimum)) for neighbor in candidates]
                else:
                    raw = []
            if not candidates:
                options[key], weights[key] = (), ()
                continue
            total = math.fsum(raw)
            normalized = [value / total for value in raw] if total > 0.0 else [1.0 / len(raw)] * len(raw)
            options[key] = (tuple(candidates),)
            weights[key] = (tuple(normalized),)
    return options, weights


_build_region_distance_fields = _build_static_fields
