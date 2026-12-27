from __future__ import annotations

from dataclasses import dataclass
import math
import random
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any

from .block_labels import format_block_label


@dataclass(frozen=True)
class PeopleRow:
    block_id: str
    display_name: str
    current_count: int


def build_people_rows(*, plan: Any, agents: list[Any]) -> list[PeopleRow]:
    counts = _agent_counts_by_block(agents)
    rows: list[PeopleRow] = []
    for block_id, block in (getattr(plan, "blocks", {}) or {}).items():
        text_id = str(block_id)
        rows.append(PeopleRow(
            block_id=text_id,
            display_name=_display_name(block, text_id),
            current_count=counts.get(text_id, 0),
        ))
    return sorted(rows, key=lambda row: _natural_key(row.display_name))


def parse_desired_counts(rows: list[PeopleRow], values: dict[str, str]) -> dict[str, int]:
    out: dict[str, int] = {}
    row_lookup = {row.block_id: row for row in rows}
    for block_id, row in row_lookup.items():
        raw = str(values.get(block_id, row.current_count)).strip()
        try:
            count = int(raw)
        except ValueError as exc:
            raise ValueError(f"{row.display_name} 的修改人数必须是非负整数") from exc
        if count < 0:
            raise ValueError(f"{row.display_name} 的修改人数必须是非负整数")
        out[block_id] = count
    return out


def parse_total_count(value: str) -> int:
    raw = str(value).strip()
    try:
        count = int(raw)
    except ValueError as exc:
        raise ValueError("目标总人数必须是非负整数") from exc
    if count < 0:
        raise ValueError("目标总人数必须是非负整数")
    return count


def distribute_total_count_across_blocks(
    *,
    plan: Any,
    total_count: int,
    seed: int | None,
) -> dict[str, int]:
    total = max(0, int(total_count))
    block_ids = [str(block_id) for block_id in (getattr(plan, "blocks", {}) or {})]
    counts = {block_id: 0 for block_id in block_ids}
    candidates = _reachable_candidate_block_ids(plan)
    if total <= 0 or not candidates:
        return counts

    rng = random.Random(seed)
    pool = list(candidates)
    rng.shuffle(pool)
    chosen = pool[: min(total, len(pool))]
    for _index in range(total - len(chosen)):
        chosen.append(rng.choice(candidates))
    for block_id in chosen:
        counts[str(block_id)] = counts.get(str(block_id), 0) + 1
    return counts


def overrides_from_desired_counts(
    *,
    desired_counts: dict[str, int],
    default_counts: dict[str, int],
) -> dict[str, int]:
    overrides: dict[str, int] = {}
    for block_id, count in desired_counts.items():
        normalized = max(0, int(count))
        if normalized != int(default_counts.get(block_id, 0)):
            overrides[str(block_id)] = normalized
    return overrides


