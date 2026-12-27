"""网络拓扑 CA 疏散仿真的算法核心。"""

from .ca_simulation import simulate
from .scenario import load_scenario
from .shortest_path import build_plan

__all__ = [
    "build_plan",
    "load_scenario",
    "simulate",
]
