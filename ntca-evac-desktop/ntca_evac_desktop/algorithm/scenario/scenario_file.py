"""One-file Pathfinder TXT plus embedded NTCA annotation and parameters."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import base64
import hashlib
import json
from pathlib import Path
import re
import tempfile
from typing import Any
import zlib

from .annotation import validate_annotation_for_source
from .contracts import ContractError, canonical_bytes, canonical_hash, merge_defaults
from .parameters import DEFAULT_PARAMETERS, validate_parameters
from .source import PathfinderSource, decode_pathfinder_bytes, load_pathfinder_source


SCHEMA = "ntca.scenario-txt"
VERSION = "1.0.0"
BEGIN = f"# >>> NTCA SCENARIO {VERSION} >>>"
END = "# <<< NTCA SCENARIO <<<"
_RECORD = re.compile(
    r"^# ntca-(manifest|annotation|parameters) ([1-9][0-9]*)/([1-9][0-9]*) ([A-Za-z0-9+/=]+)$"
)
_CHUNK_SIZE = 96


@dataclass(frozen=True)
class ScenarioFile:
    path: Path
    map_name: str
    map_bytes: bytes
    annotation: dict[str, Any]
    parameters: dict[str, Any]
    manifest: dict[str, Any]


def build_scenario_file(
    map_bytes: bytes,
    *,
    map_name: str,
    annotation: dict[str, Any],
    parameters: dict[str, Any],
    application: str = "ntca-evac-desktop",
    created_at: str | None = None,
) -> bytes:
    """Return a Pathfinder-compatible TXT containing all NTCA inputs."""

    if not isinstance(map_bytes, bytes) or not map_bytes:
        raise ContractError("Pathfinder map bytes must be nonempty")
    if not isinstance(map_name, str) or not map_name.lower().endswith(".txt"):
        raise ContractError("scenario map name must end with .txt")
    if _has_marker(map_bytes):
        raise ContractError("map bytes already contain NTCA scenario data")

    encoding, map_text = decode_pathfinder_bytes(map_bytes)
    map_hash = hashlib.sha256(map_bytes).hexdigest()
    stored_annotation = deepcopy(annotation)
    validate_annotation_for_source(
        stored_annotation,
        filename=map_name,
        sha256=map_hash,
    )
    stored_parameters = merge_defaults(DEFAULT_PARAMETERS, deepcopy(parameters))
    validate_parameters(stored_parameters)

    payloads = {
        "annotation": _encode_object(stored_annotation),
        "parameters": _encode_object(stored_parameters),
    }
    manifest = {
        "schema": SCHEMA,
        "version": VERSION,
        "map": {
            "file": map_name,
            "byte_length": len(map_bytes),
            "sha256": map_hash,
            "encoding": encoding,
            "newline": "crlf" if "\r\n" in map_text else "lf",
        },
        "annotation": {
            "schema": stored_annotation["schema"],
            "version": stored_annotation["version"],
            "sha256": canonical_hash(stored_annotation),
            "codec": "zlib+base64",
        },
        "parameters": {
            "schema": stored_parameters["schema"],
            "version": stored_parameters["version"],
            "sha256": canonical_hash(stored_parameters),
            "codec": "zlib+base64",
        },
        "provenance": {
            "application": application,
            "created_at": created_at or datetime.now(timezone.utc).isoformat(),
        },
    }
    payloads["manifest"] = _encode_object(manifest)
    lines = ["", BEGIN]
    for label in ("manifest", "annotation", "parameters"):
        chunks = _chunks(payloads[label])
        lines.extend(
            f"# ntca-{label} {index}/{len(chunks)} {chunk}"
            for index, chunk in enumerate(chunks, start=1)
        )
    lines.extend((END, ""))
    suffix = "\n".join(lines).encode(_suffix_encoding(map_bytes, encoding))
    return map_bytes + suffix


def write_scenario_file(
    path: str | Path,
    *,
    map_bytes: bytes,
    map_name: str | None = None,
    annotation: dict[str, Any],
    parameters: dict[str, Any],
    application: str = "ntca-evac-desktop",
) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(build_scenario_file(
        map_bytes,
        map_name=map_name or target.name,
        annotation=annotation,
        parameters=parameters,
        application=application,
    ))
    return target


def load_scenario_file(path: str | Path) -> ScenarioFile:
    source = Path(path)
    try:
        raw = source.read_bytes()
    except OSError as exc:
        raise ContractError(f"cannot read scenario TXT: {source}: {exc}") from exc
    _, text = decode_pathfinder_bytes(raw)
    records = _read_records(text)
    manifest = _decode_object(records["manifest"], "manifest")
    _validate_manifest(manifest)

    map_info = manifest["map"]
    map_length = map_info["byte_length"]
    if not isinstance(map_length, int) or isinstance(map_length, bool) or map_length <= 0:
        raise ContractError("scenario manifest map.byte_length must be a positive integer")
    if map_length >= len(raw):
        raise ContractError("scenario manifest map.byte_length is outside the TXT file")
    map_bytes = raw[:map_length]
    map_encoding, _ = decode_pathfinder_bytes(map_bytes)
    if map_encoding != map_info.get("encoding"):
        raise ContractError("scenario map encoding does not match manifest")
    map_hash = hashlib.sha256(map_bytes).hexdigest()
    if map_hash != map_info.get("sha256"):
        raise ContractError("scenario map content does not match manifest hash")

    suffix_encoding = _suffix_encoding(map_bytes, map_encoding)
    try:
        suffix_text = raw[map_length:].decode(suffix_encoding)
    except UnicodeDecodeError as exc:
        raise ContractError("embedded scenario data does not use the map encoding") from exc
    if suffix_text.count(BEGIN) != 1 or suffix_text.count(END) != 1:
        raise ContractError("embedded scenario markers must appear after the Pathfinder map")

    annotation = _decode_object(records["annotation"], "annotation")
    parameters = _decode_object(records["parameters"], "parameters")
    if canonical_hash(annotation) != manifest["annotation"].get("sha256"):
        raise ContractError("embedded annotation does not match manifest hash")
    if canonical_hash(parameters) != manifest["parameters"].get("sha256"):
        raise ContractError("embedded parameters do not match manifest hash")
    validate_annotation_for_source(
        annotation,
        filename=map_info["file"],
        sha256=map_hash,
    )
    validate_parameters(parameters)
    return ScenarioFile(
        path=source,
        map_name=map_info["file"],
        map_bytes=map_bytes,
        annotation=annotation,
        parameters=parameters,
        manifest=manifest,
    )


def compile_scenario_file(
    path: str | Path,
    *,
    backend_root: str | Path | None = None,
):
    """Compile one scenario TXT through the same compiler as the old workflow."""

    bundle = load_scenario_file(path)
    with tempfile.TemporaryDirectory(prefix="ntca-scenario-") as temporary:
        map_path = Path(temporary) / bundle.map_name
        map_path.write_bytes(bundle.map_bytes)
        parsed = load_pathfinder_source(map_path, backend_root=backend_root)
    parsed = replace(parsed, path=bundle.path)
    errors = [item for item in parsed.diagnostics if item.severity == "error"]
    if errors:
        first = errors[0]
        location = f" line {first.line}" if first.line is not None else ""
        raise ContractError(f"Pathfinder TXT parse error{location}: {first.message}")

    from .compiler import compile_loaded_scenario

    return compile_loaded_scenario(
        state_path=bundle.path,
        map_name=bundle.map_name,
        source=parsed,
        annotation=bundle.annotation,
        parameters=bundle.parameters,
        annotation_path=None,
        parameters_path=None,
        source_kind="scenario_txt",
        compiler_name="ntca_scenario.compile_scenario_file",
        backend_root=backend_root,
    )


def _read_records(text: str) -> dict[str, str]:
    if text.count(BEGIN) != 1 or text.count(END) != 1:
        raise ContractError("TXT does not contain one complete NTCA scenario block")
    before, remainder = text.split(BEGIN, 1)
    body, after = remainder.split(END, 1)
    if BEGIN in before or BEGIN in after or END in before or END in after:
        raise ContractError("TXT contains duplicate NTCA scenario markers")

    found: dict[str, dict[int, str]] = {
        "manifest": {},
        "annotation": {},
        "parameters": {},
    }
    totals: dict[str, int] = {}
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        match = _RECORD.fullmatch(line)
        if match is None:
            raise ContractError(f"invalid embedded scenario record: {line[:80]}")
        label, index_text, total_text, data = match.groups()
        index = int(index_text)
        total = int(total_text)
        if index > total:
            raise ContractError(f"invalid {label} chunk index")
        if label in totals and totals[label] != total:
            raise ContractError(f"inconsistent {label} chunk count")
        if index in found[label]:
            raise ContractError(f"duplicate {label} chunk {index}")
        totals[label] = total
        found[label][index] = data
    out: dict[str, str] = {}
    for label, chunks in found.items():
        total = totals.get(label)
        if total is None or set(chunks) != set(range(1, total + 1)):
            raise ContractError(f"embedded {label} chunks are incomplete")
        out[label] = "".join(chunks[index] for index in range(1, total + 1))
    return out


def _validate_manifest(manifest: dict[str, Any]) -> None:
    if manifest.get("schema") != SCHEMA or manifest.get("version") != VERSION:
        raise ContractError("unsupported NTCA scenario TXT schema or version")
    for label in ("map", "annotation", "parameters", "provenance"):
        if not isinstance(manifest.get(label), dict):
            raise ContractError(f"scenario manifest {label} must be an object")
    map_name = manifest["map"].get("file")
    if not isinstance(map_name, str) or not map_name.lower().endswith(".txt"):
        raise ContractError("scenario manifest map.file must end with .txt")
    for label in ("annotation", "parameters"):
        if manifest[label].get("codec") != "zlib+base64":
            raise ContractError(f"unsupported embedded {label} codec")


def _encode_object(value: dict[str, Any]) -> str:
    return base64.b64encode(zlib.compress(canonical_bytes(value), level=9)).decode("ascii")


def _decode_object(encoded: str, label: str) -> dict[str, Any]:
    try:
        raw = zlib.decompress(base64.b64decode(encoded, validate=True))
        value = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeError, json.JSONDecodeError, zlib.error) as exc:
        raise ContractError(f"cannot decode embedded {label}: {exc}") from exc
    if not isinstance(value, dict):
        raise ContractError(f"embedded {label} must contain one JSON object")
    return value


def _chunks(value: str) -> list[str]:
    return [value[index:index + _CHUNK_SIZE] for index in range(0, len(value), _CHUNK_SIZE)]


def _suffix_encoding(map_bytes: bytes, detected: str) -> str:
    if detected == "utf-16":
        if map_bytes.startswith(b"\xff\xfe"):
            return "utf-16-le"
        if map_bytes.startswith(b"\xfe\xff"):
            return "utf-16-be"
        raise ContractError("UTF-16 Pathfinder TXT is missing a byte-order mark")
    return "utf-8" if detected == "utf-8-sig" else detected


def _has_marker(raw: bytes) -> bool:
    try:
        _, text = decode_pathfinder_bytes(raw)
    except ContractError:
        return False
    return BEGIN in text or END in text
