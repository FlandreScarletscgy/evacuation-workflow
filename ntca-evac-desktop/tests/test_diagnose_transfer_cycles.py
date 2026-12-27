from __future__ import annotations

from types import SimpleNamespace

from tools.diagnose_transfer_cycles import diagnose_transfer_cycles


def _action(action_id: str, kind: str, edge_id: str) -> SimpleNamespace:
    return SimpleNamespace(id=action_id, kind=kind, edge_id=edge_id)


def _buffer(
    action_id: str,
    node_id: str,
    upstream_block_id: str,
    downstream_block_id: str,
    source_cell_keys: tuple[str, ...],
    entry_cell_keys: tuple[str, ...],
) -> SimpleNamespace:
    return SimpleNamespace(
        action_id=action_id,
        node_id=node_id,
        upstream_block_id=upstream_block_id,
        downstream_block_id=downstream_block_id,
        source_cell_keys=source_cell_keys,
        entry_cell_keys=entry_cell_keys,
    )


def test_diagnose_transfer_cycles_finds_a_b_a_return() -> None:
    plan = SimpleNamespace(
        cell_actions={
            "a-exit": _action("a-to-b", "transfer", "edge-a-b"),
            "b-return": _action("b-to-a", "transfer", "edge-b-a"),
        },
        transfer_actions={
            "a-exit": _action("a-to-b", "transfer", "edge-a-b"),
            "b-return": _action("b-to-a", "transfer", "edge-b-a"),
        },
        buffer_grids={
            "a-to-b": _buffer("a-to-b", "door-a-b", "room:a", "room:b", ("a-exit",), ("b-entry",)),
            "b-to-a": _buffer("b-to-a", "door-b-a", "room:b", "room:a", ("b-return",), ("a-entry",)),
        },
        move_options={
            "b-entry": (("b-mid",),),
            "b-mid": (("b-return",),),
        },
    )

    candidates = diagnose_transfer_cycles(plan)

    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.source_block_id == "room:a"
    assert candidate.middle_block_id == "room:b"
    assert candidate.return_block_id == "room:a"
    assert candidate.first_node_id == "door-a-b"
    assert candidate.return_node_id == "door-b-a"
    assert candidate.path_cell_keys == ("b-entry", "b-mid", "b-return")


def test_diagnose_transfer_cycles_ignores_transfer_to_third_block() -> None:
    plan = SimpleNamespace(
        cell_actions={
            "a-exit": _action("a-to-b", "transfer", "edge-a-b"),
            "b-exit": _action("b-to-c", "transfer", "edge-b-c"),
        },
        transfer_actions={
            "a-exit": _action("a-to-b", "transfer", "edge-a-b"),
            "b-exit": _action("b-to-c", "transfer", "edge-b-c"),
        },
        buffer_grids={
            "a-to-b": _buffer("a-to-b", "door-a-b", "room:a", "room:b", ("a-exit",), ("b-entry",)),
            "b-to-c": _buffer("b-to-c", "door-b-c", "room:b", "room:c", ("b-exit",), ("c-entry",)),
        },
        move_options={"b-entry": (("b-exit",),)},
    )

    assert diagnose_transfer_cycles(plan) == []


def test_diagnose_transfer_cycles_respects_block_filter() -> None:
    plan = SimpleNamespace(
        cell_actions={
            "a-exit": _action("a-to-b", "transfer", "edge-a-b"),
            "b-return": _action("b-to-a", "transfer", "edge-b-a"),
        },
        transfer_actions={
            "a-exit": _action("a-to-b", "transfer", "edge-a-b"),
            "b-return": _action("b-to-a", "transfer", "edge-b-a"),
        },
        buffer_grids={
            "a-to-b": _buffer("a-to-b", "door-a-b", "room:a", "room:b", ("a-exit",), ("b-entry",)),
            "b-to-a": _buffer("b-to-a", "door-b-a", "room:b", "room:a", ("b-return",), ("a-entry",)),
        },
        move_options={"b-entry": (("b-return",),)},
    )

    assert diagnose_transfer_cycles(plan, block_filter={"room:z"}) == []
    assert diagnose_transfer_cycles(plan, block_filter={"room:a"})
