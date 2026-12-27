from __future__ import annotations

from dataclasses import dataclass
from copy import deepcopy
import inspect
from pathlib import Path
from types import SimpleNamespace

from ntca_evac_desktop.simulation_ui.scenario import ProgramAScenarioState
from ntca_evac_desktop.algorithm.simulation import ProgramASimulationState
from ntca_evac_desktop.simulation_ui.launcher import ProgramAShellSpec
from ntca_evac_desktop.algorithm.scenario import DEFAULT_PARAMETERS, ScenarioFile


def _shell_spec() -> ProgramAShellSpec:
    return ProgramAShellSpec(
        title="test",
        project_root=Path("/tmp/ntca"),
        default_scenario=Path("/tmp/ntca/references/compiled/case.json"),
        visible_engines=("C-NTCA", "C-传统CA"),
        default_engine="C-NTCA",
    )


def test_program_a_app_module_has_no_result_compare_dependency() -> None:
    from ntca_evac_desktop.simulation_ui import app as program_a_app

    source = inspect.getsource(program_a_app)

    assert "ResultComparePanel" not in source
    assert "result_compare" not in source
    assert "ttk.Notebook" not in source
    assert "simulate_parallel" not in source
    assert "ProgramAControlPanel" in source


def test_program_a_app_builds_standard_menu_bar() -> None:
    from ntca_evac_desktop.simulation_ui import app as program_a_app

    source = inspect.getsource(program_a_app.ProgramAApp._build_menu_bar)

    assert '"文件"' in source
    assert '"编辑"' in source
    assert '"人员"' in source
    assert '"仿真"' in source
    assert '"另存为"' in source
    assert '"取消当前操作"' in source


def test_program_a_app_factory_passes_shell_spec_to_app_class() -> None:
    from ntca_evac_desktop.simulation_ui.app import create_program_a_app

    received = []

    class FakeApp:
        def __init__(self, shell_spec, widget_factory=None):
            received.append((shell_spec, widget_factory))

    app = create_program_a_app(_shell_spec(), app_class=FakeApp, widget_factory="widgets")

    assert isinstance(app, FakeApp)
    assert received == [(_shell_spec(), "widgets")]


def test_program_a_app_load_scenario_file_updates_state_without_running_simulation() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeControl:
        def __init__(self):
            self.settings_calls = []

        def set_settings(self, **kwargs):
            self.settings_calls.append(kwargs)

    class FakeInfo:
        def __init__(self):
            self.floor_options = None

        def set_floor_options(self, options):
            self.floor_options = options

    class FakeCanvas:
        def __init__(self):
            self.simulation = None

        def set_simulation(self, plan, result, compiled):
            self.simulation = (plan, result, compiled)

    class FakeScenario:
        name = "case"
        seed = 7
        max_steps = 5000
        seconds_per_step = 1.0
        grid_size = 0.5
        compiled = {"display_layers": [{"id": "layer:0", "name": "Floor 0"}]}

    app = ProgramAApp.__new__(ProgramAApp)
    app.shell_spec = _shell_spec()
    app.control_panel = FakeControl()
    app.info = FakeInfo()
    app.canvas_view = FakeCanvas()
    app.scenario_cache = {}
    app.reset_called = False
    app.display_plan_builder = lambda compiled: ("display-plan", compiled)
    preview_result = object()
    preview_calls = []
    app.initial_preview_builder = lambda **kwargs: (
        preview_calls.append(kwargs)
        or type(
            "Preview",
            (),
            {
                "agents": ["preview-agent"],
                "source_agents": ["preview-source-agent"],
                "result": preview_result,
            },
        )()
    )
    app.plan = "old-plan"
    app.result = "old-result"
    app.agents = ["old-agent"]
    app.source_agents = ["old-source-agent"]

    def fake_loader(path):
        return ProgramAScenarioState(
            path=Path(path),
            scenario=FakeScenario(),
            source_occupants=[{"id": 1}],
            initial_count=1,
            payload={"name": "case", "compiled": FakeScenario.compiled},
        )

    app.scenario_loader = fake_loader
    app.reset_simulation = lambda: setattr(app, "reset_called", True)
    app.dirty = True

    ProgramAApp.load_scenario_file(app, Path("case.txt"))

    assert app.scenario_path == Path("case.txt")
    assert app.scenario.name == "case"
    assert app.scenario_payload == {"name": "case", "compiled": FakeScenario.compiled}
    assert app.source_occupants == [{"id": 1}]
    assert app.spawn_block_overrides == {}
    assert app.dirty is False
    assert app.scenario_cache == {0.5: app.scenario}
    assert app.control_panel.settings_calls == [
        {
            "count": 1,
            "seed": 7,
            "max_steps": 5000,
            "seconds_per_step": 1.0,
            "grid_size": 0.5,
            "engine": "C-NTCA",
        }
    ]
    assert app.info.floor_options == [("all", "全部"), ("layer:0", "Floor 0")]
    assert app.reset_called is False
    assert app.plan == ("display-plan", FakeScenario.compiled)
    assert app.result is None
    assert app.agents == ["preview-agent"]
    assert app.source_agents == ["preview-source-agent"]
    assert preview_calls == [
        {
            "plan": ("display-plan", FakeScenario.compiled),
            "compiled": FakeScenario.compiled,
            "source_occupants": [{"id": 1}],
            "count": 1,
            "seed": 7,
            "spawn_block_overrides": {},
        }
    ]
    assert app.canvas_view.simulation == (("display-plan", FakeScenario.compiled), preview_result, FakeScenario.compiled)
    assert "已加载包含标注的 TXT" in app.last_status
    assert "初始人员 1 人" in app.last_status


def test_program_a_app_load_dialog_loads_selected_compiled_file() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario_path = Path("/cases/old.compiled.json")
    app.dirty = False
    app.scenario_file_picker = lambda initialdir: (
        Path(initialdir),
        "/cases/new.compiled.json",
    )[1]
    loaded = []
    app.load_scenario_file = lambda path: loaded.append(Path(path))

    result = ProgramAApp.load_scenario_dialog(app)

    assert result == Path("/cases/new.compiled.json")
    assert loaded == [Path("/cases/new.compiled.json")]


def test_program_a_app_load_dialog_cancels_when_dirty_prompt_is_cancelled() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario_path = Path("/cases/old.compiled.json")
    app.dirty = True
    app.close_prompt = lambda: None
    app.save_current_scenario = lambda: (_ for _ in ()).throw(AssertionError("should not save"))
    app.scenario_file_picker = lambda _initialdir: (_ for _ in ()).throw(AssertionError("should not pick"))

    assert ProgramAApp.load_scenario_dialog(app) is None


