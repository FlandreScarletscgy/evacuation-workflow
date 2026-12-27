from __future__ import annotations

from typing import Any

from .block_labels import format_block_name_from_plan
from .selection import SelectedTopologyObject


EMPTY_BLOCK_COUNT_INFO = {
    "block_count_block": "-",
    "block_original_count": "-",
    "block_effective_count": "-",
    "block_override_count": "-",
    "block_override_entry": "",
}


def build_block_count_info_values(
    *,
    block_id: str | None,
    source_agents: list[Any],
    agents: list[Any],
    block_overrides: dict[str, int],
    plan: Any | None = None,
) -> dict[str, object]:
    if not block_id:
        return dict(EMPTY_BLOCK_COUNT_INFO)

    block_id = str(block_id)
    overrides = {str(key): max(0, int(value)) for key, value in (block_overrides or {}).items()}
    source_count = _count_agents_in_block(source_agents, block_id)
    current_count = _count_agents_in_block(agents, block_id)
    has_source_count = bool(source_agents)
    has_override = block_id in overrides
    effective_count = overrides[block_id] if has_override else current_count
    if not has_override and not agents and has_source_count:
        effective_count = source_count

    return {
        "block_count_block": format_block_name_from_plan(plan, block_id) if plan is not None else block_id,
        "block_original_count": source_count if has_source_count else "-",
        "block_effective_count": effective_count,
        "block_override_count": overrides[block_id] if has_override else "-",
        "block_override_entry": str(effective_count),
    }


def selected_block_id_from_topology(
    compiled: dict[str, Any],
    selected: SelectedTopologyObject | None,
) -> str | None:
    if selected is None:
        return None
    item = _object_payload(compiled, selected)
    if item is not None:
        if selected.kind == "connector":
            block_id = item.get("region_id")
            if block_id:
                return str(block_id)
        region_ids = item.get("region_ids")
        if isinstance(region_ids, list) and region_ids:
            return str(region_ids[0])
    return selected_block_id_from_cell_key(selected.cell_key)


def selected_block_id_from_cell_key(cell_key: str | None) -> str | None:
    parts = str(cell_key or "").split(",")
    if len(parts) < 3:
        return None
    raw = parts[2].strip()
    if not raw:
        return None
    return raw if raw.startswith("room:") else f"room:{raw}"


def _count_agents_in_block(agents: list[Any], block_id: str) -> int:
    count = 0
    for agent in agents or []:
        if str(getattr(agent, "region_id", "")) == block_id:
            count += 1
    return count


def _object_payload(
    compiled: dict[str, Any],
    selected: SelectedTopologyObject,
) -> dict[str, Any] | None:
    collection_name = {
        "node": "nodes",
        "edge": "edges",
        "connector": "connectors",
    }.get(selected.kind)
    if collection_name is None:
        return None
    for item in compiled.get(collection_name, []) or []:
        if isinstance(item, dict) and str(item.get("id")) == selected.object_id:
            return item
    return None
