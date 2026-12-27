from __future__ import annotations

import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from ntca_core.ca_simulation import simulate_parallel, spawn_parallel_random
from ntca_core.scenario import Scenario, compile_scenario_from_sources, load_scenario
from ntca_core.shortest_path import build_plan

from .c_engine_runner import simulate_with_c_engine
from .canvas_view import CanvasView
from .control_panel import ControlPanel
from .info_panel import InfoPanel
from .pathfinder_occupants import load_pathfinder_occupants, spawn_from_pathfinder_occupants
from .result_compare_panel import ResultComparePanel


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SCENARIO = ROOT / "references" / "compiled" / "一教1000人.0.5m.embedded-occupants.compiled.json"
FALLBACK_SCENARIO = ROOT / "references" / "compiled" / "yijiao_1f.compiled.json"


class EvacuationApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("网络拓扑 CA 疏散仿真")
        self.geometry("1320x820")
        self.minsize(1040, 680)

        self.scenario_path = DEFAULT_SCENARIO
        self.scenario: Scenario | None = None
        self.scenario_cache: dict[float, Scenario] = {}
        self.plan = None
        self.result = None
        self.pathfinder_occupants = []
        self.current_index = 0
        self.running = False

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True)
        self.sim_tab = ttk.Frame(self.notebook)
        self.compare_tab = ttk.Frame(self.notebook)
        self.notebook.add(self.sim_tab, text="仿真")
        self.notebook.add(self.compare_tab, text="结果对比")

        self.control_panel = ControlPanel(
            self.sim_tab,
            {
                "load": self.load_scenario_dialog,
                "reset": self.reset_simulation,
                "step": self.step_once,
                "run_pause": self.toggle_run,
                "timeline": self.seek_step,
            },
        )
        self.control_panel.pack(side="top", fill="x")

        body = ttk.Frame(self.sim_tab, padding=(8, 0, 8, 8))
        body.pack(side="top", fill="both", expand=True)

        left = ttk.Frame(body)
        left.pack(side="left", fill="both", expand=True)
        right = ttk.Frame(body, width=420)
        right.pack(side="right", fill="both", padx=(8, 0))
        right.pack_propagate(False)

        self.canvas_view = CanvasView(left)
        self.canvas_view.pack(fill="both", expand=True)
        self.info = InfoPanel(right, self.on_layers_changed, self.on_floor_changed)
        self.info.pack(fill="both", expand=True)
        self.canvas_view.set_layers(self.info.layer_values())

        self.result_compare = ResultComparePanel(
            self.compare_tab,
            run_engine_callback=self.run_engine_for_comparison,
        )
        self.result_compare.pack(fill="both", expand=True)

        self.load_scenario_file(DEFAULT_SCENARIO if DEFAULT_SCENARIO.exists() else FALLBACK_SCENARIO)

    def load_scenario_dialog(self) -> None:
        path = filedialog.askopenfilename(
            title="加载编译场景",
            initialdir=str(ROOT / "references" / "compiled"),
            filetypes=(("Compiled scenario", "*.json"), ("All files", "*.*")),
        )
        if path:
            self.load_scenario_file(Path(path))

    def load_scenario_file(self, path: Path) -> None:
        try:
            self.scenario = load_scenario(path)
            self.scenario_path = path
            self.pathfinder_occupants = self._load_pathfinder_occupants()
            self.control_panel.set_settings(
                len(self.pathfinder_occupants) or self.scenario.spawn_count,
                self.scenario.seed,
                self.scenario.max_steps,
                self.scenario.seconds_per_step,
                self.scenario.grid_size,
            )
            self.control_panel.set_grid_size_locked(
                not self._can_recompile_current_scenario()
            )
            self.scenario_cache = {self._grid_cache_key(self.scenario.grid_size): self.scenario}
            self.reset_simulation()
        except Exception as exc:
            messagebox.showerror("场景加载失败", str(exc))

    def reset_simulation(self) -> None:
        if self.scenario is None:
            return
        self.running = False
        try:
            settings = self.control_panel.settings()
            scenario = self._scenario_for_grid_size(float(settings["grid_size"]))
            self.scenario = scenario
            self.info.set_floor_options(self._floor_options(scenario.compiled))
            self.plan = build_plan(scenario.compiled)
            agents = self._spawn_agents(scenario.compiled, int(settings["count"]), settings["seed"])
            engine = str(settings.get("engine", "Python"))
            self.result = self._simulate_engine(self.plan, agents, engine, settings)
            self.current_index = 0
            self.canvas_view.set_simulation(self.plan, self.result, scenario.compiled)
            self.update_panels()
            self.result_compare.set_current_result(
                self.scenario,
                self.plan,
                self.result,
                engine=engine,
                seconds_per_step=float(settings["seconds_per_step"]),
                source_agents=self._source_agents_label(),
            )
        except Exception as exc:
            messagebox.showerror("仿真失败", str(exc))

    def run_engine_for_comparison(self, engine: str) -> None:
        if self.scenario is None:
            raise ValueError("尚未加载场景")
        self.running = False
        self.control_panel.engine_var.set(engine)
        settings = self.control_panel.settings()
        scenario = self._scenario_for_grid_size(float(settings["grid_size"]))
        self.scenario = scenario
        self.info.set_floor_options(self._floor_options(scenario.compiled))
        self.plan = build_plan(scenario.compiled)
        agents = self._spawn_agents(scenario.compiled, int(settings["count"]), settings["seed"])
        self.result = self._simulate_engine(self.plan, agents, engine, settings)
        self.current_index = 0
        self.canvas_view.set_simulation(self.plan, self.result, scenario.compiled)
        self.update_panels()
        self.result_compare.set_current_result(
            self.scenario,
            self.plan,
            self.result,
            engine=engine,
            seconds_per_step=float(settings["seconds_per_step"]),
            source_agents=self._source_agents_label(),
        )

    def _simulate_engine(self, plan, agents, engine: str, settings: dict[str, object]):
        if engine in {"C", "C-NTCA", "C-传统CA"}:
            workers = settings["workers"]
            c_threads = int(workers) if workers is not None else max(1, os.cpu_count() or 1)
            return simulate_with_c_engine(
                plan,
                agents,
                max_steps=int(settings["max_steps"]),
                threads=c_threads,
                project_root=ROOT,
                engine="traditional" if engine == "C-传统CA" else "ntca",
            )
        return simulate_parallel(
            plan,
            agents,
            max_steps=int(settings["max_steps"]),
            seed=settings["seed"],
            record_state_matrices=True,
            record_paths=False,
            record_region_series=True,
            record_connector_series=True,
            parallel_workers=settings["workers"],
        )

    def _source_agents_label(self) -> str:
        return "pathfinder_occupants" if self.pathfinder_occupants else "random"

    def _scenario_for_grid_size(self, grid_size: float) -> Scenario:
        key = self._grid_cache_key(grid_size)
        cached = self.scenario_cache.get(key)
        if cached is not None:
            return cached
        if self.scenario is None:
            raise ValueError("尚未加载场景")

        map_path, annotations_path = self._source_paths()
        scenario = compile_scenario_from_sources(
            map_path,
            annotations_path,
            grid_size,
            name=self.scenario.name,
            spawn_count=self.scenario.spawn_count,
            seed=self.scenario.seed,
            seconds_per_step=self.scenario.seconds_per_step,
            max_steps=self.scenario.max_steps,
            source_map=self._source_value("map"),
            source_annotations=self._source_value("annotations"),
            pf_evac_root=ROOT.parent / "pf-evac",
        )
        self.scenario_cache[key] = scenario
        return scenario

    def _source_paths(self) -> tuple[Path, Path]:
        if self.scenario is None or not self.scenario.source:
            raise ValueError("当前场景缺少 source.map/source.annotations，无法在 GUI 中重新编译格子尺寸")
        map_path = self._resolve_source_path(self.scenario.source.get("map"))
        annotations_path = self._resolve_source_path(self.scenario.source.get("annotations"))
        if map_path is None or annotations_path is None:
            raise ValueError("当前场景的地图或标注文件不存在，无法重新编译格子尺寸")
        return map_path, annotations_path

    def _resolve_source_path(self, value: object) -> Path | None:
        if not isinstance(value, str) or not value:
            return None
        raw = Path(value)
        candidates = [raw] if raw.is_absolute() else [
            ROOT / raw,
            self.scenario_path.parent / raw,
        ]
        candidates.extend(self._package_source_fallbacks(raw))
        for candidate in candidates:
            if candidate.exists():
                return candidate
        return None

    def _package_source_fallbacks(self, raw: Path) -> list[Path]:
        candidates: list[Path] = []
        name = raw.name
        if not name:
            return candidates
        candidates.append(ROOT / "references" / "pathfinder-runs" / "一教1000人" / name)
        candidates.append(ROOT / "references" / "maps" / name)
        candidates.append(ROOT / "references" / "annotations" / name)
        return candidates

    def _source_value(self, key: str) -> str | None:
        if self.scenario is None or not self.scenario.source:
            return None
        value = self.scenario.source.get(key)
        return str(value) if value is not None else None

    def _can_recompile_current_scenario(self) -> bool:
        map_value = self._source_value("map")
        annotations_value = self._source_value("annotations")
        return bool(
            map_value
            and annotations_value
            and self._resolve_source_path(map_value)
            and self._resolve_source_path(annotations_value)
        )

    def _load_pathfinder_occupants(self) -> list[tuple[float, float, float]]:
        if self.scenario is not None and self.scenario.source_occupants:
            embedded: list[tuple[float, float, float]] = []
            for occupant in self.scenario.source_occupants:
                try:
                    embedded.append((
                        float(occupant["x"]),
                        float(occupant["y"]),
                        float(occupant["z"]),
                    ))
                except (KeyError, TypeError, ValueError):
                    continue
            if embedded:
                return embedded
        map_value = self._source_value("map")
        map_path = self._resolve_source_path(map_value) if map_value else None
        if map_path is None:
            return []
        return load_pathfinder_occupants(map_path)

    def _spawn_agents(self, compiled: dict, count: int, seed: int | None):
        if self.plan is None:
            return []
        agents = spawn_from_pathfinder_occupants(
            self.plan,
            compiled,
            self.pathfinder_occupants,
            count,
        )
        if agents:
            return agents
        return spawn_parallel_random(self.plan, count, seed)

    def _grid_cache_key(self, grid_size: float) -> float:
        return round(float(grid_size), 6)

    def step_once(self) -> None:
        if self.result is None:
            return
        frame_count = len(self.result.per_step)
        if frame_count <= 0:
            return
        self.current_index = min(self.current_index + 1, frame_count - 1)
        self.update_panels()

    def toggle_run(self) -> None:
        self.running = not self.running
        if self.running:
            self.after(0, self._run_tick)

    def seek_step(self, index: int) -> None:
        if self.result is None:
            return
        self.running = False
        frame_count = len(self.result.per_step)
        if frame_count <= 0:
            return
        self.current_index = max(0, min(index, frame_count - 1))
        self.update_panels()

    def on_layers_changed(self, layers: dict[str, bool]) -> None:
        self.canvas_view.set_layers(layers)

    def on_floor_changed(self, floor_id: str) -> None:
        self.canvas_view.set_floor(floor_id)

    def _floor_options(self, compiled: dict) -> list[tuple[str, str]]:
        options = [("all", "全部")]
        seen_labels = {"全部"}
        for index, layer in enumerate(compiled.get("display_layers", [])):
            if not isinstance(layer, dict):
                continue
            floor_id = str(layer.get("id") or f"layer_{index}")
            label = str(layer.get("name") or floor_id)
            if label in seen_labels:
                label = f"{label} ({floor_id})"
            seen_labels.add(label)
            options.append((floor_id, label))
        return options

    def _run_tick(self) -> None:
        if not self.running or self.result is None:
            return
        frame_count = len(self.result.per_step)
        if frame_count <= 0 or self.current_index >= frame_count - 1:
            self.running = False
            return
        self.current_index += 1
        self.update_panels()
        fps = int(self.control_panel.settings()["fps"])
        self.after(max(10, int(1000 / fps)), self._run_tick)

    def update_panels(self) -> None:
        if self.scenario is None or self.result is None:
            return
        frame_count = len(self.result.per_step)
        index = min(self.current_index, max(0, frame_count - 1))
        step_data = self.result.per_step[index] if frame_count else {}
        seconds_per_step = float(self.control_panel.settings()["seconds_per_step"])
        evac_steps = self.result.evac_time
        evac_seconds = "-" if evac_steps < 0 else f"{evac_steps * seconds_per_step:.2f}"
        self.info.update_info({
            "scenario": self.scenario.name,
            "grid_size": self.plan.grid_size if self.plan is not None else "-",
            "blocks": len(self.plan.blocks) if self.plan is not None else "-",
            "connectors": (
                sum(1 for item in self.plan.connect_grids.values() if item.node_type == "shared")
                if self.plan is not None else "-"
            ),
            "buffers": len(self.plan.buffer_grids) if self.plan is not None else "-",
            "engine": self.control_panel.settings().get("engine", "Python"),
            "cpu_threads": os.cpu_count() or 1,
            "workers": self.result.summary.get("parallel_workers", "-"),
            "initial": self.result.initial_count,
            "step": f"{index + 1 if frame_count else 0} / {frame_count}",
            "evacuated": step_data.get("evacuated", 0),
            "active": step_data.get("active", 0),
            "buffered": step_data.get("buffered", 0),
            "evac_steps": evac_steps,
            "evac_seconds": evac_seconds,
            "compute": f"{self.result.compute_seconds:.9f}",
            "max_buffered": self.result.max_buffered,
            "transfers": self.result.buffer_transfers,
        })
        self.canvas_view.set_current_index(index)
        self.control_panel.set_timeline(index, frame_count)


def main() -> None:
    app = EvacuationApp()
    app.mainloop()
