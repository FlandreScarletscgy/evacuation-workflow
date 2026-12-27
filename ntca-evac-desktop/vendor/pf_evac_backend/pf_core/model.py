"""
Pathfinder 疏散工具 — 核心数据模型

设计原则：
1. 完整还原 .txt 文件的全部 16 个段落实体（不丢弃任何信息）。
2. 从第一天起就内建后续功能所需的三个扩展层级：
   - Region     区域划分（在房间内画线切分出的子分区）
   - SubMap     子地图（一组房间/楼层的命名集合）
   - SharedNode 共享节点（一个节点跨多个子地图）
   Phase 1 中这三个集合为空，但结构就位，避免后期返工。

本模块为纯 Python，零 web 依赖，论文脚本可直接 import。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


# ---------------------------------------------------------------------------
# 基础几何实体（直接对应 .txt 段落）
# ---------------------------------------------------------------------------

@dataclass
class Floor:
    """[floors] 段：楼层。"""
    id: int
    name: str
    z: float


@dataclass
class Vert:
    """[verts] 段：顶点。"""
    id: int
    x: float
    y: float
    z: float


@dataclass
class Node:
    """[nodes] 段：房间/门节点。

    格式 `id: "name" room_idx, flag`
    - room_idx: 房间索引，-1 表示该节点是门（而非房间）
    - flag:     占位字段（真实数据恒为 -1）
    现有 React 版只取了 name，丢弃了 room_idx —— 这里完整保留。
    """
    id: int
    name: str
    room_idx: int = -1
    flag: int = -1

    @property
    def is_door_node(self) -> bool:
        """room_idx == -1 表示这是个门节点而非房间。"""
        return self.room_idx == -1


@dataclass
class Edge:
    """[edges] 段：边。

    真实数据只有两种 type：
    - boundary:  墙/边界，格式 `id: boundary v1 v2`
    - exit_door: 出口门，格式 `id: exit_door node_id v1 v2`
    （React 版里的 'door' 内部门边类型在真实文件中不存在，是 demo 残留。）
    """
    id: int
    type: str
    v1: int
    v2: int
    node_id: Optional[int] = None


@dataclass
class NavMeshTri:
    """[navmesh] 段：导航网格三角形。格式 `id: node_id type v1 v2 v3`"""
    id: int
    node_id: int
    type: str
    v1: int
    v2: int
    v3: int


@dataclass(frozen=True)
class StairSpec:
    """[stairs] 段中的楼梯参数。

    Pathfinder 的旧文件可能只提供 ``node_id``；较新的导出还会附带
    nominal riser / tread。``stairs`` 集合继续作为算法兼容字段，详细
    参数单独保留给显示几何导出使用。
    """
    id: int
    node_id: int
    riser: Optional[float] = None
    tread: Optional[float] = None


@dataclass
class Door:
    """[doors] 段：门。

    格式 `id: door_node_id width n1 n2 - - -`
    - width: 门宽（React 版丢弃了，这里保留 —— 后续疏散流量/区域划分会用到）
    - n1, n2: 连接的两个房间节点；n2 为 None 表示出口门（通向外部）
    """
    id: int
    door_node_id: int
    width: float
    n1: int
    n2: Optional[int] = None

    @property
    def is_exit(self) -> bool:
        return self.n2 is None


@dataclass
class Occupant:
    """[occupants] 段：真实人员初始分布（JSON 行）。

    真实地图含 4937 个人员，每个带精确起始坐标和行为画像。
    这是疏散模型的真实初始条件来源（不必只靠随机撒点）。
    """
    id: int
    name: str
    x: float
    y: float
    z: float
    profile: int = 0
    behavior: int = 0
    # 其余 OccProfile.* 属性原样留存，按需取用
    raw: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# 派生/预计算实体
# ---------------------------------------------------------------------------

@dataclass
class RoomCenter:
    """房间几何中心。

    重要：Phase 2 拓扑重写时，这里会从'顶点算术平均'升级为
    '面积加权质心'，以修复凹多边形房间中心落到墙外的问题。
    Phase 1 先用简单质心占位。
    """
    node_id: int
    x: float
    y: float
    z: float


@dataclass
class DoorCenter:
    """门的中点坐标（门边两端点的中点）。"""
    door_node_id: int
    x: float
    y: float
    z: float


# ---------------------------------------------------------------------------
# 扩展层级（Phase 3/4 功能的容器，Phase 1 为空但结构就位）
# ---------------------------------------------------------------------------

@dataclass
class Region:
    """区域划分：在房间内部画线切分出的子分区。

    Phase 3「在边上画线切分」功能的核心实体。
    一个房间可被切分为多个 Region，每个 Region 持有归属它的网格单元 key。
    """
    id: int
    name: str
    parent_room_id: int
    color: Optional[tuple[float, float, float, float]] = None  # RGBA
    cell_keys: set[str] = field(default_factory=set)
    # 切分线（世界坐标点序列），用于持久化与重算
    split_lines: list[list[tuple[float, float]]] = field(default_factory=list)


@dataclass
class SubMap:
    """子地图：一组房间/楼层的命名集合。

    Phase 4「子地图绑定」功能的核心实体。
    可跨楼层、跨文件组合，作为独立可分析/可拼接的单元。
    """
    id: int
    name: str
    room_ids: set[int] = field(default_factory=set)
    floor_ids: set[int] = field(default_factory=set)


@dataclass
class SharedNode:
    """共享节点：一个节点同时归属多个子地图，作为它们的拼接/传送点。

    Phase 4「共享节点」功能的核心实体。
    """
    node_id: int
    submap_ids: set[int] = field(default_factory=set)
    label: str = ""


# ---------------------------------------------------------------------------
# 顶层模型
# ---------------------------------------------------------------------------

@dataclass
class MapModel:
    """完整地图模型 —— 持有解析出的一切 + 三个扩展层级。"""

    # 仿真参数 [param]（key -> 原始字符串值，按需转换）
    params: dict[str, str] = field(default_factory=dict)
    version: int = 0

    # 基础实体
    floors: list[Floor] = field(default_factory=list)
    verts: dict[int, Vert] = field(default_factory=dict)
    nodes: dict[int, Node] = field(default_factory=dict)
    edges: list[Edge] = field(default_factory=list)
    navmesh: list[NavMeshTri] = field(default_factory=list)
    doors: list[Door] = field(default_factory=list)
    stairs: set[int] = field(default_factory=set)
    stair_specs: dict[int, StairSpec] = field(default_factory=dict)
    occupants: list[Occupant] = field(default_factory=list)

    # 每房间 RGBA 颜色 [nodedisp]（React 版丢弃了，这里保留）
    node_colors: dict[int, tuple[float, float, float, float]] = field(default_factory=dict)

    # 行为/标签/画像/函数 [behaviors][tags][profiles][functions]
    # 原样留存为 id -> dict，论文级疏散模型按需取用
    behaviors: dict[int, dict] = field(default_factory=dict)
    tags: dict[int, dict] = field(default_factory=dict)
    profiles: dict[int, dict] = field(default_factory=dict)
    functions: dict[int, dict] = field(default_factory=dict)

    # 预计算
    node_centers: dict[int, RoomCenter] = field(default_factory=dict)
    door_centers: dict[int, DoorCenter] = field(default_factory=dict)

    # 扩展层级（Phase 3/4）
    regions: dict[int, Region] = field(default_factory=dict)
    submaps: dict[int, SubMap] = field(default_factory=dict)
    shared_nodes: dict[int, SharedNode] = field(default_factory=dict)

    # --- 便捷查询 ---

    def floor_z(self, index: int) -> float:
        return self.floors[index].z if 0 <= index < len(self.floors) else 0.0

    def exit_doors(self) -> list[Door]:
        return [d for d in self.doors if d.is_exit]

    def interior_doors(self) -> list[Door]:
        return [d for d in self.doors if not d.is_exit]

    def stats(self) -> dict[str, int]:
        """用于测试断言与前端展示的实体计数。"""
        return {
            "floors": len(self.floors),
            "verts": len(self.verts),
            "nodes": len(self.nodes),
            "edges": len(self.edges),
            "navmesh": len(self.navmesh),
            "doors": len(self.doors),
            "occupants": len(self.occupants),
            "node_colors": len(self.node_colors),
        }
