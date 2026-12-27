"""CA 执行配置。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SynchronousCAConfig:
    """同步 CA 执行参数。

    record_* 只影响结果记录量，不改变人员移动和缓存调度规则。
    """

    max_steps: int = 5000
    seed: int | None = None
    record_state_matrices: bool = False
    record_paths: bool = True
    record_region_series: bool = True
    record_connector_series: bool = True
    parallel_workers: int | None = None
