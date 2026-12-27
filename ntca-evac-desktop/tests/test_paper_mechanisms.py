from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from itertools import combinations
import math
from pathlib import Path
import random
import shutil
import subprocess

import pytest

from ntca_core.ca_simulation import simulate_parallel
from ntca_core.ca_simulation.proposal import _choose_move_target
from ntca_core.data_structure import BufferGrid, BufferSlot, BufferSlotState, CellAction, ParallelAgent
from ntca_core.ca_simulation.transfer import _paper_dispatch_pairs
from ntca_core.shortest_path import build_plan
from ntca_gui.c_engine_runner import _read_c_frames, _write_c_plan


def _runtime(room_id: int, points: list[tuple[int, int, float, float]]) -> dict:
    cells = [
        {
            "key": f"{c},{r},{room_id}",
            "c": c,
            "r": r,
            "local_c": c,
            "local_r": r,
            "cx": x,
            "cy": y,
        }
        for c, r, x, y in points
    ]
    return {
        "region_id": f"room:{room_id}",
        "room_id": room_id,
        "origin_c": 0,
        "origin_r": 0,
        "cols": max(cell["c"] for cell in cells) + 1,
        "rows": max(cell["r"] for cell in cells) + 1,
        "cell_count": len(cells),
        "cell_keys": [cell["key"] for cell in cells],
        "cells": cells,
    }


def _compiled() -> dict:
    model = {
        "paper_mode_ok": True,
        "clock": {"delta_t_s": 0.1},
        "movement": {
            "static_field_sensitivity": 1.0,
            "stair": {"right_preference_alpha": 0.3},
        },
        "capacity": {
            "specific_flow_person_m_s": {
                "door": 1.3,
                "stair_down": 1.1,
                "stair_up": 0.88,
            },
        },
        "merging": {"floor_priority": 0.5, "stair_priority": 0.5},
        "random": {"seed": 17},
        "flat": {"movement_interval_s": 0.5 / 1.2},
        "stairs": [{
            "source_node_id": 10,
            "block_id": "room:10",
            "tread_count": 10,
            "lane_count": 2,
            "clear_width_m": 1.0,
            "lower_point": {"x": 0.5, "y": 0.0, "z": 0.0},
            "upper_point": {"x": 0.5, "y": 3.0, "z": 1.8},
            "up_interval_s": 0.5,
            "down_interval_s": 0.4,
        }],
    }
    return {
        "ok": True,
        "grid_size": 0.5,
        "regions": [
            {"id": "room:1", "room_id": 1, "label": "floor"},
            {"id": "room:10", "room_id": 10, "label": "stair"},
        ],
        "region_runtimes": [
            _runtime(1, [(0, 0, -0.5, 0.5), (1, 0, 0.5, 0.5)]),
            _runtime(10, [(0, 0, 0.5, 0.2), (0, 1, 0.5, 2.8)]),
        ],
        "nodes": [
            {"id": "start", "type": "other", "x": -0.5, "y": 0.5, "region_ids": ["room:1"]},
            {"id": "junction", "type": "shared", "x": 0.5, "y": 0.0, "region_ids": ["room:1", "room:10"]},
            {"id": "exit", "type": "exit", "x": 0.5, "y": 3.0, "region_ids": ["room:10"]},
        ],
        "edges": [
            {
                "id": "floor-edge",
                "from_node_id": "start",
                "to_node_id": "junction",
                "distance": 1.0,
                "region_ids": ["room:1"],
                "segments": [{"id": "floor-seg", "region_id": "room:1", "cell_keys": ["0,0,1", "1,0,1"]}],
            },
            {
                "id": "stair-edge",
                "from_node_id": "junction",
                "to_node_id": "exit",
                "distance": 3.0,
                "region_ids": ["room:10"],
                "segments": [{"id": "stair-seg", "region_id": "room:10", "cell_keys": ["0,0,10", "0,1,10"]}],
            },
        ],
        "connectors": [
            {
                "id": "floor-junction", "node_id": "junction", "node_type": "shared",
                "region_id": "room:1", "role": "transfer", "cell_keys": ["1,0,1"],
                "capacity_per_step": 1,
            },
            {
                "id": "stair-junction", "node_id": "junction", "node_type": "shared",
                "region_id": "room:10", "role": "transfer", "cell_keys": ["0,0,10"],
                "capacity_per_step": 1,
            },
            {
                "id": "stair-exit", "node_id": "exit", "node_type": "exit",
                "region_id": "room:10", "role": "exit", "cell_keys": ["0,1,10"],
                "capacity_per_step": 1,
            },
        ],
        "adjacency": {
            "start": ["junction"],
            "junction": ["start", "exit"],
            "exit": ["junction"],
        },
        "exit_node_ids": ["exit"],
        "ntca_model": model,
    }


