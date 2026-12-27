from __future__ import annotations

from typing import Any


def format_block_label(block_id: object, label: object | None = None) -> str:
    """Return the UI label used for a Block across Program A."""
    text_id = str(block_id or "").strip()
    text_label = str(label or "").strip()
    if not text_id:
        return text_label or "-"
    if not text_label or text_label == text_id:
        return text_id
    return f"{text_label} ({text_id})"


def format_block_name_from_plan(plan: Any, block_id: object) -> str:
    text_id = str(block_id or "").strip()
    block = (getattr(plan, "blocks", {}) or {}).get(text_id) if plan is not None else None
    return format_block_label(text_id, getattr(block, "label", None))


def format_block_name_from_compiled(compiled: dict[str, Any], block_id: object) -> str:
    text_id = str(block_id or "").strip()
    return format_block_label(text_id, _compiled_block_label(compiled, text_id))


def _compiled_block_label(compiled: dict[str, Any], block_id: str) -> str | None:
    for region in compiled.get("regions", []) or []:
        if not isinstance(region, dict) or str(region.get("id")) != block_id:
            continue
        label = region.get("label") or region.get("name")
        return str(label) if label else None
    return None
