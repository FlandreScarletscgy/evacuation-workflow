from __future__ import annotations

from copy import deepcopy

from ntca_evac_desktop.simulation_ui.authoring import (
    apply_run_settings,
    sync_annotation_from_compiled,
)
from ntca_evac_desktop.algorithm.scenario import DEFAULT_PARAMETERS, create_annotation_for_source


def test_sync_annotation_translates_add_delete_to_authoring_deltas() -> None:
    annotation = create_annotation_for_source("case.txt", "a" * 64)
    before = {
        "grid_size": 0.5,
        "regions": [{"id": "room:10", "room_id": 10}],
        "region_runtimes": [{
            "region_id": "room:10",
            "cells": [
                {"key": "0,0,10", "cx": 0.25, "cy": 0.25},
                {"key": "1,0,10", "cx": 0.75, "cy": 0.25},
            ],
        }],
        "nodes": [{"id": "auto-node", "cell_key": "0,0,10"}],
        "edges": [],
    }
    after = deepcopy(before)
    after["nodes"] = [{
        "id": "manual-node",
        "label": "Manual",
        "x": 0.75,
        "y": 0.25,
        "cell_key": "1,0,10",
        "region_ids": ["room:10"],
    }]
    after["edges"] = [{
        "id": "manual-edge",
        "from_node_id": "manual-node",
        "to_node_id": "manual-node-2",
        "segments": [{"cell_keys": ["0,0,10", "1,0,10"]}],
        "distance": 0.5,
    }]

    updated = sync_annotation_from_compiled(annotation, before, after)

    assert updated["spatial"]["disabled_auto_object_ids"] == ["auto-node"]
    assert updated["spatial"]["topology"]["nodes"][0]["id"] == "manual-node"
    assert updated["spatial"]["topology"]["nodes"][0]["binding"]["kind"] == "room"
    assert updated["spatial"]["topology"]["edges"][0]["manual_waypoints"] == []


def test_apply_run_settings_keeps_parameter_contract_authoritative() -> None:
    updated = apply_run_settings(
        DEFAULT_PARAMETERS,
        count=123,
        seed=99,
        workers=4,
        block_overrides={"room:b": 2, "room:a": 1},
    )

    assert updated["random"]["seed"] == 99
    assert updated["run"]["parallel_workers"] == 4
    assert updated["run"]["population"]["random_count"] == 123
    assert list(updated["run"]["population"]["block_overrides"]) == ["room:a", "room:b"]
    assert DEFAULT_PARAMETERS["random"]["seed"] == 7
