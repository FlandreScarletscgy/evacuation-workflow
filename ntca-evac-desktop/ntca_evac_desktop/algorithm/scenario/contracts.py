from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
from typing import Any


ANNOTATION_SCHEMA = "ntca.annotation"
ANNOTATION_VERSION = "2.0.0"
PARAMETERS_SCHEMA = "ntca.parameters"
PARAMETERS_VERSION = "1.0.0"


class ContractError(ValueError):
    """A source, annotation, or parameter contract is invalid."""


def file_sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def canonical_hash(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def merge_defaults(defaults: dict[str, Any], value: dict[str, Any]) -> dict[str, Any]:
    """Deep-merge known defaults while preserving all caller-owned fields."""
    merged = deepcopy(defaults)
    for key, item in value.items():
        if isinstance(item, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge_defaults(merged[key], item)
        else:
            merged[key] = deepcopy(item)
    return merged


def read_json_object(path: str | Path, *, label: str) -> dict[str, Any]:
    source = Path(path)
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ContractError(f"cannot read {label}: {source}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ContractError(f"{label} must contain one JSON object: {source}")
    return payload


def write_json_object(path: str | Path, payload: dict[str, Any]) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return target