def _compiled_with_centerline_stair_transfer() -> dict:
    compiled = deepcopy(_compiled())
    compiled["regions"].append({"id": "room:2", "room_id": 2, "label": "landing"})
    compiled["region_runtimes"].append(
        _runtime(2, [(0, 0, 0.5, 3.5), (1, 0, 1.0, 3.5)])
    )
    compiled["nodes"] = [
        {
            "id": "stair-start",
            "type": "other",
            "x": 0.5,
            "y": 0.0,
            "region_ids": ["room:10"],
        },
        {
            "id": "stair-platform",
            "type": "shared",
            "x": 0.5,
            "y": 3.0,
            "region_ids": ["room:10", "room:2"],
        },
        {
            "id": "exit",
            "type": "exit",
            "x": 1.0,
            "y": 3.5,
            "region_ids": ["room:2"],
        },
    ]
    compiled["edges"] = [{
        "id": "mixed-edge",
        "from_node_id": "stair-start",
        "to_node_id": "exit",
        "distance": 4.0,
        "region_ids": ["room:10", "room:2"],
        "segments": [
            {
                "id": "stair-segment",
                "region_id": "room:10",
                "cell_keys": ["0,0,10", "0,1,10"],
            },
            {
                "id": "landing-segment",
                "region_id": "room:2",
                "cell_keys": ["0,0,2", "1,0,2"],
            },
        ],
    }]
    compiled["connectors"] = [
        {
            "id": "stair-platform-connector",
            "node_id": "stair-platform",
            "node_type": "shared",
            "region_id": "room:10",
            "role": "transfer",
            "cell_keys": ["0,1,10"],
            "capacity_per_step": 1,
        },
        {
            "id": "landing-exit",
            "node_id": "exit",
            "node_type": "exit",
            "region_id": "room:2",
            "role": "exit",
            "cell_keys": ["1,0,2"],
            "capacity_per_step": 2,
        },
    ]
    compiled["adjacency"] = {
        "stair-start": ["exit"],
        "stair-platform": [],
        "exit": ["stair-start"],
    }
    return compiled


def _compiled_with_three_cell_floor() -> dict:
    compiled = deepcopy(_compiled())
    compiled["region_runtimes"][0] = _runtime(
        1,
        [
            (0, 0, -0.5, 0.5),
            (1, 0, 0.0, 0.5),
            (2, 0, 0.5, 0.5),
        ],
    )
    compiled["edges"][0]["segments"][0]["cell_keys"] = [
        "0,0,1",
        "1,0,1",
        "2,0,1",
    ]
    compiled["connectors"][0]["cell_keys"] = ["2,0,1"]
    return compiled