def test_program_a_app_load_dialog_saves_dirty_file_before_loading() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario_path = Path("/cases/old.compiled.json")
    app.dirty = True
    events = []
    app.close_prompt = lambda: True
    app.save_current_scenario = lambda: events.append("save")
    app.scenario_file_picker = lambda _initialdir: "/cases/new.compiled.json"
    app.load_scenario_file = lambda path: events.append(Path(path))

    result = ProgramAApp.load_scenario_dialog(app)

    assert result == Path("/cases/new.compiled.json")
    assert events == ["save", Path("/cases/new.compiled.json")]


def test_program_a_app_set_block_override_updates_wrapper_and_marks_dirty() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario_payload = {"compiled": {}, "spawn": {"count": 10}}
    app.spawn_block_overrides = {}
    app.dirty = False

    ProgramAApp.set_block_override_count(app, "room:a", 3)

    assert app.spawn_block_overrides == {"room:a": 3}
    assert app.scenario_payload["spawn"]["block_overrides"] == {"room:a": 3}
    assert app.dirty is True


def test_program_a_app_clear_block_override_updates_wrapper_and_marks_dirty() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario_payload = {"compiled": {}, "spawn": {"block_overrides": {"room:a": 3}}}
    app.spawn_block_overrides = {"room:a": 3}
    app.dirty = False

    ProgramAApp.clear_block_override_count(app, "room:a")

    assert app.spawn_block_overrides == {}
    assert app.scenario_payload["spawn"]["block_overrides"] == {}
    assert app.dirty is True


def test_program_a_app_selected_block_override_refreshes_preview_when_available() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeControl:
        def settings(self):
            return {"count": 10, "seed": 7}

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario_payload = {"compiled": {}, "spawn": {}}
    app.spawn_block_overrides = {}
    app.control_panel = FakeControl()
    app.plan = object()
    app.result = "old-result"
    app.current_index = 3
    app.dirty = False
    calls = []
    app.preview_initial_agents = lambda count, seed: calls.append((count, seed, dict(app.spawn_block_overrides)))

    ProgramAApp.set_block_override_count(app, "room:a", 5)

    assert app.result is None
    assert app.current_index == 0
    assert calls == [(10, 7, {"room:a": 5})]


def test_program_a_app_save_current_scenario_overwrites_with_backup() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeScenario:
        compiled = {"ok": True, "nodes": [{"id": "n1"}]}

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario_path = Path("case.txt")
    app.scenario = FakeScenario()
    annotation = {"schema": "ntca.annotation"}
    parameters = deepcopy(DEFAULT_PARAMETERS)
    app.scenario_file = ScenarioFile(Path("case.txt"), "case.txt", b"map", annotation, parameters, {})
    app.scenario_annotation = annotation
    app.scenario_parameters = parameters
    app.control_panel = SimpleNamespace(settings=lambda: {
        "count": 1, "seed": 7, "workers": None,
    })
    app.dirty = True
    calls = []

    def fake_saver(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            path=Path("case.txt"),
            annotation=annotation,
            parameters=parameters,
        )

    app.scenario_saver = fake_saver

    result = ProgramAApp.save_current_scenario(app)

    assert result.path == Path("case.txt")
    assert app.scenario_annotation == annotation
    assert app.dirty is False
    assert "已保存" in app.last_status
    assert calls == [
        {
            "path": Path("case.txt"),
            "map_bytes": b"map",
            "annotation": annotation,
            "parameters": calls[0]["parameters"],
            "require_existing": True,
        }
    ]


def test_program_a_app_save_as_writes_new_file_and_switches_current_path() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeScenario:
        compiled = {"ok": True, "nodes": [{"id": "n1"}]}

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario_path = Path("/cases/old.txt")
    app.scenario = FakeScenario()
    annotation = {"schema": "ntca.annotation"}
    parameters = deepcopy(DEFAULT_PARAMETERS)
    app.scenario_file = ScenarioFile(Path("/cases/old.txt"), "old.txt", b"map", annotation, parameters, {})
    app.scenario_annotation = annotation
    app.scenario_parameters = parameters
    app.control_panel = SimpleNamespace(settings=lambda: {
        "count": 1, "seed": 7, "workers": None,
    })
    app.dirty = True
    calls = []

    def fake_saver(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            path=Path("/cases/new.txt"),
            annotation=annotation,
            parameters=parameters,
        )

    app.scenario_saver = fake_saver

    result = ProgramAApp.save_current_scenario_as(app, Path("/cases/new.txt"))

    assert result.path == Path("/cases/new.txt")
    assert app.scenario_path == Path("/cases/new.txt")
    assert app.dirty is False
    assert "已另存为" in app.last_status
    assert calls == [
        {
            "path": Path("/cases/new.txt"),
            "map_bytes": b"map",
            "annotation": annotation,
            "parameters": calls[0]["parameters"],
            "require_existing": False,
        }
    ]


def test_program_a_app_save_as_dialog_uses_current_directory_and_filename() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario_path = Path("/cases/old.compiled.json")
    app.scenario = object()
    picker_calls = []
    app.scenario_save_as_picker = lambda initialdir, initialfile: (
        picker_calls.append((Path(initialdir), initialfile)) or "/cases/new.compiled.json"
    )
    saved = []
    app.save_current_scenario_as = lambda path: saved.append(Path(path)) or "saved"

    result = ProgramAApp.save_scenario_as_dialog(app)

    assert result == "saved"
    assert picker_calls == [(Path("/cases"), "old.compiled.json")]
    assert saved == [Path("/cases/new.compiled.json")]


def test_program_a_app_mark_dirty_sets_unsaved_flag() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    app = ProgramAApp.__new__(ProgramAApp)
    app.dirty = False

    ProgramAApp.mark_dirty(app)

    assert app.dirty is True


def test_program_a_app_set_status_updates_visible_status_var() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeStatusVar:
        def __init__(self):
            self.value = None

        def set(self, value):
            self.value = value

    app = ProgramAApp.__new__(ProgramAApp)
    app.status_var = FakeStatusVar()

    ProgramAApp.set_status(app, "已选择格点")

    assert app.last_status == "已选择格点"
    assert app.status_var.value == "已选择格点"


