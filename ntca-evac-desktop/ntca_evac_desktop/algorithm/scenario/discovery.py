"""Discovery and filename rules for the formal three-file workflow."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .contracts import ContractError


@dataclass(frozen=True)
class ScenarioFiles:
    map_path: Path
    annotation_path: Path
    parameters_path: Path


def annotation_path_for(map_path: str | Path) -> Path:
    source = Path(map_path)
    return source.with_name(f"{source.stem}.ntca.json")


def discover_scenario_files(
    map_path: str | Path,
    *,
    annotation_path: str | Path | None = None,
    parameters_path: str | Path | None = None,
) -> ScenarioFiles:
    source = Path(map_path).expanduser().resolve()
    if source.suffix.lower() != ".txt":
        raise ContractError("formal scenario source map must be a Pathfinder .txt file")
    annotation = (
        Path(annotation_path).expanduser().resolve()
        if annotation_path is not None
        else annotation_path_for(source)
    )
    parameters = (
        Path(parameters_path).expanduser().resolve()
        if parameters_path is not None
        else source.with_name("parameters.json")
    )
    expected_annotation = annotation_path_for(source).name
    if annotation.name != expected_annotation:
        raise ContractError(
            f"annotation filename must be {expected_annotation!r} for {source.name!r}"
        )
    if parameters.name != "parameters.json":
        raise ContractError("parameter filename must be exactly 'parameters.json'")
    for label, path in (
        ("Pathfinder TXT", source),
        ("NTCA annotation", annotation),
        ("parameters", parameters),
    ):
        if not path.is_file():
            raise ContractError(f"{label} file does not exist: {path}")
    return ScenarioFiles(source, annotation, parameters)