def test_plan_reuses_blocks_and_buffers_for_stair_rules() -> None:
    plan = build_plan(_compiled())

    stair = plan.blocks["room:10"]
    assert stair.kind == "stair"
    assert stair.stair_direction == 1
    assert stair.movement_interval_s == 0.5
    assert stair.bounds.rows == 10
    assert stair.bounds.cols == 2
    assert len(stair.cell_keys) == 20
    assert all(len(key.split(",")) == 3 for key in stair.cell_keys)

    candidates = plan.move_options["0,4,10"][0]
    assert {stair.cells[key].local_r for key in candidates} == {5}
    assert math.isclose(sum(plan.move_weights["0,4,10"][0]), 1.0)

    transfer = next(iter(plan.buffer_grids.values()))
    assert transfer.upstream_block_id == "room:1"
    assert transfer.downstream_block_id == "room:10"
    assert math.isclose(transfer.max_flow_person_s or 0.0, 0.88)
    assert plan.delta_t_s == 0.1
    assert plan.configured_seed == 17


def test_flat_paper_candidates_strictly_descend_the_static_field() -> None:
    plan = build_plan(_compiled_with_three_cell_floor())
    field = plan.static_fields["room:1"]

    assert plan.move_options["0,0,1"] == (("1,0,1",),)
    assert plan.move_options["1,0,1"] == (("2,0,1",),)
    assert plan.move_options["2,0,1"] == ()

    for source in plan.blocks["room:1"].cell_keys:
        for group in plan.move_options[source]:
            assert all(field[target] < field[source] for target in group)


def test_stair_centerline_transfer_covers_the_complete_end_connector() -> None:
    plan = build_plan(_compiled_with_centerline_stair_transfer())
    stair = plan.blocks["room:10"]
    terminal = tuple(
        key
        for key in stair.cell_keys
        if stair.cells[key].local_r == stair.bounds.rows - 1
    )

    assert set(terminal) == {"0,9,10", "1,9,10"}
    assert set(terminal) <= set(plan.cell_actions)
    assert {plan.cell_actions[key].id for key in terminal} == {"mixed-edge:seg-1"}
    assert plan.buffer_grids["mixed-edge:seg-1"].source_cell_keys == terminal
    assert len(plan.buffer_grids["mixed-edge:seg-1"].slots) == 2


def test_plan_rejects_an_incomplete_stair_end_connection() -> None:
    compiled = _compiled_with_centerline_stair_transfer()
    compiled["connectors"] = [
        item
        for item in compiled["connectors"]
        if item["id"] != "stair-platform-connector"
    ]

    with pytest.raises(
        ValueError,
        match=r"STAIR_END_CONNECTION_INCOMPLETE .*: room:10: 0,9,10",
    ):
        build_plan(compiled)


def test_block_timer_and_stair_capacity_use_global_delta_t() -> None:
    plan = build_plan(_compiled())
    stair_cell = plan.cells["0,0,10"]
    stair_agent = ParallelAgent(1, stair_cell.key, stair_cell.region_id, stair_cell.cx, stair_cell.cy)
    result = simulate_parallel(
        plan,
        [stair_agent],
        max_steps=10,
        seed=17,
        record_paths=False,
        record_region_series=False,
        record_connector_series=False,
        parallel_workers=1,
    )

    assert [item["moved"] for item in result.per_step[:5]] == [0, 0, 0, 0, 1]
    assert result.per_step[9]["moved"] == 1
    assert result.summary["block_activations"]["room:10"] == 2
    assert result.summary["simulated_time_s"] == 1.0

    plan = build_plan(_compiled())
    floor_cell = plan.cells["1,0,1"]
    floor_agent = ParallelAgent(1, floor_cell.key, floor_cell.region_id, floor_cell.cx, floor_cell.cy)
    result = simulate_parallel(
        plan,
        [floor_agent],
        max_steps=12,
        seed=17,
        record_paths=False,
        record_region_series=False,
        record_connector_series=False,
        parallel_workers=1,
    )

    assert result.per_step[4]["transfers"] == 1
    assert sum(item["dispatched"] for item in result.per_step[:11]) == 0
    assert result.per_step[11]["dispatched"] == 1
    action_id = next(iter(plan.buffer_grids))
    assert result.summary["capacity_accumulators"][action_id] == 0.0


