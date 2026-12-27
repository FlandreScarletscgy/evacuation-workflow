"""CA_Simulation 和 Block 级线程执行器。"""

from .executor import BlockParallelCAExecutor, SynchronousCAExecutor, simulate_parallel
from .config import SynchronousCAConfig
from .result import analyze_parallel_phase
from .spawn import spawn_parallel_from_points, spawn_parallel_random

__all__ = [
    "analyze_parallel_phase",
    "BlockParallelCAExecutor",
    "SynchronousCAConfig",
    "SynchronousCAExecutor",
    "simulate_parallel",
    "simulate",
    "spawn_parallel_from_points",
    "spawn_parallel_random",
]

simulate = simulate_parallel
