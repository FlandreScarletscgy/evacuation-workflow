"""Pathfinder 疏散工具 — FastAPI 后端。

职责：
1. 提供地图解析 / 转格子 / 距离场计算的 HTTP 接口。
2. 托管前端静态文件（单进程，无需独立 web 服务器）。

安全设计（公网可达 pf-evac，故全面加固）：
- 仅接受受支持地图源上传，按扩展名 + 内容嗅探双重校验
- 上传与请求体大小硬上限（防内存耗尽 DoS）
- 内存会话隔离，限制并发会话数与单会话寿命（防累积 OOM）
- CORS 白名单仅放行自身域名
- 统一异常处理，绝不向前端泄露服务器内部路径/堆栈
- 静态文件目录锁定，FastAPI StaticFiles 自带路径遍历防护
- 安全响应头（X-Content-Type-Options 等）
"""
from __future__ import annotations

import json
import hashlib
import time
import tempfile
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from pf_evac.api_payload.api import parallel_simulation_response
from pf_evac.map_sources.building_graph_json import (
    building_graph_to_map_model,
    looks_like_building_graph_json,
    parse_building_graph_json,
)
from pf_evac.network_construction.binding import (
    _binding_with_grid,
    _division_and_descendant_ids,
    _node_region_cells,
    _remove_manual_nodes_for_parent_region,
    _remove_other_nodes_for_division,
    _validate_other_node_binding,
    _validate_transition_node_binding,
)
from pf_evac.network_construction.compiler import _compile_topology
from pf_evac.network_construction.pathing import (
    _build_direct_topology_edge,
    _build_fixed_topology_edge,
    _build_manual_topology_edge,
    _build_topology_edge,
    _refresh_edges_for_node,
    _rebuild_topology_edge,
    _remove_duplicate_topology_edge,
)
from pf_evac.network_construction.projection import (
    _cells_for_keys,
    _grid_for_session,
    _leaf_regions_for_grid,
    _room_region_id,
    _upsert_auto_transition_for_division,
)
from pf_evac.formal_scenario import (
    build_scenario_file,
    ContractError as FormalContractError,
    DEFAULT_PARAMETERS as FORMAL_DEFAULT_PARAMETERS,
    compile_three_file_scenario,
    create_annotation_for_source,
    migrate_annotation_for_source,
    validate_annotation_for_source,
    validate_parameters as validate_formal_parameters,
)

from pf_core import (
    MapModel,
    Division,
    build_distance_field,
    build_grid,
    build_parallel_plan,
    parse_pathfinder,
    Point,
    run_parallel_scan,
    SubRegion,
    split_cells_by_grid,
    simulate,
    simulate_parallel,
    spawn_parallel_from_points,
    spawn_parallel_random,
    spawn_from_occupants,
    spawn_random,
)

from .schemas import (
    AnnotationResponse,
    AnnotationSaveRequest,
    DistanceFieldResponse,
    DivisionOut,
    DivisionResponse,
    DoorOut,
    FormalAnnotationResponse,
    FormalCompileRequest,
    DisplayLayerInfo,
    EdgeOut,
    FloorInfo,
    GridCellOut,
    GridResponse,
    LoadResponse,
    NavTriOut,
    ParallelSimulateRequest,
    ParallelScanRequest,
    ParallelScanResponse,
    ParallelSimulationResponse,
    PointOut,
    RegionSplitRequest,
    RegionsListResponse,
    SimulateRequest,
    SimulationResponse,
    SourceNodeOut,
    StairSpecOut,
    StatsResponse,
    SubRegionOut,
    TopologyCompileRequest,
    TopologyCompileResponse,
    TopologyConnectorOverridesRequest,
    TopologyEdgeOut,
    TopologyEdgeRequest,
    TopologyEdgesResponse,
    TopologyManualEdgeRequest,
    TopologyNodeCreateRequest,
    TopologyNodeMoveRequest,
    TopologyNodeOut,
    TopologyNodesResponse,
    VertOut,
)

# ---------------------------------------------------------------------------
# 配置常量
# ---------------------------------------------------------------------------

# 上传大小上限：真实地图约 2.1MB，给到 16MB 余量，超出即拒绝
MAX_UPLOAD_BYTES = 16 * 1024 * 1024
# 并发会话上限（每个会话持有一份解析后的模型，约几十 MB）
MAX_SESSIONS = 16
# 会话寿命（秒）：超时的旧会话在新建时被清理
SESSION_TTL_SEC = 60 * 60 * 2  # 2 小时
# 网格尺寸合法范围（与前端滑块一致，防止极小值导致内存爆炸）
GRID_SIZE_MIN = 0.2
GRID_SIZE_MAX = 5.0
# 显示层判断只用于前端渲染，不表达算法连通性。
DISPLAY_LAYER_MATCH_TOLERANCE = 0.1
DISPLAY_LAYER_Z_TOLERANCE = 2.0
# Structured building graph JSON has no Pathfinder occupants. Use a modest
# nonzero random spawn so exported scenarios are immediately runnable in NTCA.
BUILDING_GRAPH_DEFAULT_SPAWN_COUNT = 80
# Current management-building workflow is intentionally scoped to the first
# two floors so upper-floor blocks/nodes cannot leak into compile/export.
BUILDING_GRAPH_ACTIVE_FLOORS = ("F1", "F2")
# 允许的前端来源
ALLOWED_ORIGINS = [
]

# 路径
BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent
FRONTEND_DIR = PROJECT_DIR / "frontend"
DATA_DIR = PROJECT_DIR / "data"
REFERENCE_MAP = DATA_DIR / "一教一层0616.txt"
ANNOTATION_DIR = DATA_DIR / "annotations"
DEFAULT_ANNOTATION_DIR = DATA_DIR / "default_annotations"


# ---------------------------------------------------------------------------
# 会话存储（内存，单机研究工具足够）
# ---------------------------------------------------------------------------

class _Session:
    __slots__ = (
        "model",
        "map_name",
        "map_text",
        "map_bytes",
        "map_sha256",
        "created_at",
        "grid_cache",
        "distance_cache",
        "parallel_plan_cache",
        "divisions",
        "topology_nodes",
        "topology_edges",
        "formal_annotation",
        "formal_annotation_error",
    )

    def __init__(
        self,
        model: MapModel,
        map_name: str,
        map_text: str = "",
        map_bytes: bytes | None = None,
    ) -> None:
        self.model = model
        self.map_name = map_name
        self.map_text = map_text
        self.map_bytes = bytes(map_bytes) if map_bytes is not None else map_text.encode("utf-8")
        self.map_sha256 = hashlib.sha256(self.map_bytes).hexdigest()
        self.created_at = time.time()
        # 缓存最近一次的转格子结果，避免距离场接口重复转格子
        self.grid_cache: dict[float, object] = {}
        self.distance_cache: dict[float, object] = {}
        self.parallel_plan_cache: dict[float, tuple[TopologyCompileResponse, object | None]] = {}
        self.divisions: dict[str, object] = {}
        self.topology_nodes: dict[str, dict] = {}
        self.topology_edges: dict[str, dict] = {}
        self.formal_annotation: dict | None = None
        self.formal_annotation_error: str | None = None


_sessions: dict[str, _Session] = {}


def _evict_expired() -> None:
    """清理超时会话；若仍超额则按最旧淘汰。"""
    now = time.time()
    expired = [
        sid for sid, s in _sessions.items()
        if now - s.created_at > SESSION_TTL_SEC
    ]
    for sid in expired:
        _sessions.pop(sid, None)

    while len(_sessions) >= MAX_SESSIONS:
        oldest = min(_sessions, key=lambda k: _sessions[k].created_at)
        _sessions.pop(oldest, None)


def _get_session(session_id: str) -> _Session:
    sess = _sessions.get(session_id)
    if sess is None:
        raise HTTPException(status_code=404, detail="会话不存在或已过期，请重新加载地图")
    return sess


# ---------------------------------------------------------------------------
# 应用
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Pathfinder 疏散工具",
    version="1.0.0",
    docs_url=None,       # 关闭交互式文档，减少公网暴露面
    redoc_url=None,
    openapi_url=None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """统一加安全响应头 + 请求体大小预检。"""
    # Content-Length 预检（在读取 body 之前挡掉超大请求）
    cl = request.headers.get("content-length")
    if cl is not None:
        try:
            if int(cl) > MAX_UPLOAD_BYTES:
                return JSONResponse(
                    status_code=413,
                    content={"detail": "上传内容过大"},
                )
        except ValueError:
            pass

    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """兜底异常处理：绝不向前端泄露内部细节。"""
    # 真实错误记录到服务端日志，前端只收到通用提示
    import logging
    logging.getLogger("pf-evac").exception("未处理异常: %s", exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "服务器内部错误"},
    )


# ---------------------------------------------------------------------------
# 业务逻辑辅助
# ---------------------------------------------------------------------------

def _looks_like_pathfinder_txt(text: str) -> bool:
    """内容嗅探：确认这确实是 Pathfinder .txt（防止伪装扩展名的恶意文件）。"""
    head = text[:4096]
    return "[version]" in head or "[verts]" in head or "[navmesh]" in head


def _is_building_graph_json_model(model: MapModel) -> bool:
    return model.params.get("_source_kind") == "building_graph_json"


def _empty_bounds() -> dict[str, float]:
    return {"minX": 0.0, "maxX": 0.0, "minY": 0.0, "maxY": 0.0}


