from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

import jsonschema
import pytest

from ntca_evac_desktop.algorithm.scenario.compiler import _select_population

from ntca_evac_desktop.algorithm.scenario import (
    ContractError,
    DEFAULT_PARAMETERS,
    compile_three_file_scenario,
    create_annotation,
    load_annotation,
    load_parameters,
    load_pathfinder_source,
    migrate_annotation,
    save_annotation,
    save_parameters,
    to_legacy_annotation,
    validate_parameters,
)


ROOT = Path(__file__).resolve().parents[1]
REFERENCE_MAP = ROOT / "references" / "maps" / "一教一层0616.txt"
LEGACY_ANNOTATION = ROOT / "references" / "annotations" / "一教一层0616.annotations.json"


def test_default_parameters_file_matches_runtime_defaults(tmp_path: Path) -> None:
    target = tmp_path / "parameters.json"
    save_parameters(target, DEFAULT_PARAMETERS)

    assert load_parameters(target) == DEFAULT_PARAMETERS
    assert json.loads((ROOT / "defaults" / "parameters.json").read_text(encoding="utf-8")) == DEFAULT_PARAMETERS
    assert set(DEFAULT_PARAMETERS["clock"]) == {"delta_t_s"}
    assert set(DEFAULT_PARAMETERS["random"]) == {"seed"}


def test_parameter_validation_rejects_invalid_probability_inputs() -> None:
    invalid_alpha = deepcopy(DEFAULT_PARAMETERS)
    invalid_alpha["movement"]["stair"]["right_preference_alpha"] = 0.5
    with pytest.raises(ContractError, match="right_preference_alpha"):
        validate_parameters(invalid_alpha)

    invalid_merge = deepcopy(DEFAULT_PARAMETERS)
    invalid_merge["merging"] = {"floor_priority": 0.8, "stair_priority": 0.3}
    with pytest.raises(ContractError, match="must equal 1"):
        validate_parameters(invalid_merge)


@pytest.mark.parametrize(
    ("mode", "occupants", "expected_count", "expected_mode", "expected_source_count"),
    (
        ("pathfinder_or_random", [{"id": 1}], 1, "pathfinder_with_block_overrides", 1),
        ("pathfinder_or_random", [], 80, "random", 0),
        ("random", [{"id": 1}], 80, "random", 0),
        ("pathfinder", [{"id": 1}], 1, "pathfinder_with_block_overrides", 1),
        ("pathfinder", [], 0, "pathfinder_with_block_overrides", 0),
    ),
)
def test_population_mode_selects_exact_authoritative_source(
    mode: str,
    occupants: list[dict],
    expected_count: int,
    expected_mode: str,
    expected_source_count: int,
) -> None:
    selected, count, spawn_mode = _select_population(
        occupants,
        {"mode": mode, "random_count": 80, "block_overrides": {}},
    )

    assert len(selected) == expected_source_count
    assert count == expected_count
    assert spawn_mode == expected_mode


def test_legacy_annotation_migrates_and_binds_to_source(tmp_path: Path) -> None:
    legacy = json.loads(LEGACY_ANNOTATION.read_text(encoding="utf-8"))
    migrated = migrate_annotation(legacy, REFERENCE_MAP)
    target = tmp_path / "一教一层0616.ntca.json"
    save_annotation(target, migrated, REFERENCE_MAP)

    loaded = load_annotation(target, REFERENCE_MAP)
    assert loaded["schema"] == "ntca.annotation"
    assert loaded["version"] == "2.0.0"
    assert loaded["migrated_from"]["version"] == "1.1.0"
    assert to_legacy_annotation(loaded, REFERENCE_MAP)["topology"] == legacy["topology"]


def test_new_annotation_contains_spatial_authoring_only(tmp_path: Path) -> None:
    map_path = tmp_path / "map.txt"
    map_path.write_text("[version]\n8\n", encoding="utf-8")

    annotation = create_annotation(map_path)

    assert "stairs" not in annotation
    assert "capacity_interfaces" not in annotation
    assert "merge_interfaces" not in annotation


def test_annotation_hash_mismatch_is_not_silent(tmp_path: Path) -> None:
    first = tmp_path / "first.txt"
    second = tmp_path / "second.txt"
    first.write_text("[version]\n8\n", encoding="utf-8")
    second.write_text("[version]\n9\n", encoding="utf-8")
    annotation_path = tmp_path / "first.ntca.json"
    save_annotation(annotation_path, create_annotation(first), first)

    with pytest.raises(ContractError, match="source hash"):
        load_annotation(annotation_path, second)


