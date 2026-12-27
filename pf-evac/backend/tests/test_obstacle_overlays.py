from types import SimpleNamespace

from api.schemas import (
    CompiledConnectorOut,
    CompiledRegionCellOut,
    CompiledRegionOut,
    CompiledRegionRuntimeOut,
)
from pf_evac.network_construction.compiler import (
    _apply_obstacle_overlays,
    _overlay_parent_candidates,
)


def _cell(key: str, c: int, r: int, z: float, room_id: int):
    return SimpleNamespace(
        key=key,
        c=c,
        r=r,
        cx=c + 0.5,
        cy=r + 0.5,
        z=z,
        room_id=room_id,
    )


def _region(region_id: str, room_id: int) -> CompiledRegionOut:
    return CompiledRegionOut(
        id=region_id,
        label=region_id,
        room_id=room_id,
        grid_size=0.5,
        source="room",
        cell_count=1,
    )


def _runtime(region_id: str, room_id: int, cell) -> CompiledRegionRuntimeOut:
    return CompiledRegionRuntimeOut(
        region_id=region_id,
        room_id=room_id,
        grid_size=0.5,
        origin_c=cell.c,
        origin_r=cell.r,
        cols=1,
        rows=1,
        walkable_matrix=[[0]],
        cell_key_matrix=[[cell.key]],
        cell_count=1,
        cell_keys=[cell.key],
        cells=[CompiledRegionCellOut(
            key=cell.key,
            c=cell.c,
            r=cell.r,
            local_c=0,
            local_r=0,
            cx=cell.cx,
            cy=cell.cy,
            z=cell.z,
        )],
    )


def _connector(region_id: str, cell_key: str) -> CompiledConnectorOut:
    return CompiledConnectorOut(
        id=f"connector:{region_id}",
        node_id="door:1",
        node_type="shared",
        region_id=region_id,
        role="transfer",
        cell_keys=[cell_key],
        anchor_cell_key=cell_key,
        cell_count=1,
        capacity_per_step=1,
    )


def test_overlay_parent_candidates_ignore_matching_xy_on_another_floor() -> None:
    lower = _cell("10,20,1", 10, 20, 0.0, 1)
    upper_obstacle = _cell("10,20,2", 10, 20, 3.0, 2)

    parent_region_id, parent_keys = _overlay_parent_candidates(
        [upper_obstacle],
        {"room:1": [lower], "room:2": [upper_obstacle]},
        {"room:1"},
    )

    assert parent_region_id is None
    assert parent_keys == {}


def test_overlay_parent_candidates_accept_small_same_surface_z_variance() -> None:
    parent = _cell("10,20,1", 10, 20, 3.0, 1)
    obstacle = _cell("10,20,2", 10, 20, 3.05, 2)

    parent_region_id, parent_keys = _overlay_parent_candidates(
        [obstacle],
        {"room:1": [parent], "room:2": [obstacle]},
        {"room:1"},
    )

    assert parent_region_id == "room:1"
    assert parent_keys == {"room:1": [parent.key]}


def test_same_floor_obstacle_topology_overlap_emits_warning() -> None:
    parent = _cell("10,20,1", 10, 20, 0.0, 1)
    obstacle = _cell("10,20,2", 10, 20, 0.0, 2)
    issues = []

    regions, runtimes, _cells, _nodes, overlays = _apply_obstacle_overlays(
        [_region("room:1", 1), _region("room:2", 2)],
        [_runtime("room:1", 1, parent), _runtime("room:2", 2, obstacle)],
        {"room:1": [parent], "room:2": [obstacle]},
        [],
        [],
        [_connector("room:1", parent.key)],
        issues,
    )

    assert [region.id for region in regions] == ["room:1"]
    assert runtimes[0].cell_keys == [parent.key]
    assert overlays[0].protected_cell_count == 1
    assert issues[0].code == "OBSTACLE_TOPOLOGY_CELL_CONFLICT"
    assert issues[0].severity == "warning"
