"""计算几何工具。

精确移植自原 TS 版 `src/utils/geometry.ts`，保留全部数值容差常量，
确保转格子结果与原 React 版逐格一致。同时提供 numpy 向量化版本用于加速。

容差常量（不得随意更改，否则与原实现产生网格差异）：
    - 重心坐标下界容差: -0.0001
    - 重心坐标上界容差:  1.0001
    - 单元外接圆半径系数: 0.7071  (截断的 √2/2)
    - 黄金角:           137.508
"""
from __future__ import annotations

import math
from typing import Sequence

import numpy as np

# ---- 容差常量（与 TS 版逐字对应）----
BARY_LOW = -0.0001
BARY_HIGH = 1.0001
CIRCUMRADIUS_FACTOR = 0.7071
GOLDEN_ANGLE = 137.508


def dist2(vx: float, vy: float, wx: float, wy: float) -> float:
    """两点间欧氏距离的平方（不开方）。"""
    dx = vx - wx
    dy = vy - wy
    return dx * dx + dy * dy


def dist_to_segment_squared(
    px: float, py: float, vx: float, vy: float, wx: float, wy: float
) -> float:
    """点 P 到线段 VW 的最短距离的平方。

    退化线段（V==W）直接返回到端点 V 的距离平方（与 TS 版一致，无 epsilon）。
    """
    l2 = dist2(vx, vy, wx, wy)
    if l2 == 0.0:
        return dist2(px, py, vx, vy)
    t = ((px - vx) * (wx - vx) + (py - vy) * (wy - vy)) / l2
    # clamp 到 [0, 1]
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    proj_x = vx + t * (wx - vx)
    proj_y = vy + t * (wy - vy)
    return dist2(px, py, proj_x, proj_y)


def is_point_in_triangle(
    px: float, py: float,
    ax: float, ay: float,
    bx: float, by: float,
    cx: float, cy: float,
) -> bool:
    """重心坐标法判定点 P 是否在三角形 ABC 内（含容差）。

    退化三角形（共线）会令分母为 0，与 TS 版一致不做保护：
    Python 中除零会抛 ZeroDivisionError，这里显式判零返回 False 以保持稳健。
    """
    v0x, v0y = cx - ax, cy - ay
    v1x, v1y = bx - ax, by - ay
    v2x, v2y = px - ax, py - ay

    dot00 = v0x * v0x + v0y * v0y
    dot01 = v0x * v1x + v0y * v1y
    dot02 = v0x * v2x + v0y * v2y
    dot11 = v1x * v1x + v1y * v1y
    dot12 = v1x * v2x + v1y * v2y

    denom = dot00 * dot11 - dot01 * dot01
    if denom == 0.0:
        return False
    inv_denom = 1.0 / denom
    u = (dot11 * dot02 - dot01 * dot12) * inv_denom
    v = (dot00 * dot12 - dot01 * dot02) * inv_denom

    return (u >= BARY_LOW) and (v >= BARY_LOW) and (u + v <= BARY_HIGH)


def points_in_triangle_vec(
    px: np.ndarray, py: np.ndarray,
    ax: float, ay: float,
    bx: float, by: float,
    cx: float, cy: float,
) -> np.ndarray:
    """向量化版重心坐标判定：px/py 为同形状数组，返回布尔掩码数组。

    用于转格子时一次性测试一个三角形 bounding box 内的全部候选点。
    """
    v0x, v0y = cx - ax, cy - ay
    v1x, v1y = bx - ax, by - ay
    v2x = px - ax
    v2y = py - ay

    dot00 = v0x * v0x + v0y * v0y
    dot01 = v0x * v1x + v0y * v1y
    dot11 = v1x * v1x + v1y * v1y
    dot02 = v0x * v2x + v0y * v2y
    dot12 = v1x * v2x + v1y * v2y

    denom = dot00 * dot11 - dot01 * dot01
    if denom == 0.0:
        return np.zeros(px.shape, dtype=bool)
    inv_denom = 1.0 / denom
    u = (dot11 * dot02 - dot01 * dot12) * inv_denom
    v = (dot00 * dot12 - dot01 * dot02) * inv_denom

    return (u >= BARY_LOW) & (v >= BARY_LOW) & (u + v <= BARY_HIGH)


def polygon_area_centroid(
    triangles: Sequence[tuple[float, float, float, float, float, float]]
) -> tuple[float, float]:
    """由一组三角形（每个为 6 元组 ax,ay,bx,by,cx,cy）计算面积加权质心。

    用于修复原版"房间中心 = 顶点算术平均"导致凹多边形中心落到墙外的问题。
    返回 (cx, cy)。若总面积为 0，回退到顶点算术平均。
    """
    total_area = 0.0
    cx_acc = 0.0
    cy_acc = 0.0
    for ax, ay, bx, by, cx, cy in triangles:
        # 三角形有符号面积
        area = 0.5 * ((bx - ax) * (cy - ay) - (cx - ax) * (by - ay))
        tri_cx = (ax + bx + cx) / 3.0
        tri_cy = (ay + by + cy) / 3.0
        total_area += area
        cx_acc += tri_cx * area
        cy_acc += tri_cy * area

    if total_area == 0.0:
        # 回退：所有顶点算术平均
        n = 0
        sx = sy = 0.0
        for ax, ay, bx, by, cx, cy in triangles:
            sx += ax + bx + cx
            sy += ay + by + cy
            n += 3
        if n == 0:
            return 0.0, 0.0
        return sx / n, sy / n

    return cx_acc / total_area, cy_acc / total_area


def room_color_hsla(room_id: int, alpha: float = 0.8) -> str:
    """黄金角散列生成房间色（CSS hsla 字符串）。

    复刻 JS 行为：用 math.fmod 而非 Python %，使负 room_id 行为与原版一致。
    """
    hue = math.fmod(room_id * GOLDEN_ANGLE, 360.0)
    return f"hsla({hue}, 70%, 60%, {alpha})"
