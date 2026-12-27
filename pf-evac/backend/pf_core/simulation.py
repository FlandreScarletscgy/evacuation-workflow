"""BFS 基线疏散模拟（贪心梯度下降）。

后端一次性算完整个疏散过程，记录每步快照，前端按时间轴播放。

核心算法（每步 tick，与原版逐条对应）：
  对每个活跃 Agent：
    1. 查当前格距离场值；若 < grid_size * 1.5 视为到达出口，标记 inactive。
    2. 从距离场的 BFS 邻接图中找距离值严格更小且未被占据的格。
       该邻接图同时包含同房间 8 邻接和内部门跳转。
    3. 移动到最优候选，即时更新占据集（顺序敏感：先处理的 Agent 会挡住后者）。

与原版的两点有意偏离（均为论文级可复现性服务，已注明）：
  - 方向洗牌用可设种子的 random.Random，而非 Math.random()。
    同一 (地图, 网格, 人员, 种子) 必产生逐格一致的轨迹，实验可复现。
  - 提供"用真实 [occupants] 坐标初始化"的生成方式，作为随机撒点之外的选项，
    支持论文中"真实分布 vs 随机分布"的对比研究。

本模块为纯 Python，零 web 依赖。
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass

from .distance import DistanceField, build_bfs_graph
from .grid import GridResult
from .model import MapModel

ARRIVAL_FACTOR = 1.5  # 到达出口判据：当前距离 < grid_size * 1.5

# 模拟步数硬上限（防极端情况下死循环占用 CPU）
MAX_STEPS_CAP = 5000


@dataclass
class Agent:
    """单个疏散人员。

    - c, r:    所在网格列/行
    - cx, cy:  当前世界坐标（格中心）
    - room_id: 所在房间
    - active:  是否仍在疏散（False 表示已到达出口）
    """
    id: int
    c: int
    r: int
    cx: float
    cy: float
    room_id: int
    active: bool = True

    @property
    def key(self) -> str:
        return f"{self.c},{self.r},{self.room_id}"


@dataclass
class SimulationResult:
    """疏散模拟结果（供前端回放）。

    - grid_size:      网格尺寸
    - steps:          总步数（轨迹长度）
    - initial_count:  初始人员数
    - paths:          agent_id -> [(cx, cy), ...]，长度 = 该人员存活到的步索引+1
                      （到达出口后不再记录，前端据 exit_steps 判定其消失）
    - exit_steps:     agent_id -> 到达出口的步索引；-1 表示模拟结束仍未疏散
    - per_step:       每步统计 [{"active": int, "evacuated": int}]
    - evac_time:      全部疏散完成的步数（= 最后一个人撤离的步）；未完成为 -1
    - compute_seconds: 核心模拟计算耗时（不含 HTTP 序列化）
    """
    grid_size: float
    steps: int
    initial_count: int
    paths: dict[int, list[tuple[float, float]]]
    exit_steps: dict[int, int]
    per_step: list[dict[str, int]]
    evac_time: int
    compute_seconds: float = 0.0


# ---------------------------------------------------------------------------
# 人员生成
# ---------------------------------------------------------------------------

def _reachable_cells(grid: GridResult, dist: DistanceField) -> list:
    """只有距离场可达的格才能放人（不可达区放人会原地卡死）。"""
    return [c for c in grid.cells if c.key in dist.field]


def spawn_random(
    grid: GridResult,
    dist: DistanceField,
    count: int,
    seed: int | None = None,
) -> list[Agent]:
    """在可达格上随机撒点生成 count 个 Agent（对标原版随机生成）。

    当人数超过可达格数量时，允许多个 Agent 初始化在同一可达格。
    用可设种子 RNG 保证可复现。
    """
    rng = random.Random(seed)
    candidates = _reachable_cells(grid, dist)
    if not candidates:
        return []
    rng.shuffle(candidates)
    agents: list[Agent] = []
    for i in range(max(0, count)):
        cell = candidates[i] if i < len(candidates) else rng.choice(candidates)
        agents.append(
            Agent(id=i, c=cell.c, r=cell.r, cx=cell.cx, cy=cell.cy,
                  room_id=cell.room_id)
        )
    return agents


def spawn_from_occupants(
    model: MapModel,
    grid: GridResult,
    dist: DistanceField,
    limit: int | None = None,
) -> list[Agent]:
    """用真实 [occupants] 坐标初始化 Agent（Python 版新能力）。

    每个 occupant 吸附到最近的可达格。多个 occupant 可能吸附到同一格，
    这符合真实场景（首个 tick 时占据集才生效，与原版自定义 spawn 行为一致）。
    """
    reachable = _reachable_cells(grid, dist)
    if not reachable:
        return []

    occ = model.occupants if limit is None else model.occupants[:limit]
    agents: list[Agent] = []
    for i, o in enumerate(occ):
        # 找最近可达格（线性最近邻；地图规模下足够快）
        best = None
        best_d2 = float("inf")
        for cell in reachable:
            d2 = (cell.cx - o.x) ** 2 + (cell.cy - o.y) ** 2
            if d2 < best_d2:
                best_d2 = d2
                best = cell
        if best is not None:
            agents.append(
                Agent(id=i, c=best.c, r=best.r, cx=best.cx, cy=best.cy,
                      room_id=best.room_id)
            )
    return agents


# ---------------------------------------------------------------------------
# 模拟
# ---------------------------------------------------------------------------

def simulate(
    model: MapModel,
    grid: GridResult,
    dist: DistanceField,
    agents: list[Agent],
    max_steps: int = MAX_STEPS_CAP,
    seed: int | None = None,
) -> SimulationResult:
    """跑完整疏散过程，返回可回放的完整轨迹。

    参数：
        agents:    初始人员（由 spawn_* 生成）
        max_steps: 步数上限（防卡死）
        seed:      方向洗牌随机种子（可复现）
    """
    compute_started_at = time.perf_counter()
    size = grid.grid_size
    field = dist.field
    arrival_thresh = size * ARRIVAL_FACTOR

    graph = dist.graph or build_bfs_graph(model, grid)
    rng = random.Random(seed)

    initial_count = len(agents)
    # 轨迹：记录每个 agent 每步的位置（含第 0 步初始位置）
    paths: dict[int, list[tuple[float, float]]] = {
        a.id: [(a.cx, a.cy)] for a in agents
    }
    exit_steps: dict[int, int] = {a.id: -1 for a in agents}
    per_step: list[dict[str, int]] = []

    max_steps = min(max_steps, MAX_STEPS_CAP)
    step = 0
    while step < max_steps:
        active_agents = [a for a in agents if a.active]
        if not active_agents:
            break

        # 占据集：本步开始时所有活跃 agent 的位置（顺序敏感地即时更新）
        occupied: set[str] = {a.key for a in active_agents}

        for agent in agents:
            if not agent.active:
                continue

            cur_dist = field.get(agent.key)

            # 1. 到达出口
            if cur_dist is not None and cur_dist < arrival_thresh:
                occupied.discard(agent.key)
                agent.active = False
                exit_steps[agent.id] = step + 1
                continue

            best_dist = cur_dist if cur_dist is not None else float("inf")
            best_c, best_r, best_room = agent.c, agent.r, agent.room_id

            choices = list(graph.neighbors.get(agent.key, ()))
            rng.shuffle(choices)
            for nkey in choices:
                nd = field.get(nkey)
                if nd is None or nd >= best_dist or nkey in occupied:
                    continue
                ncell = graph.cell_by_key[nkey]
                best_dist = nd
                best_c, best_r, best_room = ncell.c, ncell.r, ncell.room_id

            # 4. 移动并更新占据集
            if best_c != agent.c or best_r != agent.r or best_room != agent.room_id:
                occupied.discard(agent.key)
                agent.c, agent.r, agent.room_id = best_c, best_r, best_room
                agent.cx = best_c * size + size / 2
                agent.cy = best_r * size + size / 2
                occupied.add(agent.key)

        step += 1
        # 记录本步快照
        evacuated = 0
        for a in agents:
            if a.active:
                paths[a.id].append((a.cx, a.cy))
            else:
                evacuated += 1
        active_now = initial_count - evacuated
        per_step.append({"active": active_now, "evacuated": evacuated})

    # 收尾统计
    evac_time = step if all(not a.active for a in agents) else -1
    compute_seconds = max(0.0, time.perf_counter() - compute_started_at)
    return SimulationResult(
        grid_size=size,
        steps=step,
        initial_count=initial_count,
        paths=paths,
        exit_steps=exit_steps,
        per_step=per_step,
        evac_time=evac_time,
        compute_seconds=compute_seconds,
    )
