"""Editor for simulation parameters embedded in scenario TXT."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Callable

from ntca_evac_desktop.algorithm.scenario import validate_parameters


@dataclass(frozen=True)
class ParameterField:
    key: str
    label: str
    path: tuple[str, ...]
    kind: str = "float"


PARAMETER_FIELDS = (
    ParameterField("cell_size", "平面格子 d (m)", ("grid", "flat_cell_size_m")),
    ParameterField("delta_t", "全局 Δt (s)", ("clock", "delta_t_s")),
    ParameterField("flat_speed", "平面速度 (m/s)", ("movement", "flat_speed_m_s")),
    ParameterField("up_speed", "上行系数 (m/s)", ("movement", "stair", "up_horizontal_speed", "coefficient_m_s")),
    ParameterField("down_speed", "下行系数 (m/s)", ("movement", "stair", "down_horizontal_speed", "coefficient_m_s")),
    ParameterField("static_sensitivity", "静态场 k_s", ("movement", "static_field_sensitivity")),
    ParameterField("right_alpha", "楼梯右偏 α", ("movement", "stair", "right_preference_alpha")),
    ParameterField("door_flow", "门比流量", ("capacity", "specific_flow_person_m_s", "door")),
    ParameterField("stair_down_flow", "下楼比流量", ("capacity", "specific_flow_person_m_s", "stair_down")),
    ParameterField("stair_up_flow", "上楼比流量", ("capacity", "specific_flow_person_m_s", "stair_up")),
    ParameterField("floor_priority", "楼层汇流优先 pF", ("merging", "floor_priority")),
    ParameterField("seed", "随机种子（空=随机）", ("random", "seed"), "optional_int"),
    ParameterField("max_time", "最大仿真时间 (s)", ("run", "max_time_s")),
    ParameterField("frame_interval", "结果帧间隔 (s)", ("run", "result_frame_interval_s")),
    ParameterField("workers", "线程数（0=自动）", ("run", "parallel_workers"), "int"),
    ParameterField("random_count", "无源人员时随机人数", ("run", "population", "random_count"), "int"),
)


def parameter_text_values(parameters: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for field in PARAMETER_FIELDS:
        value = _get(parameters, field.path)
        out[field.key] = "" if value is None else str(value)
    return out


def updated_parameters_from_text_values(
    parameters: dict[str, Any],
    values: dict[str, object],
) -> dict[str, Any]:
    updated = deepcopy(parameters)
    for field in PARAMETER_FIELDS:
        raw = str(values.get(field.key, "")).strip()
        if field.kind == "optional_int":
            value: Any = None if not raw else int(raw)
        elif field.kind == "int":
            value = int(raw)
        else:
            value = float(raw)
        _set(updated, field.path, value)
    floor_priority = float(updated["merging"]["floor_priority"])
    updated["merging"]["stair_priority"] = 1.0 - floor_priority
    validate_parameters(updated)
    return updated


class ProgramAParametersDialog(tk.Toplevel):
    def __init__(
        self,
        master: tk.Misc,
        *,
        parameters: dict[str, Any],
        apply_callback: Callable[[dict[str, Any]], object],
    ) -> None:
        super().__init__(master)
        self.title("仿真参数")
        self.transient(master)
        self.resizable(True, True)
        self.parameters = deepcopy(parameters)
        self.apply_callback = apply_callback
        self.variables = {
            key: tk.StringVar(value=value)
            for key, value in parameter_text_values(parameters).items()
        }
        self._build()
        self.grab_set()

    def _build(self) -> None:
        outer = ttk.Frame(self, padding=12)
        outer.pack(fill="both", expand=True)
        provenance = self.parameters.get("provenance") or {}
        ttk.Label(
            outer,
            text=(
                f"来源：{provenance.get('document', '-')}\n"
                "速度、Δt、左右偏好、容量与汇流概率保存在当前场景 TXT 中。"
            ),
            justify="left",
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))
        for index, field in enumerate(PARAMETER_FIELDS, start=1):
            column = (index - 1) % 2
            row = (index - 1) // 2 + 1
            frame = ttk.Frame(outer)
            frame.grid(row=row, column=column, sticky="ew", padx=(0, 8) if column == 0 else (8, 0), pady=4)
            ttk.Label(frame, text=field.label).pack(anchor="w")
            ttk.Entry(frame, textvariable=self.variables[field.key]).pack(fill="x")
        button_row = (len(PARAMETER_FIELDS) + 1) // 2 + 1
        buttons = ttk.Frame(outer)
        buttons.grid(row=button_row, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(buttons, text="取消", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="应用并重新编译", command=self._apply).pack(side="right", padx=(0, 8))
        outer.columnconfigure(0, weight=1)
        outer.columnconfigure(1, weight=1)

    def _apply(self) -> None:
        try:
            updated = updated_parameters_from_text_values(
                self.parameters,
                {key: variable.get() for key, variable in self.variables.items()},
            )
            self.apply_callback(updated)
        except (TypeError, ValueError) as exc:
            messagebox.showerror("参数无效", str(exc), parent=self)
            return
        self.destroy()


def _get(payload: dict[str, Any], path: tuple[str, ...]) -> Any:
    value: Any = payload
    for key in path:
        value = value[key]
    return value


def _set(payload: dict[str, Any], path: tuple[str, ...], value: Any) -> None:
    target: Any = payload
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
