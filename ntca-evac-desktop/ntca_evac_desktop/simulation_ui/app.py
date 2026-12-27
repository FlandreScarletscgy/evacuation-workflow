from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, is_dataclass, replace
import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Callable

from .block_counts import (
    build_block_count_info_values,
    selected_block_id_from_cell_key,
    selected_block_id_from_topology,
)
from .block_labels import format_block_name_from_compiled, format_block_name_from_plan
from .canvas_hit import cell_keys_from_canvas_view
from ..results_ui.export import export_program_a_run
from .info import build_info_values
from .controls import ProgramAControlPanel
from .launcher import ProgramAShellSpec
from .authoring import (
    apply_run_settings,
    sync_annotation_from_compiled,
)
from .parameters import ProgramAParametersDialog
from .people import (
    PeopleManagerDialog,
    build_people_rows,
    distribute_total_count_across_blocks,
    overrides_from_desired_counts,
)
from .preview import build_initial_agent_preview
from .save import save_scenario_txt
from .scenario import (
    control_defaults_for_scenario,
    display_floor_options,
    load_program_a_scenario,
    normalize_block_overrides,
)
from .selection import SelectedTopologyObject, select_topology_object_at_cell
from .selection_info import build_selection_info_values
from ..algorithm.simulation import run_program_a_simulation
from .pathing import extend_orthogonal_route
from .topology import add_other_node, add_same_block_edge, delete_topology_object


PROGRAM_A_DEFAULT_STATUS = "准备就绪：加载场景后，可选择格点编辑拓扑并运行仿真。"


@dataclass(frozen=True)
class ProgramAWidgetFactory:
    control_panel: Callable[..., object]
    canvas_view: Callable[..., object]
    info_panel: Callable[..., object]


