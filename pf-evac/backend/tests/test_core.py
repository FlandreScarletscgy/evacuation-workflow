"""核心层正确性测试 —— 用论文参考地图断言。

覆盖：解析 / 转格子 / 距离场 / 几何工具。
运行：cd backend && python3 -m pytest tests/ -v
"""
from __future__ import annotations

from pathlib import Path

import pytest

from pf_core import (
    build_bfs_graph,
    build_distance_field,
    build_grid,
    parse_file,
    parse_pathfinder,
)
from pf_core.distance import DistanceField
from pf_core.geometry import (
    is_point_in_triangle,
    dist_to_segment_squared,
    polygon_area_centroid,
)
from pf_core.grid import GridCell, GridResult
from pf_core.model import Door, DoorCenter, MapModel
from pf_core.simulation import spawn_random

DATA = Path(__file__).resolve().parent.parent.parent / "data" / "一教一层0616.txt"


@pytest.fixture(scope="module")
def model():
    assert DATA.exists(), f"测试地图缺失: {DATA}"
    return parse_file(str(DATA))


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------

def test_entity_counts(model):
    """实体计数必须与参考地图文件吻合。"""
    s = model.stats()
    assert s["verts"] == 571
    assert s["nodes"] == 209
    assert s["navmesh"] == 1032
    assert s["doors"] == 69
    assert s["edges"] == 648
    assert s["floors"] == 1
    assert s["occupants"] == 0
    assert s["node_colors"] == 140


def test_version(model):
    assert model.version == 8


def test_doors_classification(model):
    """10 出口门 + 59 内部门。"""
    assert len(model.exit_doors()) == 10
    assert len(model.interior_doors()) == 59


def test_door_width_preserved(model):
    """门宽必须保留（React 版丢弃了）。"""
    d0 = next(d for d in model.doors if d.id == 0)
    assert d0.width == pytest.approx(1.0, abs=0.01)
    assert d0.n1 == 182 and d0.n2 == 38


def test_node_room_idx_preserved(model):
    """[nodes] 的 room_idx 必须保留（React 版只取 name）。"""
    n0 = model.nodes[0]
    assert n0.name == "Room08"
    assert n0.room_idx == 0
    door_node = next(node for node in model.nodes.values() if node.is_door_node)
    assert door_node.is_door_node


def test_occupant_coords_parser():
    """人员坐标解析正确。"""
    model = parse_pathfinder(
        '[occupants]\n'
        '7: {"name":"P7","loc":"8.0 2.0 0.0","profile":1,"behavior":0}\n'
    )
    occ = model.occupants[0]
    assert occ.id == 7
    assert occ.x == pytest.approx(8.0, abs=0.01)
    assert occ.y == pytest.approx(2.0, abs=0.01)
    assert occ.behavior == 0


def test_node_colors_rgba(model):
    """房间颜色为 4 元组 RGBA，值域 [0,1]。"""
    c0 = model.node_colors[0]
    assert len(c0) == 4
    assert all(0.0 <= v <= 1.0 for v in c0)


def test_params_parsed(model):
    """仿真参数解析（论文标定基准）。"""
    assert "density_max" in model.params
    assert model.params["density_max"] == "1.88"
    assert model.params["max_time"] == "3600.0"


def test_centers_computed(model):
    """房间中心与门中心已预计算。"""
    assert len(model.node_centers) > 0
    assert len(model.door_centers) == 69


# ---------------------------------------------------------------------------
# 转格子
# ---------------------------------------------------------------------------

def test_grid_generation(model):
    grid = build_grid(model, 1.0)
    assert grid.cells, "转格子结果不应为空"
    assert len(grid.cells) == 2410
    # 单元中心公式 cx = c*size + size/2
    cell = grid.cells[0]
    assert cell.cx == pytest.approx(cell.c * 1.0 + 0.5)
    assert cell.cy == pytest.approx(cell.r * 1.0 + 0.5)


def test_grid_dedup(model):
    """key 三段去重，无重复。"""
    grid = build_grid(model, 1.0)
    keys = [c.key for c in grid.cells]
    assert len(keys) == len(set(keys))


def test_grid_size_scaling(model):
    """更小的网格 → 更多单元。"""
    g1 = build_grid(model, 1.0)
    g2 = build_grid(model, 0.5)
    assert len(g2.cells) > len(g1.cells)


def test_grid_invalid_size(model):
    with pytest.raises(ValueError):
        build_grid(model, 0.0)


