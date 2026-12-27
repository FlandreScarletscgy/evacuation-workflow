from __future__ import annotations

from typing import Any

from .block_labels import format_block_name_from_compiled
from .selection import SelectedTopologyObject


EMPTY_SELECTION_INFO = {
    "selected_kind": "-",
    "selected_id": "-",
    "selected_label": "-",
    "selected_cell": "-",
    "selected_block": "-",
}


def build_selection_info_values(
    compiled: dict[str, Any],
    selected: SelectedTopologyObject | None,
) -> dict[str, object]:
    if selected is None:
        return dict(EMPTY_SELECTION_INFO)

    item = _object_payload(compiled, selected)
    return {
        "selected_kind": selected.kind,
        "selected_id": selected.object_id,
        "selected_label": _label_for_selection(selected, item),
        "selected_cell": selected.cell_key,
        "selected_block": _block_for_selection(compiled, selected, item),
    }


def _object_payload(
    compiled: dict[str, Any],
    selected: SelectedTopologyObject,
) -> dict[str, Any] | None:
    key = "id"
    collection_name = {
        "node": "nodes",
        "edge": "edges",
        "connector": "connectors",
    }.get(selected.kind)
    if collection_name is None:
        return None
    for item in compiled.get(collection_name, []) or []:
        if isinstance(item, dict) and str(item.get(key)) == selected.object_id:
            return item
    return None


def _label_for_selection(
    selected: SelectedTopologyObject,
    item: dict[str, Any] | None,
) -> str:
    if item is None:
        return "-"
    if selected.kind == "edge":
        return f"{item.get('from_node_id', '-')} -> {item.get('to_node_id', '-')}"
    if selected.kind == "connector":
        return str(item.get("node_id") or selected.object_id)
    return str(item.get("label") or selected.object_id)


def _block_for_selection(
    compiled: dict[str, Any],
    selected: SelectedTopologyObject,
    item: dict[str, Any] | None,
) -> str:
    if item is None:
        return "-"
    if selected.kind == "connector":
        region_id = item.get("region_id")
        return format_block_name_from_compiled(compiled, region_id) if region_id else "-"
    region_ids = item.get("region_ids")
    if isinstance(region_ids, list) and region_ids:
        return ", ".join(format_block_name_from_compiled(compiled, region_id) for region_id in region_ids)
    return "-"