def test_source_inventory_preserves_unknown_sections(tmp_path: Path) -> None:
    path = tmp_path / "future.txt"
    path.write_text("[version]\n8\n[future-section]\n0: opaque\n", encoding="utf-8")

    source = load_pathfinder_source(path)

    assert source.text.endswith("0: opaque\n")
    assert source.unknown_sections == ("future-section",)
    assert source.section_line_counts["future-section"] == 1
    assert source.section_records["future-section"][0].line == 4
    assert source.diagnostics[0].code == "UNKNOWN_SECTION"


def test_source_loader_reports_malformed_known_record_by_line(tmp_path: Path) -> None:
    path = tmp_path / "broken.txt"
    path.write_text("[version]\n8\n[verts]\nnot-a-vertex\n", encoding="utf-8")

    source = load_pathfinder_source(path)

    assert source.has_errors is True
    assert source.diagnostics[-1].code == "UNPARSED_RECORD"
    assert source.diagnostics[-1].line == 4


def test_json_schemas_accept_defaults_and_spatial_annotation(tmp_path: Path) -> None:
    schemas = ROOT / "schemas"
    parameter_schema = json.loads((schemas / "parameters.schema.json").read_text(encoding="utf-8"))
    annotation_schema = json.loads((schemas / "annotation.schema.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(parameter_schema).validate(DEFAULT_PARAMETERS)

    map_path = tmp_path / "map.txt"
    map_path.write_text("[version]\n8\n", encoding="utf-8")
    annotation = create_annotation(map_path)
    annotation["stairs"] = [{"legacy_extension": True}]
    target = tmp_path / "map.ntca.json"
    save_annotation(target, annotation, map_path)
    jsonschema.Draft202012Validator(annotation_schema).validate(annotation)
    assert load_annotation(target, map_path)["stairs"] == annotation["stairs"]


def test_formal_filename_contract_is_explicit(tmp_path: Path) -> None:
    map_path = tmp_path / "map.txt"
    map_path.write_text("[version]\n8\n", encoding="utf-8")
    annotation = tmp_path / "wrong-name.json"
    parameters = tmp_path / "parameters.json"
    save_annotation(annotation, create_annotation(map_path), map_path)
    save_parameters(parameters, DEFAULT_PARAMETERS)

    with pytest.raises(ContractError, match="annotation filename"):
        compile_three_file_scenario(map_path, annotation, parameters)


def test_reference_three_file_compile_is_offline_and_additive(tmp_path: Path) -> None:
    annotation_path = tmp_path / "一教一层0616.ntca.json"
    parameters_path = tmp_path / "parameters.json"
    legacy = json.loads(LEGACY_ANNOTATION.read_text(encoding="utf-8"))
    save_annotation(annotation_path, migrate_annotation(legacy, REFERENCE_MAP), REFERENCE_MAP)
    save_parameters(parameters_path, DEFAULT_PARAMETERS)

    state = compile_three_file_scenario(
        REFERENCE_MAP,
        annotation_path,
        parameters_path,
    )

    assert state.payload["schema"] == "ntca.runtime-scenario"
    assert state.compiled["ok"] is True
    assert state.compiled["ntca_model"]["clock"]["delta_t_s"] == 0.1
    assert state.payload["source"]["map_sha256"] == state.source.raw_sha256
    assert state.payload["source"]["scenario_ir_sha256"] == state.ir.sha256
    assert state.ir.canonical_bytes() == state.ir.canonical_bytes()


def test_compiler_does_not_import_fastapi(tmp_path: Path) -> None:
    script = r'''
import json
from pathlib import Path
import sys
from ntca_evac_desktop.algorithm.scenario import DEFAULT_PARAMETERS, compile_three_file_scenario, migrate_annotation, save_annotation, save_parameters
root = Path.cwd()
target = Path(sys.argv[1])
source = root / "references" / "maps" / "一教一层0616.txt"
legacy = json.loads((root / "references" / "annotations" / "一教一层0616.annotations.json").read_text(encoding="utf-8"))
annotation = target / "一教一层0616.ntca.json"
parameters = target / "parameters.json"
save_annotation(annotation, migrate_annotation(legacy, source), source)
save_parameters(parameters, DEFAULT_PARAMETERS)
compile_three_file_scenario(source, annotation, parameters)
assert not any(name == "fastapi" or name.startswith("fastapi.") for name in sys.modules)
'''
    completed = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
