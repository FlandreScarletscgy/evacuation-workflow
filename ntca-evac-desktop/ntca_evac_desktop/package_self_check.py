from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys
from typing import Callable

from .algorithm.policy import VISIBLE_ENGINE_VALUES
from .package_check import check_windows_package_root
from .simulation_ui.launcher import ensure_source_paths
from .simulation_ui.scenario import ProgramAScenarioState, load_program_a_scenario
from .runtime_config import DEFAULT_SCENARIO, ProgramAConfig, ProgramBConfig


ScenarioStateLoader = Callable[[Path, Path], ProgramAScenarioState]
ScenarioCompileChecker = Callable[[Path], tuple[bool, str]]


@dataclass(frozen=True)
class SelfCheckItem:
    name: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class PackageSelfCheckResult:
    root: Path
    items: tuple[SelfCheckItem, ...]

    @property
    def ok(self) -> bool:
        return all(item.ok for item in self.items)


def run_package_self_check(
    root: str | Path = ".",
    *,
    scenario_loader: ScenarioStateLoader | None = None,
    scenario_compile_checker: ScenarioCompileChecker | None = None,
) -> PackageSelfCheckResult:
    package_root = Path(root).resolve()
    items: list[SelfCheckItem] = []

    package_result = check_windows_package_root(
        package_root,
        forbid_runtime_dirs=False,
    )
    items.append(SelfCheckItem(
        "package contents",
        package_result.ok,
        _package_check_detail(package_result),
    ))

    config_a = ProgramAConfig.from_project_root(package_root)
    expected_scenario = DEFAULT_SCENARIO
    items.append(SelfCheckItem(
        "program a engines",
        config_a.visible_engines == VISIBLE_ENGINE_VALUES,
        f"visible={config_a.visible_engines}",
    ))
    items.append(SelfCheckItem(
        "default scenario",
        config_a.default_scenario.name == expected_scenario and config_a.default_scenario.exists(),
        str(config_a.default_scenario),
    ))

    state = None
    if config_a.default_scenario.exists():
        try:
            state = _load_scenario_for_self_check(
                config_a,
                package_root,
                scenario_loader or _load_program_a_scenario_from_package,
            )
            items.append(SelfCheckItem("scenario load", True, str(config_a.default_scenario)))
        except Exception as exc:  # pragma: no cover - exact loader errors are environment-specific.
            items.append(SelfCheckItem("scenario load", False, f"{type(exc).__name__}: {exc}"))
    else:
        items.append(SelfCheckItem("scenario load", False, "default scenario is missing"))

    occupants = list(getattr(state, "source_occupants", []) or []) if state is not None else []
    origin = str(getattr(state, "source_occupants_origin", "none")) if state is not None else "none"
    items.append(SelfCheckItem(
        "Pathfinder occupants",
        bool(occupants) and origin == "pathfinder_txt",
        f"count={len(occupants)}, origin={origin}",
    ))

    scenario_ok, scenario_detail = (scenario_compile_checker or _check_scenario_txt)(
        package_root
    )
    items.append(SelfCheckItem("scenario TXT compile", scenario_ok, scenario_detail))

    config_b = ProgramBConfig.from_project_root(package_root)
    items.append(SelfCheckItem(
        "program b separation",
        config_b.project_root.resolve() == package_root and not config_b.enable_simulation_run,
        f"root={config_b.project_root}, simulation_run={config_b.enable_simulation_run}",
    ))

    return PackageSelfCheckResult(root=package_root, items=tuple(items))


def format_package_self_check_result(result: PackageSelfCheckResult) -> str:
    lines = [f"Package root: {result.root}"]
    for item in result.items:
        status = "OK" if item.ok else "FAIL"
        lines.append(f"{status}: {item.name} - {item.detail}")
    lines.append("OK: package self-check passed" if result.ok else "FAIL: package self-check failed")
    return "\n".join(lines)


def _load_program_a_scenario_from_package(path: Path, package_root: Path) -> ProgramAScenarioState:
    return load_program_a_scenario(path)


def _load_scenario_for_self_check(
    config: ProgramAConfig,
    package_root: Path,
    loader: ScenarioStateLoader,
) -> ProgramAScenarioState:
    original_sys_path = list(sys.path)
    try:
        ensure_source_paths(config)
        return loader(config.default_scenario, package_root)
    finally:
        sys.path[:] = original_sys_path


def _package_check_detail(package_result) -> str:
    if package_result.ok:
        return "required files present"
    parts = []
    if package_result.missing_paths:
        parts.append("missing=" + ",".join(package_result.missing_paths))
    if package_result.forbidden_paths:
        parts.append("forbidden=" + ",".join(package_result.forbidden_paths))
    return "; ".join(parts)


def _check_scenario_txt(package_root: Path) -> tuple[bool, str]:
    from ntca_evac_desktop.algorithm.scenario import compile_scenario_file

    source = package_root / "references" / "maps" / DEFAULT_SCENARIO
    if not source.is_file():
        return False, f"missing scenario TXT: {source.name}"
    try:
        state = compile_scenario_file(
            source,
            backend_root=package_root / "vendor" / "pf_evac_backend",
        )
        return True, f"IR={state.ir.sha256[:12]}, paper_mode={state.compiled['ntca_model']['paper_mode_ok']}"
    except Exception as exc:  # pragma: no cover - exact packaged environment error varies.
        return False, f"{type(exc).__name__}: {exc}"