def test_program_a_app_update_action_states_reflects_current_context() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp
    from ntca_evac_desktop.simulation_ui.selection import SelectedTopologyObject

    class FakeControl:
        def __init__(self):
            self.states = None

        def set_action_states(self, **kwargs):
            self.states = kwargs

    class FakeMenu:
        def __init__(self):
            self.states = {}

        def entryconfig(self, label, **kwargs):
            self.states[label] = kwargs["state"]

    class FakeResult:
        per_step = [{}, {}]

    fake_menu = FakeMenu()
    app = ProgramAApp.__new__(ProgramAApp)
    app.control_panel = FakeControl()
    app.menu_items = {
        "save": (fake_menu, "保存"),
        "save_as": (fake_menu, "另存为"),
        "export": (fake_menu, "导出结果"),
        "delete_selected": (fake_menu, "删除选中"),
        "add_node": (fake_menu, "添加节点"),
        "add_edge": (fake_menu, "连接节点"),
        "cancel_operation": (fake_menu, "取消当前操作"),
        "people_manager": (fake_menu, "调整人数"),
        "clear_all_people": (fake_menu, "清空所有人员"),
        "restore_default_people": (fake_menu, "恢复默认人员"),
        "reset": (fake_menu, "运行仿真"),
        "step": (fake_menu, "下一帧"),
        "run_pause": (fake_menu, "播放/暂停"),
    }
    app.scenario = object()
    app.selected_cell_key = "1,1,10"
    app.selected_topology = SelectedTopologyObject(kind="node", object_id="node-a", cell_key="1,1,10")
    app.plan = object()
    app.result = FakeResult()

    ProgramAApp.update_action_states(app)

    assert app.control_panel.states == {
        "can_save": True,
        "can_delete": True,
        "can_add_node": True,
        "can_add_edge": True,
        "can_manage_people": True,
        "can_export": True,
        "can_reset": True,
        "can_step": True,
        "can_run": True,
    }
    assert fake_menu.states == {
        "保存": "normal",
        "另存为": "normal",
        "导出结果": "normal",
        "删除选中": "normal",
        "添加节点": "normal",
        "连接节点": "normal",
        "取消当前操作": "disabled",
        "调整人数": "normal",
        "清空所有人员": "normal",
        "恢复默认人员": "normal",
        "运行仿真": "normal",
        "下一帧": "normal",
        "播放/暂停": "normal",
    }


def test_program_a_app_invalid_scenario_disables_run_but_keeps_txt_save_as() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeControl:
        def __init__(self):
            self.states = None

        def set_action_states(self, **kwargs):
            self.states = kwargs

    class FakeMenu:
        def __init__(self):
            self.states = {}

        def entryconfig(self, label, **kwargs):
            self.states[label] = kwargs["state"]

    menu = FakeMenu()
    app = ProgramAApp.__new__(ProgramAApp)
    app.control_panel = FakeControl()
    app.menu_items = {
        "save": (menu, "保存"),
        "save_as": (menu, "另存为"),
        "parameters": (menu, "编辑参数"),
        "reset": (menu, "运行仿真"),
    }
    app.scenario = object()
    app.scenario_mode = "scenario_txt"
    app.paper_mode_ok = False
    app.plan = object()
    app.result = None

    ProgramAApp.update_action_states(app)

    assert app.control_panel.states["can_reset"] is False
    assert menu.states["保存"] == "normal"
    assert menu.states["另存为"] == "normal"
    assert menu.states["编辑参数"] == "normal"
    assert menu.states["运行仿真"] == "disabled"


def test_program_a_app_apply_compiled_edit_replaces_scenario_and_marks_dirty() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    @dataclass(frozen=True)
    class FrozenScenario:
        name: str
        grid_size: float
        compiled: dict

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = FrozenScenario(name="case", grid_size=0.5, compiled={"old": True})
    app.scenario_cache = {0.5: app.scenario}
    app.plan = "stale-plan"
    app.result = "stale-result"
    app.agents = ["stale-agent"]
    app.dirty = False

    ProgramAApp.apply_compiled_edit(app, {"new": True})

    assert app.scenario.compiled == {"new": True}
    assert app.scenario_cache == {0.5: app.scenario}
    assert app.plan is None
    assert app.result is None
    assert app.agents == []
    assert app.dirty is True


def test_program_a_app_compiled_edit_updates_embedded_annotation() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeScenario:
        grid_size = 0.5
        compiled = {"regions": [], "region_runtimes": [], "nodes": [], "edges": []}

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = FakeScenario()
    app.scenario_mode = "scenario_txt"
    app.scenario_annotation = {
        "spatial": {
            "topology": {"nodes": [], "edges": []},
            "disabled_auto_object_ids": [],
        }
    }
    app.scenario_cache = {}
    app.rebuild_display_plan = lambda: None
    app._refresh_initial_preview_after_compiled_edit = lambda: None
    app.mark_dirty = lambda: setattr(app, "dirty", True)
    app.update_selection_info = lambda: None
    after = {
        "regions": [{"id": "room:10", "room_id": 10}],
        "region_runtimes": [],
        "nodes": [{
            "id": "manual-node",
            "label": "Manual",
            "x": 1.0,
            "y": 2.0,
            "cell_key": "2,4,10",
            "region_ids": ["room:10"],
        }],
        "edges": [],
    }

    ProgramAApp.apply_compiled_edit(app, after)

    saved_node = app.scenario_annotation["spatial"]["topology"]["nodes"][0]
    assert saved_node["id"] == "manual-node"
    assert saved_node["binding"]["authoring_point"] == {"x": 1.0, "y": 2.0}
    assert app.scenario.compiled == after
    assert app.dirty is True


def test_program_a_app_selection_values_exclude_formal_input_identity() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeScenario:
        compiled = {"nodes": []}

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = FakeScenario()
    app.formal_identity = {"input_mode": "正式三文件", "scenario_ir": "abc123"}
    app.source_agents = []
    app.agents = []
    app.spawn_block_overrides = {}

    values = ProgramAApp._selection_and_block_info_values(app)

    assert "input_mode" not in values
    assert "scenario_ir" not in values


