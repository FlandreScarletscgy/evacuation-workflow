from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
import tkinter as tk
from tkinter import ttk

import pytest

from ntca_evac_desktop.simulation_ui.people import (
    PeopleRow,
    build_people_rows,
    distribute_total_count_across_blocks,
    overrides_from_desired_counts,
    parse_desired_counts,
    parse_total_count,
)


@dataclass(frozen=True)
class FakeBlock:
    id: str
    label: str


@dataclass(frozen=True)
class FakeAgent:
    region_id: str


@dataclass(frozen=True)
class FakePlan:
    blocks: dict[str, FakeBlock]


def test_parse_total_count_accepts_non_negative_integers() -> None:
    assert parse_total_count("100") == 100
    assert parse_total_count(" 0 ") == 0

    with pytest.raises(ValueError, match="非负整数"):
        parse_total_count("-1")

    with pytest.raises(ValueError, match="非负整数"):
        parse_total_count("10.5")


def test_distribute_total_count_across_blocks_uses_reachable_cells_and_seed() -> None:
    plan = SimpleNamespace(
        blocks={
            "room:a": FakeBlock("room:a", "A"),
            "room:b": FakeBlock("room:b", "B"),
            "room:c": FakeBlock("room:c", "C"),
        },
        cells={
            "a1": SimpleNamespace(block_id="room:a"),
            "a2": SimpleNamespace(block_id="room:a"),
            "b1": SimpleNamespace(block_id="room:b"),
            "c1": SimpleNamespace(block_id="room:c"),
        },
        static_fields={
            "room:a": {"a1": 0.0, "a2": 1.0},
            "room:b": {"b1": 2.0},
            "room:c": {"c1": float("inf")},
        },
    )

    first = distribute_total_count_across_blocks(plan=plan, total_count=7, seed=11)
    second = distribute_total_count_across_blocks(plan=plan, total_count=7, seed=11)

    assert first == second
    assert sum(first.values()) == 7
    assert set(first) == {"room:a", "room:b", "room:c"}
    assert first["room:c"] == 0


def test_distribute_total_count_returns_zero_for_all_blocks_when_target_is_zero() -> None:
    plan = SimpleNamespace(
        blocks={
            "room:a": FakeBlock("room:a", "A"),
            "room:b": FakeBlock("room:b", "B"),
        },
        cells={"a1": SimpleNamespace(block_id="room:a")},
        static_fields={"room:a": {"a1": 0.0}},
    )

    assert distribute_total_count_across_blocks(plan=plan, total_count=0, seed=7) == {
        "room:a": 0,
        "room:b": 0,
    }


def test_build_people_rows_uses_map_block_labels_and_ids() -> None:
    rows = build_people_rows(
        plan=FakePlan(
            blocks={
                "room:135": FakeBlock("room:135", "Room128"),
                "room:105": FakeBlock("room:105", "Stair40"),
            }
        ),
        agents=[
            FakeAgent("room:135"),
            FakeAgent("room:135"),
            FakeAgent("room:105"),
        ],
    )

    assert rows == [
        PeopleRow(block_id="room:135", display_name="Room128 (room:135)", current_count=2),
        PeopleRow(block_id="room:105", display_name="Stair40 (room:105)", current_count=1),
    ]


def test_parse_desired_counts_rejects_negative_or_non_integer_values() -> None:
    rows = [
        PeopleRow("room:a", "A (room:a)", 1),
        PeopleRow("room:b", "B (room:b)", 2),
    ]

    assert parse_desired_counts(rows, {"room:a": "3", "room:b": " 0 "}) == {
        "room:a": 3,
        "room:b": 0,
    }

    with pytest.raises(ValueError, match="A"):
        parse_desired_counts(rows, {"room:a": "-1", "room:b": "0"})

    with pytest.raises(ValueError, match="B"):
        parse_desired_counts(rows, {"room:a": "1", "room:b": "oops"})


def test_overrides_from_desired_counts_stores_only_changes_from_default() -> None:
    assert overrides_from_desired_counts(
        desired_counts={"room:a": 0, "room:b": 4, "room:c": 2},
        default_counts={"room:a": 1, "room:b": 4},
    ) == {
        "room:a": 0,
        "room:c": 2,
    }


def test_people_manager_dialog_has_scroll_table_bulk_row_and_single_confirm() -> None:
    from ntca_evac_desktop.simulation_ui.people import PeopleManagerDialog

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk is not available: {exc}")
    root.withdraw()
    try:
        dialog = PeopleManagerDialog(
            root,
            get_rows=lambda: [PeopleRow("room:a", "A (room:a)", 1)],
            apply_counts=lambda _counts: None,
            clear_all=lambda: None,
            restore_default=lambda: None,
            confirm_action=lambda _message: True,
        )
        root.update_idletasks()
        button_texts = [
            child.cget("text")
            for frame in dialog.winfo_children()[0].winfo_children()
            for child in getattr(frame, "winfo_children", lambda: [])()
            if isinstance(child, ttk.Button)
        ]

        assert dialog.resizable() == (1, 1)
        assert "随机分散" in button_texts
        assert "全部清空" in button_texts
        assert "恢复默认" in button_texts
        assert button_texts.count("确定") == 1
        assert "关闭" not in button_texts
        assert dialog.table_canvas.winfo_exists()
        dialog.destroy()
    finally:
        root.destroy()
