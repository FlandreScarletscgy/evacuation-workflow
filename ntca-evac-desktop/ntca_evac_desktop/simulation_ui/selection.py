from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable


@dataclass(frozen=True)
class SelectedTopologyObject:
    kind: str
    object_id: str
    cell_key: str


def select_topology_object_at_cell(
    compiled: dict[str, Any],
    cell_key: str,
    *,
    visible_cell_keys: Iterable[str] | None = None,
) -> SelectedTopologyObject | None:
    hits = topology_objects_for_cell(
        compiled,
        cell_key,
        visible_cell_keys=visible_cell_keys,
    )
    return hits[0] if hits else None


def topology_objects_for_cell(
    compiled: dict[str, Any],
    cell_key: str,
    *,
    visible_cell_keys: Iterable[str] | None = None,
) -> list[SelectedTopologyObject]:
    key = str(cell_key)
    if visible_cell_keys is not None and key not in {str(item) for item in visible_cell_keys}:
        return []
    hits: list[SelectedTopologyObject] = []
    hits.extend(_node_hits(compiled, key))
    hits.extend(_connector_hits(compiled, key))
    hits.extend(_edge_hits(compiled, key))
    return hits


def _node_hits(compiled: dict[str, Any], cell_key: str) -> list[SelectedTopologyObject]:
    hits: list[SelectedTopologyObject] = []
    for node in compiled.get("nodes", []) or []:
        if not isinstance(node, dict) or str(node.get("cell_key")) != cell_key:
            continue
        node_id = node.get("id")
        if node_id is not None:
            hits.append(SelectedTopologyObject("node", str(node_id), cell_key))
    return hits


def _connector_hits(compiled: dict[str, Any], cell_key: str) -> list[SelectedTopologyObject]:
    hits: list[SelectedTopologyObject] = []
    for connector in compiled.get("connectors", []) or []:
        if not isinstance(connector, dict):
            continue
        connector_id = connector.get("id")
        if connector_id is None or cell_key not in {str(key) for key in connector.get("cell_keys", []) or []}:
            continue
        hits.append(SelectedTopologyObject("connector", str(connector_id), cell_key))
    return hits


def _edge_hits(compiled: dict[str, Any], cell_key: str) -> list[SelectedTopologyObject]:
    hits: list[SelectedTopologyObject] = []
    for edge in compiled.get("edges", []) or []:
        if not isinstance(edge, dict) or not _edge_has_cell(edge, cell_key):
            continue
        edge_id = edge.get("id")
        if edge_id is not None:
            hits.append(SelectedTopologyObject("edge", str(edge_id), cell_key))
    return hits


def _edge_has_cell(edge: dict[str, Any], cell_key: str) -> bool:
    for segment in edge.get("segments", []) or []:
        if not isinstance(segment, dict):
            continue
        if cell_key in {str(key) for key in segment.get("cell_keys", []) or []}:
            return True
    return False
