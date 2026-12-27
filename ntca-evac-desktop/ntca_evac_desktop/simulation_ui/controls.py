from __future__ import annotations

import os
import tkinter as tk
from tkinter import ttk
from typing import Callable

from .control_spec import ControlDefaults, build_control_spec, parse_control_settings
from .launcher import ProgramAShellSpec


class ProgramAControlPanel(ttk.Frame):
    """Simulation controls built from the C-only control specification."""

    def __init__(
        self,
        master: tk.Misc,
        shell_spec: ProgramAShellSpec,
        callbacks: dict[str, Callable[..., object]],
        *,
        cpu_count: int | None = None,
    ) -> None:
        super().__init__(master, padding=(10, 8))
        self.callbacks = callbacks
        self.cpu_count = max(1, int(cpu_count or os.cpu_count() or 1))
        self.control_spec = build_control_spec(shell_spec, self.cpu_count)
        self.worker_values = self.control_spec.worker_values
        self.engine_values = self.control_spec.engine_values
        self._updating_timeline = False
        self.action_buttons: dict[str, ttk.Button] = {}
        self.field_widgets: dict[str, tk.Widget] = {}
        self.field_label_vars: dict[str, tk.StringVar] = {}
        self.formal_mode = False

        defaults = ControlDefaults(engine=self.control_spec.default_engine).as_text_values()
        self.variables = {
            key: tk.StringVar(value=value)
            for key, value in defaults.items()
        }
        self.engine_var = self.variables["engine"]
        self.timeline_var = tk.DoubleVar(value=0.0)
        self.timeline_text = tk.StringVar(value="0 / 0")

        self._build()

    def settings(self) -> dict[str, object]:
        return parse_control_settings({
            key: variable.get()
            for key, variable in self.variables.items()
        })

    def set_settings(
        self,
        count: int | None,
        seed: int | None,
        max_steps: int,
        seconds_per_step: float,
        grid_size: float,
        engine: str | None = None,
    ) -> None:
        defaults = ControlDefaults.from_scenario(
            count=count,
            seed=seed,
            max_steps=max_steps,
            seconds_per_step=seconds_per_step,
            grid_size=grid_size,
            engine=engine or self.control_spec.default_engine,
        )
        for key, value in defaults.as_text_values().items():
            self.variables[key].set(value)

    def set_timeline(self, index: int, frame_count: int) -> None:
        self._updating_timeline = True
        upper = max(0, frame_count - 1)
        self.timeline.configure(to=upper)
        self.timeline_var.set(float(min(index, upper)))
        shown_index = index + 1 if frame_count else 0
        self.timeline_text.set(f"{shown_index} / {frame_count}")
        self._updating_timeline = False

    def set_formal_mode(self, enabled: bool) -> None:
        """Keep embedded TXT parameters authoritative for model/run fields."""

        self.formal_mode = bool(enabled)
        locked = {"seed", "max_steps", "grid_size", "seconds_per_step", "workers"}
        for key in locked:
            widget = self.field_widgets.get(key)
            if widget is None:
                continue
            if isinstance(widget, ttk.Combobox):
                widget.configure(state="disabled" if self.formal_mode else "readonly")
            else:
                widget.configure(state="readonly" if self.formal_mode else "normal")
        seconds_label = self.field_label_vars.get("seconds_per_step")
        if seconds_label is not None:
            seconds_label.set("Δt(s) [TXT]" if self.formal_mode else "秒/步")

    def set_action_states(
        self,
        *,
        can_save: bool,
        can_delete: bool,
        can_add_node: bool,
        can_add_edge: bool,
        can_manage_people: bool,
        can_export: bool,
        can_reset: bool,
        can_step: bool,
        can_run: bool,
    ) -> None:
        states = {
            "reset": can_reset,
            "step": can_step,
            "run_pause": can_run,
        }
        for name, enabled in states.items():
            button = self.action_buttons.get(name)
            if button is not None:
                button.configure(state="normal" if enabled else "disabled")

    def _build(self) -> None:
        self._action_button("reset", "运行仿真", 0, 0)
        self._action_button("step", "下一帧", 0, 1)
        self._action_button("run_pause", "播放/暂停", 0, 2)

        for col, field in enumerate(self.control_spec.fields):
            variable = self.variables[field.key]
            if field.kind == "combo":
                values = self.worker_values if field.key == "workers" else self.engine_values
                self._labeled_combo(field.key, field.label, variable, values, 1, col)
            else:
                self._labeled_entry(field.key, field.label, variable, 1, col)

        ttk.Label(self, text="时间步").grid(row=2, column=0, sticky="w", padx=3, pady=(8, 0))
        self.timeline = ttk.Scale(
            self,
            from_=0,
            to=0,
            variable=self.timeline_var,
            command=self._on_timeline,
        )
        self.timeline.grid(row=2, column=1, columnspan=6, sticky="ew", padx=3, pady=(8, 0))
        ttk.Label(self, textvariable=self.timeline_text, width=12, anchor="e").grid(
            row=2,
            column=7,
            sticky="e",
            padx=3,
            pady=(8, 0),
        )

        for col in range(8):
            self.columnconfigure(col, weight=1)

    def _on_timeline(self, value: str) -> None:
        if self._updating_timeline:
            return
        callback = self.callbacks.get("timeline")
        if callback is not None:
            callback(int(round(float(value))))

    def _call(self, name: str):
        return self.callbacks[name]

    def _action_button(self, name: str, text: str, row: int, col: int) -> None:
        button = ttk.Button(self, text=text, command=self._call(name))
        button.grid(row=row, column=col, sticky="ew", padx=3)
        self.action_buttons[name] = button

    def _labeled_entry(
        self,
        key: str,
        label: str,
        variable: tk.StringVar,
        row: int,
        col: int,
    ) -> None:
        frame = ttk.Frame(self)
        frame.grid(row=row, column=col, sticky="ew", padx=3, pady=(8, 0))
        label_var = tk.StringVar(value=label)
        ttk.Label(frame, textvariable=label_var).pack(anchor="w")
        entry = ttk.Entry(frame, textvariable=variable, width=10)
        entry.pack(fill="x")
        self.field_label_vars[key] = label_var
        self.field_widgets[key] = entry

    def _labeled_combo(
        self,
        key: str,
        label: str,
        variable: tk.StringVar,
        values: tuple[str, ...],
        row: int,
        col: int,
    ) -> None:
        frame = ttk.Frame(self)
        frame.grid(row=row, column=col, sticky="ew", padx=3, pady=(8, 0))
        label_var = tk.StringVar(value=label)
        ttk.Label(frame, textvariable=label_var).pack(anchor="w")
        combo = ttk.Combobox(
            frame,
            textvariable=variable,
            values=values,
            width=10,
            state="readonly",
        )
        combo.pack(fill="x")
        self.field_label_vars[key] = label_var
        self.field_widgets[key] = combo
