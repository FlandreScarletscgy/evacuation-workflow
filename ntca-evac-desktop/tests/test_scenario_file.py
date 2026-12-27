from __future__ import annotations

from copy import deepcopy
import hashlib
from pathlib import Path

import pytest

from ntca_evac_desktop.algorithm.scenario import (
    ContractError,
    DEFAULT_PARAMETERS,
    build_scenario_file,
    compile_scenario_file,
    compile_three_file_scenario,
    create_annotation_for_source,
    load_pathfinder_source,
    load_scenario_file,
    save_annotation,
    save_parameters,
)


@pytest.mark.parametrize(
    ("encoding", "text"),
    [
        ("utf-8", "[version]\n8\n# 教学楼\n"),
        ("utf-16", "[version]\r\n8\r\n# 教学楼\r\n"),
        ("gb18030", "[version]\n8\n# 教学楼\n"),
    ],
)
def test_scenario_txt_roundtrip_preserves_map_prefix(
    tmp_path: Path,
    encoding: str,
    text: str,
) -> None:
    map_bytes = text.encode(encoding)
    annotation = _annotation("教学楼.txt", map_bytes)
    output = tmp_path / "教学楼.txt"

    output.write_bytes(build_scenario_file(
        map_bytes,
        map_name=output.name,
        annotation=annotation,
        parameters=DEFAULT_PARAMETERS,
        created_at="2026-07-29T00:00:00+00:00",
    ))
    loaded = load_scenario_file(output)

    assert loaded.map_name == "教学楼.txt"
    assert loaded.map_bytes == map_bytes
    assert loaded.annotation == annotation
    assert loaded.parameters == DEFAULT_PARAMETERS
    assert output.read_bytes().startswith(map_bytes)
    assert loaded.manifest["schema"] == "ntca.scenario-txt"


def test_pathfinder_parser_ignores_embedded_scenario_comments(tmp_path: Path) -> None:
    map_bytes = b"[version]\n8\n"
    path = tmp_path / "case.txt"
    path.write_bytes(build_scenario_file(
        map_bytes,
        map_name=path.name,
        annotation=_annotation(path.name, map_bytes),
        parameters=DEFAULT_PARAMETERS,
    ))

    parsed = load_pathfinder_source(path)

    assert parsed.model.version == 8
    assert parsed.section_line_counts == {"version": 1}
    assert not parsed.has_errors


def test_scenario_txt_rejects_plain_pathfinder_txt(tmp_path: Path) -> None:
    path = tmp_path / "plain.txt"
    path.write_text("[version]\n8\n", encoding="utf-8")

    with pytest.raises(ContractError, match="does not contain one complete"):
        load_scenario_file(path)


def test_scenario_txt_rejects_tampered_map(tmp_path: Path) -> None:
    map_bytes = b"[version]\n8\n"
    path = tmp_path / "case.txt"
    payload = bytearray(build_scenario_file(
        map_bytes,
        map_name=path.name,
        annotation=_annotation(path.name, map_bytes),
        parameters=DEFAULT_PARAMETERS,
    ))
    payload[payload.index(b"8")] = ord("9")
    path.write_bytes(payload)

    with pytest.raises(ContractError, match="map content does not match"):
        load_scenario_file(path)


def test_scenario_txt_rejects_tampered_embedded_data(tmp_path: Path) -> None:
    map_bytes = b"[version]\n8\n"
    path = tmp_path / "case.txt"
    payload = build_scenario_file(
        map_bytes,
        map_name=path.name,
        annotation=_annotation(path.name, map_bytes),
        parameters=DEFAULT_PARAMETERS,
    )
    marker = b"# ntca-annotation 1/"
    start = payload.index(marker)
    second_space = payload.index(b" ", payload.index(b" ", start) + 1)
    data_start = payload.index(b" ", second_space + 1) + 1
    changed = b"A" if payload[data_start:data_start + 1] != b"A" else b"B"
    path.write_bytes(payload[:data_start] + changed + payload[data_start + 1:])

    with pytest.raises(ContractError, match="cannot decode embedded annotation|manifest hash"):
        load_scenario_file(path)


def test_single_txt_compile_matches_three_file_compile(tmp_path: Path) -> None:
    map_path = tmp_path / "case.txt"
    annotation_path = tmp_path / "case.ntca.json"
    parameters_path = tmp_path / "parameters.json"
    map_bytes = b"[version]\n8\n"
    map_path.write_bytes(map_bytes)
    annotation = _annotation(map_path.name, map_bytes)
    save_annotation(annotation_path, annotation, map_path)
    save_parameters(parameters_path, deepcopy(DEFAULT_PARAMETERS))
    old = compile_three_file_scenario(map_path, annotation_path, parameters_path)

    bundle_dir = tmp_path / "bundle"
    bundle_dir.mkdir()
    one_file = bundle_dir / map_path.name
    one_file.write_bytes(build_scenario_file(
        map_bytes,
        map_name=one_file.name,
        annotation=annotation,
        parameters=DEFAULT_PARAMETERS,
    ))
    new = compile_scenario_file(one_file)

    assert new.compiled == old.compiled
    assert new.ir.sha256 == old.ir.sha256
    assert new.payload.get("display_geometry") == old.payload.get("display_geometry")
    assert new.payload["source_occupants"] == old.payload["source_occupants"]
    assert new.payload["parameters"] == old.payload["parameters"]
    assert new.payload["seconds_per_step"] == old.payload["seconds_per_step"]
    assert new.payload["max_steps"] == old.payload["max_steps"]
    assert new.payload["source"]["source_kind"] == "scenario_txt"


def _annotation(name: str, map_bytes: bytes) -> dict:
    return create_annotation_for_source(name, hashlib.sha256(map_bytes).hexdigest())
