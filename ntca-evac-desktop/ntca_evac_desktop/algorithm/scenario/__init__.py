"""NTCA scenario contracts and offline compilation."""

from .annotation import (
    create_annotation,
    create_annotation_for_source,
    load_annotation,
    migrate_annotation,
    migrate_annotation_for_source,
    rebind_annotation_source,
    save_annotation,
    to_legacy_annotation,
    validate_annotation_for_source,
)
from .compiler import CompiledScenarioState, compile_three_file_scenario
from .contracts import ContractError, canonical_hash, file_sha256
from .discovery import ScenarioFiles, annotation_path_for, discover_scenario_files
from .ir import ScenarioIR
from .parameters import (
    DEFAULT_PARAMETERS,
    load_parameters,
    save_parameters,
    validate_parameters,
)
from .source import PathfinderSource, SourceDiagnostic, SourceRecord, load_pathfinder_source
from .scenario_file import (
    ScenarioFile,
    build_scenario_file,
    compile_scenario_file,
    load_scenario_file,
    write_scenario_file,
)

__all__ = [
    "CompiledScenarioState",
    "ContractError",
    "DEFAULT_PARAMETERS",
    "PathfinderSource",
    "ScenarioFiles",
    "ScenarioFile",
    "ScenarioIR",
    "SourceDiagnostic",
    "SourceRecord",
    "annotation_path_for",
    "canonical_hash",
    "build_scenario_file",
    "compile_scenario_file",
    "compile_three_file_scenario",
    "create_annotation",
    "create_annotation_for_source",
    "discover_scenario_files",
    "file_sha256",
    "load_annotation",
    "load_parameters",
    "load_pathfinder_source",
    "load_scenario_file",
    "migrate_annotation",
    "migrate_annotation_for_source",
    "rebind_annotation_source",
    "save_annotation",
    "save_parameters",
    "to_legacy_annotation",
    "validate_parameters",
    "validate_annotation_for_source",
    "write_scenario_file",
]