def _navmesh_vertex_ids(model: MapModel) -> set[int]:
    ids: set[int] = set()
    for tri in model.navmesh:
        ids.update((tri.v1, tri.v2, tri.v3))
    return ids or set(model.verts)


def _geometry_z_clusters(model: MapModel) -> list[dict[str, float | int]]:
    values = sorted(
        model.verts[vid].z
        for vid in _navmesh_vertex_ids(model)
        if vid in model.verts
    )
    clusters: list[dict[str, float | int]] = []
    for z in values:
        if (
            clusters
            and abs(float(clusters[-1]["z"]) - z) <= DISPLAY_LAYER_MATCH_TOLERANCE
        ):
            cluster = clusters[-1]
            count = int(cluster["vertex_count"])
            next_count = count + 1
            cluster["z"] = (float(cluster["z"]) * count + z) / next_count
            cluster["z_min"] = min(float(cluster["z_min"]), z)
            cluster["z_max"] = max(float(cluster["z_max"]), z)
            cluster["vertex_count"] = next_count
        else:
            clusters.append({
                "z": z,
                "z_min": z,
                "z_max": z,
                "vertex_count": 1,
            })
    return clusters


def _z_layer_id(z: float) -> str:
    token = f"{z:.3f}".rstrip("0").rstrip(".")
    token = token.replace("-", "m").replace(".", "p")
    return f"layer:z{token or '0'}"


def _build_display_layers(model: MapModel) -> list[dict[str, object]]:
    clusters = _geometry_z_clusters(model)
    if not clusters:
        return []

    raw_display_floors = [
        floor
        for floor in model.floors
        if any(
            abs(float(cluster["z"]) - floor.z) <= DISPLAY_LAYER_MATCH_TOLERANCE
            for cluster in clusters
        )
    ]

    if raw_display_floors:
        assignments: dict[int, list[dict[str, float | int]]] = {
            index: [] for index in range(len(raw_display_floors))
        }
        orphan_clusters: list[dict[str, float | int]] = []
        for cluster in clusters:
            candidates = [
                (abs(float(cluster["z"]) - floor.z), index)
                for index, floor in enumerate(raw_display_floors)
                if abs(float(cluster["z"]) - floor.z) <= DISPLAY_LAYER_Z_TOLERANCE
            ]
            if not candidates:
                orphan_clusters.append(cluster)
                continue
            _, index = min(candidates, key=lambda item: (item[0], item[1]))
            assignments[index].append(cluster)

        layers: list[dict[str, object]] = []
        for index, floor in enumerate(raw_display_floors):
            assigned = assignments[index] or [
                cluster
                for cluster in clusters
                if abs(float(cluster["z"]) - floor.z) <= DISPLAY_LAYER_MATCH_TOLERANCE
            ]
            z_min = min(float(cluster["z_min"]) for cluster in assigned)
            z_max = max(float(cluster["z_max"]) for cluster in assigned)
            vertex_count = sum(int(cluster["vertex_count"]) for cluster in assigned)
            max_delta = max(abs(float(cluster["z"]) - floor.z) for cluster in assigned)
            layers.append({
                "id": _z_layer_id(floor.z),
                "name": floor.name or f"z={floor.z:.2f}",
                "z": floor.z,
                "z_min": z_min,
                "z_max": z_max,
                "z_tolerance": max(
                    DISPLAY_LAYER_MATCH_TOLERANCE,
                    min(DISPLAY_LAYER_Z_TOLERANCE, max_delta + 1e-6),
                ),
                "vertex_count": vertex_count,
                "raw_floor_id": floor.id,
                "source": "raw_floor_geometry",
            })

        for cluster in orphan_clusters:
            z = float(cluster["z"])
            layers.append({
                "id": _z_layer_id(z),
                "name": f"z={z:.2f}",
                "z": z,
                "z_min": float(cluster["z_min"]),
                "z_max": float(cluster["z_max"]),
                "z_tolerance": DISPLAY_LAYER_MATCH_TOLERANCE,
                "vertex_count": int(cluster["vertex_count"]),
                "raw_floor_id": None,
                "source": "geometry",
            })
        return _adjust_display_layers_for_source(model, sorted(layers, key=lambda layer: float(layer["z"])))

    layer_tolerance = (
        DISPLAY_LAYER_Z_TOLERANCE
        if len(clusters) == 1
        else DISPLAY_LAYER_MATCH_TOLERANCE
    )
    return _adjust_display_layers_for_source(model, [
        {
            "id": _z_layer_id(float(cluster["z"])),
            "name": f"z={float(cluster['z']):.2f}",
            "z": float(cluster["z"]),
            "z_min": float(cluster["z_min"]),
            "z_max": float(cluster["z_max"]),
            "z_tolerance": layer_tolerance,
            "vertex_count": int(cluster["vertex_count"]),
            "raw_floor_id": None,
            "source": "geometry",
        }
        for cluster in clusters
    ])


def _adjust_display_layers_for_source(
    model: MapModel,
    layers: list[dict[str, object]],
) -> list[dict[str, object]]:
    """Source-specific display tuning, without changing algorithm semantics."""
    if not _is_building_graph_json_model(model) or len(layers) < 2:
        return layers
    zs = sorted(float(layer["z"]) for layer in layers)
    gaps = [
        abs(current - previous)
        for previous, current in zip(zs, zs[1:])
        if abs(current - previous) > 1e-9
    ]
    if not gaps:
        return layers
    min_gap = min(gaps)
    tolerance = min(DISPLAY_LAYER_Z_TOLERANCE, min_gap / 2.0 + 0.05)
    out: list[dict[str, object]] = []
    for layer in layers:
        adjusted = dict(layer)
        adjusted["z_tolerance"] = max(float(adjusted.get("z_tolerance") or 0.0), tolerance)
        adjusted["source"] = "building_graph_json"
        out.append(adjusted)
    return out


def _all_geometry_bounds(model: MapModel) -> dict[str, float]:
    xs: list[float] = []
    ys: list[float] = []
    for vid in _navmesh_vertex_ids(model):
        v = model.verts.get(vid)
        if v is None:
            continue
        xs.append(v.x)
        ys.append(v.y)
    if not xs:
        return _empty_bounds()
    return {"minX": min(xs), "maxX": max(xs), "minY": min(ys), "maxY": max(ys)}


def _display_layer_bounds(model: MapModel, layer: dict[str, object] | None) -> dict[str, float]:
    """计算显示层顶点包围盒（前端初始视图用）。"""
    if layer is None:
        return _all_geometry_bounds(model)
    z_min = float(layer["z_min"]) - DISPLAY_LAYER_MATCH_TOLERANCE
    z_max = float(layer["z_max"]) + DISPLAY_LAYER_MATCH_TOLERANCE
    xs: list[float] = []
    ys: list[float] = []
    for vid in _navmesh_vertex_ids(model):
        v = model.verts.get(vid)
        if v is None:
            continue
        if z_min <= v.z <= z_max:
            xs.append(v.x)
            ys.append(v.y)
    if not xs:
        return _all_geometry_bounds(model)
    return {"minX": min(xs), "maxX": max(xs), "minY": min(ys), "maxY": max(ys)}


def _source_nodes_for_response(model: MapModel) -> list[SourceNodeOut]:
    raw = model.params.get("_source_nodes_json")
    if not raw:
        return []
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(payload, list):
        return []

    nodes: list[SourceNodeOut] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        try:
            nodes.append(SourceNodeOut(**item))
        except (TypeError, ValueError):
            continue
    return nodes


def _build_load_response(
    model: MapModel,
    map_name: str,
    map_text: str = "",
    map_bytes: bytes | None = None,
) -> LoadResponse:
    """把解析后的模型打包成前端一次性需要的几何数据。"""
    _evict_expired()
    session_id = uuid.uuid4().hex
    sess = _Session(model, map_name, map_text, map_bytes)
    _seed_topology_nodes(sess)
    _seed_building_graph_source_nodes(sess)
    _seed_building_graph_topology_edges(sess)
    _load_annotations(sess)
    _sessions[session_id] = sess

    s = model.stats()
    raw_floors = [FloorInfo(id=f.id, name=f.name, z=f.z) for f in model.floors]
    display_layers = _build_display_layers(model)
    display_floors = [
        FloorInfo(id=index, name=str(layer["name"]), z=float(layer["z"]))
        for index, layer in enumerate(display_layers)
    ] or raw_floors
    return LoadResponse(
        session_id=session_id,
        map_name=map_name,
        stats=StatsResponse(**s),
        floors=display_floors,
        raw_floors=raw_floors,
        display_layers=[DisplayLayerInfo(**layer) for layer in display_layers],
        bounds=_display_layer_bounds(model, display_layers[0] if display_layers else None),
        verts=[VertOut(id=v.id, x=v.x, y=v.y, z=v.z) for v in model.verts.values()],
        edges=[
            EdgeOut(id=e.id, type=e.type, v1=e.v1, v2=e.v2, node_id=e.node_id)
            for e in model.edges
        ],
        navmesh=[
            NavTriOut(id=t.id, node_id=t.node_id, v1=t.v1, v2=t.v2, v3=t.v3)
            for t in model.navmesh
        ],
        doors=[
            DoorOut(
                id=d.id, door_node_id=d.door_node_id, width=d.width,
                n1=d.n1, n2=d.n2, is_exit=d.is_exit,
            )
            for d in model.doors
        ],
        stairs=sorted(model.stairs),
        stair_specs=[
            StairSpecOut(
                id=int(spec.id),
                node_id=int(spec.node_id),
                riser=None if spec.riser is None else float(spec.riser),
                tread=None if spec.tread is None else float(spec.tread),
            )
            for spec in sorted(model.stair_specs.values(), key=lambda item: (item.id, item.node_id))
        ],
        source_nodes=_source_nodes_for_response(model),
        node_colors={k: list(v) for k, v in model.node_colors.items()},
        source_sha256=sess.map_sha256,
        formal_annotation_available=sess.formal_annotation is not None,
        formal_annotation_error=sess.formal_annotation_error,
    )


