from __future__ import annotations

import inspect
from pathlib import Path
import tkinter as tk

import pytest

from ntca_evac_desktop.simulation_ui import controls as program_a_control_panel
from ntca_evac_desktop.simulation_ui.controls import ProgramAControlPanel
from ntca_evac_desktop.simulation_ui.launcher import ProgramAShellSpec


def _root() -> tk.Tk:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk is not available: {exc}")
    root.withdraw()
    return root


def _shell_spec() -> ProgramAShellSpec:
    return ProgramAShellSpec(
        title="test",
        project_root=Path("/tmp/ntca"),
        default_scenario=Path("/tmp/ntca/references/compiled/case.json"),
        visible_engines=("C-NTCA", "C-传统CA"),
        default_engine="C-NTCA",
    )


def _callbacks() -> dict[str, object]:
    return {
        "load": lambda: None,
        "save": lambda: None,
        "delete_selected": lambda: None,
        "add_node": lambda: None,
        "add_edge": lambda: None,
        "people_manager": lambda: None,
        "export": lambda: None,
        "reset": lambda: None,
        "step": lambda: None,
        "run_pause": lambda: None,
        "timeline": lambda _index: None,
    }


def test_program_a_control_panel_module_uses_shared_c_only_specs() -> None:
    source = inspect.getsource(program_a_control_panel.ProgramAControlPanel)

    assert "build_control_spec" in source
    assert "parse_control_settings" in source
    assert '"Python"' not in source
    assert "engine_values" in source
    assert '"reset"' in source
    assert '"step"' in source
    assert '"run_pause"' in source


def test_program_a_control_panel_is_c_only() -> None:
    root = _root()
    try:
        panel = ProgramAControlPanel(root, _shell_spec(), _callbacks(), cpu_count=4)

        assert panel.engine_values == ("C-NTCA", "C-传统CA")
        assert panel.engine_var.get() == "C-NTCA"
        assert "Python" not in panel.engine_values
        assert panel.settings()["engine"] == "C-NTCA"
    finally:
        root.destroy()


def test_program_a_control_panel_uses_task_oriented_button_labels() -> None:
    root = _root()
    try:
        panel = ProgramAControlPanel(root, _shell_spec(), _callbacks(), cpu_count=4)

        labels = {
            name: str(button.cget("text"))
            for name, button in panel.action_buttons.items()
        }

        assert labels == {
            "reset": "运行仿真",
            "step": "下一帧",
            "run_pause": "播放/暂停",
        }
    finally:
        root.destroy()


def test_program_a_control_panel_settings_use_shared_parser() -> None:
    root = _root()
    try:
        panel = ProgramAControlPanel(root, _shell_spec(), _callbacks(), cpu_count=4)
        panel.set_settings(
            count=1000,
            seed=7,
            max_steps=5000,
            seconds_per_step=1.0,
            grid_size=0.5,
            engine="C-传统CA",
        )

        settings = panel.settings()

        assert settings["count"] == 1000
        assert settings["seed"] == 7
        assert settings["workers"] is None
        assert settings["engine"] == "C-传统CA"
    finally:
        root.destroy()


def test_program_a_control_panel_rejects_python_even_if_var_is_forced() -> None:
    root = _root()
    try:
        panel = ProgramAControlPanel(root, _shell_spec(), _callbacks(), cpu_count=4)
        panel.engine_var.set("Python")

        with pytest.raises(ValueError, match="Unsupported simulation engine"):
            panel.settings()
    finally:
        root.destroy()


def test_program_a_control_panel_can_disable_invalid_actions() -> None:
    root = _root()
    try:
        panel = ProgramAControlPanel(root, _shell_spec(), _callbacks(), cpu_count=4)

        panel.set_action_states(
            can_save=False,
            can_delete=False,
            can_add_node=False,
            can_add_edge=False,
            can_manage_people=False,
            can_export=False,
            can_reset=False,
            can_step=False,
            can_run=False,
        )

        for name in ("reset", "step", "run_pause"):
            assert str(panel.action_buttons[name].cget("state")) == "disabled"

        assert set(panel.action_buttons) == {"reset", "step", "run_pause"}

        panel.set_action_states(
            can_save=True,
            can_delete=True,
            can_add_node=True,
            can_add_edge=True,
            can_manage_people=True,
            can_export=True,
            can_reset=True,
            can_step=True,
            can_run=True,
        )

        for name in ("reset", "step", "run_pause"):
            assert str(panel.action_buttons[name].cget("state")) != "disabled"
    finally:
        root.destroy()


def test_program_a_control_panel_locks_parameter_authoritative_fields_in_formal_mode() -> None:
    root = _root()
    try:
        panel = ProgramAControlPanel(root, _shell_spec(), _callbacks(), cpu_count=4)

        panel.set_formal_mode(True)

        for key in ("seed", "max_steps", "grid_size", "seconds_per_step", "workers"):
            assert str(panel.field_widgets[key].cget("state")) in {"readonly", "disabled"}
        assert str(panel.field_widgets["count"].cget("state")) == "normal"
        assert str(panel.field_widgets["engine"].cget("state")) == "readonly"
        assert panel.field_label_vars["seconds_per_step"].get() == "Δt(s) [parameters]"

        panel.set_formal_mode(False)

        assert str(panel.field_widgets["grid_size"].cget("state")) == "normal"
        assert str(panel.field_widgets["workers"].cget("state")) == "readonly"
        assert panel.field_label_vars["seconds_per_step"].get() == "秒/步"
    finally:
        root.destroy()
