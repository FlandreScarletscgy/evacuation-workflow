"""
Pathfinder .txt 文件解析器

状态机逐行解析全部 16 个段落。相比 React 版的关键修复：
1. [nodedisp]  —— 还原每房间 RGBA 颜色（React 版完全丢弃）
2. [nodes]     —— 保留 room_idx（React 版只取 name）
3. [doors]     —— 保留门宽 width（React 版丢弃）
4. [occupants] —— 解析 4937 个真实人员（React 版完全未解析）
另外 [param][behaviors][tags][profiles][functions] 也全部保留。

仅处理 .txt 文本格式；.pth 是 Java 序列化二进制，不在本管线内。
"""

from __future__ import annotations

import json
import re

from .model import (
    Door,
    DoorCenter,
    Edge,
    Floor,
    MapModel,
    NavMeshTri,
    Node,
    Occupant,
    RoomCenter,
    StairSpec,
    Vert,
)

# 段落头形如 [verts]
_SECTION_RE = re.compile(r"^\[([a-z\-]+)\]$")
# floors:  id: "name" z
_FLOOR_RE = re.compile(r'^(\d+):\s+"([^"]*)"\s+([-\d.eE]+)')
# nodes:   id: "name" room_idx, flag
_NODE_RE = re.compile(r'^(\d+):\s+"([^"]*)"\s+(-?\d+)\s*,\s*(-?\d+)')


def _to_float(tok: str) -> float:
    """容错浮点解析，支持 Infinity。"""
    if tok == "Infinity":
        return float("inf")
    if tok == "-Infinity":
        return float("-inf")
    return float(tok)


def parse_file(path: str) -> MapModel:
    """从 .txt 文件路径读取并解析，返回完整 MapModel。

    便捷封装；论文脚本与测试可直接调用。仅接受 .txt 文本格式，
    .pth 是 Java 序列化二进制，不在本管线内。
    """
    with open(path, "r", encoding="utf-8") as fh:
        return parse_pathfinder(fh.read())


def parse_pathfinder(text: str) -> MapModel:
    """解析 Pathfinder .txt 文本，返回完整 MapModel。"""
    model = MapModel()
    section = ""

    for raw_line in text.split("\n"):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        m = _SECTION_RE.match(line)
        if m:
            section = m.group(1)
            continue

        try:
            _parse_line(model, section, line)
        except (ValueError, IndexError, json.JSONDecodeError):
            # 单行解析失败不应中断整体解析；跳过坏行。
            continue

    model.floors.sort(key=lambda f: f.z)
    _precompute_centers(model)
    return model