def _validate_grid_size(size: float) -> None:
    if not (GRID_SIZE_MIN <= size <= GRID_SIZE_MAX):
        raise HTTPException(
            status_code=400,
            detail=f"网格尺寸需在 {GRID_SIZE_MIN}~{GRID_SIZE_MAX} 之间",
        )


def _annotation_slug(map_name: str) -> str:
    stem = Path(map_name).stem or "current"
    return "".join(ch if ch.isalnum() or ch in ("-", "_", ".") else "_" for ch in stem)


def _safe_id_token(value: str) -> str:
    text = str(value)
    return "".join(ch if ch.isalnum() or ch in ("-", "_", ".") else "_" for ch in text) or "item"


def _is_building_graph_auto_edge_id(edge_id: str) -> bool:
    return str(edge_id).startswith("bg-edge-")


def _annotation_path(sess: _Session) -> Path:
    return ANNOTATION_DIR / f"{_annotation_slug(sess.map_name)}.annotations.json"


def _default_annotation_path(sess: _Session) -> Path:
    return DEFAULT_ANNOTATION_DIR / f"{_annotation_slug(sess.map_name)}.annotations.json"


def _formal_annotation_path(sess: _Session) -> Path:
    return ANNOTATION_DIR / f"{_annotation_slug(sess.map_name)}.ntca.json"


def _default_formal_annotation_path(sess: _Session) -> Path:
    return DEFAULT_ANNOTATION_DIR / f"{_annotation_slug(sess.map_name)}.ntca.json"


def _seed_topology_nodes(sess: _Session) -> None:
    """Generate auto topology nodes from Pathfinder doors."""
    nodes: dict[str, dict] = {}
    for door in sess.model.doors:
        center = sess.model.door_centers.get(door.door_node_id)
        if center is None:
            continue
        if door.is_exit:
            node_id = f"exit-door-{door.id}"
            nodes[node_id] = {
                "id": node_id,
                "type": "exit",
                "label": f"出口 {door.id}",
                "x": center.x,
                "y": center.y,
                "auto": True,
                "binding": {
                    "kind": "door",
                    "door_id": door.id,
                    "door_node_id": door.door_node_id,
                    "room_id": door.n1,
                },
            }
        else:
            node_id = f"transition-door-{door.id}"
            nodes[node_id] = {
                "id": node_id,
                "type": "transition",
                "label": f"过渡 {door.id}",
                "x": center.x,
                "y": center.y,
                "auto": True,
                "binding": {
                    "kind": "door",
                    "door_id": door.id,
                    "door_node_id": door.door_node_id,
                    "from_room": door.n1,
                    "to_room": door.n2,
                },
            }
    sess.topology_nodes = nodes


def _building_graph_metadata_list(sess: _Session, key: str) -> list[dict]:
    if not _is_building_graph_json_model(sess.model):
        return []
    raw = sess.model.params.get(key)
    if not raw:
        return []
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(payload, list):
        return []
    return [item for item in payload if isinstance(item, dict)]


def _seed_building_graph_source_nodes(sess: _Session) -> None:
    for item in _building_graph_metadata_list(sess, "_building_graph_topology_nodes_json"):
        try:
            node_id = str(item["id"])
            room_id = int(item["room_id"])
            x = float(item["x"])
            y = float(item["y"])
        except (KeyError, TypeError, ValueError):
            continue
        if node_id in sess.topology_nodes:
            continue
        sess.topology_nodes[node_id] = {
            "id": node_id,
            "type": "other",
            "label": str(item.get("label") or node_id),
            "x": x,
            "y": y,
            "auto": True,
            "binding": {
                "kind": "room",
                "room_id": room_id,
            },
        }


def _seed_building_graph_topology_edges(sess: _Session, grid_size: float = 0.5) -> None:
    if not _is_building_graph_json_model(sess.model):
        return
    for item in _building_graph_metadata_list(sess, "_building_graph_topology_edges_json"):
        source_edge_id = str(item.get("source_edge_id") or item.get("id") or "")
        routing = str(item.get("routing") or "auto")
        node_ids = [str(node_id) for node_id in item.get("node_ids", []) if node_id]
        if len(node_ids) < 2:
            continue
        for index, (from_node_id, to_node_id) in enumerate(zip(node_ids, node_ids[1:]), start=1):
            if from_node_id == to_node_id:
                continue
            edge_id = f"bg-edge-{_safe_id_token(source_edge_id)}-{index}"
            if edge_id in sess.topology_edges:
                continue
            try:
                if routing == "fixed":
                    edge = _build_fixed_topology_edge(
                        sess,
                        grid_size,
                        from_node_id,
                        to_node_id,
                        edge_id=edge_id,
                    )
                else:
                    edge = _build_topology_edge(
                        sess,
                        grid_size,
                        from_node_id,
                        to_node_id,
                        edge_id=edge_id,
                    )
            except HTTPException:
                try:
                    edge = _build_fixed_topology_edge(
                        sess,
                        grid_size,
                        from_node_id,
                        to_node_id,
                        edge_id=edge_id,
                    )
                except HTTPException:
                    continue
            edge["auto"] = True
            edge["source"] = "building_graph_edge"
            sess.topology_edges[edge_id] = edge


def _grid_for_session(sess: _Session, size: float):
    grid = sess.grid_cache.get(size)
    if grid is None:
        grid = build_grid(sess.model, size)
        sess.grid_cache[size] = grid
    return grid


def _distance_field_for_session(sess: _Session, size: float):
    df = sess.distance_cache.get(size)
    if df is None:
        grid = _grid_for_session(sess, size)
        df = build_distance_field(sess.model, grid)
        sess.distance_cache[size] = df
    return df


def _clear_parallel_plan_cache(sess: _Session) -> None:
    sess.parallel_plan_cache.clear()


def _attach_compile_display_metadata(sess: _Session, compiled: TopologyCompileResponse) -> TopologyCompileResponse:
    compiled.display_layers = [
        DisplayLayerInfo(**layer)
        for layer in _build_display_layers(sess.model)
    ]
    compiled.stairs = sorted(sess.model.stairs)
    return compiled


def _compiled_topology_for_session(sess: _Session, grid_size: float) -> TopologyCompileResponse:
    key = float(grid_size)
    cached = sess.parallel_plan_cache.get(key)
    if cached is not None:
        return cached[0]
    compiled = _attach_compile_display_metadata(sess, _compile_topology(sess, grid_size))
    sess.parallel_plan_cache[key] = (compiled, None)
    return compiled


def _parallel_plan_for_session(sess: _Session, grid_size: float):
    key = float(grid_size)
    cached = sess.parallel_plan_cache.get(key)
    if cached is not None:
        compiled, plan = cached
        if plan is not None:
            return compiled, plan
    else:
        compiled = _attach_compile_display_metadata(sess, _compile_topology(sess, grid_size))

    plan = build_parallel_plan(compiled.model_dump())
    sess.parallel_plan_cache[key] = (compiled, plan)
    return compiled, plan


def _point_out(point: Point) -> PointOut:
    return PointOut(x=point.x, y=point.y)


def _division_out(division) -> DivisionOut:
    return DivisionOut(
        id=division.id,
        room_id=division.room_id,
        grid_size=division.grid_size,
        axis=division.axis,
        position=division.position,
        line_start=_point_out(division.line_start),
        line_end=_point_out(division.line_end),
        sub_regions=[
            SubRegionOut(
                id=sr.id,
                label=sr.label,
                color=sr.color,
                cell_count=sr.cell_count,
                cell_keys=sr.cell_keys,
            )
            for sr in division.sub_regions
        ],
        balance_delta=division.balance_delta,
        snapped_to_balance=division.snapped_to_balance,
        parent_region_id=getattr(division, "parent_region_id", None),
        parent_cell_keys=list(getattr(division, "parent_cell_keys", []) or []),
    )


def _division_from_payload(payload: dict) -> Division:
    sub_regions = [
        SubRegion(
            id=sr["id"],
            label=sr.get("label", sr["id"]),
            color=tuple(sr.get("color", (0.2, 0.6, 1.0))),
            cell_keys=list(sr.get("cell_keys", [])),
        )
        for sr in payload.get("sub_regions", [])
    ]
    return Division(
        id=payload["id"],
        room_id=int(payload["room_id"]),
        grid_size=float(payload["grid_size"]),
        axis=payload["axis"],
        position=float(payload["position"]),
        line_start=Point(**payload["line_start"]),
        line_end=Point(**payload["line_end"]),
        sub_regions=sub_regions,
        balance_delta=int(payload.get("balance_delta", 0)),
        snapped_to_balance=bool(payload.get("snapped_to_balance", False)),
        parent_region_id=payload.get("parent_region_id"),
        parent_cell_keys=[str(key) for key in payload.get("parent_cell_keys", [])],
    )


def _topology_node_out(node: dict) -> TopologyNodeOut:
    return TopologyNodeOut(
        id=str(node["id"]),
        type=str(node["type"]),
        label=str(node.get("label") or node["id"]),
        x=float(node["x"]),
        y=float(node["y"]),
        binding=dict(node.get("binding") or {}),
        auto=bool(node.get("auto", False)),
    )