def test_capacity_waits_for_a_vacancy_without_losing_credit() -> None:
    plan = build_plan(_compiled())
    plan.blocks["room:10"] = replace(plan.blocks["room:10"], movement_interval_s=100.0)
    floor = plan.cells["1,0,1"]
    agents = [ParallelAgent(1, floor.key, floor.region_id, floor.cx, floor.cy)]
    for agent_id, key in enumerate(("0,0,10", "1,0,10"), start=2):
        cell = plan.cells[key]
        agents.append(ParallelAgent(agent_id, key, cell.region_id, cell.cx, cell.cy))

    result = simulate_parallel(
        plan,
        agents,
        max_steps=12,
        seed=17,
        record_paths=False,
        record_region_series=False,
        record_connector_series=False,
        parallel_workers=1,
    )

    action_id = next(iter(plan.buffer_grids))
    assert sum(item["dispatched"] for item in result.per_step) == 0
    assert result.summary["capacity_accumulators"][action_id] > 1.0
    assert result.summary["max_conservation_error"] == 0


def test_ordinary_transfer_uses_q_min_vacancies_and_cached() -> None:
    buffer = BufferGrid(
        id="ordinary",
        action_id="ordinary",
        node_id="node",
        upstream_block_id="a",
        downstream_block_id="b",
        source_cell_keys=("s0", "s1", "s2"),
        entry_cell_keys=("e0", "e1"),
        capacity_per_step=1,
        slots=tuple(
            BufferSlot(index, f"s{index}", f"cache{index}", "e0")
            for index in range(3)
        ),
    )
    slots = [BufferSlotState(slot, index) for index, slot in enumerate(buffer.slots)]

    pairs = _paper_dispatch_pairs(
        buffer,
        slots,
        {},
        {"e0", "e1"},
        len(slots),
        random.Random(17),
    )

    assert len(pairs) == 2
    assert {target for _slot, target in pairs} == {"e0", "e1"}


def _merge_run(floor_priority: float, include_stair: bool = True):
    plan = build_plan(_compiled())
    plan.floor_priority = floor_priority
    plan.cell_actions.pop("1,0,1", None)
    action_id = "floor-cache"
    plan.buffer_grids[action_id] = BufferGrid(
        id=action_id,
        action_id=action_id,
        node_id="merge",
        upstream_block_id="room:1",
        downstream_block_id="room:1",
        source_cell_keys=("source",),
        entry_cell_keys=("1,0,1",),
        capacity_per_step=1,
        slots=(BufferSlot(0, "source", "cache", "1,0,1"),),
    )
    plan.transfer_actions[action_id] = CellAction(
        id=action_id,
        kind="transfer",
        edge_id="merge",
        block_id="room:1",
        target_cell_key="source",
        downstream_node_id="merge",
        downstream_distance=0.0,
        entry_cell_keys=("1,0,1",),
    )
    agents = [ParallelAgent(1, None, None, 0.0, 0.0, buffer_id=action_id)]
    if include_stair:
        cell = plan.cells["0,0,1"]
        agents.append(ParallelAgent(2, cell.key, cell.region_id, cell.cx, cell.cy, from_stair=True))
    result = simulate_parallel(
        plan,
        agents,
        max_steps=5,
        seed=17,
        record_paths=False,
        record_region_series=False,
        record_connector_series=False,
        parallel_workers=1,
    )
    return result, agents


def test_merge_draw_occurs_only_for_a_shared_vacancy() -> None:
    floor_result, floor_agents = _merge_run(1.0)
    stair_result, stair_agents = _merge_run(0.0)
    sole_result, sole_agents = _merge_run(0.0, include_stair=False)

    assert floor_result.summary["merge_floor_wins"] == 1
    assert floor_agents[0].cell_key == "1,0,1"
    assert floor_agents[1].cell_key == "0,0,1"
    assert stair_result.summary["merge_stair_wins"] == 1
    assert stair_agents[0].buffer_id == "floor-cache"
    assert stair_agents[1].cell_key == "1,0,1"
    assert sole_result.summary["merge_conflicts"] == 0
    assert sole_agents[0].cell_key == "1,0,1"