def _parse_line(model: MapModel, section: str, line: str) -> None:
    if section == "version":
        # 单独一行整数
        model.version = int(line)

    elif section == "param":
        # key value（value 可能含空格，如带引号的文件名）
        parts = line.split(None, 1)
        if len(parts) == 2:
            model.params[parts[0]] = parts[1].strip()
        elif len(parts) == 1:
            model.params[parts[0]] = ""

    elif section == "floors":
        m = _FLOOR_RE.match(line)
        if m:
            fid = int(m.group(1))
            model.floors.append(Floor(id=fid, name=m.group(2), z=_to_float(m.group(3))))

    elif section == "nodedisp":
        # id: r g b a
        head, _, rest = line.partition(":")
        toks = rest.split()
        if len(toks) >= 4:
            nid = int(head)
            model.node_colors[nid] = (
                float(toks[0]),
                float(toks[1]),
                float(toks[2]),
                float(toks[3]),
            )

    elif section == "nodes":
        m = _NODE_RE.match(line)
        if m:
            nid = int(m.group(1))
            model.nodes[nid] = Node(
                id=nid,
                name=m.group(2),
                room_idx=int(m.group(3)),
                flag=int(m.group(4)),
            )

    elif section == "verts":
        head, _, rest = line.partition(":")
        toks = rest.split()
        if len(toks) >= 3:
            vid = int(head)
            model.verts[vid] = Vert(
                id=vid, x=float(toks[0]), y=float(toks[1]), z=float(toks[2])
            )

    elif section == "stairs":
        # 兼容 `id: node_id` 与 `id: node_id riser tread`。
        head, _, rest = line.partition(":")
        toks = rest.split()
        if toks:
            record_id = int(head)
            node_id = int(toks[0])
            model.stairs.add(node_id)
            model.stair_specs[node_id] = StairSpec(
                id=record_id,
                node_id=node_id,
                riser=_to_float(toks[1]) if len(toks) >= 2 else None,
                tread=_to_float(toks[2]) if len(toks) >= 3 else None,
            )

    elif section == "doors":
        # id: door_node_id width n1 n2 - - -
        head, _, rest = line.partition(":")
        toks = rest.split()
        if len(toks) >= 4:
            did = int(head)
            door_node_id = int(toks[0])
            width = _to_float(toks[1])
            n1 = int(toks[2])
            n2_tok = toks[3]
            n2 = None if n2_tok == "-" else int(n2_tok)
            model.doors.append(
                Door(id=did, door_node_id=door_node_id, width=width, n1=n1, n2=n2)
            )

    elif section == "edges":
        # boundary: id: boundary v1 v2
        # exit_door: id: exit_door node_id v1 v2
        head, _, rest = line.partition(":")
        toks = rest.split()
        if len(toks) >= 3:
            eid = int(head)
            etype = toks[0]
            if etype == "boundary":
                model.edges.append(
                    Edge(id=eid, type=etype, v1=int(toks[1]), v2=int(toks[2]))
                )
            elif etype in ("door", "exit_door"):
                # door 在真实文件中不存在，兼容 demo 保留
                if len(toks) >= 4:
                    model.edges.append(
                        Edge(
                            id=eid,
                            type=etype,
                            node_id=int(toks[1]),
                            v1=int(toks[2]),
                            v2=int(toks[3]),
                        )
                    )

    elif section == "navmesh":
        # id: node_id type v1 v2 v3
        head, _, rest = line.partition(":")
        toks = rest.split()
        if len(toks) >= 5:
            tid = int(head)
            model.navmesh.append(
                NavMeshTri(
                    id=tid,
                    node_id=int(toks[0]),
                    type=toks[1],
                    v1=int(toks[2]),
                    v2=int(toks[3]),
                    v3=int(toks[4]),
                )
            )

    elif section in ("behaviors", "tags", "profiles", "functions",
                      "component-restrictions"):
        # id: {JSON}
        head, _, rest = line.partition(":")
        obj = json.loads(rest.strip())
        key = section.replace("-", "_")
        target = getattr(model, key, None)
        if isinstance(target, dict):
            target[int(head)] = obj

    elif section == "occupants":
        # id: {JSON}，含 loc "x y z"
        head, _, rest = line.partition(":")
        obj = json.loads(rest.strip())
        oid = int(head)
        loc = obj.get("loc", "0 0 0").split()
        x = float(loc[0]) if len(loc) > 0 else 0.0
        y = float(loc[1]) if len(loc) > 1 else 0.0
        z = float(loc[2]) if len(loc) > 2 else 0.0
        model.occupants.append(
            Occupant(
                id=oid,
                name=str(obj.get("name", "")),
                x=x,
                y=y,
                z=z,
                profile=int(obj.get("profile", 0)),
                behavior=int(obj.get("behavior", 0)),
                raw=obj,
            )
        )


def _precompute_centers(model: MapModel) -> None:
    """预计算房间中心与门中心。

    Phase 1：房间中心用三角形质心的算术平均（与 React 版一致），
    Phase 2 拓扑重写时升级为面积加权质心。
    """
    # --- 房间中心：所有属于该 node 的三角形质心的算术平均 ---
    acc: dict[int, list[float]] = {}  # node_id -> [sx, sy, sz, count]
    for tri in model.navmesh:
        v1 = model.verts.get(tri.v1)
        v2 = model.verts.get(tri.v2)
        v3 = model.verts.get(tri.v3)
        if not (v1 and v2 and v3):
            continue
        cx = (v1.x + v2.x + v3.x) / 3.0
        cy = (v1.y + v2.y + v3.y) / 3.0
        cz = (v1.z + v2.z + v3.z) / 3.0
        a = acc.setdefault(tri.node_id, [0.0, 0.0, 0.0, 0.0])
        a[0] += cx
        a[1] += cy
        a[2] += cz
        a[3] += 1.0

    for node_id, (sx, sy, sz, count) in acc.items():
        if count > 0:
            model.node_centers[node_id] = RoomCenter(
                node_id=node_id, x=sx / count, y=sy / count, z=sz / count
            )

    # --- 门中心：门边（exit_door 边）两端点中点 ---
    # 真实文件中只有 exit_door 边带 node_id；内部门的几何中点
    # 需从 [doors] 段间接获取。这里先用 edges 里的 exit_door。
    for edge in model.edges:
        if edge.type in ("door", "exit_door") and edge.node_id is not None:
            v1 = model.verts.get(edge.v1)
            v2 = model.verts.get(edge.v2)
            if v1 and v2:
                model.door_centers[edge.node_id] = DoorCenter(
                    door_node_id=edge.node_id,
                    x=(v1.x + v2.x) / 2.0,
                    y=(v1.y + v2.y) / 2.0,
                    z=(v1.z + v2.z) / 2.0,
                )