def test_program_a_app_apply_compiled_edit_rebuilds_display_plan_and_refreshes_canvas() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp
    from ntca_evac_desktop.simulation_ui.selection import SelectedTopologyObject

    class FakeScenario:
        grid_size = 0.5
        compiled = {"old": True}

    class FakeCanvas:
        def __init__(self):
            self.simulations = []
            self.feedback = []

        def set_simulation(self, plan, result, compiled):
            self.simulations.append((plan, result, compiled))

        def set_editor_selection(self, **kwargs):
            self.feedback.append(kwargs)

    class FakeControl:
        def settings(self):
            return {"count": 12, "seed": 7}

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = FakeScenario()
    app.scenario_cache = {0.5: app.scenario}
    app.canvas_view = FakeCanvas()
    app.control_panel = FakeControl()
    app.display_plan_builder = lambda compiled: ("rebuilt-plan", compiled)
    preview_calls = []
    app.initial_preview_builder = lambda **kwargs: (
        preview_calls.append(kwargs)
        or type(
            "Preview",
            (),
            {
                "agents": ["preview-agent"],
                "source_agents": ["preview-source-agent"],
                "result": "preview-result",
            },
        )()
    )
    app.source_occupants = [{"id": 1}]
    app.spawn_block_overrides = {"room:a": 3}
    app.plan = "stale-plan"
    app.result = "stale-result"
    app.agents = ["stale-agent"]
    app.source_agents = ["stale-source-agent"]
    app.current_index = 12
    app.dirty = False
    app.selected_cell_key = "1,1,10"
    app.selected_topology = SelectedTopologyObject(kind="node", object_id="node-a", cell_key="1,1,10")
    app.pending_edge_from_node_id = "node-a"

    ProgramAApp.apply_compiled_edit(app, {"new": True})

    assert app.scenario.compiled == {"new": True}
    assert app.plan == ("rebuilt-plan", {"new": True})
    assert app.result is None
    assert app.agents == ["preview-agent"]
    assert app.source_agents == ["preview-source-agent"]
    assert app.current_index == 0
    assert app.canvas_view.simulations == [
        (("rebuilt-plan", {"new": True}), None, {"new": True}),
        (("rebuilt-plan", {"new": True}), "preview-result", {"new": True}),
    ]
    assert preview_calls[-1]["count"] == 12
    assert preview_calls[-1]["seed"] == 7
    assert preview_calls[-1]["spawn_block_overrides"] == {"room:a": 3}
    assert app.canvas_view.feedback[-1]["pending_node_id"] == "node-a"
    assert app.dirty is True


def test_program_a_app_select_topology_at_cell_updates_selection() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp
    from ntca_evac_desktop.simulation_ui.selection import SelectedTopologyObject

    class FakeScenario:
        compiled = {"nodes": [{"id": "node-a", "cell_key": "1,1,10"}]}

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = FakeScenario()
    app.selected_topology = None

    selection = ProgramAApp.select_topology_at_cell(app, "1,1,10")

    assert selection == SelectedTopologyObject(kind="node", object_id="node-a", cell_key="1,1,10")
    assert app.selected_topology == selection
    assert app.selected_cell_key == "1,1,10"


def test_program_a_app_select_topology_updates_selection_info() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeInfo:
        def __init__(self):
            self.values = []

        def update_info(self, values):
            self.values.append(values)

    class FakeScenario:
        compiled = {
            "nodes": [
                {
                    "id": "node-a",
                    "label": "节点 A",
                    "cell_key": "1,1,10",
                    "region_ids": ["room:10"],
                }
            ]
        }

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = FakeScenario()
    app.info = FakeInfo()
    app.selected_topology = None

    ProgramAApp.select_topology_at_cell(app, "1,1,10")

    assert app.info.values[-1]["selected_id"] == "node-a"
    assert app.info.values[-1]["selected_label"] == "节点 A"
    assert app.info.values[-1]["block_count_block"] == "room:10"
    assert app.info.values[-1]["block_original_count"] == "-"


def test_program_a_app_select_topology_syncs_canvas_feedback() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeCanvas:
        def __init__(self):
            self.feedback = []

        def set_editor_selection(self, **kwargs):
            self.feedback.append(kwargs)

    class FakeScenario:
        compiled = {"nodes": [{"id": "node-a", "cell_key": "1,1,10"}]}

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = FakeScenario()
    app.canvas_view = FakeCanvas()
    app.selected_topology = None
    app.pending_edge_from_node_id = None

    ProgramAApp.select_topology_at_cell(app, "1,1,10")

    assert app.canvas_view.feedback[-1] == {
        "cell_key": "1,1,10",
        "object_kind": "node",
        "object_id": "node-a",
        "pending_node_id": None,
        "pending_route_cell_keys": [],
        "pending_route_valid": True,
    }


def test_program_a_app_select_topology_at_canvas_point_uses_canvas_cell_picker() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp
    from ntca_evac_desktop.simulation_ui.selection import SelectedTopologyObject

    class FakeScenario:
        compiled = {"nodes": [{"id": "node-a", "cell_key": "1,1,10"}]}

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = FakeScenario()
    app.canvas_view = "canvas-view"
    app.selected_topology = None
    app.canvas_cell_picker = lambda canvas_view, x, y: ["0,0,10", "1,1,10"]

    selection = ProgramAApp.select_topology_at_canvas_point(app, 12.0, 34.0)

    assert selection == SelectedTopologyObject(kind="node", object_id="node-a", cell_key="1,1,10")
    assert app.selected_topology == selection
    assert app.selected_block_id == "room:10"
    assert app.selected_cell_key == "1,1,10"


def test_program_a_app_select_canvas_empty_topology_keeps_clicked_block() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeInfo:
        def __init__(self):
            self.values = []

        def update_info(self, values):
            self.values.append(values)

    class FakeScenario:
        compiled = {"nodes": []}

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = FakeScenario()
    app.canvas_view = "canvas-view"
    app.info = FakeInfo()
    app.selected_topology = None
    app.source_agents = []
    app.agents = []
    app.spawn_block_overrides = {"room:10": 4}
    app.canvas_cell_picker = lambda canvas_view, x, y: ["1,1,10"]

    selection = ProgramAApp.select_topology_at_canvas_point(app, 12.0, 34.0)

    assert selection is None
    assert app.selected_topology is None
    assert app.selected_block_id == "room:10"
    assert app.selected_cell_key == "1,1,10"
    assert app.info.values[-1]["block_count_block"] == "room:10"
    assert app.info.values[-1]["block_override_count"] == 4


def test_program_a_app_confirm_and_revert_selected_block_override_updates_panel() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeInfo:
        def __init__(self):
            self.values = []

        def update_info(self, values):
            self.values.append(values)

    class FakeScenario:
        compiled = {"nodes": []}

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = FakeScenario()
    app.info = FakeInfo()
    app.selected_topology = None
    app.selected_block_id = "room:10"
    app.scenario_payload = {"compiled": {}, "spawn": {}}
    app.spawn_block_overrides = {}
    app.source_agents = []
    app.agents = []
    app.dirty = False

    assert ProgramAApp.confirm_selected_block_override(app, 5) == 5
    assert app.spawn_block_overrides == {"room:10": 5}
    assert app.info.values[-1]["block_override_count"] == 5

    assert ProgramAApp.revert_selected_block_override(app) == "room:10"
    assert app.spawn_block_overrides == {}
    assert app.info.values[-1]["block_override_count"] == "-"


