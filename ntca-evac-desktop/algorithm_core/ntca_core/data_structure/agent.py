"""人员对象。"""

from __future__ import annotations

from dataclasses import dataclass


PathPoint = tuple[float | None, float | None]


@dataclass(slots=True)
class ParallelAgent:
    """仿真中的单个人员。

    cell_key 和 region_id 同时为 None 且 buffer_id 不为空时，表示人员在不可见缓存槽中。
    """

    id: int
    cell_key: str | None
    region_id: str | None
    x: float
    y: float
    active: bool = True
    buffer_id: str | None = None
    from_stair: bool = False