def _connector_overrides_from_binding(binding: dict) -> dict[str, list[str]] | None:
    overrides = binding.get("connector_cell_overrides")
    if not isinstance(overrides, dict):
        return None

    clean: dict[str, list[str]] = {}
    for region_id, keys in overrides.items():
        if not isinstance(keys, list):
            continue
        clean[str(region_id)] = [str(key) for key in keys]
    return clean


def _topology_edge_out(edge: dict) -> TopologyEdgeOut:
    return TopologyEdgeOut(
        id=str(edge["id"]),
        from_node_id=str(edge["from_node_id"]),
        to_node_id=str(edge["to_node_id"]),
        grid_size=float(edge["grid_size"]),
        routing=str(edge.get("routing") or "auto"),
        points=[
            PointOut(x=float(point["x"]), y=float(point["y"]))
            for point in edge.get("points", [])
        ],
        cell_keys=[str(key) for key in edge.get("cell_keys", [])],
        distance=float(edge.get("distance", 0.0)),
        manual_waypoints=[
            PointOut(x=float(point["x"]), y=float(point["y"]))
            for point in edge.get("manual_waypoints", [])
        ],
    )


def _topology_edge_from_payload(payload: dict) -> dict:
    edge = {
        "id": str(payload["id"]),
        "routing": str(payload.get("routing") or "auto"),
        "from_node_id": str(payload["from_node_id"]),
        "to_node_id": str(payload["to_node_id"]),
        "grid_size": float(payload["grid_size"]),
        "points": [
            {"x": float(point["x"]), "y": float(point["y"])}
            for point in payload.get("points", [])
        ],
        "cell_keys": [str(key) for key in payload.get("cell_keys", [])],
        "distance": float(payload.get("distance", 0.0)),
    }
    if edge["routing"] == "manual":
        edge["manual_waypoints"] = [
            {"x": float(point["x"]), "y": float(point["y"])}
            for point in payload.get("manual_waypoints", [])
        ]
    return edge


def _annotations_payload(sess: _Session) -> dict:
    return {
        "version": "1.1.0",
        "map_name": sess.map_name,
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "regions": [_division_out(d).model_dump() for d in sess.divisions.values()],
        "topology": {
            "nodes": [
                _topology_node_out(n).model_dump()
                for n in sess.topology_nodes.values()
            ],
            "edges": [
                _topology_edge_out(edge).model_dump()
                for edge in sess.topology_edges.values()
            ],
        },
    }


def _formal_supported(sess: _Session) -> bool:
    return Path(sess.map_name).suffix.lower() == ".txt"


def _formal_annotations_payload(sess: _Session) -> dict:
    base = deepcopy(
        sess.formal_annotation
        or create_annotation_for_source(sess.map_name, sess.map_sha256)
    )
    base["source"] = {"file": sess.map_name, "sha256": sess.map_sha256}
    spatial = base.setdefault("spatial", {})
    spatial["regions"] = [_division_out(d).model_dump() for d in sess.divisions.values()]
    spatial["topology"] = {
        "nodes": [
            _topology_node_out(node).model_dump()
            for node in sess.topology_nodes.values()
        ],
        "edges": [
            _topology_edge_out(edge).model_dump()
            for edge in sess.topology_edges.values()
        ],
    }
    spatial.setdefault("guidance_outlets", [])
    spatial.setdefault("disabled_auto_object_ids", [])
    base.setdefault("extensions", {})
    base["authoring"] = {
        **dict(base.get("authoring") or {}),
        "application": "pf-evac",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    validate_annotation_for_source(
        base,
        filename=sess.map_name,
        sha256=sess.map_sha256,
    )
    return base


def _write_json_atomic(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
    return path


def _save_formal_annotations(sess: _Session) -> Path | None:
    if not _formal_supported(sess):
        return None
    if sess.formal_annotation is None and sess.formal_annotation_error:
        return None
    payload = _formal_annotations_payload(sess)
    path = _write_json_atomic(_formal_annotation_path(sess), payload)
    sess.formal_annotation = payload
    sess.formal_annotation_error = None
    return path


def _save_annotations(sess: _Session) -> Path:
    ANNOTATION_DIR.mkdir(parents=True, exist_ok=True)
    path = _annotation_path(sess)
    _write_json_atomic(path, _annotations_payload(sess))
    _save_formal_annotations(sess)
    return path


def _remove_invalid_topology_edges(sess: _Session) -> None:
    node_ids = set(sess.topology_nodes)
    removed = False
    for edge_id, edge in list(sess.topology_edges.items()):
        if edge.get("from_node_id") not in node_ids or edge.get("to_node_id") not in node_ids:
            sess.topology_edges.pop(edge_id, None)
            removed = True
            continue
        if not _topology_edge_cell_keys_valid(sess, edge):
            sess.topology_edges.pop(edge_id, None)
            removed = True
    if removed:
        _clear_parallel_plan_cache(sess)


def _topology_edge_cell_keys_valid(sess: _Session, edge: dict) -> bool:
    try:
        grid_size = float(edge.get("grid_size"))
    except (TypeError, ValueError):
        return False
    if not (GRID_SIZE_MIN <= grid_size <= GRID_SIZE_MAX):
        return False
    if edge.get("routing") == "direct":
        return True
    cell_keys = [str(key) for key in edge.get("cell_keys", [])]
    if not cell_keys:
        return False
    try:
        valid_keys = _grid_for_session(sess, grid_size).cell_keys()
    except (TypeError, ValueError):
        return False
    return all(key in valid_keys for key in cell_keys)


def _remove_edges_for_node(sess: _Session, node_id: str) -> None:
    removed = False
    for edge_id, edge in list(sess.topology_edges.items()):
        if edge.get("from_node_id") == node_id or edge.get("to_node_id") == node_id:
            sess.topology_edges.pop(edge_id, None)
            removed = True
    if removed:
        _clear_parallel_plan_cache(sess)


def _load_annotations(sess: _Session) -> None:
    if _formal_supported(sess):
        formal_path = _formal_annotation_path(sess)
        if not formal_path.exists():
            formal_path = _default_formal_annotation_path(sess)
        if formal_path.exists():
            try:
                payload = json.loads(formal_path.read_text(encoding="utf-8"))
                payload = migrate_annotation_for_source(
                    payload,
                    filename=sess.map_name,
                    sha256=sess.map_sha256,
                )
                validate_annotation_for_source(
                    payload,
                    filename=sess.map_name,
                    sha256=sess.map_sha256,
                )
            except (OSError, json.JSONDecodeError, FormalContractError) as exc:
                sess.formal_annotation_error = f"正式标注未加载：{exc}"
                return
            sess.formal_annotation = payload
            _apply_formal_annotation(sess, payload)
            return

    path = _annotation_path(sess)
    if not path.exists():
        path = _default_annotation_path(sess)
    if not path.exists():
        if _formal_supported(sess):
            sess.formal_annotation = create_annotation_for_source(
                sess.map_name,
                sess.map_sha256,
            )
        return
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        sess.formal_annotation_error = f"旧标注未加载：{exc}"
        return

    if _formal_supported(sess):
        try:
            sess.formal_annotation = migrate_annotation_for_source(
                payload,
                filename=sess.map_name,
                sha256=sess.map_sha256,
            )
            validate_annotation_for_source(
                sess.formal_annotation,
                filename=sess.map_name,
                sha256=sess.map_sha256,
            )
        except FormalContractError as exc:
            sess.formal_annotation_error = f"旧标注迁移失败：{exc}"
    _apply_annotation_payload(sess, payload)


def _apply_annotation_payload(sess: _Session, payload: dict) -> None:

    divisions = {}
    for item in payload.get("regions", []):
        try:
            division = _division_from_payload(item)
        except (KeyError, TypeError, ValueError):
            continue
        divisions[division.id] = division
    sess.divisions = divisions
    for division in sess.divisions.values():
        _upsert_auto_transition_for_division(sess, division)

    # Start from current auto nodes, then overlay saved coordinates/labels and manual nodes.
    current_auto = dict(sess.topology_nodes)
    for item in payload.get("topology", {}).get("nodes", []):
        if not isinstance(item, dict) or "id" not in item:
            continue
        node = dict(item)
        if node.get("auto") and node["id"] in current_auto:
            merged = dict(current_auto[node["id"]])
            merged.update({
                "label": node.get("label", merged.get("label")),
                "x": node.get("x", merged.get("x")),
                "y": node.get("y", merged.get("y")),
            })
            saved_overrides = _connector_overrides_from_binding(node.get("binding") or {})
            if saved_overrides is not None:
                merged_binding = dict(merged.get("binding") or {})
                merged_binding["connector_cell_overrides"] = saved_overrides
                merged["binding"] = merged_binding
            sess.topology_nodes[node["id"]] = merged
        elif not node.get("auto"):
            sess.topology_nodes[node["id"]] = node

    edges = dict(sess.topology_edges)
    for item in payload.get("topology", {}).get("edges", []):
        if not isinstance(item, dict) or "id" not in item:
            continue
        try:
            edge = _topology_edge_from_payload(item)
        except (KeyError, TypeError, ValueError):
            continue
        if (
            _is_building_graph_json_model(sess.model)
            and _is_building_graph_auto_edge_id(edge["id"])
        ):
            continue
        endpoints = {edge.get("from_node_id"), edge.get("to_node_id")}
        for auto_edge_id, auto_edge in list(edges.items()):
            if not auto_edge.get("auto"):
                continue
            if {auto_edge.get("from_node_id"), auto_edge.get("to_node_id")} == endpoints:
                edges.pop(auto_edge_id, None)
        edges[edge["id"]] = edge
    sess.topology_edges = edges
    _remove_invalid_topology_edges(sess)


def _projected_topology_edge(sess: _Session, edge: dict, grid_size: float) -> dict | None:
    try:
        return _rebuild_topology_edge(sess, edge, grid_size)
    except (HTTPException, KeyError, TypeError, ValueError):
        return None


def _topology_edges_for_response(sess: _Session, grid_size: float | None = None) -> list[dict]:
    if grid_size is None:
        return list(sess.topology_edges.values())

    edges = []
    for edge in sess.topology_edges.values():
        projected = _projected_topology_edge(sess, edge, grid_size)
        if projected is not None:
            edges.append(projected)
    return edges


def _division_response_list(sess: _Session, grid_size: float | None = None) -> list[Division]:
    if grid_size is None:
        return list(sess.divisions.values())

    projected: dict[str, Division] = {}
    _leaf_regions_for_grid(sess, grid_size, projected_divisions=projected)
    return list(projected.values())


def _annotation_response(sess: _Session, grid_size: float | None = None) -> AnnotationResponse:
    return AnnotationResponse(
        map_name=sess.map_name,
        annotation_file=f"data/annotations/{_annotation_path(sess).name}",
        regions=[_division_out(div) for div in _division_response_list(sess, grid_size)],
        topology_nodes=[
            _topology_node_out(node) for node in sess.topology_nodes.values()
        ],
        topology_edges=[
            _topology_edge_out(edge) for edge in _topology_edges_for_response(sess, grid_size)
        ],
        formal_version="2.0.0",
        formal_annotation_file=f"data/annotations/{_formal_annotation_path(sess).name}",
        formal_annotation_error=sess.formal_annotation_error,
    )

# ---------------------------------------------------------------------------
# API 路由
# ---------------------------------------------------------------------------

@app.get("/api/health")
async def health():
    return {"status": "ok", "sessions": len(_sessions)}


@app.post("/api/load", response_model=LoadResponse)
async def load_map(file: UploadFile = File(...)):
    """上传并解析受支持地图源。"""
    # 1. 扩展名校验
    fname = file.filename or ""
    suffix = Path(fname).suffix.lower()
    if suffix not in {".txt", ".json"}:
        raise HTTPException(status_code=400, detail="仅支持 .txt / .json 格式地图文件")

    # 2. 读取（带大小上限，分块累计防绕过 Content-Length）
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="文件过大")
    if not data:
        raise HTTPException(status_code=400, detail="文件为空")

    # 3. 解码（容错：Pathfinder 导出为 UTF-8）
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="文件编码无法识别（应为 UTF-8）")

    if suffix == ".json":
        if not looks_like_building_graph_json(text):
            raise HTTPException(status_code=400, detail="不是有效的结构化建筑图 JSON")
        try:
            source = parse_building_graph_json(text, floor_names=BUILDING_GRAPH_ACTIVE_FLOORS)
            model = building_graph_to_map_model(source)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if not model.navmesh:
            raise HTTPException(status_code=400, detail="结构化建筑图缺少可显示 block 几何")
        return _build_load_response(model, fname, text, data)

    # 4. 内容嗅探
    if not _looks_like_pathfinder_txt(text):
        raise HTTPException(status_code=400, detail="不是有效的 Pathfinder 地图文件")

    # 5. 解析
    model = parse_pathfinder(text)
    if not model.navmesh:
        raise HTTPException(status_code=400, detail="地图缺少导航网格数据")

    return _build_load_response(model, fname, text, data)