class PeopleManagerDialog(tk.Toplevel):
    """Scrollable block-level people editor."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        get_rows,
        apply_counts,
        clear_all,
        restore_default,
        apply_total_count=None,
        confirm_action=None,
    ) -> None:
        super().__init__(master)
        self.get_rows = get_rows
        self.apply_counts = apply_counts
        self.clear_all = clear_all
        self.restore_default = restore_default
        self.apply_total_count = apply_total_count
        self.confirm_action = confirm_action or self._default_confirm_action
        self.rows: list[PeopleRow] = []
        self.entry_vars: dict[str, tk.StringVar] = {}
        self.total_count_var = tk.StringVar(value="0")
        self.total_target_var = tk.StringVar(value="0")
        self.title("人员管理")
        self.geometry("620x560")
        self.minsize(520, 360)
        self.resizable(True, True)
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self._build()
        self.refresh()

    def refresh(self) -> None:
        self.rows = list(self.get_rows())
        total = sum(row.current_count for row in self.rows)
        self.total_count_var.set(str(total))
        self.total_target_var.set(str(total))
        for child in self.table_frame.winfo_children():
            child.destroy()
        self.entry_vars = {}
        ttk.Label(self.table_frame, text="Block").grid(row=0, column=0, sticky="w", padx=6, pady=(0, 4))
        ttk.Label(self.table_frame, text="当前人数").grid(row=0, column=1, sticky="e", padx=6, pady=(0, 4))
        ttk.Label(self.table_frame, text="修改人数").grid(row=0, column=2, sticky="ew", padx=6, pady=(0, 4))
        for row_index, row in enumerate(self.rows, start=1):
            ttk.Label(self.table_frame, text=row.display_name).grid(row=row_index, column=0, sticky="w", padx=6, pady=2)
            ttk.Label(self.table_frame, text=str(row.current_count)).grid(row=row_index, column=1, sticky="e", padx=6, pady=2)
            var = tk.StringVar(value=str(row.current_count))
            self.entry_vars[row.block_id] = var
            ttk.Entry(self.table_frame, textvariable=var, width=8).grid(row=row_index, column=2, sticky="ew", padx=6, pady=2)
        self.table_frame.columnconfigure(0, weight=1)
        self.table_frame.columnconfigure(2, weight=0)
        self.table_canvas.configure(scrollregion=self.table_canvas.bbox("all"))

    def _build(self) -> None:
        outer = ttk.Frame(self, padding=10)
        outer.pack(fill="both", expand=True)

        total_frame = ttk.LabelFrame(outer, text="总人数", padding=8)
        total_frame.pack(fill="x", pady=(0, 10))
        ttk.Label(total_frame, text="当前总人数").grid(row=0, column=0, sticky="w", padx=(0, 6))
        ttk.Label(total_frame, textvariable=self.total_count_var, width=8, anchor="e").grid(
            row=0,
            column=1,
            sticky="e",
            padx=(0, 14),
        )
        ttk.Label(total_frame, text="目标总人数").grid(row=0, column=2, sticky="w", padx=(0, 6))
        ttk.Entry(total_frame, textvariable=self.total_target_var, width=10).grid(
            row=0,
            column=3,
            sticky="ew",
            padx=(0, 8),
        )
        ttk.Button(total_frame, text="随机分散", command=self._apply_total_count).grid(
            row=0,
            column=4,
            sticky="ew",
        )
        total_frame.columnconfigure(3, weight=1)

        table_container = ttk.Frame(outer)
        table_container.pack(fill="both", expand=True)
        self.table_canvas = tk.Canvas(table_container, highlightthickness=0, borderwidth=0)
        scrollbar = ttk.Scrollbar(table_container, orient="vertical", command=self.table_canvas.yview)
        self.table_frame = ttk.Frame(self.table_canvas)
        self.table_window_id = self.table_canvas.create_window((0, 0), window=self.table_frame, anchor="nw")
        self.table_canvas.configure(yscrollcommand=scrollbar.set)
        self.table_canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.table_frame.bind("<Configure>", self._on_table_configured)
        self.table_canvas.bind("<Configure>", self._on_canvas_configured)

        bulk_row = ttk.Frame(outer)
        bulk_row.pack(fill="x", pady=(10, 6))
        ttk.Button(bulk_row, text="全部清空", command=self._clear_all).pack(side="left")
        ttk.Button(bulk_row, text="恢复默认", command=self._restore_default).pack(side="right")

        confirm_row = ttk.Frame(outer)
        confirm_row.pack(fill="x")
        ttk.Button(confirm_row, text="确定", command=self._apply).pack(side="right")

    def _apply(self) -> None:
        try:
            counts = parse_desired_counts(self.rows, {
                block_id: var.get()
                for block_id, var in self.entry_vars.items()
            })
        except ValueError as exc:
            messagebox.showerror("人数设置无效", str(exc), parent=self)
            return
        self.apply_counts(counts)
        self.refresh()

    def _apply_total_count(self) -> None:
        if self.apply_total_count is None:
            return
        try:
            total = parse_total_count(self.total_target_var.get())
        except ValueError as exc:
            messagebox.showerror("人数设置无效", str(exc), parent=self)
            return
        self.apply_total_count(total)
        self.refresh()

    def _clear_all(self) -> None:
        if not self.confirm_action("确认清空所有 block 人员？"):
            return
        self.clear_all()
        self.refresh()

    def _restore_default(self) -> None:
        if not self.confirm_action("确认恢复默认人员分布？"):
            return
        self.restore_default()
        self.refresh()

    def _on_table_configured(self, _event) -> None:
        self.table_canvas.configure(scrollregion=self.table_canvas.bbox("all"))

    def _on_canvas_configured(self, event) -> None:
        self.table_canvas.itemconfigure(self.table_window_id, width=event.width)

    def _default_confirm_action(self, message: str) -> bool:
        return bool(messagebox.askyesno("确认操作", message, parent=self))


def _agent_counts_by_block(agents: list[Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for agent in agents or []:
        block_id = getattr(agent, "region_id", None)
        if block_id is None:
            continue
        key = str(block_id)
        counts[key] = counts.get(key, 0) + 1
    return counts


def _reachable_candidate_block_ids(plan: Any) -> list[str]:
    cells = getattr(plan, "cells", {}) or {}
    block_ids = {str(block_id) for block_id in (getattr(plan, "blocks", {}) or {})}
    static_fields = getattr(plan, "static_fields", {}) or {}
    use_static_fields = isinstance(static_fields, dict) and bool(static_fields)
    candidates: list[str] = []
    for key, cell in cells.items():
        block_id = str(getattr(cell, "block_id", getattr(cell, "region_id", "")))
        if not block_id:
            continue
        if block_ids and block_id not in block_ids:
            continue
        if use_static_fields:
            distance = (static_fields.get(block_id, {}) or {}).get(str(key), float("inf"))
            try:
                if not math.isfinite(float(distance)):
                    continue
            except (TypeError, ValueError):
                continue
        candidates.append(block_id)
    return candidates


def _display_name(block: Any, block_id: str) -> str:
    return format_block_label(block_id, getattr(block, "label", None))


def _natural_key(value: str) -> tuple[object, ...]:
    parts: list[object] = []
    current = ""
    is_digit = False
    for char in value:
        if char.isdigit() != is_digit and current:
            parts.append(int(current) if is_digit else current.lower())
            current = ""
        is_digit = char.isdigit()
        current += char
    if current:
        parts.append(int(current) if is_digit else current.lower())
    return tuple(parts)
