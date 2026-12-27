"""Connect-grid, buffer-grid, and cell-action domain models."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, init=False)
class ConnectGrid:
    id: str
    node_id: str
    node_type: str
    block_id: str
    role: str
    cell_keys: tuple[str, ...]
    capacity_per_step: int
    buffer_cell_keys: tuple[str, ...] = ()

    def __init__(
        self,
        id: str,
        node_id: str,
        node_type: str,
        region_id: str | None = None,
        role: str = "",
        cell_keys: tuple[str, ...] = (),
        capacity_per_step: int = 1,
        buffer_cell_keys: tuple[str, ...] = (),
        *,
        block_id: str | None = None,
    ) -> None:
        resolved_block_id = block_id if block_id is not None else region_id
        if resolved_block_id is None:
            raise TypeError("ConnectGrid requires block_id")
        object.__setattr__(self, "id", id)
        object.__setattr__(self, "node_id", node_id)
        object.__setattr__(self, "node_type", node_type)
        object.__setattr__(self, "block_id", resolved_block_id)
        object.__setattr__(self, "role", role)
        object.__setattr__(self, "cell_keys", cell_keys)
        object.__setattr__(self, "capacity_per_step", capacity_per_step)
        object.__setattr__(self, "buffer_cell_keys", buffer_cell_keys)

    @property
    def region_id(self) -> str:
        return self.block_id


@dataclass(frozen=True)
class BufferGrid:
    id: str
    action_id: str
    node_id: str
    upstream_block_id: str
    downstream_block_id: str | None
    source_cell_keys: tuple[str, ...]
    entry_cell_keys: tuple[str, ...]
    capacity_per_step: int
    upstream_connector_id: str | None = None
    downstream_connector_id: str | None = None

    @property
    def slot_count(self) -> int:
        return max(len(self.source_cell_keys), len(self.entry_cell_keys))


@dataclass(frozen=True, init=False)
class CellAction:
    id: str
    kind: str
    edge_id: str
    block_id: str
    target_cell_key: str
    downstream_node_id: str
    downstream_distance: float
    entry_cell_key: str | None = None
    target_cell_keys: tuple[str, ...] = ()
    entry_cell_keys: tuple[str, ...] = ()
    capacity_per_step: int = 1

    def __init__(
        self,
        id: str,
        kind: str,
        edge_id: str,
        region_id: str | None = None,
        target_cell_key: str = "",
        downstream_node_id: str = "",
        downstream_distance: float = 0.0,
        entry_cell_key: str | None = None,
        target_cell_keys: tuple[str, ...] = (),
        entry_cell_keys: tuple[str, ...] = (),
        capacity_per_step: int = 1,
        *,
        block_id: str | None = None,
    ) -> None:
        resolved_block_id = block_id if block_id is not None else region_id
        if resolved_block_id is None:
            raise TypeError("CellAction requires block_id")
        object.__setattr__(self, "id", id)
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "edge_id", edge_id)
        object.__setattr__(self, "block_id", resolved_block_id)
        object.__setattr__(self, "target_cell_key", target_cell_key)
        object.__setattr__(self, "downstream_node_id", downstream_node_id)
        object.__setattr__(self, "downstream_distance", downstream_distance)
        object.__setattr__(self, "entry_cell_key", entry_cell_key)
        object.__setattr__(self, "target_cell_keys", target_cell_keys)
        object.__setattr__(self, "entry_cell_keys", entry_cell_keys)
        object.__setattr__(self, "capacity_per_step", capacity_per_step)

    @property
    def region_id(self) -> str:
        return self.block_id


ParallelConnector = ConnectGrid
DirectedSegmentAction = CellAction