class ProgramAApp(tk.Tk):
    """Program A shell for scenario editing and NTCA simulation."""

    def __init__(
        self,
        shell_spec: ProgramAShellSpec,
        widget_factory: ProgramAWidgetFactory | None = None,
    ) -> None:
        super().__init__()
        self.shell_spec = shell_spec
        self.title(shell_spec.title)
        self.geometry("1320x820")
        self.minsize(1040, 680)

        self.scenario_path = shell_spec.default_scenario
        self.scenario = None
        self.scenario_cache = {}
        self.plan = None
        self.result = None
        self.agents = []
        self.source_agents = []
        self.initial_preview_signature = None
        self.pathfinder_occupants = []
        self.source_occupants = []
        self.source_occupants_origin = "none"
        self.spawn_block_overrides: dict[str, int] = {}
        self.scenario_payload = {}
        self.scenario_mode = "scenario_txt"
        self.scenario_file = None
        self.scenario_annotation = None
        self.scenario_parameters = None
        self.paper_mode_ok = True
        self.validation_diagnostics = []
        self.parameters_window = None
        self.selected_topology: SelectedTopologyObject | None = None
        self.selected_cell_key: str | None = None
        self.selected_block_id: str | None = None
        self.pending_edge_from_node_id: str | None = None
        self.pending_edge_cell_keys: list[str] = []
        self.pending_edge_valid = True
        self.people_manager_window = None
        self.current_index = 0
        self.running = False
        self.dirty = False
        self.status_var = tk.StringVar(value=PROGRAM_A_DEFAULT_STATUS)
        self.last_status = PROGRAM_A_DEFAULT_STATUS
        self.scenario_loader = load_program_a_scenario
        self.simulation_runner = run_program_a_simulation
        self.scenario_saver = save_scenario_txt
        self.run_exporter = export_program_a_run
        self.topology_deleter = delete_topology_object
        self.topology_node_adder = add_other_node
        self.topology_edge_adder = add_same_block_edge
        self.display_plan_builder = _default_display_plan_builder
        self.initial_preview_builder = build_initial_agent_preview
        self.node_id_factory = next_manual_node_id
        self.edge_id_factory = next_manual_edge_id
        self.canvas_cell_picker = cell_keys_from_canvas_view
        self.scenario_file_picker = self._default_scenario_file_picker
        self.scenario_save_as_picker = self._default_scenario_save_as_picker
        self.export_directory_picker = self._default_export_directory_picker
        self.close_prompt = self._default_close_prompt
        self.default_results_dir = shell_spec.project_root / "results"
        self.menu_items: dict[str, tuple[tk.Menu, str]] = {}
        self._build_menu_bar()

        factory = widget_factory or _default_widget_factory()
        self.control_panel = factory.control_panel(
            self,
            shell_spec,
            {
                "load": self.load_scenario_dialog,
                "save": self.save_current_scenario,
                "delete_selected": self.delete_selected_topology_object,
                "add_node": self.add_node_at_selected_cell,
                "add_edge": self.add_edge_with_selected_node,
                "people_manager": self.open_people_manager,
                "export": self.export_result_dialog,
                "reset": self.reset_simulation,
                "step": self.step_once,
                "run_pause": self.toggle_run,
                "timeline": self.seek_step,
            },
        )
        self.control_panel.pack(side="top", fill="x")

        self.status_bar = ttk.Label(
            self,
            textvariable=self.status_var,
            anchor="w",
            padding=(10, 4),
            relief="sunken",
        )
        self.status_bar.pack(side="bottom", fill="x")

        body = ttk.Frame(self, padding=(8, 0, 8, 8))
        body.pack(side="top", fill="both", expand=True)

        left = ttk.Frame(body)
        left.pack(side="left", fill="both", expand=True)
        right = ttk.Frame(body, width=420)
        right.pack(side="right", fill="both", padx=(8, 0))
        right.pack_propagate(False)

        self.canvas_view = factory.canvas_view(left)
        self.canvas_view.pack(fill="both", expand=True)
        self.info = factory.info_panel(right, self.on_layers_changed, self.on_floor_changed)
        self.info.pack(fill="both", expand=True)
        self.canvas_view.set_layers(self.info.layer_values())
        self._bind_editor_events()
        if self.scenario_path.exists():
            self.set_status("界面已启动，正在加载默认场景…")
            self.after(50, self._load_default_scenario)
        else:
            self.update_action_states()
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def load_scenario_dialog(self):
        if not self._confirm_dirty_before_replacing_scenario():
            return None
        initialdir = Path(self.scenario_path).parent if self.scenario_path else self.shell_spec.project_root
        selected = self.scenario_file_picker(initialdir)
        if not selected:
            return None
        path = Path(selected)
        self.load_scenario_file(path)
        return path

    def _load_default_scenario(self) -> None:
        if self.scenario is None and self.scenario_path.exists():
            self.load_scenario_file(self.scenario_path)

    def _build_menu_bar(self) -> None:
        menu_bar = tk.Menu(self)

        file_menu = tk.Menu(menu_bar, tearoff=False)
        self._add_menu_command(file_menu, "load", "打开包含标注的 TXT", self.load_scenario_dialog)
        self._add_menu_command(file_menu, "save", "保存", self.save_current_scenario)
        self._add_menu_command(file_menu, "save_as", "另存为", self.save_scenario_as_dialog)
        self._add_menu_command(file_menu, "parameters", "编辑仿真参数", self.open_parameter_editor)
        self._add_menu_command(file_menu, "export", "导出结果", self.export_result_dialog)
        file_menu.add_separator()
        self._add_menu_command(file_menu, "exit", "退出", self.on_close)
        menu_bar.add_cascade(label="文件", menu=file_menu)

        edit_menu = tk.Menu(menu_bar, tearoff=False)
        self._add_menu_command(edit_menu, "add_node", "添加节点", self.add_node_at_selected_cell)
        self._add_menu_command(edit_menu, "add_edge", "连接节点", self.add_edge_with_selected_node)
        self._add_menu_command(edit_menu, "delete_selected", "删除选中", self.delete_selected_topology_object)
        self._add_menu_command(edit_menu, "cancel_operation", "取消当前操作", self.cancel_current_operation)
        menu_bar.add_cascade(label="编辑", menu=edit_menu)

        people_menu = tk.Menu(menu_bar, tearoff=False)
        self._add_menu_command(people_menu, "people_manager", "调整人数", self.open_people_manager)
        self._add_menu_command(people_menu, "clear_all_people", "清空所有人员", self.clear_all_people)
        self._add_menu_command(people_menu, "restore_default_people", "恢复默认人员", self.restore_default_people)
        menu_bar.add_cascade(label="人员", menu=people_menu)

        simulation_menu = tk.Menu(menu_bar, tearoff=False)
        self._add_menu_command(simulation_menu, "reset", "运行仿真", self.reset_simulation)
        self._add_menu_command(simulation_menu, "step", "下一帧", self.step_once)
        self._add_menu_command(simulation_menu, "run_pause", "播放/暂停", self.toggle_run)
        menu_bar.add_cascade(label="仿真", menu=simulation_menu)

        self.config(menu=menu_bar)
        self.menu_bar = menu_bar

    def _add_menu_command(self, menu: tk.Menu, key: str, label: str, command) -> None:
        menu.add_command(label=label, command=command)
        self.menu_items[key] = (menu, label)

    def load_scenario_file(self, path) -> None:
        state = self.scenario_loader(path)
        self.scenario_path = state.path
        self.scenario = state.scenario
        self.source_occupants = state.source_occupants
        self.source_occupants_origin = state.source_occupants_origin
        self.spawn_block_overrides = dict(state.spawn_block_overrides or {})
        self.scenario_payload = dict(state.payload or {})
        self.scenario_mode = str(getattr(state, "mode", "scenario_txt"))
        self.scenario_file = getattr(state, "scenario_file", None)
        annotation = getattr(state, "annotation", None)
        parameters = getattr(state, "parameters", None)
        self.scenario_annotation = deepcopy(annotation) if isinstance(annotation, dict) else None
        self.scenario_parameters = deepcopy(parameters) if isinstance(parameters, dict) else None
        self.paper_mode_ok = bool(getattr(state, "paper_mode_ok", True))
        self.validation_diagnostics = [
            dict(item) for item in (getattr(state, "validation_diagnostics", ()) or ())
        ]
        self.selected_topology = None
        self.selected_cell_key = None
        self.selected_block_id = None
        self.pending_edge_from_node_id = None
        self.pending_edge_cell_keys = []
        self.pending_edge_valid = True
        self.plan = None
        self.result = None
        self.agents = []
        self.source_agents = []
        self.initial_preview_signature = None
        self.current_index = 0
        self.running = False
        self.dirty = False
        grid_size = float(getattr(self.scenario, "grid_size", 0.5))
        self.scenario_cache = {round(grid_size, 6): self.scenario}
        defaults = control_defaults_for_scenario(
            state,
            engine=self.shell_spec.default_engine,
        )
        self.control_panel.set_settings(
            count=defaults.count,
            seed=defaults.seed,
            max_steps=defaults.max_steps,
            seconds_per_step=defaults.seconds_per_step,
            grid_size=defaults.grid_size,
            engine=defaults.engine,
        )
        formal_mode_setter = getattr(self.control_panel, "set_formal_mode", None)
        if formal_mode_setter is not None:
            formal_mode_setter(True)
        self.info.set_floor_options(display_floor_options(self.scenario.compiled))
        self.rebuild_display_plan(render=False)
        self.preview_initial_agents(defaults.count, defaults.seed)
        self.update_selection_info()
        if not self.paper_mode_ok:
            errors = sum(1 for item in self.validation_diagnostics if item.get("severity") == "error")
            self.set_status(
                f"已加载 TXT，但论文模式被 {errors} 项错误阻断；请在 pf-evac 修正标注。"
            )
        else:
            self.set_status(
                f"已加载包含标注的 TXT：{Path(self.scenario_path).name}，初始人员 {len(self.agents)} 人。"
            )

    def rebuild_display_plan(self, *, render: bool = True):
        scenario = self.__dict__.get("scenario")
        canvas_view = self.__dict__.get("canvas_view")
        if scenario is None or canvas_view is None:
            return None
        compiled = getattr(scenario, "compiled", {})
        plan = self.__dict__.get("display_plan_builder", _default_display_plan_builder)(compiled)
        self.plan = plan
        if render:
            setter = getattr(canvas_view, "set_simulation", None)
            if setter is not None:
                setter(plan, self.__dict__.get("result"), compiled)
        self.update_action_states()
        return plan

    def preview_initial_agents(self, count: int, seed: int | None):
        scenario = self.__dict__.get("scenario")
        plan = self.__dict__.get("plan")
        canvas_view = self.__dict__.get("canvas_view")
        if scenario is None or plan is None or canvas_view is None:
            return None
        preview = self.__dict__.get("initial_preview_builder", build_initial_agent_preview)(
            plan=plan,
            compiled=getattr(scenario, "compiled", {}),
            source_occupants=list(self.__dict__.get("source_occupants") or []),
            count=max(0, int(count or 0)),
            seed=seed,
            spawn_block_overrides=dict(self.__dict__.get("spawn_block_overrides") or {}),
        )
        self.source_agents = list(getattr(preview, "source_agents", []) or [])
        self.agents = list(getattr(preview, "agents", []) or [])
        self.initial_preview_signature = self._initial_preview_signature({
            "count": count,
            "seed": seed,
        })
        setter = getattr(canvas_view, "set_simulation", None)
        if setter is not None:
            setter(plan, getattr(preview, "result", None), getattr(scenario, "compiled", {}))
        return preview

    def reset_simulation(self) -> None:
        if self.scenario is None:
            self.set_status("请先加载场景。")
            self.update_action_states()
            return
        if self.__dict__.get("paper_mode_ok") is False:
            first = next(
                (item for item in self.__dict__.get("validation_diagnostics", []) if item.get("severity") == "error"),
                None,
            )
            detail = f" {first.get('code')}：{first.get('message')}" if first else ""
            self.set_status(f"论文模式校验未通过，不能运行 C-NTCA。{detail}")
            self.update_action_states()
            return
        self.running = False
        settings = self.control_panel.settings()
        prebuilt = self._matching_initial_preview(settings)
        state = self.simulation_runner(
            scenario=self.scenario,
            source_occupants=self.source_occupants,
            settings=settings,
            project_root=self.shell_spec.project_root,
            spawn_block_overrides=self.spawn_block_overrides,
            **prebuilt,
        )
        self.plan = state.plan
        self.source_agents = list(getattr(state, "source_agents", []) or [])
        self.agents = state.agents
        self.result = state.result
        self.current_index = 0
        self.canvas_view.set_simulation(self.plan, self.result, self.scenario.compiled)
        self.update_panels()
        frame_count = len(getattr(self.result, "per_step", []) or [])
        self.set_status(f"已完成 {settings.get('engine', 'C')} 仿真，共 {frame_count} 帧。")

    def _matching_initial_preview(self, settings: dict[str, object]) -> dict[str, object]:
        if (
            self.__dict__.get("plan") is None
            or not self.__dict__.get("agents")
            or self.__dict__.get("initial_preview_signature") != self._initial_preview_signature(settings)
        ):
            return {}
        return {
            "prebuilt_plan": self.__dict__.get("plan"),
            "prebuilt_agents": list(self.__dict__.get("agents") or []),
            "prebuilt_source_agents": list(self.__dict__.get("source_agents") or []),
        }

    def _initial_preview_signature(self, settings: dict[str, object]) -> tuple[object, ...]:
        seed = settings.get("seed")
        return (
            id(self.__dict__.get("scenario")),
            id(getattr(self.__dict__.get("scenario"), "compiled", None)),
            max(0, int(settings.get("count", 0) or 0)),
            None if seed is None else int(seed),
            tuple(sorted((str(key), int(value)) for key, value in (self.__dict__.get("spawn_block_overrides") or {}).items())),
        )

    def save_current_scenario(self):
        return self._save_scenario_to(
            self.scenario_path,
            require_existing=True,
            status_prefix="已保存场景",
        )

    def save_scenario_as_dialog(self):
        if self.scenario is None:
            self.set_status("没有可另存为的场景。")
            self.update_action_states()
            return None
        current = Path(self.scenario_path)
        selected = self.scenario_save_as_picker(current.parent, current.name)
        if not selected:
            self.set_status("已取消另存为。")
            return None
        return self.save_current_scenario_as(Path(selected))

    def save_current_scenario_as(self, path: str | os.PathLike[str]):
        return self._save_scenario_to(
            Path(path),
            require_existing=False,
            status_prefix="已另存为场景",
        )

    def _save_scenario_to(
        self,
        path: str | os.PathLike[str],
        *,
        require_existing: bool,
        status_prefix: str,
    ):
        if self.scenario is None:
            self.set_status("没有可保存的场景。")
            self.update_action_states()
            return None
        target = Path(path)
        source_file = self.__dict__.get("scenario_file")
        annotation = self.__dict__.get("scenario_annotation")
        parameters = self.__dict__.get("scenario_parameters")
        if source_file is None or not isinstance(annotation, dict) or not isinstance(parameters, dict):
            self.set_status("TXT 场景上下文不完整，无法保存。")
            return None
        settings = self.control_panel.settings()
        parameters = apply_run_settings(
            parameters,
            count=max(0, int(settings.get("count", 0) or 0)),
            seed=settings.get("seed"),
            workers=settings.get("workers"),
            block_overrides=dict(self.__dict__.get("spawn_block_overrides") or {}),
        )
        result = self.scenario_saver(
            path=target,
            map_bytes=source_file.map_bytes,
            annotation=annotation,
            parameters=parameters,
            require_existing=require_existing,
        )
        self.scenario_path = Path(getattr(result, "path", target))
        self.scenario_annotation = result.annotation
        self.scenario_parameters = result.parameters
        self.scenario_file = replace(
            source_file,
            path=self.scenario_path,
            map_name=self.scenario_path.name,
            annotation=result.annotation,
            parameters=result.parameters,
        )
        self.dirty = False
        self.set_status(f"{status_prefix}: {Path(self.scenario_path).name}")
        self.update_action_states()
        return result

    def open_parameter_editor(self):
        parameters = self.__dict__.get("scenario_parameters")
        if not isinstance(parameters, dict):
            self.set_status("TXT 中的仿真参数尚未加载。")
            return None
        existing = self.__dict__.get("parameters_window")
        if existing is not None:
            try:
                if existing.winfo_exists():
                    existing.lift()
                    existing.focus_set()
                    return existing
            except Exception:
                pass
        window = ProgramAParametersDialog(
            self,
            parameters=parameters,
            apply_callback=self.apply_scenario_parameters,
        )
        self.parameters_window = window
        return window

    def apply_scenario_parameters(self, parameters: dict) -> None:
        self.scenario_parameters = deepcopy(parameters)
        self.dirty = True
        self.save_current_scenario()
        self.load_scenario_file(self.scenario_path)
        self.set_status("TXT 中的仿真参数已保存并完成重新编译。")

    def export_current_result(self, output_root: str | os.PathLike[str]):
        if self.scenario is None or self.plan is None or self.result is None:
            self.set_status("请先运行仿真后再导出结果。")
            self.update_action_states()
            return None
        exported = self.run_exporter(
            scenario=self.scenario,
            scenario_path=self.scenario_path,
            plan=self.plan,
            result=self.result,
            agents=self.agents,
            settings=self.control_panel.settings(),
            output_root=output_root,
            source_agents=self._source_agents_label(),
        )
        self.set_status(f"已导出结果: {_exported_result_path(exported)}")
        return exported

    def export_result_dialog(self):
        if self.scenario is None or self.plan is None or self.result is None:
            self.set_status("请先运行仿真后再导出结果。")
            return None
        initialdir = self._default_results_directory()
        initialdir.mkdir(parents=True, exist_ok=True)
        selected = self.export_directory_picker(initialdir)
        if not selected:
            self.set_status("已取消导出结果。")
            return None
        exported = self.export_current_result(Path(selected))
        if exported is not None:
            self.set_status(f"已导出结果: {_exported_result_path(exported)}")
        return exported

    def _default_results_directory(self) -> Path:
        return Path(self.__dict__.get("default_results_dir") or (Path.cwd() / "results"))

    def set_status(self, message: str) -> None:
        text = str(message)
        self.__dict__["last_status"] = text
        status_var = self.__dict__.get("status_var")
        setter = getattr(status_var, "set", None)
        if setter is not None:
            setter(text)

    def update_action_states(self) -> None:
        scenario = self.__dict__.get("scenario")
        selection = self.__dict__.get("selected_topology")
        result = self.__dict__.get("result")
        is_drawing_edge = bool(self.__dict__.get("pending_edge_from_node_id"))
        frame_count = len(getattr(result, "per_step", []) or []) if result is not None else 0
        formal_mode = scenario is not None
        paper_mode_ok = bool(self.__dict__.get("paper_mode_ok", True))
        scenario_can_run = scenario is not None and (not formal_mode or paper_mode_ok)
        states = dict(
            can_save=scenario is not None,
            can_delete=selection is not None and not is_drawing_edge,
            can_add_node=scenario is not None and bool(self.__dict__.get("selected_cell_key")) and not is_drawing_edge,
            can_add_edge=scenario is not None
            and (
                getattr(selection, "kind", None) == "node"
                or is_drawing_edge
            ),
            can_manage_people=scenario is not None and self.__dict__.get("plan") is not None,
            can_export=scenario is not None
            and self.__dict__.get("plan") is not None
            and result is not None,
            can_reset=scenario_can_run,
            can_step=frame_count > 0,
            can_run=frame_count > 0,
        )
        control_panel = self.__dict__.get("control_panel")
        setter = getattr(control_panel, "set_action_states", None)
        if setter is not None:
            setter(**states)
        self._set_menu_action_states(
            states,
            can_cancel=is_drawing_edge,
            formal_mode=formal_mode,
        )

    def _set_menu_action_states(
        self,
        states: dict[str, bool],
        *,
        can_cancel: bool,
        formal_mode: bool,
    ) -> None:
        mapping = {
            "save": states["can_save"],
            "save_as": states["can_save"],
            "parameters": states["can_save"],
            "export": states["can_export"],
            "delete_selected": states["can_delete"],
            "add_node": states["can_add_node"],
            "add_edge": states["can_add_edge"],
            "cancel_operation": can_cancel,
            "people_manager": states["can_manage_people"],
            "clear_all_people": states["can_manage_people"],
            "restore_default_people": states["can_manage_people"],
            "reset": states["can_reset"],
            "step": states["can_step"],
            "run_pause": states["can_run"],
        }
        for key, enabled in mapping.items():
            menu_item = self.__dict__.get("menu_items", {}).get(key)
            if menu_item is None:
                continue
            menu, label = menu_item
            menu.entryconfig(label, state="normal" if enabled else "disabled")

    def _sync_editor_canvas_feedback(self) -> None:
        canvas_view = self.__dict__.get("canvas_view")
        setter = getattr(canvas_view, "set_editor_selection", None)
        if setter is None:
            return
        selection = self.__dict__.get("selected_topology")
        setter(
            cell_key=self.__dict__.get("selected_cell_key"),
            object_kind=getattr(selection, "kind", None),
            object_id=getattr(selection, "object_id", None),
            pending_node_id=self.__dict__.get("pending_edge_from_node_id"),
            pending_route_cell_keys=list(self.__dict__.get("pending_edge_cell_keys") or []),
            pending_route_valid=bool(self.__dict__.get("pending_edge_valid", True)),
        )

    def mark_dirty(self) -> None:
        self.dirty = True
        self.update_action_states()

    def open_people_manager(self):
        if self.__dict__.get("scenario") is None or self.__dict__.get("plan") is None:
            self.set_status("请先加载场景。")
            return None
        existing = self.__dict__.get("people_manager_window")
        if existing is not None:
            try:
                if existing.winfo_exists():
                    existing.lift()
                    existing.focus_set()
                    return existing
            except Exception:
                pass
        window = PeopleManagerDialog(
            self,
            get_rows=self.people_manager_rows,
            apply_counts=self.apply_people_counts,
            clear_all=self.clear_all_people,
            restore_default=self.restore_default_people,
            apply_total_count=self.apply_total_people_count,
        )
        self.people_manager_window = window
        return window

    def people_manager_rows(self):
        return build_people_rows(
            plan=self.__dict__.get("plan"),
            agents=list(self.__dict__.get("agents") or []),
        )

    def apply_people_counts(self, desired_counts: dict[str, int]) -> None:
        overrides = overrides_from_desired_counts(
            desired_counts={str(key): max(0, int(value)) for key, value in desired_counts.items()},
            default_counts=self._default_people_counts(),
        )
        self._apply_people_overrides(overrides, "已更新人员设置。")

    def apply_total_people_count(self, total_count: int) -> None:
        plan = self.__dict__.get("plan")
        if plan is None:
            self.set_status("请先加载场景。")
            return

        target = max(0, int(total_count))
        seed = self._current_control_seed()
        desired_counts = distribute_total_count_across_blocks(
            plan=plan,
            total_count=target,
            seed=seed,
        )
        if target > 0 and sum(desired_counts.values()) != target:
            self.set_status("没有可用格点，无法随机分散总人数。")
            return

        self._set_control_count(target)
        self._apply_people_overrides(
            desired_counts,
            f"已随机分散总人数 {target} 人。",
        )

    def clear_all_people(self) -> None:
        self._apply_people_overrides(
            {block_id: 0 for block_id in self._all_block_ids()},
            "已清空所有人员。",
        )

    def restore_default_people(self) -> None:
        self._apply_people_overrides({}, "已恢复默认人员设置。")

    def _apply_people_overrides(self, overrides: dict[str, int], status: str) -> None:
        self.spawn_block_overrides = {
            str(block_id): max(0, int(count))
            for block_id, count in (overrides or {}).items()
        }
        self.result = None
        self.current_index = 0
        self.initial_preview_signature = None
        self._sync_spawn_block_overrides()
        settings = self.control_panel.settings()
        self.preview_initial_agents(
            max(0, int(settings.get("count", 0) or 0)),
            settings.get("seed"),
        )
        self.mark_dirty()
        self.update_selection_info()
        self.set_status(status)

    def _default_people_counts(self) -> dict[str, int]:
        counts = {block_id: 0 for block_id in self._all_block_ids()}
        source_agents = list(self.__dict__.get("source_agents") or [])
        if not source_agents:
            source_agents = list(self.__dict__.get("agents") or [])
        for agent in source_agents:
            block_id = getattr(agent, "region_id", None)
            if block_id is None:
                continue
            key = str(block_id)
            counts[key] = counts.get(key, 0) + 1
        return counts

    def _all_block_ids(self) -> list[str]:
        plan = self.__dict__.get("plan")
        blocks = getattr(plan, "blocks", {}) or {}
        return [str(block_id) for block_id in blocks]

    def set_block_override_count(self, block_id: str, count: int) -> None:
        overrides = dict(self.__dict__.get("spawn_block_overrides") or {})
        overrides[str(block_id)] = max(0, int(count))
        self.spawn_block_overrides = overrides
        self.initial_preview_signature = None
        self._sync_spawn_block_overrides()
        self._refresh_people_preview_after_override()
        self.mark_dirty()

    def clear_block_override_count(self, block_id: str) -> None:
        overrides = dict(self.__dict__.get("spawn_block_overrides") or {})
        overrides.pop(str(block_id), None)
        self.spawn_block_overrides = overrides
        self.initial_preview_signature = None
        self._sync_spawn_block_overrides()
        self._refresh_people_preview_after_override()
        self.mark_dirty()

    def _refresh_people_preview_after_override(self) -> None:
        if self.__dict__.get("plan") is None:
            return
        control_panel = self.__dict__.get("control_panel")
        settings_func = getattr(control_panel, "settings", None)
        if settings_func is None:
            return
        settings = settings_func()
        self.result = None
        self.current_index = 0
        self.preview_initial_agents(
            max(0, int(settings.get("count", 0) or 0)),
            settings.get("seed"),
        )

    def confirm_selected_block_override(self, count: int) -> int | None:
        block_id = self.__dict__.get("selected_block_id")
        if not block_id:
            return None
        self.set_block_override_count(str(block_id), count)
        self.update_selection_info()
        return max(0, int(count))

    def revert_selected_block_override(self) -> str | None:
        block_id = self.__dict__.get("selected_block_id")
        if not block_id:
            return None
        self.clear_block_override_count(str(block_id))
        self.update_selection_info()
        return str(block_id)

    def apply_compiled_edit(self, compiled: dict) -> None:
        if self.scenario is None:
            return
        before_compiled = deepcopy(getattr(self.scenario, "compiled", {}) or {})
        if (
            self.__dict__.get("scenario_mode") == "scenario_txt"
            and isinstance(self.__dict__.get("scenario_annotation"), dict)
        ):
            self.scenario_annotation = sync_annotation_from_compiled(
                self.scenario_annotation,
                before_compiled,
                compiled,
            )
        if is_dataclass(self.scenario):
            self.scenario = replace(self.scenario, compiled=compiled)
        else:
            self.scenario.compiled = compiled
        grid_size = float(getattr(self.scenario, "grid_size", 0.5))
        self.scenario_cache = {round(grid_size, 6): self.scenario}
        self.plan = None
        self.result = None
        self.agents = []
        self.source_agents = []
        self.current_index = 0
        self.initial_preview_signature = None
        self.rebuild_display_plan()
        self._refresh_initial_preview_after_compiled_edit()
        self.mark_dirty()
        self.update_selection_info()

    def _refresh_initial_preview_after_compiled_edit(self) -> None:
        if self.__dict__.get("plan") is None:
            return
        control_panel = self.__dict__.get("control_panel")
        settings_func = getattr(control_panel, "settings", None)
        if settings_func is None:
            return
        settings = settings_func()
        self.preview_initial_agents(
            max(0, int(settings.get("count", 0) or 0)),
            settings.get("seed"),
        )

    def select_topology_at_cell(self, cell_key: str) -> SelectedTopologyObject | None:
        if self.scenario is None:
            self.selected_topology = None
            self.selected_cell_key = None
            self.selected_block_id = None
            self.update_selection_info()
            self.set_status("请先加载场景。")
            return None
        self.selected_cell_key = str(cell_key)
        self.selected_topology = select_topology_object_at_cell(self.scenario.compiled, cell_key)
        self.selected_block_id = (
            selected_block_id_from_topology(self.scenario.compiled, self.selected_topology)
            or selected_block_id_from_cell_key(cell_key)
        )
        self.update_selection_info()
        self.set_status(self._selection_status_text())
        return self.selected_topology

    def select_topology_at_canvas_point(self, x: float, y: float) -> SelectedTopologyObject | None:
        if self.scenario is None:
            self.selected_topology = None
            self.selected_cell_key = None
            self.selected_block_id = None
            self.update_selection_info()
            self.set_status("请先加载场景。")
            return None
        first_block_id = None
        first_cell_key = None
        for cell_key in self.canvas_cell_picker(self.canvas_view, x, y):
            if first_cell_key is None:
                first_cell_key = str(cell_key)
            if first_block_id is None:
                first_block_id = selected_block_id_from_cell_key(cell_key)
            selection = select_topology_object_at_cell(self.scenario.compiled, cell_key)
            if selection is not None:
                self.selected_topology = selection
                self.selected_cell_key = str(cell_key)
                self.selected_block_id = (
                    selected_block_id_from_topology(self.scenario.compiled, selection)
                    or first_block_id
                )
                self.update_selection_info()
                self.set_status(self._selection_status_text())
                return selection
        self.selected_topology = None
        self.selected_cell_key = first_cell_key
        self.selected_block_id = first_block_id
        self.update_selection_info()
        self.set_status(self._selection_status_text())
        return None

    def delete_selected_topology_object(self) -> None:
        if self.scenario is None:
            self.set_status("请先加载场景。")
            self.update_action_states()
            return
        if self.selected_topology is None:
            self.set_status("请先选中要删除的拓扑对象。")
            self.update_action_states()
            return
        deleted = self.selected_topology
        edited = self.topology_deleter(self.scenario.compiled, self.selected_topology.object_id)
        self.selected_topology = None
        self.selected_cell_key = None
        self.selected_block_id = None
        self.pending_edge_from_node_id = None
        self.pending_edge_cell_keys = []
        self.pending_edge_valid = True
        self.apply_compiled_edit(edited)
        self.set_status(f"已删除 {deleted.kind}: {deleted.object_id}")

    def add_node_at_selected_cell(self) -> str | None:
        scenario = self.__dict__.get("scenario")
        cell_key = self.__dict__.get("selected_cell_key")
        if scenario is None:
            self.set_status("请先加载场景。")
            self.update_action_states()
            return None
        if not cell_key:
            self.set_status("请先在地图上选择一个格点。")
            self.update_action_states()
            return None

        compiled = getattr(scenario, "compiled", {})
        node_id = self.__dict__.get("node_id_factory", next_manual_node_id)(compiled)
        x, y = cell_center_for_key(compiled, str(cell_key))
        edited = self.__dict__.get("topology_node_adder", add_other_node)(
            compiled=compiled,
            node_id=node_id,
            cell_key=str(cell_key),
            x=x,
            y=y,
            label=node_id,
        )
        self.apply_compiled_edit(edited)
        self.selected_topology = select_topology_object_at_cell(
            getattr(self.scenario, "compiled", {}),
            str(cell_key),
        )
        self.selected_cell_key = str(cell_key)
        self.selected_block_id = selected_block_id_from_cell_key(str(cell_key))
        self.update_selection_info()
        self.set_status(f"已添加节点: {node_id}")
        return node_id

    def add_edge_with_selected_node(self) -> str | None:
        scenario = self.__dict__.get("scenario")
        selection = self.__dict__.get("selected_topology")
        if scenario is None:
            self.set_status("请先加载场景。")
            self.update_action_states()
            return None
        if self.__dict__.get("pending_edge_from_node_id"):
            self.cancel_pending_edge_route("已取消连接节点。")
            return None
        if getattr(selection, "kind", None) != "node":
            self.set_status("请先选中一个拓扑节点。")
            self.update_action_states()
            return None

        selected_node_id = str(selection.object_id)
        start_cell_key = getattr(selection, "cell_key", None)
        if not start_cell_key:
            self.set_status("选中节点缺少格点，不能连接。")
            self.update_action_states()
            return None
        self.pending_edge_from_node_id = selected_node_id
        self.pending_edge_cell_keys = [str(start_cell_key)]
        self.pending_edge_valid = True
        self.update_selection_info()
        self.set_status(
            f"已选择起点节点 {selected_node_id}。按住鼠标拖出 90°折线，松开到目标节点完成；Esc 取消。"
        )
        return selected_node_id

    def cancel_pending_edge_route(self, status: str = "已取消连接节点。") -> None:
        self.pending_edge_from_node_id = None
        self.pending_edge_cell_keys = []
        self.pending_edge_valid = True
        self.update_selection_info()
        self.set_status(status)

    def cancel_current_operation(self) -> None:
        if self.__dict__.get("pending_edge_from_node_id"):
            self.cancel_pending_edge_route("已取消当前操作。")
            return
        self.set_status("没有正在进行的操作。")
        self.update_action_states()

    def complete_pending_edge_to_node(self, target: SelectedTopologyObject) -> str | None:
        scenario = self.__dict__.get("scenario")
        pending_node_id = self.__dict__.get("pending_edge_from_node_id")
        if scenario is None or not pending_node_id:
            return None
        if getattr(target, "kind", None) != "node":
            self.set_status("请把连线松开到目标节点。")
            self.update_selection_info()
            return None
        selected_node_id = str(target.object_id)
        if pending_node_id == selected_node_id:
            self.set_status("请选择不同的目标节点完成连线。")
            self.update_selection_info()
            return None
        self._extend_pending_edge_route_to_cell(str(target.cell_key), announce=True)
        if not self.__dict__.get("pending_edge_valid", True):
            self.set_status("当前连线路径无效，不能创建边。")
            self.update_selection_info()
            return None

        compiled = getattr(scenario, "compiled", {})
        edge_id = self.__dict__.get("edge_id_factory", next_manual_edge_id)(compiled)
        path_cell_keys = list(self.__dict__.get("pending_edge_cell_keys") or [])
        edited = self.__dict__.get("topology_edge_adder", add_same_block_edge)(
            compiled=compiled,
            edge_id=edge_id,
            from_node_id=pending_node_id,
            to_node_id=selected_node_id,
            cell_keys=path_cell_keys,
        )
        self.pending_edge_from_node_id = None
        self.pending_edge_cell_keys = []
        self.pending_edge_valid = True
        self.apply_compiled_edit(edited)
        self.selected_topology = SelectedTopologyObject("edge", edge_id, path_cell_keys[-1])
        self.selected_cell_key = path_cell_keys[-1]
        self.selected_block_id = selected_block_id_from_cell_key(path_cell_keys[-1])
        self.update_selection_info()
        self.set_status(f"已连接节点: {edge_id} ({pending_node_id} -> {selected_node_id})")
        return edge_id

    def update_selection_info(self) -> None:
        info = self.__dict__.get("info")
        if self.scenario is not None and info is not None and hasattr(info, "update_info"):
            info.update_info(self._selection_and_block_info_values())
        self._sync_editor_canvas_feedback()
        self.update_action_states()

    def _selection_status_text(self) -> str:
        selection = self.__dict__.get("selected_topology")
        if selection is not None:
            return f"已选中 {self._selection_kind_label(selection.kind)}: {selection.object_id}"
        cell_key = self.__dict__.get("selected_cell_key")
        block_id = self.__dict__.get("selected_block_id")
        if cell_key and block_id:
            return f"已选中格点 {cell_key}，Block {self._block_display_name(block_id)}。"
        if cell_key:
            return f"已选中格点 {cell_key}。"
        return "未选中拓扑对象。"

    def _selection_kind_label(self, kind: str) -> str:
        return {
            "node": "节点",
            "edge": "边",
            "connector": "连接器",
        }.get(str(kind), str(kind))

    def _selection_and_block_info_values(self) -> dict[str, object]:
        compiled = getattr(self.scenario, "compiled", {}) if self.scenario is not None else {}
        values = build_selection_info_values(
            compiled,
            self.__dict__.get("selected_topology"),
        )
        values.update(
            build_block_count_info_values(
                block_id=self.__dict__.get("selected_block_id"),
                source_agents=list(self.__dict__.get("source_agents") or []),
                agents=list(self.__dict__.get("agents") or []),
                block_overrides=dict(self.__dict__.get("spawn_block_overrides") or {}),
                plan=self.__dict__.get("plan"),
            )
        )
        return values

    def _block_display_name(self, block_id: str | None) -> str:
        plan = self.__dict__.get("plan")
        if plan is not None:
            return format_block_name_from_plan(plan, block_id)
        compiled = getattr(self.__dict__.get("scenario"), "compiled", {})
        return format_block_name_from_compiled(compiled, block_id)

    def _sync_spawn_block_overrides(self) -> None:
        payload = self.__dict__.get("scenario_payload")
        if not isinstance(payload, dict):
            return
        spawn = payload.get("spawn")
        if not isinstance(spawn, dict):
            spawn = {}
            payload["spawn"] = spawn
        spawn["block_overrides"] = normalize_block_overrides(
            self.__dict__.get("spawn_block_overrides") or {}
        )

    def _current_control_seed(self) -> int | None:
        control_panel = self.__dict__.get("control_panel")
        settings_func = getattr(control_panel, "settings", None)
        if settings_func is None:
            return None
        seed = (settings_func() or {}).get("seed")
        if seed is None:
            return None
        try:
            return int(seed)
        except (TypeError, ValueError):
            return None

    def _set_control_count(self, count: int) -> None:
        target = max(0, int(count))
        control_panel = self.__dict__.get("control_panel")
        variables = getattr(control_panel, "variables", None)
        variable = variables.get("count") if isinstance(variables, dict) else None
        setter = getattr(variable, "set", None)
        if setter is not None:
            setter(str(target))

        payload = self.__dict__.get("scenario_payload")
        if not isinstance(payload, dict):
            return
        spawn = payload.get("spawn")
        if not isinstance(spawn, dict):
            spawn = {}
            payload["spawn"] = spawn
        spawn["count"] = target

    def _extend_pending_edge_route_from_canvas_point(
        self,
        x: float,
        y: float,
        *,
        announce: bool = False,
    ) -> str | None:
        for cell_key in self.canvas_cell_picker(self.canvas_view, x, y):
            if self._extend_pending_edge_route_to_cell(str(cell_key), announce=announce):
                return str(cell_key)
        return None

    def _extend_pending_edge_route_to_cell(
        self,
        cell_key: str,
        *,
        announce: bool = False,
    ) -> bool:
        scenario = self.__dict__.get("scenario")
        route = list(self.__dict__.get("pending_edge_cell_keys") or [])
        if scenario is None or not route:
            return False
        region_id = selected_block_id_from_cell_key(route[0])
        if not region_id:
            return False
        try:
            self.pending_edge_cell_keys = extend_orthogonal_route(
                getattr(scenario, "compiled", {}),
                route,
                str(cell_key),
                region_id,
            )
        except ValueError as exc:
            self.pending_edge_valid = False
            self.update_selection_info()
            if announce:
                self.set_status(f"连线路径无效: {exc}")
            return False
        self.pending_edge_valid = True
        self.update_selection_info()
        return True

    def _node_selection_at_canvas_point(self, x: float, y: float) -> SelectedTopologyObject | None:
        scenario = self.__dict__.get("scenario")
        if scenario is None:
            return None
        compiled = getattr(scenario, "compiled", {})
        for cell_key in self.canvas_cell_picker(self.canvas_view, x, y):
            selection = select_topology_object_at_cell(compiled, str(cell_key))
            if getattr(selection, "kind", None) == "node":
                return selection
        return None

    def _bind_editor_events(self) -> None:
        canvas = getattr(self.canvas_view, "canvas", None)
        if canvas is not None and hasattr(canvas, "bind"):
            canvas.bind("<Button-1>", self._on_canvas_click)
            canvas.bind("<B1-Motion>", self._on_canvas_drag)
            canvas.bind("<ButtonRelease-1>", self._on_canvas_release)
        self.bind("<Delete>", self._on_delete_key)
        self.bind("<Escape>", self._on_escape_key)
        self.bind("<BackSpace>", self._on_backspace_key)

    def _on_canvas_click(self, event) -> None:
        if self.__dict__.get("pending_edge_from_node_id"):
            self._extend_pending_edge_route_from_canvas_point(float(event.x), float(event.y), announce=True)
            return
        self.select_topology_at_canvas_point(float(event.x), float(event.y))

    def _on_canvas_drag(self, event) -> None:
        if self.__dict__.get("pending_edge_from_node_id"):
            self._extend_pending_edge_route_from_canvas_point(float(event.x), float(event.y))

    def _on_canvas_release(self, event) -> None:
        if not self.__dict__.get("pending_edge_from_node_id"):
            return
        self._extend_pending_edge_route_from_canvas_point(float(event.x), float(event.y), announce=True)
        target = self._node_selection_at_canvas_point(float(event.x), float(event.y))
        if target is None:
            self.set_status("继续拖到目标节点并松开，或按 Esc 取消连接。")
            return
        self.complete_pending_edge_to_node(target)

    def _on_delete_key(self, _event) -> None:
        if self.__dict__.get("pending_edge_from_node_id"):
            self.cancel_pending_edge_route("已取消连接节点。")
            return
        self.delete_selected_topology_object()

    def _on_escape_key(self, _event) -> None:
        if self.__dict__.get("pending_edge_from_node_id"):
            self.cancel_pending_edge_route("已取消连接节点。")

    def _on_backspace_key(self, _event) -> None:
        if not self.__dict__.get("pending_edge_from_node_id"):
            return
        route = list(self.__dict__.get("pending_edge_cell_keys") or [])
        if len(route) > 1:
            self.pending_edge_cell_keys = route[:-1]
            self.pending_edge_valid = True
            self.update_selection_info()
            self.set_status("已回退一个连线路径格。")
        else:
            self.set_status("连线起点不能删除，按 Esc 可取消连接。")

    def on_close(self) -> None:
        if not self.dirty:
            self.destroy()
            return
        answer = self.close_prompt()
        if answer is None:
            return
        if answer is True:
            self.save_current_scenario()
        self.destroy()

    def step_once(self) -> None:
        if self.result is None:
            self.set_status("请先运行仿真后再播放下一帧。")
            self.update_action_states()
            return
        frame_count = len(getattr(self.result, "per_step", []) or [])
        if frame_count <= 0:
            self.set_status("当前仿真结果没有可播放帧。")
            self.update_action_states()
            return
        self.current_index = min(self.current_index + 1, frame_count - 1)
        self.update_panels()

    def toggle_run(self) -> None:
        result = self.__dict__.get("result")
        frame_count = len(getattr(result, "per_step", []) or []) if result is not None else 0
        if frame_count <= 0:
            self.running = False
            self.set_status("请先运行仿真后再播放。")
            self.update_action_states()
            return
        self.running = not self.running
        self.set_status("开始播放仿真结果。" if self.running else "已暂停播放。")
        if self.running:
            self.after(0, self._run_tick)

    def seek_step(self, index: int) -> None:
        if self.result is None:
            self.set_status("请先运行仿真后再调整时间步。")
            self.update_action_states()
            return
        self.running = False
        frame_count = len(getattr(self.result, "per_step", []) or [])
        if frame_count <= 0:
            self.set_status("当前仿真结果没有可播放帧。")
            self.update_action_states()
            return
        self.current_index = max(0, min(int(index), frame_count - 1))
        self.update_panels()

    def on_layers_changed(self, layers: dict[str, bool]) -> None:
        self.canvas_view.set_layers(layers)

    def on_floor_changed(self, floor_id: str) -> None:
        self.canvas_view.set_floor(floor_id)

    def update_panels(self) -> None:
        if self.scenario is None or self.plan is None or self.result is None:
            return
        values, index, frame_count = build_info_values(
            scenario=self.scenario,
            plan=self.plan,
            result=self.result,
            current_index=self.current_index,
            settings=self.control_panel.settings(),
            cpu_count=os.cpu_count() or 1,
        )
        values.update(self._selection_and_block_info_values())
        self.current_index = index
        self.info.update_info(values)
        self.canvas_view.set_current_index(index)
        self.control_panel.set_timeline(index, frame_count)
        self.update_action_states()

    def _run_tick(self) -> None:
        if not self.running or self.result is None:
            return
        frame_count = len(getattr(self.result, "per_step", []) or [])
        if frame_count <= 0 or self.current_index >= frame_count - 1:
            self.running = False
            return
        self.current_index += 1
        self.update_panels()
        fps = int(self.control_panel.settings()["fps"])
        self.after(max(10, int(1000 / fps)), self._run_tick)

    def _source_agents_label(self) -> str:
        if not self.source_occupants:
            return "random"
        return str(self.__dict__.get("source_occupants_origin") or "embedded_source_occupants")

    def _confirm_dirty_before_replacing_scenario(self) -> bool:
        if not self.dirty:
            return True
        answer = self.close_prompt()
        if answer is None:
            return False
        if answer is True:
            self.save_current_scenario()
        return True

    def _default_scenario_file_picker(self, initialdir: Path):
        return filedialog.askopenfilename(
            parent=self,
            title="打开包含标注的 NTCA TXT",
            initialdir=str(initialdir),
            filetypes=(
                ("NTCA 场景 TXT", "*.txt"),
            ),
        )

    def _default_scenario_save_as_picker(self, initialdir: Path, initialfile: str):
        return filedialog.asksaveasfilename(
            parent=self,
            title="另存为场景",
            initialdir=str(initialdir),
            initialfile=initialfile,
            defaultextension=".txt",
            filetypes=(
                ("NTCA 场景 TXT", "*.txt"),
            ),
        )

    def _default_export_directory_picker(self, initialdir: Path):
        return filedialog.askdirectory(
            parent=self,
            title="选择 NTCA 结果导出目录",
            initialdir=str(initialdir),
        )

    def _default_close_prompt(self) -> bool | None:
        return messagebox.askyesnocancel(
            "保存更改",
            "当前场景有未保存更改，是否先保存？",
            parent=self,
        )