@app.post("/api/load-reference", response_model=LoadResponse)
async def load_reference():
    """加载论文示意参考地图。"""
    if not REFERENCE_MAP.exists():
        raise HTTPException(status_code=404, detail="参考地图不存在")
    data = REFERENCE_MAP.read_bytes()
    text = data.decode("utf-8")
    model = parse_pathfinder(text)
    return _build_load_response(model, REFERENCE_MAP.name, text, data)


@app.get("/api/grid", response_model=GridResponse)
async def get_grid(
    session: str = Query(..., min_length=8, max_length=64),
    size: float = Query(0.5),
):
    """对指定会话的地图转格子。"""
    _validate_grid_size(size)
    sess = _get_session(session)

    grid = _grid_for_session(sess, size)

    return GridResponse(
        grid_size=size,
        count=len(grid.cells),
        cells=[
            GridCellOut(
                c=c.c, r=c.r, cx=c.cx, cy=c.cy, z=c.z, room_id=c.room_id
            )
            for c in grid.cells
        ],
    )


@app.get("/api/distance-field", response_model=DistanceFieldResponse)
async def get_distance_field(
    session: str = Query(..., min_length=8, max_length=64),
    size: float = Query(0.5),
):
    """计算指定会话地图的静态距离场。"""
    _validate_grid_size(size)
    sess = _get_session(session)

    df = _distance_field_for_session(sess, size)

    return DistanceFieldResponse(
        grid_size=size,
        max_distance=df.max_distance,
        field=df.field,
        reachable=len(df.field),
    )


@app.post("/api/simulate", response_model=SimulationResponse)
async def run_simulation(req: SimulateRequest):
    """运行疏散模拟，返回完整轨迹供前端回放。"""
    _validate_grid_size(req.grid_size)
    sess = _get_session(req.session_id)

    grid = _grid_for_session(sess, req.grid_size)
    df = _distance_field_for_session(sess, req.grid_size)

    # 生成人员
    if req.spawn_mode == "random":
        if req.count is None or req.count <= 0:
            raise HTTPException(status_code=400, detail="random 模式需指定 count")
        agents = spawn_random(grid, df, req.count, seed=req.seed)
    elif req.spawn_mode == "occupants":
        agents = spawn_from_occupants(sess.model, grid, df, limit=req.count)
    else:
        raise HTTPException(status_code=400, detail="spawn_mode 只支持 random / occupants")

    if not agents:
        raise HTTPException(status_code=400, detail="无法生成人员（无可达格或 occupants 为空）")

    # 运行模拟
    result = simulate(sess.model, grid, df, agents, max_steps=req.max_steps, seed=req.seed)

    return SimulationResponse(
        grid_size=result.grid_size,
        steps=result.steps,
        initial_count=result.initial_count,
        evac_time=result.evac_time,
        compute_seconds=result.compute_seconds,
        paths=result.paths,
        exit_steps=result.exit_steps,
        per_step=result.per_step,
    )

# 兼容旧前端缓存中出现过的双横线/拼写错误路径，避免 POST 掉入 StaticFiles 返回 405。
@app.post("/simulate--parael", response_model=ParallelSimulationResponse, include_in_schema=False)
@app.post("/simulate-parael", response_model=ParallelSimulationResponse, include_in_schema=False)
@app.post("/simulate--parallel", response_model=ParallelSimulationResponse, include_in_schema=False)
@app.post("/api/simulate--parael", response_model=ParallelSimulationResponse, include_in_schema=False)
@app.post("/api/simulate-parael", response_model=ParallelSimulationResponse, include_in_schema=False)
@app.post("/api/simulate--parallel", response_model=ParallelSimulationResponse, include_in_schema=False)
@app.post("/api/simulate-parallel", response_model=ParallelSimulationResponse)
async def run_parallel_simulation(req: ParallelSimulateRequest):
    """Run the topology-driven parallel cellular automaton simulation."""
    _validate_grid_size(req.grid_size)
    sess = _get_session(req.session_id)
    _remove_invalid_topology_edges(sess)
    compiled = _compiled_topology_for_session(sess, req.grid_size)
    if not compiled.ok:
        raise HTTPException(status_code=400, detail="拓扑编译存在错误，无法运行并行仿真")
    if compiled.stats.get("exits", 0) <= 0:
        raise HTTPException(status_code=400, detail="拓扑没有可用出口节点，无法运行并行仿真")
    if compiled.stats.get("edges", 0) <= 0:
        raise HTTPException(status_code=400, detail="当前网格尺寸下没有可用拓扑连线，无法运行并行仿真")
    if compiled.stats.get("connector_links", 0) <= 0:
        raise HTTPException(status_code=400, detail="拓扑没有连接器绑定，无法运行并行仿真")

    try:
        _, plan = _parallel_plan_for_session(sess, req.grid_size)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if req.spawn_mode == "random":
        if req.count is None or req.count <= 0:
            raise HTTPException(status_code=400, detail="random 模式需指定 count")
        agents = spawn_parallel_random(plan, req.count, seed=req.seed)
    elif req.spawn_mode == "occupants":
        points = [(occ.x, occ.y) for occ in sess.model.occupants]
        agents = spawn_parallel_from_points(plan, points, limit=req.count)
    else:
        raise HTTPException(status_code=400, detail="spawn_mode 只支持 random / occupants")

    if not agents:
        raise HTTPException(status_code=400, detail="无法生成人员（无可达拓扑区域或 occupants 为空）")

    result = simulate_parallel(
        plan,
        agents,
        max_steps=req.max_steps,
        seed=req.seed,
        record_state_matrices=req.include_state_matrices,
        record_paths=req.include_paths,
        record_region_series=req.include_detail_series,
        record_connector_series=req.include_detail_series,
        parallel_workers=req.parallel_workers,
    )
    return parallel_simulation_response(result)