def test_stair_availability_cases_and_worker_counts_are_stable() -> None:
    compiled = _compiled()
    compiled["ntca_model"]["stairs"][0]["lane_count"] = 3
    compiled["ntca_model"]["stairs"][0]["clear_width_m"] = 1.5
    plan = build_plan(compiled)
    source = "1,4,10"
    group = plan.move_options[source][0]
    weights = plan.move_weights[source][0]
    assert len(group) == 3
    assert math.isclose(sum(weights), 1.0)

    for count in range(4):
        for open_cells in combinations(group, count):
            target = _choose_move_target(
                1,
                "room:10",
                source,
                (group,),
                (weights,),
                frozenset(set(group) - set(open_cells)),
                17,
                4,
            )
            if open_cells:
                assert target in open_cells
            else:
                assert target is None

    def run(workers: int):
        agents = []
        for agent_id, key in enumerate(("0,0,10", "2,0,10"), start=1):
            cell = plan.cells[key]
            agents.append(ParallelAgent(agent_id, key, cell.region_id, cell.cx, cell.cy))
        return simulate_parallel(
            plan,
            agents,
            max_steps=10,
            seed=17,
            record_paths=False,
            record_region_series=False,
            record_connector_series=False,
            parallel_workers=workers,
        )

    assert run(1).per_step == run(2).per_step