def test_spawn_random_allows_more_agents_than_reachable_cells():
    grid = GridResult(
        cells=[
            GridCell(c=0, r=0, cx=0.5, cy=0.5, z=0.0, room_id=1),
            GridCell(c=1, r=0, cx=1.5, cy=0.5, z=0.0, room_id=1),
        ],
        grid_size=1.0,
    )
    dist = DistanceField(
        field={cell.key: float(index) for index, cell in enumerate(grid.cells)},
        max_distance=1.0,
        grid_size=1.0,
    )

    agents = spawn_random(grid, dist, count=5, seed=1)

    assert len(agents) == 5
    assert len({agent.key for agent in agents}) < len(agents)


# ---------------------------------------------------------------------------
# 距离场
# ---------------------------------------------------------------------------

def test_distance_field(model):
    grid = build_grid(model, 1.0)
    df = build_distance_field(model, grid)
    assert df.field, "距离场不应为空"
    assert df.max_distance > 0
    assert df.max_distance == pytest.approx(33.0)
    assert df.max_distance == pytest.approx(max(df.steps.values()) * grid.grid_size)
    assert all(
        distance == pytest.approx(df.steps[key] * grid.grid_size)
        for key, distance in df.field.items()
    )
    assert df.graph is not None
    assert set(df.graph.exit_seed_keys).issubset(df.field)
    # 距离值非负
    assert all(v >= 0 for v in df.field.values())


def test_distance_field_reachable(model):
    """可达单元数应为正且不超过总格数。"""
    grid = build_grid(model, 1.0)
    df = build_distance_field(model, grid)
    assert 0 < len(df.field) <= len(grid.cells)


def test_bfs_graph_reuses_door_jumps_as_unweighted_neighbors():
    model = MapModel()
    model.doors = [
        Door(id=0, door_node_id=100, width=1.0, n1=2, n2=None),
        Door(id=1, door_node_id=101, width=1.0, n1=1, n2=2),
    ]
    model.door_centers = {
        100: DoorCenter(door_node_id=100, x=3.5, y=0.5, z=0.0),
        101: DoorCenter(door_node_id=101, x=1.5, y=0.5, z=0.0),
    }
    grid = GridResult(
        grid_size=1.0,
        cells=[
            GridCell(c=0, r=0, cx=0.5, cy=0.5, z=0.0, room_id=1),
            GridCell(c=1, r=0, cx=1.5, cy=0.5, z=0.0, room_id=1),
            GridCell(c=2, r=0, cx=2.5, cy=0.5, z=0.0, room_id=2),
            GridCell(c=3, r=0, cx=3.5, cy=0.5, z=0.0, room_id=2),
        ],
    )

    graph = build_bfs_graph(model, grid)
    assert "2,0,2" in graph.door_jump_neighbors["1,0,1"]
    assert "2,0,2" in graph.neighbors["1,0,1"]

    df = build_distance_field(model, grid, graph)
    assert df.steps["1,0,1"] == 1
    assert df.field["1,0,1"] == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# 几何工具
# ---------------------------------------------------------------------------

def test_point_in_triangle():
    # 单位直角三角形 (0,0)(1,0)(0,1)
    assert is_point_in_triangle(0.25, 0.25, 0, 0, 1, 0, 0, 1)
    assert not is_point_in_triangle(0.9, 0.9, 0, 0, 1, 0, 0, 1)
    # 退化三角形返回 False，不抛异常
    assert not is_point_in_triangle(0.5, 0.5, 0, 0, 1, 1, 2, 2)


def test_dist_to_segment():
    # 点 (0,1) 到线段 (0,0)-(2,0) 的距离平方 = 1
    assert dist_to_segment_squared(0, 1, 0, 0, 2, 0) == pytest.approx(1.0)
    # 投影落在端点外，取端点距离
    assert dist_to_segment_squared(-1, 0, 0, 0, 2, 0) == pytest.approx(1.0)
    # 退化线段
    assert dist_to_segment_squared(3, 4, 0, 0, 0, 0) == pytest.approx(25.0)


def test_area_centroid():
    # 单个三角形的面积质心 = 顶点平均
    tris = [(0.0, 0.0, 3.0, 0.0, 0.0, 3.0)]
    cx, cy = polygon_area_centroid(tris)
    assert cx == pytest.approx(1.0)
    assert cy == pytest.approx(1.0)


def test_parse_empty():
    """空内容不崩溃。"""
    m = parse_pathfinder("")
    assert m.stats()["verts"] == 0
