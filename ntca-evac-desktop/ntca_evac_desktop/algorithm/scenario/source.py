from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
import sys
from typing import Any

from .contracts import ContractError, file_sha256


_SECTION = re.compile(r"^\[([^]]+)\]\s*$")
KNOWN_SECTIONS = {
    "version",
    "param",
    "floors",
    "nodedisp",
    "nodes",
    "verts",
    "stairs",
    "doors",
    "edges",
    "navmesh",
    "behaviors",
    "tags",
    "profiles",
    "functions",
    "distributions",
    "component-restrictions",
    "occupants",
}


@dataclass(frozen=True)
class PathfinderSource:
    path: Path
    raw_sha256: str
    encoding: str
    newline: str
    text: str
    section_names: tuple[str, ...]
    unknown_sections: tuple[str, ...]
    section_line_counts: dict[str, int]
    section_records: dict[str, tuple["SourceRecord", ...]]
    diagnostics: tuple["SourceDiagnostic", ...]
    model: Any

    @property
    def has_errors(self) -> bool:
        return any(item.severity == "error" for item in self.diagnostics)


@dataclass(frozen=True)
class SourceRecord:
    """One non-comment record retained exactly enough for diagnostics."""

    line: int
    section: str
    text: str


@dataclass(frozen=True)
class SourceDiagnostic:
    """Line-addressable parser diagnostic."""

    severity: str
    code: str
    message: str
    line: int | None = None
    section: str | None = None
    record: str | None = None


def load_pathfinder_source(
    path: str | Path,
    *,
    backend_root: str | Path | None = None,
) -> PathfinderSource:
    source = Path(path)
    raw = source.read_bytes()
    encoding, text = decode_pathfinder_bytes(raw)
    section_names, counts, records = _section_inventory(text)
    root = Path(backend_root) if backend_root is not None else _vendored_backend_root()
    root_text = str(root)
    if root_text not in sys.path:
        sys.path.insert(0, root_text)
    try:
        from pf_core.model import MapModel
        from pf_core.parser import _parse_line, _precompute_centers
    except ImportError as exc:
        raise ContractError(f"Pathfinder parser is unavailable: {root}") from exc
    model = MapModel()
    diagnostics: list[SourceDiagnostic] = []
    for section_name in section_names:
        if section_name not in KNOWN_SECTIONS:
            first = records.get(section_name, (SourceRecord(0, section_name, ""),))[0]
            diagnostics.append(SourceDiagnostic(
                severity="info",
                code="UNKNOWN_SECTION",
                message=f"section [{section_name}] is preserved but has no implemented semantics",
                line=first.line or None,
                section=section_name,
            ))
    for section_name, section_records in records.items():
        for record in section_records:
            before = _section_entity_count(model, section_name)
            try:
                _parse_line(model, section_name, record.text)
            except (ValueError, IndexError, TypeError, json.JSONDecodeError) as exc:
                diagnostics.append(SourceDiagnostic(
                    severity="error",
                    code="INVALID_RECORD",
                    message=str(exc) or "record cannot be parsed",
                    line=record.line,
                    section=section_name,
                    record=record.text,
                ))
                continue
            after = _section_entity_count(model, section_name)
            if section_name in _ENTITY_SECTIONS and after == before:
                diagnostics.append(SourceDiagnostic(
                    severity="warning" if section_name in _UNSUPPORTED_SECTIONS else "error",
                    code="UNSUPPORTED_RECORD" if section_name in _UNSUPPORTED_SECTIONS else "UNPARSED_RECORD",
                    message=(
                        "record is retained but this section has no implemented semantics"
                        if section_name in _UNSUPPORTED_SECTIONS
                        else "record did not produce a parsed entity"
                    ),
                    line=record.line,
                    section=section_name,
                    record=record.text,
                ))
    model.floors.sort(key=lambda floor: floor.z)
    _precompute_centers(model)
    newline = "\r\n" if b"\r\n" in raw else "\n"
    return PathfinderSource(
        path=source,
        raw_sha256=file_sha256(source),
        encoding=encoding,
        newline=newline,
        text=text,
        section_names=section_names,
        unknown_sections=tuple(name for name in section_names if name not in KNOWN_SECTIONS),
        section_line_counts=counts,
        section_records=records,
        diagnostics=tuple(diagnostics),
        model=model,
    )


def _vendored_backend_root() -> Path:
    return Path(__file__).resolve().parents[3] / "vendor" / "pf_evac_backend"


def decode_pathfinder_bytes(raw: bytes) -> tuple[str, str]:
    """Decode Pathfinder TXT bytes without changing their original content."""

    encodings = (
        ("utf-16",) if raw.startswith((b"\xff\xfe", b"\xfe\xff"))
        else ("utf-8-sig", "gb18030")
    )
    for encoding in encodings:
        try:
            return encoding, raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ContractError("Pathfinder TXT encoding is not UTF-8, UTF-16, or GB18030")


def _section_inventory(
    text: str,
) -> tuple[tuple[str, ...], dict[str, int], dict[str, tuple[SourceRecord, ...]]]:
    names: list[str] = []
    counts: dict[str, int] = {}
    mutable_records: dict[str, list[SourceRecord]] = {}
    current = ""
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        match = _SECTION.match(line)
        if match:
            current = match.group(1).lower()
            if current not in names:
                names.append(current)
            counts.setdefault(current, 0)
            continue
        if current and line and not line.startswith("#"):
            counts[current] = counts.get(current, 0) + 1
            mutable_records.setdefault(current, []).append(SourceRecord(
                line=line_number,
                section=current,
                text=line,
            ))
    return tuple(names), counts, {
        key: tuple(value) for key, value in mutable_records.items()
    }


_UNSUPPORTED_SECTIONS = {"distributions", "component-restrictions"}
_ENTITY_SECTIONS = KNOWN_SECTIONS - {"param"}


def _section_entity_count(model: Any, section: str) -> int:
    if section == "version":
        return 1 if model.version else 0
    if section == "floors":
        return len(model.floors)
    if section == "nodedisp":
        return len(model.node_colors)
    if section == "nodes":
        return len(model.nodes)
    if section == "verts":
        return len(model.verts)
    if section == "stairs":
        return len(model.stair_specs)
    if section == "doors":
        return len(model.doors)
    if section == "edges":
        return len(model.edges)
    if section == "navmesh":
        return len(model.navmesh)
    if section == "occupants":
        return len(model.occupants)
    if section in {"behaviors", "tags", "profiles", "functions"}:
        return len(getattr(model, section))
    return 0
