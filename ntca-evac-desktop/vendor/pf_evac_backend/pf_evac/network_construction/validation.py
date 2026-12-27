"""Topology compile issue and reachability validation helpers."""

from __future__ import annotations

from collections import deque

from api.schemas import CompiledTopologyNodeOut, TopologyCompileIssueOut


def issue(
    severity: str,
    code: str,
    message: str,
    *,
    node_id: str | None = None,
    edge_id: str | None = None,
    region_id: str | None = None,
) -> TopologyCompileIssueOut:
    return TopologyCompileIssueOut(
        severity=severity,
        code=code,
        message=message,
        node_id=node_id,
        edge_id=edge_id,
        region_id=region_id,
    )


def add_reachability_issues(
    nodes: list[CompiledTopologyNodeOut],
    adjacency: dict[str, set[str]],
    issues: list[TopologyCompileIssueOut],
) -> list[str]:
    node_by_id = {node.id: node for node in nodes}
    exit_node_ids = sorted(node.id for node in nodes if node.type == "exit")
    if not exit_node_ids:
        issues.append(issue(
            "error",
            "NO_EXIT_NODE",
            "拓扑图中没有出口节点",
        ))
        return []

    visited = set(exit_node_ids)
    queue = deque(exit_node_ids)
    while queue:
        node_id = queue.popleft()
        for next_id in adjacency.get(node_id, set()):
            if next_id in visited:
                continue
            visited.add(next_id)
            queue.append(next_id)

    for node_id in sorted(node_by_id):
        if node_id in visited:
            continue
        node = node_by_id[node_id]
        degree = len(adjacency.get(node_id, set()))
        issues.append(issue(
            "error" if degree > 0 else "warning",
            "NODE_NO_PATH_TO_EXIT" if degree > 0 else "NODE_ISOLATED",
            f"节点 {node.label} {'无法连通到出口' if degree > 0 else '没有连线'}",
            node_id=node_id,
        ))

    return exit_node_ids


_issue = issue
_add_reachability_issues = add_reachability_issues
