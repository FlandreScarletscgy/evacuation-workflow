"""转格子（网格采样）。

精确移植自原 TS 版 `src/workers/grid.worker.ts` 的网格生成步骤：
对每个 navmesh 三角形取其 bounding box，按 grid_size 离散为列/行范围，
逐 (c, r) 计算单元中心，用重心坐标法测试中心点是否落在三角形内。
命中则以 "c,r,node_id" 为 key 去重存入。

与原版的一致性保证：
- 单元中心坐标公式 cx = c*size + size/2 完全一致
- 列/行范围 floor(min/size)..floor(max/size) 完全一致
- 去重 key 为三段 "c,r,room_id"（含 room_id，故不同房间可共用同一 (c,r)）
- 重心坐标容差沿用 geometry.BARY_LOW/HIGH

性能：用 numpy 向量化一次性测试每个三角形 bounding box 内全部候选点，
比逐点 Python 调用快一到两个数量级。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .geometry import points_in_triangle_vec
from .model import MapModel


@dataclass
class GridCell:
    """单个网格单元。

    - c, r:   列/行整数索引
    - cx, cy: 单元中心世界坐标 = c*size + size/2, r*size + size/2
    - z:      所属三角形三顶点 z 的均值
    - room_id: 所属房间（navmesh 三角形的 node_id）
    """
    c: int
    r: int
    cx: float
    cy: float
    z: float
    room_id: int

    @property
    def key(self) -> str:
        return f"{self.c},{self.r},{self.room_id}"


@dataclass
class GridResult:
    """转格子结果。"""
    cells: list[GridCell]
    grid_size: float

    def cell_keys(self) -> set[str]:
        return {cell.key for cell in self.cells}

    def cells_by_room(self) -> dict[int, list[GridCell]]:
        out: dict[int, list[GridCell]] = {}
        for cell in self.cells:
            out.setdefault(cell.room_id, []).append(cell)
        return out


def build_grid(model: MapModel, grid_size: float) -> GridResult:
    """对整张地图转格子。

    参数：
        model:     已解析的地图模型
        grid_size: 网格单元边长（米），对应原版 debouncedGridSize

    返回：
        GridResult，含去重后的网格单元列表
    """
    if grid_size <= 0:
        raise ValueError("grid_size 必须 > 0")

    cells: list[GridCell] = []
    seen: set[str] = set()

    verts = model.verts

    for tri in model.navmesh:
        v1 = verts.get(tri.v1)
        v2 = verts.get(tri.v2)
        v3 = verts.get(tri.v3)
        if v1 is None or v2 is None or v3 is None:
            continue

        ax, ay = v1.x, v1.y
        bx, by = v2.x, v2.y
        cx_t, cy_t = v3.x, v3.y

        min_x = min(ax, bx, cx_t)
        max_x = max(ax, bx, cx_t)
        min_y = min(ay, by, cy_t)
        max_y = max(ay, by, cy_t)
        avg_z = (v1.z + v2.z + v3.z) / 3.0

        start_col = math.floor(min_x / grid_size)
        end_col = math.floor(max_x / grid_size)
        start_row = math.floor(min_y / grid_size)
        end_row = math.floor(max_y / grid_size)

        n_cols = end_col - start_col + 1
        n_rows = end_row - start_row + 1
        if n_cols <= 0 or n_rows <= 0:
            continue

        # 构造候选单元中心网格（向量化）
        cols = np.arange(start_col, end_col + 1)
        rows = np.arange(start_row, end_row + 1)
        cc, rr = np.meshgrid(cols, rows)  # shape (n_rows, n_cols)
        cxs = cc * grid_size + grid_size / 2.0
        cys = rr * grid_size + grid_size / 2.0

        mask = points_in_triangle_vec(cxs, cys, ax, ay, bx, by, cx_t, cy_t)

        hit_c = cc[mask]
        hit_r = rr[mask]
        hit_cx = cxs[mask]
        hit_cy = cys[mask]

        room_id = tri.node_id
        for c_i, r_i, cx_i, cy_i in zip(
            hit_c.tolist(), hit_r.tolist(), hit_cx.tolist(), hit_cy.tolist()
        ):
            key = f"{c_i},{r_i},{room_id}"
            if key in seen:
                continue
            seen.add(key)
            cells.append(
                GridCell(
                    c=c_i, r=r_i, cx=cx_i, cy=cy_i, z=avg_z, room_id=room_id
                )
            )

    return GridResult(cells=cells, grid_size=grid_size)
