from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import re
from typing import Any, Callable, Iterable


RoomsWriter = Callable[..., None]
SummaryWriter = Callable[..., None]
Clock = Callable[[], datetime]


@dataclass(frozen=True)
class ProgramAExportResult:
    run_dir: Path
    initial_agents_path: Path | None = None


def export_program_a_run(
    *,
    scenario: Any,
    scenario_path: str | Path | None,
    plan: Any,
    result: Any,
    settings: dict[str, object],
    output_root: str | Path,
    source_agents: str,
    agents: Iterable[Any] | None = None,
    include_initial_agents: bool = False,
    rooms_writer: RoomsWriter | None = None,
    summary_writer: SummaryWriter | None = None,
    clock: Clock | None = None,
) -> ProgramAExportResult:
    scenario_name = str(getattr(scenario, "name", "scenario") or "scenario")
    engine = str(settings.get("engine", "C-NTCA") or "C-NTCA")
    source = source_id_for_engine(engine)
    seconds_per_step = float(settings.get("seconds_per_step", 1.0) or 1.0)
    run_dir = result_run_directory(
        output_root=output_root,
        scenario_name=scenario_name,
        source=source,
        now=(clock or datetime.now)(),
    )
    run_dir.mkdir(parents=True, exist_ok=False)

    write_rooms = rooms_writer or _default_rooms_writer()
    write_summary = summary_writer or _default_summary_writer()
    compiled = getattr(scenario, "compiled", None)
    write_rooms(
        result,
        seconds_per_step,
        run_dir / "ntca_rooms.csv",
        plan=plan,
        compiled=compiled,
    )
    write_summary(
        result,
        seconds_per_step,
        run_dir / "ntca_summary.json",
        engine=engine,
        scenario_name=scenario_name,
        scenario_path=str(scenario_path) if scenario_path is not None else None,
        seed=settings.get("seed"),
        max_steps=settings.get("max_steps"),
        source_agents=source_agents,
        plan=plan,
        compiled=compiled,
    )

    initial_agents_path = None
    if include_initial_agents and agents is not None:
        initial_agents_path = run_dir / "initial_agents.json"
        initial_agents_path.write_text(
            json.dumps(_agent_payloads(agents), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return ProgramAExportResult(run_dir=run_dir, initial_agents_path=initial_agents_path)


def result_run_directory(
    *,
    output_root: str | Path,
    scenario_name: str,
    source: str,
    now: datetime,
) -> Path:
    root = Path(output_root)
    timestamp = now.strftime("%Y%m%d-%H%M%S")
    stem = f"{timestamp}_{_slug(scenario_name)}_{_slug(source)}"
    candidate = root / stem
    if not candidate.exists():
        return candidate
    for index in range(1, 1000):
        numbered = root / f"{stem}-{index:03d}"
        if not numbered.exists():
            return numbered
    raise FileExistsError(f"no available result directory near {candidate}")


def source_id_for_engine(engine: str) -> str:
    normalized = str(engine or "").strip()
    if normalized in {"C", "C-NTCA"}:
        return "c_ntca"
    if normalized in {"C-传统CA", "C-traditional", "C-Traditional"}:
        return "c_traditional_ca"
    raise ValueError(f"Unsupported Program A export engine: {engine or '-'}")


def _agent_payloads(agents: Iterable[Any]) -> list[dict[str, object]]:
    payloads: list[dict[str, object]] = []
    for agent in agents:
        payloads.append({
            "id": int(getattr(agent, "id")),
            "cell_key": getattr(agent, "cell_key", None),
            "region_id": getattr(agent, "region_id", None),
            "x": float(getattr(agent, "x")),
            "y": float(getattr(agent, "y")),
            "active": bool(getattr(agent, "active", True)),
            "buffer_id": getattr(agent, "buffer_id", None),
        })
    return payloads


def _slug(value: str) -> str:
    text = str(value or "").strip().replace(" ", "_")
    text = re.sub(r"[^\w.\-\u4e00-\u9fff]+", "_", text, flags=re.UNICODE)
    return text.strip("._") or "run"


def _default_rooms_writer() -> RoomsWriter:
    from ntca_gui.result_export import write_ntca_rooms_csv

    return write_ntca_rooms_csv


def _default_summary_writer() -> SummaryWriter:
    from ntca_gui.result_export import write_ntca_summary_json

    return write_ntca_summary_json