@pytest.fixture(scope="module")
def c_paper_engine(tmp_path_factory: pytest.TempPathFactory) -> Path:
    compiler = shutil.which("gcc")
    if compiler is None:
        pytest.skip("gcc is required for C-NTCA mechanism checks")
    project_root = Path(__file__).resolve().parents[1]
    executable = tmp_path_factory.mktemp("c-paper-engine") / "ntca_c_engine"
    subprocess.run(
        [
            compiler,
            "-O2",
            "-fopenmp",
            str(project_root / "c_engine" / "src" / "ntca_c_engine.c"),
            "-o",
            str(executable),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return executable


def _run_c_paper(
    plan,
    agents: list[ParallelAgent],
    *,
    executable: Path,
    directory: Path,
    max_steps: int,
    threads: int,
):
    id_to_cell = tuple(sorted(plan.cells))
    cell_to_id = {key: index for index, key in enumerate(id_to_cell)}
    plan_path = directory / f"plan-{threads}.txt"
    frames_path = directory / f"frames-{threads}.txt"
    _write_c_plan(plan, agents, max_steps, plan_path, id_to_cell, cell_to_id)
    completed = subprocess.run(
        [
            str(executable),
            str(plan_path),
            str(threads),
            "--samples",
            "1",
            "--warmup",
            "0",
            "--frames",
            str(frames_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return _read_c_frames(
        plan,
        frames_path,
        id_to_cell,
        initial_count=len(agents),
        threads=threads,
        fallback_compute_seconds=0.0,
        stdout=completed.stdout,
    )


def test_c_paper_timer_capacity_and_workers_match_mechanism_checkpoints(
    c_paper_engine: Path,
    tmp_path: Path,
) -> None:
    plan = build_plan(_compiled())
    stair_cell = plan.cells["0,0,10"]

    def stair_run(threads: int):
        return _run_c_paper(
            plan,
            [ParallelAgent(1, stair_cell.key, stair_cell.region_id, stair_cell.cx, stair_cell.cy)],
            executable=c_paper_engine,
            directory=tmp_path,
            max_steps=10,
            threads=threads,
        )

    single = stair_run(1)
    parallel = stair_run(2)
    parallel_four = stair_run(4)
    assert [item["moved"] for item in single.per_step[:5]] == [0, 0, 0, 0, 1]
    assert single.per_step[9]["moved"] == 1
    assert single.summary["block_activations"]["room:10"] == 2
    assert single.summary["simulated_time_s"] == pytest.approx(1.0)
    assert single.per_step == parallel.per_step
    assert single.state_matrix_series == parallel.state_matrix_series
    assert single.per_step == parallel_four.per_step
    assert single.state_matrix_series == parallel_four.state_matrix_series
    python_stair = simulate_parallel(
        plan,
        [ParallelAgent(1, stair_cell.key, stair_cell.region_id, stair_cell.cx, stair_cell.cy)],
        max_steps=10,
        seed=17,
        record_paths=False,
        record_region_series=False,
        record_connector_series=False,
        parallel_workers=1,
    )
    checkpoint_fields = ("time_s", "transfers", "dispatched", "exits", "moved", "active_blocks")
    assert [tuple(step[key] for key in checkpoint_fields) for step in single.per_step] == [
        tuple(step[key] for key in checkpoint_fields) for step in python_stair.per_step
    ]

    floor_cell = plan.cells["1,0,1"]
    capacity = _run_c_paper(
        plan,
        [ParallelAgent(1, floor_cell.key, floor_cell.region_id, floor_cell.cx, floor_cell.cy)],
        executable=c_paper_engine,
        directory=tmp_path,
        max_steps=12,
        threads=1,
    )
    assert capacity.per_step[4]["transfers"] == 1
    assert sum(item["dispatched"] for item in capacity.per_step[:11]) == 0
    assert capacity.per_step[11]["dispatched"] == 1
    python_capacity = simulate_parallel(
        plan,
        [ParallelAgent(1, floor_cell.key, floor_cell.region_id, floor_cell.cx, floor_cell.cy)],
        max_steps=12,
        seed=17,
        record_paths=False,
        record_region_series=False,
        record_connector_series=False,
        parallel_workers=1,
    )
    assert [tuple(step[key] for key in checkpoint_fields) for step in capacity.per_step] == [
        tuple(step[key] for key in checkpoint_fields) for step in python_capacity.per_step
    ]


def test_c_paper_flat_movement_cannot_return_up_the_static_field(
    c_paper_engine: Path,
    tmp_path: Path,
) -> None:
    plan = build_plan(_compiled_with_three_cell_floor())
    start = plan.cells["0,0,1"]

    c_result = _run_c_paper(
        plan,
        [ParallelAgent(1, start.key, start.region_id, start.cx, start.cy)],
        executable=c_paper_engine,
        directory=tmp_path,
        max_steps=10,
        threads=1,
    )
    python_result = simulate_parallel(
        plan,
        [ParallelAgent(1, start.key, start.region_id, start.cx, start.cy)],
        max_steps=10,
        seed=17,
        record_state_matrices=True,
        record_paths=False,
        record_region_series=False,
        record_connector_series=False,
        parallel_workers=1,
    )

    assert c_result.state_matrix_series == python_result.state_matrix_series
    occupied_columns = [
        next(
            (
                column
                for row in frame["room:1"]
                for column, value in enumerate(row)
                if value == 2
            ),
            None,
        )
        for frame in c_result.state_matrix_series
    ]
    assert occupied_columns == sorted(
        occupied_columns,
        key=lambda column: math.inf if column is None else column,
    )


def test_c_paper_retains_capacity_credit_and_dispatches_ordinary_q(
    c_paper_engine: Path,
    tmp_path: Path,
) -> None:
    plan = build_plan(_compiled())
    plan.blocks["room:10"] = replace(plan.blocks["room:10"], movement_interval_s=100.0)
    constrained_id = next(iter(plan.buffer_grids))
    constrained = plan.buffer_grids[constrained_id]
    agents = [ParallelAgent(1, None, None, 0.0, 0.0, buffer_id=constrained_id)]
    for agent_id, key in enumerate(dict.fromkeys(constrained.entry_cell_keys), start=2):
        cell = plan.cells[key]
        agents.append(ParallelAgent(agent_id, key, cell.region_id, cell.cx, cell.cy))
    blocked = _run_c_paper(
        plan,
        agents,
        executable=c_paper_engine,
        directory=tmp_path,
        max_steps=12,
        threads=1,
    )
    assert sum(item["dispatched"] for item in blocked.per_step) == 0
    assert blocked.summary["capacity_accumulators"][constrained_id] > 1.0

    plan = build_plan(_compiled())
    action_id = "ordinary-cache"
    targets = ("0,0,1", "1,0,1", "1,0,1")
    plan.buffer_grids[action_id] = BufferGrid(
        id=action_id,
        action_id=action_id,
        node_id="ordinary",
        upstream_block_id="room:1",
        downstream_block_id="room:1",
        source_cell_keys=("source-0", "source-1", "source-2"),
        entry_cell_keys=targets,
        capacity_per_step=1,
        slots=tuple(
            BufferSlot(index, f"source-{index}", f"cache-{index}", targets[index])
            for index in range(3)
        ),
    )
    plan.transfer_actions[action_id] = CellAction(
        id=action_id,
        kind="transfer",
        edge_id="ordinary",
        block_id="room:1",
        target_cell_key="source-0",
        downstream_node_id="ordinary",
        downstream_distance=0.0,
        entry_cell_keys=targets,
    )
    ordinary = _run_c_paper(
        plan,
        [ParallelAgent(index, None, None, 0.0, 0.0, buffer_id=action_id) for index in range(1, 4)],
        executable=c_paper_engine,
        directory=tmp_path,
        max_steps=5,
        threads=1,
    )
    assert ordinary.per_step[4]["dispatched"] == 2
    assert ordinary.per_step[4]["buffered"] == 1


def _c_merge_result(
    floor_priority: float,
    *,
    executable: Path,
    directory: Path,
):
    plan = build_plan(_compiled())
    plan.floor_priority = floor_priority
    plan.cell_actions.pop("1,0,1", None)
    action_id = "floor-cache"
    plan.buffer_grids[action_id] = BufferGrid(
        id=action_id,
        action_id=action_id,
        node_id="merge",
        upstream_block_id="room:1",
        downstream_block_id="room:1",
        source_cell_keys=("source",),
        entry_cell_keys=("1,0,1",),
        capacity_per_step=1,
        slots=(BufferSlot(0, "source", "cache", "1,0,1"),),
    )
    plan.transfer_actions[action_id] = CellAction(
        id=action_id,
        kind="transfer",
        edge_id="merge",
        block_id="room:1",
        target_cell_key="source",
        downstream_node_id="merge",
        downstream_distance=0.0,
        entry_cell_keys=("1,0,1",),
    )
    stair_cell = plan.cells["0,0,1"]
    return _run_c_paper(
        plan,
        [
            ParallelAgent(1, None, None, 0.0, 0.0, buffer_id=action_id),
            ParallelAgent(
                2,
                stair_cell.key,
                stair_cell.region_id,
                stair_cell.cx,
                stair_cell.cy,
                from_stair=True,
            ),
        ],
        executable=executable,
        directory=directory,
        max_steps=5,
        threads=1,
    )


def test_c_paper_merge_draws_only_for_the_shared_vacancy(
    c_paper_engine: Path,
    tmp_path: Path,
) -> None:
    floor = _c_merge_result(1.0, executable=c_paper_engine, directory=tmp_path)
    stair = _c_merge_result(0.0, executable=c_paper_engine, directory=tmp_path)
    assert floor.summary["merge_conflicts"] == 1
    assert floor.summary["merge_floor_wins"] == 1
    assert floor.per_step[4]["buffered"] == 0
    assert stair.summary["merge_conflicts"] == 1
    assert stair.summary["merge_stair_wins"] == 1
    assert stair.per_step[4]["buffered"] == 1
