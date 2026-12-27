from __future__ import annotations

from typing import Any


# 这些字段是 build_parallel_plan() 后续构建 Block、Network 和缓存槽的最低输入。
REQUIRED_COMPILED_KEYS = (
    "ok",
    "grid_size",
    "regions",
    "region_runtimes",
    "nodes",
    "edges",
    "connectors",
    "adjacency",
    "exit_node_ids",
)


def validate_compiled_scenario(payload: dict[str, Any]) -> None:
    """校验场景包装和 compiled 对象是否满足算法入口要求。"""
    if not isinstance(payload, dict):
        raise ValueError("scenario payload must be an object")
    if "compiled" not in payload or not isinstance(payload["compiled"], dict):
        raise ValueError("scenario requires a compiled object")

    compiled = payload["compiled"]
    missing = [key for key in REQUIRED_COMPILED_KEYS if key not in compiled]
    if missing:
        raise ValueError(f"compiled scenario missing keys: {', '.join(missing)}")
    if compiled.get("ok") is not True:
        raise ValueError("compiled scenario is not marked ok")
    if not compiled.get("region_runtimes"):
        raise ValueError("compiled scenario must contain at least one block runtime")
    if not compiled.get("nodes"):
        raise ValueError("compiled scenario must contain network nodes")
    if not compiled.get("exit_node_ids"):
        raise ValueError("compiled scenario must contain at least one exit node")
