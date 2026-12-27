from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

from .contracts import (
    ANNOTATION_SCHEMA,
    ANNOTATION_VERSION,
    ContractError,
    file_sha256,
    read_json_object,
    write_json_object,
)


def create_annotation(map_path: str | Path) -> dict[str, Any]:
    source = Path(map_path)
    return create_annotation_for_source(source.name, file_sha256(source))


def create_annotation_for_source(filename: str, sha256: str) -> dict[str, Any]:
    if not isinstance(filename, str) or not filename:
        raise ContractError("source filename must be a nonempty string")
    if not isinstance(sha256, str) or len(sha256) != 64:
        raise ContractError("source sha256 must contain 64 hexadecimal characters")
    return {
        "schema": ANNOTATION_SCHEMA,
        "version": ANNOTATION_VERSION,
        "source": {"file": filename, "sha256": sha256},
        "spatial": {
            "regions": [],
            "guidance_outlets": [],
            "topology": {"nodes": [], "edges": []},
            "disabled_auto_object_ids": [],
        },
        "extensions": {},
    }


def load_annotation(path: str | Path, map_path: str | Path) -> dict[str, Any]:
    payload = read_json_object(path, label="annotation")
    normalized = migrate_annotation(payload, map_path)
    validate_annotation(normalized, map_path)
    return normalized


def save_annotation(
    path: str | Path,
    payload: dict[str, Any],
    map_path: str | Path,
) -> Path:
    normalized = migrate_annotation(payload, map_path)
    validate_annotation(normalized, map_path)
    return write_json_object(path, normalized)


def migrate_annotation(payload: dict[str, Any], map_path: str | Path) -> dict[str, Any]:
    source = Path(map_path)
    return migrate_annotation_for_source(
        payload,
        filename=source.name,
        sha256=file_sha256(source),
    )


def migrate_annotation_for_source(
    payload: dict[str, Any],
    *,
    filename: str,
    sha256: str,
) -> dict[str, Any]:
    if payload.get("schema") == ANNOTATION_SCHEMA:
        if payload.get("version") != ANNOTATION_VERSION:
            raise ContractError(f"unsupported annotation version: {payload.get('version')!r}")
        return deepcopy(payload)

    legacy_version = str(payload.get("version") or "")
    if legacy_version not in {"1.0.0", "1.1.0", ""}:
        raise ContractError(f"unsupported legacy annotation version: {legacy_version!r}")

    migrated = create_annotation_for_source(filename, sha256)
    migrated["migrated_from"] = {
        "schema": "pf-evac.annotation",
        "version": legacy_version or "unknown",
        "map_name": payload.get("map_name"),
        "saved_at": payload.get("saved_at"),
    }
    migrated["spatial"]["regions"] = deepcopy(payload.get("regions") or [])
    topology = payload.get("topology") or {}
    migrated["spatial"]["topology"] = {
        "nodes": deepcopy(topology.get("nodes") or []),
        "edges": deepcopy(topology.get("edges") or []),
    }
    known = {"version", "map_name", "saved_at", "regions", "topology"}
    migrated["extensions"]["legacy_unknown"] = {
        key: deepcopy(value) for key, value in payload.items() if key not in known
    }
    return migrated


def validate_annotation(payload: dict[str, Any], map_path: str | Path) -> None:
    validate_annotation_for_source(
        payload,
        filename=Path(map_path).name,
        sha256=file_sha256(map_path),
    )


def validate_annotation_for_source(
    payload: dict[str, Any],
    *,
    filename: str,
    sha256: str,
) -> None:
    if payload.get("schema") != ANNOTATION_SCHEMA:
        raise ContractError(f"annotation.schema must be {ANNOTATION_SCHEMA!r}")
    if payload.get("version") != ANNOTATION_VERSION:
        raise ContractError(f"unsupported annotation version: {payload.get('version')!r}")
    source = payload.get("source")
    if not isinstance(source, dict):
        raise ContractError("annotation.source must be an object")
    if source.get("sha256") != sha256:
        raise ContractError(
            "annotation source hash does not match TXT; explicit rebind/migration is required"
        )
    if source.get("file") != filename:
        raise ContractError("annotation source filename does not match TXT")
    spatial = payload.get("spatial")
    if not isinstance(spatial, dict):
        raise ContractError("annotation.spatial must be an object")
    topology = spatial.get("topology")
    if not isinstance(topology, dict):
        raise ContractError("annotation.spatial.topology must be an object")
    for key in ("regions", "guidance_outlets"):
        if not isinstance(spatial.get(key), list):
            raise ContractError(f"annotation.spatial.{key} must be an array")
    for key in ("nodes", "edges"):
        if not isinstance(topology.get(key), list):
            raise ContractError(f"annotation.spatial.topology.{key} must be an array")
    disabled = spatial.get("disabled_auto_object_ids")
    if not isinstance(disabled, list) or not all(isinstance(item, str) and item for item in disabled):
        raise ContractError("annotation.spatial.disabled_auto_object_ids must be a string array")

    _validate_unique_ids(spatial["regions"], "annotation.spatial.regions")
    _validate_unique_ids(topology["nodes"], "annotation.spatial.topology.nodes")
    _validate_unique_ids(topology["edges"], "annotation.spatial.topology.edges")
    _validate_guidance(spatial["guidance_outlets"])


def to_legacy_annotation(payload: dict[str, Any], map_path: str | Path) -> dict[str, Any]:
    validate_annotation(payload, map_path)
    spatial = payload["spatial"]
    return {
        "version": "1.1.0",
        "map_name": Path(map_path).name,
        "regions": deepcopy(spatial["regions"]),
        "topology": deepcopy(spatial["topology"]),
    }


def rebind_annotation_source(
    payload: dict[str, Any],
    map_path: str | Path,
) -> dict[str, Any]:
    """Explicitly bind an annotation copy to a source after user confirmation."""

    rebound = deepcopy(payload)
    source = Path(map_path)
    rebound["source"] = {"file": source.name, "sha256": file_sha256(source)}
    validate_annotation(rebound, source)
    return rebound


def _validate_unique_ids(items: list[Any], label: str) -> None:
    seen: set[str] = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ContractError(f"{label}[{index}] must be an object")
        item_id = item.get("id")
        if not isinstance(item_id, str) or not item_id:
            raise ContractError(f"{label}[{index}].id must be a nonempty string")
        if item_id in seen:
            raise ContractError(f"duplicate id {item_id!r} in {label}")
        seen.add(item_id)


def _validate_guidance(items: list[Any]) -> None:
    _validate_unique_ids(items, "annotation.spatial.guidance_outlets")
    for index, item in enumerate(items):
        _string(item, "block_id", f"guidance_outlets[{index}]")
        outlets = item.get("outlet_node_ids")
        if not isinstance(outlets, list) or not outlets or not all(
            isinstance(value, str) and value for value in outlets
        ):
            raise ContractError(f"guidance_outlets[{index}].outlet_node_ids must be a nonempty string array")


def _string(value: dict[str, Any], key: str, label: str) -> str:
    item = value.get(key)
    if not isinstance(item, str) or not item:
        raise ContractError(f"{label}.{key} must be a nonempty string")
    return item