def test_program_a_app_people_manager_rows_use_block_labels_and_current_agents() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp
    from ntca_evac_desktop.simulation_ui.people import PeopleRow

    @dataclass(frozen=True)
    class FakeBlock:
        label: str

    @dataclass(frozen=True)
    class FakeAgent:
        region_id: str

    class FakePlan:
        blocks = {
            "room:105": FakeBlock("Stair40"),
            "room:135": FakeBlock("Room128"),
        }

    app = ProgramAApp.__new__(ProgramAApp)
    app.plan = FakePlan()
    app.agents = [FakeAgent("room:135"), FakeAgent("room:135"), FakeAgent("room:105")]

    assert ProgramAApp.people_manager_rows(app) == [
        PeopleRow("room:135", "Room128 (room:135)", 2),
        PeopleRow("room:105", "Stair40 (room:105)", 1),
    ]


def test_program_a_app_apply_people_counts_updates_overrides_and_preview() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    @dataclass(frozen=True)
    class FakeBlock:
        label: str

    @dataclass(frozen=True)
    class FakeAgent:
        region_id: str

    class FakePlan:
        blocks = {
            "room:a": FakeBlock("A"),
            "room:b": FakeBlock("B"),
            "room:c": FakeBlock("C"),
        }

    class FakeControl:
        def settings(self):
            return {"count": 3, "seed": 7}

    app = ProgramAApp.__new__(ProgramAApp)
    app.plan = FakePlan()
    app.source_agents = [FakeAgent("room:a"), FakeAgent("room:a"), FakeAgent("room:b")]
    app.agents = list(app.source_agents)
    app.spawn_block_overrides = {}
    app.scenario_payload = {"compiled": {}, "spawn": {}}
    app.control_panel = FakeControl()
    app.result = "old-result"
    app.current_index = 99
    app.dirty = False
    calls = []
    app.preview_initial_agents = lambda count, seed: calls.append((count, seed, dict(app.spawn_block_overrides)))
    app.update_selection_info = lambda: calls.append("selection-updated")
    app.set_status = lambda text: calls.append(("status", text))

    ProgramAApp.apply_people_counts(app, {"room:a": 0, "room:b": 1, "room:c": 4})

    assert app.spawn_block_overrides == {"room:a": 0, "room:c": 4}
    assert app.scenario_payload["spawn"]["block_overrides"] == {"room:a": 0, "room:c": 4}
    assert app.result is None
    assert app.current_index == 0
    assert app.dirty is True
    assert calls == [
        (3, 7, {"room:a": 0, "room:c": 4}),
        "selection-updated",
        ("status", "已更新人员设置。"),
    ]


def test_program_a_app_apply_total_people_count_randomizes_all_blocks_and_syncs_count() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    @dataclass(frozen=True)
    class FakeBlock:
        label: str

    class FakeVariable:
        def __init__(self, value: str):
            self.value = value

        def get(self):
            return self.value

        def set(self, value):
            self.value = str(value)

    class FakeControl:
        def __init__(self):
            self.variables = {"count": FakeVariable("2")}

        def settings(self):
            return {"count": int(self.variables["count"].get()), "seed": 7}

    class FakePlan:
        blocks = {
            "room:a": FakeBlock("A"),
            "room:b": FakeBlock("B"),
            "room:c": FakeBlock("C"),
        }
        cells = {
            "a1": SimpleNamespace(block_id="room:a"),
            "a2": SimpleNamespace(block_id="room:a"),
            "b1": SimpleNamespace(block_id="room:b"),
            "c1": SimpleNamespace(block_id="room:c"),
        }
        static_fields = {
            "room:a": {"a1": 0.0, "a2": 1.0},
            "room:b": {"b1": 0.0},
            "room:c": {"c1": 0.0},
        }

    app = ProgramAApp.__new__(ProgramAApp)
    app.plan = FakePlan()
    app.spawn_block_overrides = {}
    app.scenario_payload = {"compiled": {}, "spawn": {"count": 2}}
    app.control_panel = FakeControl()
    app.result = "old-result"
    app.current_index = 99
    app.dirty = False
    calls = []
    app.preview_initial_agents = lambda count, seed: calls.append((count, seed, dict(app.spawn_block_overrides)))
    app.update_selection_info = lambda: calls.append("selection-updated")
    app.set_status = lambda text: calls.append(("status", text))

    ProgramAApp.apply_total_people_count(app, 5)

    assert set(app.spawn_block_overrides) == {"room:a", "room:b", "room:c"}
    assert sum(app.spawn_block_overrides.values()) == 5
    assert app.scenario_payload["spawn"]["count"] == 5
    assert app.scenario_payload["spawn"]["block_overrides"] == app.spawn_block_overrides
    assert app.control_panel.variables["count"].get() == "5"
    assert app.result is None
    assert app.current_index == 0
    assert app.dirty is True
    assert calls == [
        (5, 7, dict(app.spawn_block_overrides)),
        "selection-updated",
        ("status", "已随机分散总人数 5 人。"),
    ]


def test_program_a_app_clear_and_restore_people_settings() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    @dataclass(frozen=True)
    class FakeBlock:
        label: str

    class FakePlan:
        blocks = {"room:a": FakeBlock("A"), "room:b": FakeBlock("B")}

    class FakeControl:
        def settings(self):
            return {"count": 2, "seed": 7}

    app = ProgramAApp.__new__(ProgramAApp)
    app.plan = FakePlan()
    app.spawn_block_overrides = {"room:a": 1}
    app.scenario_payload = {"compiled": {}, "spawn": {}}
    app.control_panel = FakeControl()
    app.dirty = False
    calls = []
    app.preview_initial_agents = lambda count, seed: calls.append((count, seed, dict(app.spawn_block_overrides)))
    app.update_selection_info = lambda: calls.append("selection-updated")
    app.set_status = lambda text: calls.append(("status", text))

    ProgramAApp.clear_all_people(app)
    assert app.spawn_block_overrides == {"room:a": 0, "room:b": 0}

    ProgramAApp.restore_default_people(app)
    assert app.spawn_block_overrides == {}
    assert calls[-2:] == [
        "selection-updated",
        ("status", "已恢复默认人员设置。"),
    ]


def test_program_a_app_bind_editor_events_registers_click_and_delete() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeCanvas:
        def __init__(self):
            self.bindings = []

        def bind(self, sequence, callback):
            self.bindings.append((sequence, callback.__name__))

    class FakeCanvasView:
        def __init__(self):
            self.canvas = FakeCanvas()

    app = ProgramAApp.__new__(ProgramAApp)
    app.canvas_view = FakeCanvasView()
    app.root_bindings = []
    app.bind = lambda sequence, callback: app.root_bindings.append((sequence, callback.__name__))

    ProgramAApp._bind_editor_events(app)

    assert app.canvas_view.canvas.bindings == [
        ("<Button-1>", "_on_canvas_click"),
        ("<B1-Motion>", "_on_canvas_drag"),
        ("<ButtonRelease-1>", "_on_canvas_release"),
    ]
    assert app.root_bindings == [
        ("<Delete>", "_on_delete_key"),
        ("<Escape>", "_on_escape_key"),
        ("<BackSpace>", "_on_backspace_key"),
    ]


