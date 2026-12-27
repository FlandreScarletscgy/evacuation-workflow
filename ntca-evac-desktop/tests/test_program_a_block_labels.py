from __future__ import annotations

from dataclasses import dataclass

from ntca_evac_desktop.simulation_ui.block_labels import (
    format_block_label,
    format_block_name_from_compiled,
    format_block_name_from_plan,
)


@dataclass(frozen=True)
class FakeBlock:
    label: str


@dataclass(frozen=True)
class FakePlan:
    blocks: dict[str, FakeBlock]


def test_format_block_label_includes_stable_id_when_label_differs() -> None:
    assert format_block_label("room:135", "Room128") == "Room128 (room:135)"
    assert format_block_label("room:135", "room:135") == "room:135"
    assert format_block_label("room:135", "") == "room:135"


def test_format_block_name_from_plan_uses_block_label() -> None:
    plan = FakePlan(blocks={"room:105": FakeBlock("Stair40")})

    assert format_block_name_from_plan(plan, "room:105") == "Stair40 (room:105)"
    assert format_block_name_from_plan(plan, "room:999") == "room:999"


def test_format_block_name_from_compiled_uses_region_label() -> None:
    compiled = {"regions": [{"id": "room:10", "label": "Room10"}]}

    assert format_block_name_from_compiled(compiled, "room:10") == "Room10 (room:10)"
    assert format_block_name_from_compiled(compiled, "room:99") == "room:99"
