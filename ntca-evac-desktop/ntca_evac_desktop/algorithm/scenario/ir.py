"""Canonical scenario intermediate representation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .contracts import canonical_bytes, canonical_hash
from .source import PathfinderSource


@dataclass(frozen=True)
class ScenarioIR:
    """Deterministic compiler input/output boundary with no runtime state."""

    source: dict[str, Any]
    annotation: dict[str, Any]
    parameters: dict[str, Any]
    compiled: dict[str, Any]
    diagnostics: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": "ntca.scenario-ir",
            "version": "1.0.0",
            "source": self.source,
            "annotation": self.annotation,
            "parameters": self.parameters,
            "compiled": self.compiled,
            "diagnostics": list(self.diagnostics),
        }

    @property
    def sha256(self) -> str:
        return canonical_hash(self.to_dict())

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(self.to_dict())


def build_scenario_ir(
    source: PathfinderSource,
    annotation: dict[str, Any],
    parameters: dict[str, Any],
    compiled: dict[str, Any],
) -> ScenarioIR:
    source_identity = {
        "file": source.path.name,
        "sha256": source.raw_sha256,
        "encoding": source.encoding,
        "newline": source.newline,
        "sections": list(source.section_names),
        "section_line_counts": dict(sorted(source.section_line_counts.items())),
        "unknown_sections": list(source.unknown_sections),
        "stats": source.model.stats(),
    }
    diagnostics = tuple(
        {
            "severity": item.severity,
            "code": item.code,
            "message": item.message,
            "line": item.line,
            "section": item.section,
        }
        for item in source.diagnostics
    )
    return ScenarioIR(
        source=source_identity,
        annotation=annotation,
        parameters=parameters,
        compiled=compiled,
        diagnostics=diagnostics,
    )