@app.post("/api/simulate-parallel/scan", response_model=ParallelScanResponse)
async def run_parallel_scan_endpoint(req: ParallelScanRequest):
    """Run a compact batch scan for phase-transition experiments."""
    _validate_grid_size(req.grid_size)
    if any(count <= 0 or count > 10000 for count in req.counts):
        raise HTTPException(status_code=400, detail="counts 中的人数需在 1~10000 之间")
    if len(req.counts) * len(req.seeds) > 100:
        raise HTTPException(status_code=400, detail="批量扫描最多支持 100 个组合")

    sess = _get_session(req.session_id)
    _remove_invalid_topology_edges(sess)
    compiled = _compiled_topology_for_session(sess, req.grid_size)
    if not compiled.ok:
        raise HTTPException(status_code=400, detail="拓扑编译存在错误，无法运行并行仿真")
    if compiled.stats.get("exits", 0) <= 0:
        raise HTTPException(status_code=400, detail="拓扑没有可用出口节点，无法运行并行仿真")
    if compiled.stats.get("edges", 0) <= 0:
        raise HTTPException(status_code=400, detail="当前网格尺寸下没有可用拓扑连线，无法运行并行仿真")
    if compiled.stats.get("connector_links", 0) <= 0:
        raise HTTPException(status_code=400, detail="拓扑没有连接器绑定，无法运行并行仿真")

    try:
        _, plan = _parallel_plan_for_session(sess, req.grid_size)
        points = [(occ.x, occ.y) for occ in sess.model.occupants]
        scan = run_parallel_scan(
            plan,
            counts=req.counts,
            seeds=req.seeds,
            max_steps=req.max_steps,
            spawn_mode=req.spawn_mode,
            occupant_points=points,
            parallel_workers=req.parallel_workers,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return ParallelScanResponse(**scan)


@app.post("/api/regions/divide", response_model=DivisionResponse)
async def divide_region(req: RegionSplitRequest):
    """Create and store a grid-based A/B split for one current leaf region."""
    _validate_grid_size(req.grid_size)
    sess = _get_session(req.session_id)
    grid = _grid_for_session(sess, req.grid_size)
    parent_region_id = req.parent_region_id or _room_region_id(req.room_id)
    leaves = _leaf_regions_for_grid(sess, req.grid_size)
    parent = leaves.get(parent_region_id)
    if parent is None:
        raise HTTPException(status_code=400, detail="父区域不存在或已经被切分")
    if int(parent["room_id"]) != int(req.room_id):
        raise HTTPException(status_code=400, detail="父区域不属于请求房间")

    parent_keys = set(parent["cell_keys"])
    if req.target_cell_keys:
        requested_keys = {str(key) for key in req.target_cell_keys}
        if not requested_keys or not requested_keys.issubset(parent_keys):
            raise HTTPException(status_code=400, detail="目标切分格子不属于父区域")
        split_keys = sorted(requested_keys)
    else:
        split_keys = sorted(parent_keys)
    split_cells = _cells_for_keys(grid, split_keys)

    division_id = uuid.uuid4().hex
    try:
        division = split_cells_by_grid(
            grid=grid,
            room_id=req.room_id,
            cells=split_cells,
            axis=req.axis,
            position=req.position,
            division_id=division_id,
            parent_region_id=parent_region_id,
            sub_region_prefix=division_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    _remove_manual_nodes_for_parent_region(sess, parent_region_id)
    _remove_invalid_topology_edges(sess)
    sess.divisions[division.id] = division
    _upsert_auto_transition_for_division(sess, division)
    _clear_parallel_plan_cache(sess)
    _save_annotations(sess)
    return DivisionResponse(division=_division_out(division))


@app.get("/api/regions", response_model=RegionsListResponse)
async def get_regions(
    session: str = Query(..., min_length=8, max_length=64),
    size: float | None = Query(None),
):
    sess = _get_session(session)
    if size is not None:
        _validate_grid_size(size)
    return RegionsListResponse(
        divisions=[_division_out(div) for div in _division_response_list(sess, size)]
    )


@app.delete("/api/regions/{division_id}")
async def delete_region(
    division_id: str,
    session: str = Query(..., min_length=8, max_length=64),
):
    sess = _get_session(session)
    if division_id not in sess.divisions:
        raise HTTPException(status_code=404, detail="切分不存在")
    remove_ids = _division_and_descendant_ids(sess, division_id)
    for item_id in remove_ids:
        removed = sess.divisions.pop(item_id, None)
        if removed is not None:
            _remove_other_nodes_for_division(sess, removed)
    _remove_invalid_topology_edges(sess)
    _clear_parallel_plan_cache(sess)
    _save_annotations(sess)
    return {"success": True, "division_id": division_id, "removed": sorted(remove_ids)}


@app.get("/api/annotations", response_model=AnnotationResponse)
async def get_annotations(
    session: str = Query(..., min_length=8, max_length=64),
    size: float | None = Query(None),
):
    sess = _get_session(session)
    if size is not None:
        _validate_grid_size(size)
    return _annotation_response(sess, size)


def _formal_annotation_response(sess: _Session) -> FormalAnnotationResponse:
    if not _formal_supported(sess):
        raise HTTPException(status_code=400, detail="正式 NTCA 标注只支持 Pathfinder TXT 地图")
    if sess.formal_annotation is None and sess.formal_annotation_error:
        raise HTTPException(status_code=409, detail=sess.formal_annotation_error)
    payload = _formal_annotations_payload(sess)
    return FormalAnnotationResponse(
        filename=_formal_annotation_path(sess).name,
        annotation=payload,
        source_sha256=sess.map_sha256,
        valid=sess.formal_annotation_error is None,
        error=sess.formal_annotation_error,
    )


def _apply_formal_annotation(sess: _Session, payload: dict) -> None:
    sess.divisions = {}
    sess.topology_nodes = {}
    sess.topology_edges = {}
    _seed_topology_nodes(sess)
    _seed_building_graph_source_nodes(sess)
    _seed_building_graph_topology_edges(sess)
    _apply_annotation_payload(sess, {
        "regions": payload["spatial"]["regions"],
        "topology": payload["spatial"]["topology"],
    })
    for object_id in payload["spatial"].get("disabled_auto_object_ids", []):
        sess.topology_nodes.pop(str(object_id), None)
        sess.topology_edges.pop(str(object_id), None)
    _remove_invalid_topology_edges(sess)
    _clear_parallel_plan_cache(sess)


@app.get("/api/annotations/formal", response_model=FormalAnnotationResponse)
async def get_formal_annotation(
    session: str = Query(..., min_length=8, max_length=64),
):
    return _formal_annotation_response(_get_session(session))


@app.post("/api/annotations/formal/import", response_model=FormalAnnotationResponse)
async def import_formal_annotation(
    session: str = Form(..., min_length=8, max_length=64),
    file: UploadFile = File(...),
):
    sess = _get_session(session)
    if not _formal_supported(sess):
        raise HTTPException(status_code=400, detail="正式 NTCA 标注只支持 Pathfinder TXT 地图")
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="标注文件过大")
    try:
        raw = json.loads(data.decode("utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("标注根节点必须是 JSON 对象")
        payload = migrate_annotation_for_source(
            raw,
            filename=sess.map_name,
            sha256=sess.map_sha256,
        )
        validate_annotation_for_source(
            payload,
            filename=sess.map_name,
            sha256=sess.map_sha256,
        )
    except (UnicodeError, json.JSONDecodeError, ValueError, FormalContractError) as exc:
        raise HTTPException(status_code=400, detail=f"标注导入失败：{exc}") from exc
    sess.formal_annotation = payload
    sess.formal_annotation_error = None
    _apply_formal_annotation(sess, payload)
    _save_annotations(sess)
    return _formal_annotation_response(sess)


@app.get("/api/exports/annotation")
async def export_formal_annotation(
    session: str = Query(..., min_length=8, max_length=64),
):
    sess = _get_session(session)
    if not _formal_supported(sess):
        raise HTTPException(status_code=400, detail="正式 NTCA 标注只支持 Pathfinder TXT 地图")
    _save_formal_annotations(sess)
    payload = _formal_annotations_payload(sess)
    filename = _formal_annotation_path(sess).name
    return JSONResponse(
        content=payload,
        headers={"Content-Disposition": _attachment_disposition(filename, "map.ntca.json")},
    )


@app.get("/api/exports/legacy-annotation")
async def export_legacy_annotation(
    session: str = Query(..., min_length=8, max_length=64),
):
    """Export the version-1.1 annotation used by archived NTCA releases."""

    sess = _get_session(session)
    _save_annotations(sess)
    filename = _annotation_path(sess).name
    return JSONResponse(
        content=_annotations_payload(sess),
        headers={"Content-Disposition": _attachment_disposition(filename, "map.annotations.json")},
    )


@app.get("/api/exports/scenario-txt")
async def export_scenario_txt(
    session: str = Query(..., min_length=8, max_length=64),
    size: float = Query(0.5),
):
    """Export the map, annotation, and parameters as one Pathfinder TXT."""

    _validate_grid_size(size)
    sess = _get_session(session)
    if not _formal_supported(sess):
        raise HTTPException(status_code=400, detail="包含标注的 TXT 只支持 Pathfinder TXT 地图")
    annotation = _formal_annotations_payload(sess)
    parameters = deepcopy(FORMAL_DEFAULT_PARAMETERS)
    parameters["grid"]["flat_cell_size_m"] = size
    try:
        validate_formal_parameters(parameters)
        payload = build_scenario_file(
            sess.map_bytes,
            map_name=sess.map_name,
            annotation=annotation,
            parameters=parameters,
            application="pf-evac",
        )
    except (FormalContractError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"TXT 场景导出失败：{exc}") from exc
    return Response(
        content=payload,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": _attachment_disposition(sess.map_name, "scenario.txt"),
        },
    )


@app.get("/api/formal/parameters/defaults")
async def get_formal_parameter_defaults():
    return deepcopy(FORMAL_DEFAULT_PARAMETERS)


@app.post("/api/formal/compile")
async def compile_formal_scenario(req: FormalCompileRequest):
    sess = _get_session(req.session_id)
    if not _formal_supported(sess):
        raise HTTPException(status_code=400, detail="正式三文件编译只支持 Pathfinder TXT 地图")
    annotation = _formal_annotations_payload(sess)
    parameters = deepcopy(req.parameters or FORMAL_DEFAULT_PARAMETERS)
    try:
        validate_formal_parameters(parameters)
        with tempfile.TemporaryDirectory(prefix="pf-evac-formal-") as temporary:
            directory = Path(temporary)
            map_path = directory / sess.map_name
            annotation_path = directory / f"{Path(sess.map_name).stem}.ntca.json"
            parameters_path = directory / "parameters.json"
            map_path.write_bytes(sess.map_bytes)
            annotation_path.write_text(
                json.dumps(annotation, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            parameters_path.write_text(
                json.dumps(parameters, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            state = compile_three_file_scenario(map_path, annotation_path, parameters_path)
    except (OSError, FormalContractError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"正式场景编译失败：{exc}") from exc
    return state.payload


def _attachment_disposition(filename: str, ascii_fallback: str) -> str:
    ascii_filename = filename if filename.isascii() else ascii_fallback
    return (
        f"attachment; filename=\"{ascii_filename}\"; "
        f"filename*=UTF-8''{quote(filename)}"
    )


def _source_occupants_payload(sess: _Session) -> list[dict[str, float | int]]:
    return [
        {
            "id": int(occupant.id),
            "x": float(occupant.x),
            "y": float(occupant.y),
            "z": float(occupant.z),
        }
        for occupant in sess.model.occupants
    ]


def _scenario_filename(map_name: str) -> str:
    source_name = Path(map_name).name.strip()
    if not source_name:
        return "scenario.json"
    path = Path(source_name)
    filename = path.with_suffix(".json").name if path.suffix else f"{path.name}.json"
    return filename if filename and filename != ".json" else "scenario.json"


def _validate_scenario_exportable(
    compiled: TopologyCompileResponse,
    *,
    require_connected_topology: bool,
) -> None:
    if not compiled.ok:
        raise HTTPException(status_code=400, detail="拓扑编译存在错误，无法导出场景")
    if not require_connected_topology:
        return
    if compiled.stats.get("exits", 0) <= 0:
        raise HTTPException(status_code=400, detail="拓扑没有可用出口节点，无法导出场景")
    if compiled.stats.get("edges", 0) <= 0:
        raise HTTPException(status_code=400, detail="当前网格尺寸下没有可用拓扑连线，无法导出场景")
    if compiled.stats.get("connectors", 0) <= 0:
        raise HTTPException(status_code=400, detail="拓扑没有连接格点，无法导出场景")
    if compiled.stats.get("connector_links", 0) <= 0:
        raise HTTPException(status_code=400, detail="拓扑没有连接器绑定，无法导出场景")


def _scenario_source_payload(sess: _Session, source_occupants: list[dict[str, float | int]]) -> dict:
    source_kind = sess.model.params.get("_source_kind") or "pathfinder_txt"
    source = {
        "annotation_version": "1.1.0",
        "compiler": "pf-evac /api/topology/compile",
        "source_kind": source_kind,
        "occupants": "Pathfinder [occupants]",
        "occupant_count": len(source_occupants),
    }
    if _is_building_graph_json_model(sess.model):
        source.update({
            "building_id": sess.model.params.get("_building_id", ""),
            "building_name": sess.model.params.get("_building_name", ""),
            "source_floor_count": int(sess.model.params.get("_source_floor_count", "0") or 0),
            "virtual_transition_count": int(sess.model.params.get("_virtual_transition_door_count", "0") or 0),
            "virtual_exit_count": int(sess.model.params.get("_virtual_exit_door_count", "0") or 0),
            "occupants": "none",
        })
    return source


def _scenario_spawn_payload(sess: _Session, source_occupants: list[dict[str, float | int]]) -> dict:
    if source_occupants:
        return {
            "mode": "pathfinder_with_block_overrides",
            "count": len(source_occupants),
            "seed": None,
            "block_overrides": {},
        }
    if _is_building_graph_json_model(sess.model):
        return {
            "mode": "random",
            "count": BUILDING_GRAPH_DEFAULT_SPAWN_COUNT,
            "seed": None,
            "block_overrides": {},
        }
    return {
        "mode": "random",
        "count": 0,
        "seed": None,
        "block_overrides": {},
    }


def _scenario_display_geometry_payload(sess: _Session) -> dict | None:
    """Return additive source geometry used only by downstream renderers."""
    if (sess.model.params.get("_source_kind") or "pathfinder_txt") != "pathfinder_txt":
        return None
    if not sess.model.verts or not sess.model.navmesh:
        return None
    door_segments: dict[int, list[dict[str, float]]] = {}
    for edge in sorted(sess.model.edges, key=lambda item: item.id):
        if edge.type not in ("door", "exit_door") or edge.node_id is None:
            continue
        first = sess.model.verts.get(edge.v1)
        second = sess.model.verts.get(edge.v2)
        if first is None or second is None:
            continue
        door_segments.setdefault(int(edge.node_id), [
            {"x": float(first.x), "y": float(first.y), "z": float(first.z)},
            {"x": float(second.x), "y": float(second.y), "z": float(second.z)},
        ])

    doors = []
    for door in sorted(sess.model.doors, key=lambda item: item.id):
        item = {
            "id": int(door.id),
            "node_id": int(door.door_node_id),
            "width": float(door.width),
            "from_room": int(door.n1),
            "to_room": None if door.n2 is None else int(door.n2),
        }
        center = sess.model.door_centers.get(door.door_node_id)
        if center is not None:
            item["center"] = {
                "x": float(center.x),
                "y": float(center.y),
                "z": float(center.z),
            }
        endpoints = door_segments.get(door.door_node_id)
        if endpoints is not None:
            item["endpoints"] = endpoints
        doors.append(item)

    return {
        "schema": "pf-evac.pathfinder-display-geometry",
        "version": "1.0.0",
        "units": "m",
        "coordinate_system": "pathfinder_xyz",
        "floor_elevations": sorted({float(floor.z) for floor in sess.model.floors}),
        "vertices": [
            {
                "id": int(vertex.id),
                "x": float(vertex.x),
                "y": float(vertex.y),
                "z": float(vertex.z),
            }
            for vertex in sorted(sess.model.verts.values(), key=lambda item: item.id)
        ],
        "triangles": [
            {
                "id": int(triangle.id),
                "node_id": int(triangle.node_id),
                "type": str(triangle.type),
                "vertex_ids": [
                    int(triangle.v1),
                    int(triangle.v2),
                    int(triangle.v3),
                ],
            }
            for triangle in sorted(sess.model.navmesh, key=lambda item: item.id)
        ],
        "stairs": [
            {
                "id": int(spec.id),
                "node_id": int(spec.node_id),
                "riser": None if spec.riser is None else float(spec.riser),
                "tread": None if spec.tread is None else float(spec.tread),
            }
            for spec in sorted(
                sess.model.stair_specs.values(),
                key=lambda item: (item.id, item.node_id),
            )
        ],
        "doors": doors,
    }


def _scenario_payload(sess: _Session, grid_size: float) -> dict:
    _remove_invalid_topology_edges(sess)
    compiled = _compiled_topology_for_session(sess, grid_size)
    _validate_scenario_exportable(
        compiled,
        require_connected_topology=_is_building_graph_json_model(sess.model),
    )
    source_occupants = _source_occupants_payload(sess)
    payload = {
        "schema": "pf-evac.ntca-compiled-scenario",
        "version": "1.0.0",
        "map_name": sess.map_name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "grid_size": grid_size,
        "source": _scenario_source_payload(sess, source_occupants),
        "source_occupants": source_occupants,
        "spawn": _scenario_spawn_payload(sess, source_occupants),
        "compiled": compiled.model_dump(),
    }
    display_geometry = _scenario_display_geometry_payload(sess)
    if display_geometry is not None:
        payload["display_geometry"] = display_geometry
    return payload


@app.get("/api/exports/scenario")
async def export_scenario(
    session: str = Query(..., min_length=8, max_length=64),
    size: float = Query(0.5),
):
    _validate_grid_size(size)
    sess = _get_session(session)
    filename = _scenario_filename(sess.map_name)
    return JSONResponse(
        content=_scenario_payload(sess, size),
        headers={
            "Content-Disposition": _attachment_disposition(
                filename,
                "scenario.json",
            )
        },
    )


@app.post("/api/annotations/save", response_model=AnnotationResponse)
async def save_annotations(req: AnnotationSaveRequest):
    sess = _get_session(req.session_id)
    _save_annotations(sess)
    return _annotation_response(sess)


@app.get("/api/topology/nodes", response_model=TopologyNodesResponse)
async def get_topology_nodes(session: str = Query(..., min_length=8, max_length=64)):
    sess = _get_session(session)
    return TopologyNodesResponse(
        nodes=[_topology_node_out(node) for node in sess.topology_nodes.values()]
    )


@app.get("/api/topology/edges", response_model=TopologyEdgesResponse)
async def get_topology_edges(
    session: str = Query(..., min_length=8, max_length=64),
    size: float | None = Query(None),
):
    sess = _get_session(session)
    if size is not None:
        _validate_grid_size(size)
    _remove_invalid_topology_edges(sess)
    return TopologyEdgesResponse(
        edges=[
            _topology_edge_out(edge)
            for edge in _topology_edges_for_response(sess, size)
        ]
    )


@app.post("/api/topology/compile", response_model=TopologyCompileResponse)
async def compile_topology(req: TopologyCompileRequest):
    """Compile annotations into the first algorithm-ready topology graph."""
    _validate_grid_size(req.grid_size)
    sess = _get_session(req.session_id)
    _remove_invalid_topology_edges(sess)
    return _compiled_topology_for_session(sess, req.grid_size)


@app.post("/api/topology/nodes", response_model=TopologyNodeOut)
async def create_topology_node(req: TopologyNodeCreateRequest):
    sess = _get_session(req.session_id)
    if req.type == "transition":
        _validate_transition_node_binding(sess, req.grid_size, req.x, req.y, req.binding)
    else:
        _validate_other_node_binding(sess, req.grid_size, req.x, req.y, req.binding)
    binding = _binding_with_grid(req.binding, req.grid_size)

    node_type = req.type
    node_id = f"{node_type}-{uuid.uuid4().hex[:10]}"
    count = len([n for n in sess.topology_nodes.values() if n.get("type") == node_type]) + 1
    default_label = "过渡节点" if node_type == "transition" else "其他节点"
    node = {
        "id": node_id,
        "type": node_type,
        "label": req.label or f"{default_label} {count}",
        "x": req.x,
        "y": req.y,
        "auto": False,
        "binding": binding,
    }
    sess.topology_nodes[node_id] = node
    _clear_parallel_plan_cache(sess)
    _save_annotations(sess)
    return _topology_node_out(node)


@app.post("/api/topology/nodes/{node_id}/move", response_model=TopologyNodeOut)
async def move_topology_node(node_id: str, req: TopologyNodeMoveRequest):
    sess = _get_session(req.session_id)
    node = sess.topology_nodes.get(node_id)
    if node is None:
        raise HTTPException(status_code=404, detail="拓扑节点不存在")
    if node.get("type") == "other":
        _validate_other_node_binding(sess, req.grid_size, req.x, req.y, node.get("binding") or {})
    elif node.get("type") == "transition" and not node.get("auto"):
        _validate_transition_node_binding(sess, req.grid_size, req.x, req.y, node.get("binding") or {})
    node["x"] = req.x
    node["y"] = req.y
    _refresh_edges_for_node(sess, node_id)
    _clear_parallel_plan_cache(sess)
    _save_annotations(sess)
    return _topology_node_out(node)


def _topology_node_region_ids_for_grid(
    sess: _Session,
    node: dict,
    grid_size: float,
) -> tuple[dict[str, dict], set[str]]:
    grid = _grid_for_session(sess, grid_size)
    leaves = _leaf_regions_for_grid(sess, grid_size)
    cell_region: dict[str, str] = {}
    for region_id, leaf in leaves.items():
        for key in leaf.get("cell_keys", []):
            cell_region[str(key)] = region_id

    region_ids: set[str] = set()
    for cell in _node_region_cells(sess, grid, node, cell_region):
        region_id = cell_region.get(cell.key)
        if region_id is not None:
            region_ids.add(region_id)
    return leaves, region_ids


@app.post("/api/topology/nodes/{node_id}/connector-overrides", response_model=TopologyNodeOut)
async def update_topology_connector_overrides(
    node_id: str,
    req: TopologyConnectorOverridesRequest,
):
    _validate_grid_size(req.grid_size)
    sess = _get_session(req.session_id)
    node = sess.topology_nodes.get(node_id)
    if node is None:
        raise HTTPException(status_code=404, detail="拓扑节点不存在")
    if node.get("type") not in {"exit", "transition"}:
        raise HTTPException(status_code=400, detail="只有出口节点和过渡节点可以编辑连接格点")

    leaves, valid_region_ids = _topology_node_region_ids_for_grid(sess, node, req.grid_size)
    if not valid_region_ids:
        raise HTTPException(status_code=400, detail="节点无法归属到当前网格区域")

    clean: dict[str, list[str]] = {}
    for raw_region_id, raw_keys in req.overrides.items():
        region_id = str(raw_region_id)
        if region_id not in valid_region_ids:
            raise HTTPException(status_code=400, detail=f"节点不属于区域 {region_id}")
        leaf_keys = {str(key) for key in leaves[region_id].get("cell_keys", [])}
        keys: list[str] = []
        seen: set[str] = set()
        for raw_key in raw_keys or []:
            key = str(raw_key)
            if key in seen:
                continue
            if key not in leaf_keys:
                raise HTTPException(status_code=400, detail=f"连接格子 {key} 不属于区域 {region_id}")
            seen.add(key)
            keys.append(key)
        clean[region_id] = keys

    binding = dict(node.get("binding") or {})
    if clean:
        binding["connector_cell_overrides"] = clean
    else:
        binding.pop("connector_cell_overrides", None)
    node["binding"] = binding

    _clear_parallel_plan_cache(sess)
    _save_annotations(sess)
    return _topology_node_out(node)


@app.delete("/api/topology/nodes/{node_id}")
async def delete_topology_node(
    node_id: str,
    session: str = Query(..., min_length=8, max_length=64),
):
    sess = _get_session(session)
    node = sess.topology_nodes.get(node_id)
    if node is None:
        raise HTTPException(status_code=404, detail="拓扑节点不存在")
    sess.topology_nodes.pop(node_id, None)
    _remove_edges_for_node(sess, node_id)
    _clear_parallel_plan_cache(sess)
    _save_annotations(sess)
    return {"success": True, "node_id": node_id}


@app.post("/api/topology/edges/preview", response_model=TopologyEdgeOut)
async def preview_topology_edge(req: TopologyEdgeRequest):
    _validate_grid_size(req.grid_size)
    sess = _get_session(req.session_id)
    if req.routing == "direct":
        edge = _build_direct_topology_edge(
            sess,
            req.grid_size,
            req.from_node_id,
            req.to_node_id,
            edge_id="preview",
        )
    else:
        edge = _build_topology_edge(
            sess,
            req.grid_size,
            req.from_node_id,
            req.to_node_id,
            edge_id="preview",
        )
    return _topology_edge_out(edge)


@app.post("/api/topology/edges", response_model=TopologyEdgeOut)
async def create_topology_edge(req: TopologyEdgeRequest):
    _validate_grid_size(req.grid_size)
    sess = _get_session(req.session_id)
    if req.routing == "direct":
        edge = _build_direct_topology_edge(
            sess,
            req.grid_size,
            req.from_node_id,
            req.to_node_id,
        )
    else:
        edge = _build_topology_edge(
            sess,
            req.grid_size,
            req.from_node_id,
            req.to_node_id,
        )
    _remove_duplicate_topology_edge(sess, edge)
    sess.topology_edges[edge["id"]] = edge
    _clear_parallel_plan_cache(sess)
    _save_annotations(sess)
    return _topology_edge_out(edge)


@app.post("/api/topology/edges/manual-preview", response_model=TopologyEdgeOut)
async def preview_manual_topology_edge(req: TopologyManualEdgeRequest):
    _validate_grid_size(req.grid_size)
    sess = _get_session(req.session_id)
    edge = _build_manual_topology_edge(
        sess,
        req.grid_size,
        req.from_node_id,
        req.to_node_id,
        [point.model_dump() for point in req.waypoints],
        edge_id="preview",
    )
    return _topology_edge_out(edge)


@app.post("/api/topology/edges/manual", response_model=TopologyEdgeOut)
async def create_manual_topology_edge(req: TopologyManualEdgeRequest):
    _validate_grid_size(req.grid_size)
    sess = _get_session(req.session_id)
    edge = _build_manual_topology_edge(
        sess,
        req.grid_size,
        req.from_node_id,
        req.to_node_id,
        [point.model_dump() for point in req.waypoints],
    )
    _remove_duplicate_topology_edge(sess, edge)
    sess.topology_edges[edge["id"]] = edge
    _clear_parallel_plan_cache(sess)
    _save_annotations(sess)
    return _topology_edge_out(edge)


@app.delete("/api/topology/edges/{edge_id}")
async def delete_topology_edge(
    edge_id: str,
    session: str = Query(..., min_length=8, max_length=64),
):
    sess = _get_session(session)
    if sess.topology_edges.pop(edge_id, None) is None:
        raise HTTPException(status_code=404, detail="拓扑连线不存在")
    _clear_parallel_plan_cache(sess)
    _save_annotations(sess)
    return {"success": True, "edge_id": edge_id}


# ---------------------------------------------------------------------------
# 静态前端（必须放在 API 路由之后；StaticFiles 自带路径遍历防护）
# ---------------------------------------------------------------------------

@app.middleware("http")
async def no_cache_static_middleware(request: Request, call_next):
    """开发期禁止缓存 HTML/JS/CSS，避免 Cloudflare/浏览器缓存旧版导致新功能不生效。"""
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.endswith((".html", ".js", ".css")):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response

if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
