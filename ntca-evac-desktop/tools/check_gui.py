#!/usr/bin/env python3
"""Open one scenario TXT in the real GUI and run a short C-NTCA simulation."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ntca_evac_desktop.runtime_config import ProgramAConfig  # noqa: E402
from ntca_evac_desktop.simulation_ui.app import create_program_a_app  # noqa: E402
from ntca_evac_desktop.simulation_ui.launcher import build_shell_spec, ensure_source_paths  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", nargs="?", type=Path, default=ROOT / "references" / "maps" / "一教1000.txt")
    parser.add_argument("--steps", type=int, default=10)
    args = parser.parse_args()

    config = ProgramAConfig.from_project_root(ROOT)
    ensure_source_paths(config)
    app = create_program_a_app(build_shell_spec(config))
    try:
        app.update_idletasks()
        app.load_scenario_file(args.scenario)
        app.update_idletasks()
        compiled = app.scenario.compiled
        if app.scenario_mode != "scenario_txt":
            raise RuntimeError(f"unexpected input mode: {app.scenario_mode}")
        if not app.paper_mode_ok:
            raise RuntimeError("paper mechanism validation failed")
        if len(app.info.floor_lookup) < 2:
            raise RuntimeError("GUI floor selector was not populated")
        if len(app.canvas_view.canvas.find_all()) <= 0:
            raise RuntimeError("GUI canvas has no rendered items")

        app.control_panel.variables["max_steps"].set(str(max(1, args.steps)))
        app.control_panel.variables["workers"].set("1")
        app.control_panel.variables["engine"].set("C-NTCA")
        app.reset_simulation()
        app.update_idletasks()
        frames = len(getattr(app.result, "per_step", []) or [])
        if frames <= 0:
            raise RuntimeError("C-NTCA returned no GUI frames")
        summary = getattr(app.result, "summary", {}) or {}
        print(json.dumps({
            "scenario": args.scenario.name,
            "mode": app.scenario_mode,
            "regions": len(compiled.get("regions", [])),
            "nodes": len(compiled.get("nodes", [])),
            "edges": len(compiled.get("edges", [])),
            "connectors": len(compiled.get("connectors", [])),
            "floors": len(app.info.floor_lookup) - 1,
            "canvas_items": len(app.canvas_view.canvas.find_all()),
            "initial_agents": len(app.agents),
            "frames": frames,
            "engine": "C-NTCA",
            "c_model": summary.get("c_model"),
        }, ensure_ascii=False, indent=2))
    finally:
        app.destroy()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