def test_program_a_app_delete_selected_topology_object_applies_edit() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp
    from ntca_evac_desktop.simulation_ui.selection import SelectedTopologyObject

    class FakeScenario:
        compiled = {"nodes": [{"id": "node-a"}]}

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = FakeScenario()
    app.selected_topology = SelectedTopologyObject(kind="node", object_id="node-a", cell_key="1,1,10")
    calls = []
    app.topology_deleter = lambda compiled, object_id: calls.append((compiled, object_id)) or {"nodes": []}
    app.apply_compiled_edit = lambda compiled: calls.append(("applied", compiled))

    ProgramAApp.delete_selected_topology_object(app)

    assert app.selected_topology is None
    assert calls == [
        ({"nodes": [{"id": "node-a"}]}, "node-a"),
        ("applied", {"nodes": []}),
    ]


def test_program_a_app_add_node_action_uses_selected_cell() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeScenario:
        compiled = {
            "grid_size": 0.5,
            "region_runtimes": [
                {"cells": [{"key": "1,1,10", "cx": 1.25, "cy": 2.5}]}
            ],
        }

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = FakeScenario()
    app.selected_cell_key = "1,1,10"
    app.selected_topology = None
    app.node_id_factory = lambda compiled: "node-manual-001"
    calls = []
    app.topology_node_adder = lambda **kwargs: calls.append(kwargs) or {"nodes": [{"id": kwargs["node_id"]}]}
    app.apply_compiled_edit = lambda compiled: calls.append({"applied": compiled})
    app.update_selection_info = lambda: calls.append("selection-updated")

    result = ProgramAApp.add_node_at_selected_cell(app)

    assert result == "node-manual-001"
    assert calls == [
        {
            "compiled": FakeScenario.compiled,
            "node_id": "node-manual-001",
            "cell_key": "1,1,10",
            "x": 1.25,
            "y": 2.5,
            "label": "node-manual-001",
        },
        {"applied": {"nodes": [{"id": "node-manual-001"}]}},
        "selection-updated",
    ]


def test_program_a_app_add_node_action_requires_selected_cell() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = object()
    app.selected_cell_key = None

    assert ProgramAApp.add_node_at_selected_cell(app) is None
    assert "请先在地图上选择一个格点" in app.last_status


def test_program_a_app_add_edge_action_starts_from_selected_node() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp
    from ntca_evac_desktop.simulation_ui.selection import SelectedTopologyObject

    class FakeCanvas:
        def __init__(self):
            self.feedback = []

        def set_editor_selection(self, **kwargs):
            self.feedback.append(kwargs)

    class FakeScenario:
        compiled = {"nodes": [{"id": "node-a"}]}

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = FakeScenario()
    app.selected_topology = SelectedTopologyObject(kind="node", object_id="node-a", cell_key="1,1,10")
    app.canvas_view = FakeCanvas()
    app.pending_edge_from_node_id = None

    result = ProgramAApp.add_edge_with_selected_node(app)

    assert result == "node-a"
    assert app.pending_edge_from_node_id == "node-a"
    assert app.pending_edge_cell_keys == ["1,1,10"]
    assert "拖出 90" in app.last_status
    assert app.canvas_view.feedback[-1]["pending_node_id"] == "node-a"
    assert app.canvas_view.feedback[-1]["pending_route_cell_keys"] == ["1,1,10"]


def test_program_a_app_add_edge_action_cancels_active_drag_route() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp
    from ntca_evac_desktop.simulation_ui.selection import SelectedTopologyObject

    class FakeScenario:
        compiled = {"nodes": [{"id": "node-a"}, {"id": "node-b"}]}

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = FakeScenario()
    app.selected_topology = SelectedTopologyObject(kind="node", object_id="node-b", cell_key="2,1,10")
    app.pending_edge_from_node_id = "node-a"
    app.pending_edge_cell_keys = ["1,1,10", "2,1,10"]
    app.pending_edge_valid = True

    result = ProgramAApp.add_edge_with_selected_node(app)

    assert result is None
    assert app.pending_edge_from_node_id is None
    assert app.pending_edge_cell_keys == []
    assert "已取消连接节点" in app.last_status


def test_program_a_app_drag_route_releases_on_target_node_to_create_edge() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp
    from ntca_evac_desktop.simulation_ui.selection import SelectedTopologyObject

    class FakeCanvas:
        def __init__(self):
            self.feedback = []

        def set_editor_selection(self, **kwargs):
            self.feedback.append(kwargs)

    class FakeScenario:
        compiled = {
            "grid_size": 0.5,
            "region_runtimes": [
                {
                    "region_id": "room:10",
                    "cells": [
                        {"key": "1,1,10", "c": 1, "r": 1},
                        {"key": "2,1,10", "c": 2, "r": 1},
                        {"key": "2,2,10", "c": 2, "r": 2},
                    ],
                }
            ],
            "nodes": [
                {"id": "node-a", "region_ids": ["room:10"], "cell_key": "1,1,10"},
                {"id": "node-b", "region_ids": ["room:10"], "cell_key": "2,2,10"},
            ],
        }

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = FakeScenario()
    app.canvas_view = FakeCanvas()
    app.selected_topology = SelectedTopologyObject(kind="node", object_id="node-a", cell_key="1,1,10")
    app.pending_edge_from_node_id = None
    app.edge_id_factory = lambda compiled: "edge-new"
    app.canvas_cell_picker = lambda _canvas, x, y: {
        (20.0, 20.0): ["2,2,10"],
    }.get((x, y), [])
    calls = []
    app.topology_edge_adder = lambda **kwargs: calls.append(kwargs) or {"edges": [{"id": kwargs["edge_id"]}]}
    app.apply_compiled_edit = lambda compiled: calls.append({"applied": compiled})

    ProgramAApp.add_edge_with_selected_node(app)
    ProgramAApp._on_canvas_drag(app, SimpleNamespace(x=20.0, y=20.0))
    ProgramAApp._on_canvas_release(app, SimpleNamespace(x=20.0, y=20.0))

    assert app.pending_edge_from_node_id is None
    assert calls == [
        {
            "compiled": FakeScenario.compiled,
            "edge_id": "edge-new",
            "from_node_id": "node-a",
            "to_node_id": "node-b",
            "cell_keys": ["1,1,10", "2,1,10", "2,2,10"],
        },
        {"applied": {"edges": [{"id": "edge-new"}]}},
    ]
    assert app.selected_topology == SelectedTopologyObject("edge", "edge-new", "2,2,10")