def create_program_a_app(
    shell_spec: ProgramAShellSpec,
    *,
    app_class=ProgramAApp,
    widget_factory: ProgramAWidgetFactory | object | None = None,
):
    return app_class(shell_spec, widget_factory=widget_factory)


def next_manual_edge_id(compiled: dict) -> str:
    existing = {
        str(item.get("id"))
        for item in compiled.get("edges", []) or []
        if isinstance(item, dict) and item.get("id") is not None
    }
    index = 1
    while True:
        edge_id = f"edge-manual-{index:03d}"
        if edge_id not in existing:
            return edge_id
        index += 1


def next_manual_node_id(compiled: dict) -> str:
    existing = {
        str(item.get("id"))
        for item in compiled.get("nodes", []) or []
        if isinstance(item, dict) and item.get("id") is not None
    }
    index = 1
    while True:
        node_id = f"node-manual-{index:03d}"
        if node_id not in existing:
            return node_id
        index += 1


def cell_center_for_key(compiled: dict, cell_key: str) -> tuple[float, float]:
    target = str(cell_key)
    for runtime in compiled.get("region_runtimes", []) or []:
        for cell in runtime.get("cells", []) or []:
            if isinstance(cell, dict) and str(cell.get("key")) == target:
                return float(cell.get("cx", 0.0)), float(cell.get("cy", 0.0))
    c, r, _region = target.split(",", 2)
    grid_size = float(compiled.get("grid_size", 0.5) or 0.5)
    return (int(c) + 0.5) * grid_size, (int(r) + 0.5) * grid_size


def _exported_result_path(exported) -> Path | object:
    return getattr(exported, "run_dir", exported)


def _default_display_plan_builder(compiled: dict):
    from ntca_core.shortest_path import build_plan

    return build_plan(compiled)


def _default_widget_factory() -> ProgramAWidgetFactory:
    from .canvas import ProgramACanvasView
    from .info_panel import ProgramAInfoPanel

    return ProgramAWidgetFactory(
        control_panel=ProgramAControlPanel,
        canvas_view=ProgramACanvasView,
        info_panel=ProgramAInfoPanel,
    )