def test_program_a_app_drag_route_backtracks_over_existing_cell() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeScenario:
        compiled = {
            "region_runtimes": [
                {
                    "region_id": "room:10",
                    "cells": [
                        {"key": "1,1,10", "c": 1, "r": 1},
                        {"key": "2,1,10", "c": 2, "r": 1},
                        {"key": "2,2,10", "c": 2, "r": 2},
                    ],
                }
            ]
        }

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = FakeScenario()
    app.pending_edge_cell_keys = ["1,1,10"]
    app.pending_edge_valid = True
    app.update_selection_info = lambda: None

    assert ProgramAApp._extend_pending_edge_route_to_cell(app, "2,2,10") is True
    assert app.pending_edge_cell_keys == ["1,1,10", "2,1,10", "2,2,10"]

    assert ProgramAApp._extend_pending_edge_route_to_cell(app, "2,1,10") is True
    assert app.pending_edge_cell_keys == ["1,1,10", "2,1,10"]


def test_program_a_app_add_edge_action_ignores_non_node_selection() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp
    from ntca_evac_desktop.simulation_ui.selection import SelectedTopologyObject

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = object()
    app.selected_topology = SelectedTopologyObject(kind="edge", object_id="edge-a", cell_key="1,1,10")
    app.pending_edge_from_node_id = None

    result = ProgramAApp.add_edge_with_selected_node(app)

    assert result is None
    assert app.pending_edge_from_node_id is None
    assert "请先选中一个拓扑节点" in app.last_status


def test_next_manual_edge_id_skips_existing_edges() -> None:
    from ntca_evac_desktop.simulation_ui.app import next_manual_edge_id

    assert next_manual_edge_id({
        "edges": [
            {"id": "edge-manual-001"},
            {"id": "edge-a"},
        ]
    }) == "edge-manual-002"


def test_next_manual_node_id_skips_existing_nodes() -> None:
    from ntca_evac_desktop.simulation_ui.app import next_manual_node_id

    assert next_manual_node_id({
        "nodes": [
            {"id": "node-manual-001"},
            {"id": "node-a"},
        ]
    }) == "node-manual-002"


def test_program_a_app_reset_simulation_runs_c_only_flow() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeControl:
        def settings(self):
            return {"count": 1, "seed": 7, "max_steps": 5, "workers": None, "engine": "C-NTCA"}

    class FakeCanvas:
        def __init__(self):
            self.simulation = None
            self.index = None

        def set_simulation(self, plan, result, compiled):
            self.simulation = (plan, result, compiled)

        def set_current_index(self, index):
            self.index = index

    class FakeScenario:
        compiled = {"ok": True}

    app = ProgramAApp.__new__(ProgramAApp)
    app.shell_spec = _shell_spec()
    app.scenario = FakeScenario()
    app.source_occupants = [{"id": 1, "x": 1, "y": 2, "z": 0}]
    app.spawn_block_overrides = {"room:a": 2}
    app.control_panel = FakeControl()
    app.canvas_view = FakeCanvas()
    app.current_index = 99
    app.running = True

    received = []

    def fake_runner(**kwargs):
        received.append(kwargs)
        return ProgramASimulationState(
            plan="plan",
            agents=["agent"],
            result="result",
            engine="C-NTCA",
        )

    app.simulation_runner = fake_runner
    app.update_panels = lambda: received.append({"updated": True})

    ProgramAApp.reset_simulation(app)

    assert app.running is False
    assert app.plan == "plan"
    assert app.agents == ["agent"]
    assert app.result == "result"
    assert app.current_index == 0
    assert app.canvas_view.simulation == ("plan", "result", {"ok": True})
    assert received[0]["scenario"] is app.scenario
    assert received[0]["source_occupants"] == [{"id": 1, "x": 1, "y": 2, "z": 0}]
    assert received[0]["settings"]["engine"] == "C-NTCA"
    assert received[0]["spawn_block_overrides"] == {"room:a": 2}
    assert received[0]["project_root"] == Path("/tmp/ntca")
    assert received[1] == {"updated": True}


def test_program_a_app_reset_simulation_reuses_matching_initial_preview() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeControl:
        def settings(self):
            return {"count": 1, "seed": 7, "max_steps": 5, "workers": None, "engine": "C-NTCA"}

    class FakeCanvas:
        def set_simulation(self, plan, result, compiled):
            self.simulation = (plan, result, compiled)

    class FakeScenario:
        compiled = {"ok": True}

    app = ProgramAApp.__new__(ProgramAApp)
    app.shell_spec = _shell_spec()
    app.scenario = FakeScenario()
    app.source_occupants = [{"id": 1, "x": 1, "y": 2, "z": 0}]
    app.spawn_block_overrides = {}
    app.control_panel = FakeControl()
    app.canvas_view = FakeCanvas()
    app.current_index = 99
    app.running = True
    app.plan = "preview-plan"
    app.agents = ["preview-agent"]
    app.source_agents = ["preview-source-agent"]
    app.initial_preview_signature = ("match",)
    app._initial_preview_signature = lambda _settings: ("match",)
    received = []

    def fake_runner(**kwargs):
        received.append(kwargs)
        return ProgramASimulationState(
            plan=kwargs["prebuilt_plan"],
            agents=kwargs["prebuilt_agents"],
            source_agents=kwargs["prebuilt_source_agents"],
            result="result",
            engine="C-NTCA",
        )

    app.simulation_runner = fake_runner
    app.update_panels = lambda: received.append({"updated": True})

    ProgramAApp.reset_simulation(app)

    assert received[0]["prebuilt_plan"] == "preview-plan"
    assert received[0]["prebuilt_agents"] == ["preview-agent"]
    assert received[0]["prebuilt_source_agents"] == ["preview-source-agent"]
    assert app.plan == "preview-plan"
    assert app.agents == ["preview-agent"]
    assert app.source_agents == ["preview-source-agent"]
    assert app.canvas_view.simulation == ("preview-plan", "result", {"ok": True})


def test_program_a_app_export_current_result_uses_last_run_agents() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeControl:
        def settings(self):
            return {"engine": "C-NTCA", "seconds_per_step": 1.0}

    class FakeScenario:
        name = "case"
        compiled = {"ok": True}

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = FakeScenario()
    app.scenario_path = Path("case.compiled.json")
    app.plan = "plan"
    app.result = "result"
    app.agents = ["agent"]
    app.source_occupants = [{"id": 1}]
    app.control_panel = FakeControl()
    calls = []

    def fake_exporter(**kwargs):
        calls.append(kwargs)
        return "run-dir"

    app.run_exporter = fake_exporter

    result = ProgramAApp.export_current_result(app, Path("results"))

    assert result == "run-dir"
    assert calls == [
        {
            "scenario": app.scenario,
            "scenario_path": Path("case.compiled.json"),
            "plan": "plan",
            "result": "result",
            "agents": ["agent"],
            "settings": {"engine": "C-NTCA", "seconds_per_step": 1.0},
            "output_root": Path("results"),
            "source_agents": "embedded_source_occupants",
        }
    ]


def test_program_a_app_export_result_dialog_uses_results_directory(tmp_path: Path) -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario_path = Path("/cases/case.compiled.json")
    app.scenario = object()
    app.plan = object()
    app.result = object()
    app.default_results_dir = tmp_path / "suite" / "results"
    app.export_directory_picker = lambda initialdir: (
        Path(initialdir),
        "/runs/out",
    )[1]
    exported = []
    app.export_current_result = lambda output_root: exported.append(Path(output_root)) or Path(output_root)

    result = ProgramAApp.export_result_dialog(app)

    assert app.default_results_dir.is_dir()
    assert result == Path("/runs/out")
    assert exported == [Path("/runs/out")]
    assert "已导出结果" in app.last_status


def test_program_a_app_export_result_dialog_requires_completed_run() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = object()
    app.plan = None
    app.result = None
    app.export_directory_picker = lambda _initialdir: (_ for _ in ()).throw(AssertionError("should not pick"))

    assert ProgramAApp.export_result_dialog(app) is None
    assert "请先运行仿真" in app.last_status


def test_program_a_app_source_agents_label_tracks_source_map_origin() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    app = ProgramAApp.__new__(ProgramAApp)
    app.source_occupants = [{"id": 1}]
    app.source_occupants_origin = "source_map_occupants"

    assert ProgramAApp._source_agents_label(app) == "source_map_occupants"

    app.source_occupants = []

    assert ProgramAApp._source_agents_label(app) == "random"


def test_program_a_app_update_panels_updates_info_and_timeline() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeControl:
        def __init__(self):
            self.timeline = None

        def settings(self):
            return {"engine": "C-NTCA", "seconds_per_step": 1.0}

        def set_timeline(self, index, frame_count):
            self.timeline = (index, frame_count)

    class FakeCanvas:
        def __init__(self):
            self.index = None

        def set_current_index(self, index):
            self.index = index

    class FakeInfo:
        def __init__(self):
            self.values = None

        def update_info(self, values):
            self.values = values

    class FakeScenario:
        name = "case"

    class FakePlan:
        grid_size = 0.5
        blocks = {"a": object()}
        connect_grids = {}
        buffer_grids = {}

    class FakeResult:
        per_step = [{"evacuated": 1, "active": 0, "buffered": 0}]
        evac_time = 1
        initial_count = 1
        compute_seconds = 0.1
        max_buffered = 0
        buffer_transfers = 0
        summary = {"parallel_workers": 2}

    app = ProgramAApp.__new__(ProgramAApp)
    app.scenario = FakeScenario()
    app.plan = FakePlan()
    app.result = FakeResult()
    app.current_index = 5
    app.control_panel = FakeControl()
    app.canvas_view = FakeCanvas()
    app.info = FakeInfo()

    ProgramAApp.update_panels(app)

    assert app.current_index == 0
    assert app.canvas_view.index == 0
    assert app.control_panel.timeline == (0, 1)
    assert app.info.values["scenario"] == "case"
    assert app.info.values["engine"] == "C-NTCA"


def test_program_a_app_step_once_advances_one_frame_and_clamps() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeResult:
        per_step = [{}, {}, {}]

    app = ProgramAApp.__new__(ProgramAApp)
    app.result = FakeResult()
    app.current_index = 1
    updates = []
    app.update_panels = lambda: updates.append(app.current_index)

    ProgramAApp.step_once(app)
    ProgramAApp.step_once(app)

    assert app.current_index == 2
    assert updates == [2, 2]


def test_program_a_app_seek_step_stops_playback_and_clamps() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeResult:
        per_step = [{}, {}, {}]

    app = ProgramAApp.__new__(ProgramAApp)
    app.result = FakeResult()
    app.current_index = 0
    app.running = True
    updates = []
    app.update_panels = lambda: updates.append(app.current_index)

    ProgramAApp.seek_step(app, 99)

    assert app.running is False
    assert app.current_index == 2
    assert updates == [2]


def test_program_a_app_toggle_run_schedules_tick_only_when_starting() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeResult:
        per_step = [{}, {}]

    app = ProgramAApp.__new__(ProgramAApp)
    app.result = FakeResult()
    app.running = False
    scheduled = []
    app.after = lambda delay, callback: scheduled.append((delay, callback.__name__))

    ProgramAApp.toggle_run(app)
    ProgramAApp.toggle_run(app)

    assert app.running is False
    assert scheduled == [(0, "_run_tick")]


def test_program_a_app_run_tick_advances_and_reschedules_by_fps() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    class FakeResult:
        per_step = [{}, {}, {}]

    class FakeControl:
        def settings(self):
            return {"fps": 20}

    app = ProgramAApp.__new__(ProgramAApp)
    app.result = FakeResult()
    app.control_panel = FakeControl()
    app.current_index = 0
    app.running = True
    updates = []
    scheduled = []
    app.update_panels = lambda: updates.append(app.current_index)
    app.after = lambda delay, callback: scheduled.append((delay, callback.__name__))

    ProgramAApp._run_tick(app)

    assert app.running is True
    assert app.current_index == 1
    assert updates == [1]
    assert scheduled == [(50, "_run_tick")]


def test_program_a_app_on_close_without_dirty_destroys_immediately() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    app = ProgramAApp.__new__(ProgramAApp)
    app.dirty = False
    events = []
    app.destroy = lambda: events.append("destroy")

    ProgramAApp.on_close(app)

    assert events == ["destroy"]


def test_program_a_app_on_close_can_cancel_unsaved_changes() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    app = ProgramAApp.__new__(ProgramAApp)
    app.dirty = True
    events = []
    app.close_prompt = lambda: None
    app.save_current_scenario = lambda: events.append("save")
    app.destroy = lambda: events.append("destroy")

    ProgramAApp.on_close(app)

    assert events == []


def test_program_a_app_on_close_saves_before_destroy_when_confirmed() -> None:
    from ntca_evac_desktop.simulation_ui.app import ProgramAApp

    app = ProgramAApp.__new__(ProgramAApp)
    app.dirty = True
    events = []
    app.close_prompt = lambda: True
    app.save_current_scenario = lambda: events.append("save")
    app.destroy = lambda: events.append("destroy")

    ProgramAApp.on_close(app)

    assert events == ["save", "destroy"]
