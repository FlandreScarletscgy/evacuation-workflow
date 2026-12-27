from __future__ import annotations

from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Callable

from .pathfinder_results import find_pathfinder_result_files, load_pathfinder_run
from .result_export import (
    export_ntca_result,
    load_ntca_result_directory,
    ntca_result_to_run_data,
    source_id_for_engine,
)
from .result_models import (
    SOURCE_ORDER,
    CurveSeries,
    EvacRunData,
    clear_time,
    compare_runs,
    component_series_for_metric,
    interpolate_value,
    peak_value,
    series_for_metric,
    source_label,
)


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PATHFINDER_DIR = ROOT / "references" / "pathfinder-runs" / "一教1000人"
FALLBACK_PATHFINDER_DIR = Path("references/pathfinder-runs/example")


class ResultComparePanel(ttk.Frame):
    def __init__(
        self,
        master: tk.Misc,
        *,
        run_engine_callback: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(master, padding=8)
        self.run_engine_callback = run_engine_callback
        self.runs: dict[str, EvacRunData] = {}
        self.current_context: dict[str, object] | None = None

        self.status_var = tk.StringVar(value="选择 Pathfinder 结果目录后开始对比")
        self.pathfinder_status_var = tk.StringVar(value="未选择")
        self.ntca_status_var = tk.StringVar(value="未加入当前 NTCA 结果")
        self.analysis_var = tk.StringVar(value="global")
        self.metric_var = tk.StringVar(value="exited")
        self.component_metric_var = tk.StringVar(value="occupancy")
        self.component_mode_var = tk.StringVar(value="room")
        self.component_var = tk.StringVar(value="")
        self.source_vars = {
            "pathfinder": tk.BooleanVar(value=True),
            "python_ntca": tk.BooleanVar(value=True),
            "c_ntca": tk.BooleanVar(value=False),
            "c_traditional_ca": tk.BooleanVar(value=False),
        }
        self.error_vars = {
            "total": tk.BooleanVar(value=True),
            "mae": tk.BooleanVar(value=True),
            "max": tk.BooleanVar(value=True),
            "rmse": tk.BooleanVar(value=False),
        }

        panes = ttk.PanedWindow(self, orient="horizontal")
        panes.pack(fill="both", expand=True)
        self.left = ttk.Frame(panes, width=300)
        self.center = ttk.Frame(panes)
        self.right = ttk.Frame(panes, width=320)
        panes.add(self.left, weight=0)
        panes.add(self.center, weight=1)
        panes.add(self.right, weight=0)

        self._build_left()
        self._build_chart()
        self._build_right()

    def set_current_result(
        self,
        scenario,
        plan,
        result,
        *,
        engine: str,
        seconds_per_step: float,
        source_agents: str | None = None,
    ) -> None:
        if scenario is None or result is None:
            return
        self.current_context = {
            "scenario": scenario,
            "plan": plan,
            "result": result,
            "engine": engine,
            "seconds_per_step": seconds_per_step,
            "source_agents": source_agents,
        }
        run = ntca_result_to_run_data(
            result,
            seconds_per_step,
            engine=engine,
            scenario_name=getattr(scenario, "name", "NTCA"),
            plan=plan,
            compiled=getattr(scenario, "compiled", None),
        )
        self._store_run(run)
        self.ntca_status_var.set(f"{source_label(run.source)} 已加入，初始 {run.summary.initial_count} 人")
        self.status_var.set("当前 NTCA 结果已加入对比")
        self.redraw_chart()

    def load_pathfinder_directory(self, path: Path) -> None:
        files = find_pathfinder_result_files(path)
        run = load_pathfinder_run(path)
        self._store_run(run)
        parts = []
        if files.rooms_csv:
            parts.append("rooms.csv")
        if files.occupants_csv:
            parts.append("occupants.csv ignored")
        if files.doors_csv:
            parts.append("doors.csv")
        self.pathfinder_status_var.set(f"{Path(path).name}: {', '.join(parts) or 'no CSV'}")
        self.status_var.set(f"已读取 Pathfinder: {run.summary.initial_count} 人")
        self.redraw_chart()

    def redraw_chart(self) -> None:
        self._draw_chart()
        self._update_summary()

    def _store_run(self, run: EvacRunData) -> None:
        self.runs[run.source] = run
        if run.source in self.source_vars:
            self.source_vars[run.source].set(True)
        self._refresh_component_choices()

    def _scrollable_left_content(self) -> ttk.Frame:
        canvas = tk.Canvas(self.left, borderwidth=0, highlightthickness=0)
        scrollbar = ttk.Scrollbar(self.left, orient="vertical", command=canvas.yview)
        content = ttk.Frame(canvas)
        window_id = canvas.create_window((0, 0), window=content, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        def update_scroll_region(_event: tk.Event) -> None:
            canvas.configure(scrollregion=canvas.bbox("all"))

        def update_content_width(event: tk.Event) -> None:
            canvas.itemconfigure(window_id, width=event.width)

        def on_mousewheel(event: tk.Event) -> None:
            if getattr(event, "num", None) == 4:
                canvas.yview_scroll(-3, "units")
            elif getattr(event, "num", None) == 5:
                canvas.yview_scroll(3, "units")
            else:
                canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        def bind_mousewheel(_event: tk.Event) -> None:
            canvas.bind_all("<MouseWheel>", on_mousewheel)
            canvas.bind_all("<Button-4>", on_mousewheel)
            canvas.bind_all("<Button-5>", on_mousewheel)

        def unbind_mousewheel(_event: tk.Event) -> None:
            canvas.unbind_all("<MouseWheel>")
            canvas.unbind_all("<Button-4>")
            canvas.unbind_all("<Button-5>")

        content.bind("<Configure>", update_scroll_region)
        canvas.bind("<Configure>", update_content_width)
        canvas.bind("<Enter>", bind_mousewheel)
        canvas.bind("<Leave>", unbind_mousewheel)
        content.bind("<Enter>", bind_mousewheel)
        content.bind("<Leave>", unbind_mousewheel)
        return content

    def _build_left(self) -> None:
        content = self._scrollable_left_content()

        pathfinder = ttk.LabelFrame(content, text="Pathfinder", padding=8)
        pathfinder.pack(fill="x", pady=(0, 8))
        ttk.Button(pathfinder, text="选择结果目录", command=self._choose_pathfinder_directory).pack(fill="x")
        ttk.Label(pathfinder, textvariable=self.pathfinder_status_var, wraplength=260).pack(fill="x", pady=(6, 0))

        ntca = ttk.LabelFrame(content, text="NTCA", padding=8)
        ntca.pack(fill="x", pady=(0, 8))
        ttk.Button(ntca, text="使用当前结果", command=self._use_current_result).pack(fill="x")
        ttk.Button(ntca, text="加载结果目录", command=self._load_ntca_directory).pack(fill="x", pady=(4, 0))
        ttk.Button(ntca, text="导出当前结果", command=self._export_current_result).pack(fill="x", pady=(4, 0))
        ttk.Separator(ntca).pack(fill="x", pady=8)
        ttk.Button(ntca, text="运行并加入: Python", command=lambda: self._run_engine("Python")).pack(fill="x")
        ttk.Button(ntca, text="运行并加入: C-NTCA", command=lambda: self._run_engine("C-NTCA")).pack(fill="x", pady=(4, 0))
        ttk.Button(ntca, text="运行并加入: C-传统CA", command=lambda: self._run_engine("C-传统CA")).pack(fill="x", pady=(4, 0))
        ttk.Label(ntca, textvariable=self.ntca_status_var, wraplength=260).pack(fill="x", pady=(6, 0))

        sources = ttk.LabelFrame(content, text="对比对象", padding=8)
        sources.pack(fill="x", pady=(0, 8))
        for source in SOURCE_ORDER:
            ttk.Checkbutton(
                sources,
                text=source_label(source),
                variable=self.source_vars[source],
                command=self.redraw_chart,
            ).pack(anchor="w")

        domain = ttk.LabelFrame(content, text="统计域", padding=8)
        domain.pack(fill="x", pady=(0, 8))
        ttk.Radiobutton(
            domain,
            text="全局疏散",
            variable=self.analysis_var,
            value="global",
            command=self.redraw_chart,
        ).pack(anchor="w")
        ttk.Radiobutton(
            domain,
            text="房间 / Block",
            variable=self.analysis_var,
            value="component",
            command=self.redraw_chart,
        ).pack(anchor="w")

        components = ttk.LabelFrame(content, text="房间 / Block", padding=8)
        components.pack(fill="x", pady=(0, 8))
        ttk.Radiobutton(
            components,
            text="按房间匹配",
            variable=self.component_mode_var,
            value="room",
            command=self._on_component_mode_changed,
        ).pack(anchor="w")
        ttk.Radiobutton(
            components,
            text="NTCA block",
            variable=self.component_mode_var,
            value="block",
            command=self._on_component_mode_changed,
        ).pack(anchor="w")
        ttk.Radiobutton(
            components,
            text="人数 Occupancy",
            variable=self.component_metric_var,
            value="occupancy",
            command=self.redraw_chart,
        ).pack(anchor="w", pady=(4, 0))
        ttk.Radiobutton(
            components,
            text="密度 Density",
            variable=self.component_metric_var,
            value="density",
            command=self.redraw_chart,
        ).pack(anchor="w")
        self.component_combo = ttk.Combobox(
            components,
            textvariable=self.component_var,
            state="readonly",
            values=[],
        )
        self.component_combo.pack(fill="x", pady=(6, 0))
        self.component_combo.bind("<<ComboboxSelected>>", lambda _event: self.redraw_chart())

        metrics = ttk.LabelFrame(content, text="全局指标", padding=8)
        metrics.pack(fill="x", pady=(0, 8))
        ttk.Radiobutton(
            metrics,
            text="累计疏散人数 Exited (Total)",
            variable=self.metric_var,
            value="exited",
            command=self.redraw_chart,
        ).pack(anchor="w")
        ttk.Radiobutton(
            metrics,
            text="剩余人数 Remaining (Total)",
            variable=self.metric_var,
            value="remaining",
            command=self.redraw_chart,
        ).pack(anchor="w")
        ttk.Radiobutton(
            metrics,
            text="每秒疏散流量 Flow rate",
            variable=self.metric_var,
            value="flow",
            command=self.redraw_chart,
        ).pack(anchor="w")

        errors = ttk.LabelFrame(content, text="误差数字", padding=8)
        errors.pack(fill="x")
        for key, label in (
            ("total", "总疏散时间差"),
            ("mae", "MAE"),
            ("max", "最大人数差"),
            ("rmse", "RMSE"),
        ):
            ttk.Checkbutton(
                errors,
                text=label,
                variable=self.error_vars[key],
                command=self._update_summary,
            ).pack(anchor="w")

    def _build_chart(self) -> None:
        toolbar = ttk.Frame(self.center)
        toolbar.pack(fill="x", pady=(0, 6))
        ttk.Label(toolbar, text="主图").pack(side="left")
        ttk.Label(toolbar, textvariable=self.status_var).pack(side="right")
        self.chart = tk.Canvas(self.center, bg="white", highlightthickness=1, highlightbackground="#c8cdd2")
        self.chart.pack(fill="both", expand=True)
        self.chart.bind("<Configure>", lambda _event: self._draw_chart())

    def _build_right(self) -> None:
        summary_frame = ttk.LabelFrame(self.right, text="摘要", padding=8)
        summary_frame.pack(fill="both", expand=True)
        self.summary_text = tk.Text(summary_frame, height=28, wrap="word", borderwidth=0)
        self.summary_text.pack(fill="both", expand=True)
        self.summary_text.configure(state="disabled")

    def _choose_pathfinder_directory(self) -> None:
        initial = self._default_pathfinder_directory()
        selected = filedialog.askdirectory(title="选择 Pathfinder 结果目录", initialdir=str(initial))
        if not selected:
            return
        try:
            self.load_pathfinder_directory(Path(selected))
        except Exception as exc:
            self.status_var.set(str(exc))
            messagebox.showerror("Pathfinder 结果读取失败", str(exc))

    def _default_pathfinder_directory(self) -> Path:
        if DEFAULT_PATHFINDER_DIR.exists():
            return DEFAULT_PATHFINDER_DIR
        if FALLBACK_PATHFINDER_DIR.exists():
            return FALLBACK_PATHFINDER_DIR
        return Path.home()

    def _use_current_result(self) -> None:
        if not self.current_context:
            self.status_var.set("当前还没有 NTCA 仿真结果")
            return
        self.set_current_result(
            self.current_context["scenario"],
            self.current_context["plan"],
            self.current_context["result"],
            engine=str(self.current_context["engine"]),
            seconds_per_step=float(self.current_context["seconds_per_step"]),
            source_agents=str(self.current_context.get("source_agents") or ""),
        )

    def _load_ntca_directory(self) -> None:
        initial = ROOT / "references" / "ntca-runs"
        selected = filedialog.askdirectory(title="加载 NTCA 结果目录", initialdir=str(initial if initial.exists() else ROOT))
        if not selected:
            return
        try:
            run = load_ntca_result_directory(Path(selected))
            self._store_run(run)
            self.ntca_status_var.set(f"已加载 {Path(selected).name}")
            self.status_var.set("已加载 NTCA CSV 结果")
            self.redraw_chart()
        except Exception as exc:
            self.status_var.set(str(exc))
            messagebox.showerror("NTCA 结果读取失败", str(exc))

    def _export_current_result(self) -> None:
        if not self.current_context:
            self.status_var.set("当前还没有 NTCA 仿真结果")
            return
        initial = ROOT / "references" / "ntca-runs"
        initial.mkdir(parents=True, exist_ok=True)
        selected = filedialog.askdirectory(title="选择 NTCA 结果导出目录", initialdir=str(initial))
        if not selected:
            return
        try:
            scenario = self.current_context["scenario"]
            run_dir = export_ntca_result(
                self.current_context["result"],
                float(self.current_context["seconds_per_step"]),
                scenario_name=str(getattr(scenario, "name", "scenario")),
                engine=str(self.current_context["engine"]),
                output_root=Path(selected),
                scenario_path=None,
                source_agents=str(self.current_context.get("source_agents") or ""),
                plan=self.current_context.get("plan"),
                compiled=getattr(scenario, "compiled", None),
            )
            self.status_var.set(f"已导出: {run_dir}")
        except Exception as exc:
            self.status_var.set(str(exc))
            messagebox.showerror("NTCA 结果导出失败", str(exc))

    def _run_engine(self, engine: str) -> None:
        if self.run_engine_callback is None:
            self.status_var.set("当前窗口没有运行回调")
            return
        try:
            self.status_var.set(f"正在运行 {engine}...")
            self.update_idletasks()
            self.run_engine_callback(engine)
            self.status_var.set(f"{source_label(source_id_for_engine(engine))} 已加入对比")
        except Exception as exc:
            self.status_var.set(str(exc))
            messagebox.showerror("对比运行失败", str(exc))

    def _selected_runs(self) -> list[EvacRunData]:
        out: list[EvacRunData] = []
        for source in SOURCE_ORDER:
            if self.source_vars[source].get() and source in self.runs:
                out.append(self.runs[source])
        return out

    def _on_component_mode_changed(self) -> None:
        self._refresh_component_choices()
        self.redraw_chart()

    def _refresh_component_choices(self) -> None:
        if not hasattr(self, "component_combo"):
            return
        mode = self.component_mode_var.get()
        labels: set[str] = set()
        for run in self.runs.values():
            for component in run.components.values():
                if mode == "block":
                    if component.component_type == "ntca_block":
                        labels.add(component.label)
                elif component.component_type in {"pathfinder_room", "ntca_room"}:
                    labels.add(component.label)
        values = sorted(labels)
        self.component_combo.configure(values=values)
        if values and self.component_var.get() not in values:
            self.component_var.set(values[0])
        elif not values:
            self.component_var.set("")

    def _selected_component_series(self) -> list[CurveSeries]:
        selected = self.component_var.get()
        if not selected:
            return []
        mode = self.component_mode_var.get()
        metric = self.component_metric_var.get()
        out: list[CurveSeries] = []
        for run in self._selected_runs():
            for component in run.components.values():
                if component.label != selected:
                    continue
                if mode == "block" and component.component_type != "ntca_block":
                    continue
                if mode != "block" and component.component_type not in {"pathfinder_room", "ntca_room"}:
                    continue
                series = component_series_for_metric(component, metric)
                if series is None:
                    continue
                out.append(CurveSeries(
                    label=f"{source_label(run.source)} {component.label}",
                    source=series.source,
                    metric=series.metric,
                    times=series.times,
                    values=series.values,
                    color=series.color,
                    style=series.style,
                ))
                break
        return out

    def _chart_series(self) -> tuple[list[CurveSeries], str]:
        if self.analysis_var.get() == "component":
            metric = self.component_metric_var.get()
            label = "density" if metric == "density" else "persons"
            return self._selected_component_series(), label
        metric = self.metric_var.get()
        label = "persons/s" if metric == "flow" else "persons"
        return [series_for_metric(run, metric) for run in self._selected_runs()], label

    def _draw_chart(self) -> None:
        canvas = self.chart
        canvas.delete("all")
        width = max(1, canvas.winfo_width())
        height = max(1, canvas.winfo_height())
        series_list, y_label = self._chart_series()
        if not series_list:
            message = "请选择或加载对比数据"
            if self.analysis_var.get() == "component":
                message = "请选择房间 / Block，或加载包含局部统计的结果"
            canvas.create_text(width / 2, height / 2, text=message, fill="#667085")
            return

        left, right, top, bottom = 58, 18, 20, 44
        plot_w = max(1, width - left - right)
        plot_h = max(1, height - top - bottom)
        max_time = max((max(series.times) for series in series_list if series.times), default=1.0)
        max_value = max((max(series.values) for series in series_list if series.values), default=1.0)
        max_time = max(1.0, max_time)
        max_value = max(1.0, max_value)

        canvas.create_line(left, top, left, top + plot_h, fill="#89919c")
        canvas.create_line(left, top + plot_h, left + plot_w, top + plot_h, fill="#89919c")
        for tick in range(6):
            x = left + plot_w * tick / 5
            time_value = max_time * tick / 5
            canvas.create_line(x, top + plot_h, x, top + plot_h + 4, fill="#89919c")
            canvas.create_text(x, top + plot_h + 18, text=f"{time_value:.0f}", fill="#475467", font=("TkDefaultFont", 8))
            y = top + plot_h - plot_h * tick / 5
            value = max_value * tick / 5
            canvas.create_line(left - 4, y, left, y, fill="#89919c")
            canvas.create_text(left - 8, y, text=f"{value:.0f}", anchor="e", fill="#475467", font=("TkDefaultFont", 8))

        canvas.create_text(left + plot_w / 2, height - 10, text="time(s)", fill="#475467")
        canvas.create_text(18, top + plot_h / 2, text=y_label, fill="#475467", angle=90)

        legend_x = left + 8
        legend_y = top + 8
        for index, series in enumerate(series_list):
            points: list[float] = []
            for time_value, value in zip(series.times, series.values):
                x = left + (time_value / max_time) * plot_w
                y = top + plot_h - (value / max_value) * plot_h
                points.extend([x, y])
            if len(points) >= 4:
                dash = (6, 4) if series.style == "dash" else None
                canvas.create_line(*points, fill=series.color, width=2, dash=dash)
            y = legend_y + index * 18
            canvas.create_line(legend_x, y, legend_x + 22, y, fill=series.color, width=2, dash=(6, 4) if series.style == "dash" else None)
            canvas.create_text(legend_x + 28, y, text=series.label, anchor="w", fill="#344054")

    def _update_summary(self) -> None:
        lines: list[str] = []
        if self.analysis_var.get() == "component":
            lines.extend(self._component_summary_lines())
            self.summary_text.configure(state="normal")
            self.summary_text.delete("1.0", "end")
            self.summary_text.insert("1.0", "\n".join(lines).strip() or "暂无数据")
            self.summary_text.configure(state="disabled")
            return

        metric_label = "Exited (Total)" if self.metric_var.get() == "exited" else "Remaining (Total)"
        if self.metric_var.get() == "flow":
            metric_label = "Flow rate"
        lines.append(f"当前指标: {metric_label}")
        lines.append("")
        for source in SOURCE_ORDER:
            run = self.runs.get(source)
            if run is None:
                continue
            total = "-" if run.summary.total_evac_time is None else f"{run.summary.total_evac_time:.2f}s"
            lines.append(f"{source_label(source)}")
            lines.append(f"  初始人数: {run.summary.initial_count}")
            lines.append(f"  总疏散时间: {total}")
            if run.rooms_csv:
                lines.append(f"  rooms: {run.rooms_csv.name}")
            lines.append("")

        reference = self.runs.get("pathfinder")
        if reference is not None:
            for source in ("python_ntca", "c_ntca", "c_traditional_ca"):
                candidate = self.runs.get(source)
                if candidate is None or not self.source_vars[source].get():
                    continue
                metrics = compare_runs(reference, candidate, self.metric_var.get())
                lines.append(f"{source_label(source)} vs Pathfinder")
                if self.error_vars["total"].get():
                    if metrics.total_time_diff is None:
                        lines.append("  总疏散时间差: -")
                    else:
                        percent = "" if metrics.total_time_diff_percent is None else f" / {metrics.total_time_diff_percent * 100:+.2f}%"
                        lines.append(f"  总疏散时间差: {metrics.total_time_diff:+.2f}s{percent}")
                if self.error_vars["mae"].get():
                    lines.append("  MAE: " + ("-" if metrics.mae is None else f"{metrics.mae:.2f} persons"))
                if self.error_vars["max"].get():
                    lines.append("  最大人数差: " + ("-" if metrics.max_diff is None else f"{metrics.max_diff:.2f} persons"))
                if self.error_vars["rmse"].get():
                    lines.append("  RMSE: " + ("-" if metrics.rmse is None else f"{metrics.rmse:.2f} persons"))
                lines.append(f"  对齐点数: {metrics.compared_points}")
                for warning in metrics.warnings:
                    lines.append(f"  warning: {warning}")
                lines.append("")
        elif any(source in self.runs for source in ("python_ntca", "c_ntca", "c_traditional_ca")):
            lines.append("选择 Pathfinder 结果目录后显示误差数字。")

        self.summary_text.configure(state="normal")
        self.summary_text.delete("1.0", "end")
        self.summary_text.insert("1.0", "\n".join(lines).strip() or "暂无数据")
        self.summary_text.configure(state="disabled")

    def _component_summary_lines(self) -> list[str]:
        lines: list[str] = []
        label = self.component_var.get() or "-"
        metric = self.component_metric_var.get()
        metric_label = "密度 Density" if metric == "density" else "人数 Occupancy"
        lines.append(f"当前对象: {label}")
        lines.append(f"当前指标: {metric_label}")
        lines.append("")

        series_by_source: dict[str, CurveSeries] = {}
        for series in self._selected_component_series():
            series_by_source[series.source] = series
            peak = peak_value(series)
            cleared = clear_time(series)
            lines.append(source_label(series.source))
            if peak is None:
                lines.append("  无可用局部序列")
            else:
                lines.append(f"  峰值: {peak[0]:.2f} @ {peak[1]:.2f}s")
                lines.append("  清空时间: " + ("-" if cleared is None else f"{cleared:.2f}s"))
            lines.append("")

        reference = series_by_source.get("pathfinder")
        if reference is not None:
            for source in ("python_ntca", "c_ntca", "c_traditional_ca"):
                candidate = series_by_source.get(source)
                if candidate is None:
                    continue
                mae = _series_mae(reference, candidate)
                peak_diff = _peak_diff(reference, candidate)
                clear_diff = _clear_diff(reference, candidate)
                lines.append(f"{source_label(source)} vs Pathfinder")
                lines.append("  局部 MAE: " + ("-" if mae is None else f"{mae:.2f}"))
                lines.append("  峰值差: " + ("-" if peak_diff is None else f"{peak_diff:+.2f}"))
                lines.append("  清空时间差: " + ("-" if clear_diff is None else f"{clear_diff:+.2f}s"))
                lines.append("")
        elif any(series.source != "pathfinder" for series in series_by_source.values()):
            lines.append("没有可匹配的 Pathfinder room，当前只显示 NTCA 局部诊断。")
        return lines


def _series_mae(reference: CurveSeries, candidate: CurveSeries) -> float | None:
    if not reference.times or not candidate.times:
        return None
    diffs = [
        abs(interpolate_value(candidate.times, candidate.values, time_value) - value)
        for time_value, value in zip(reference.times, reference.values)
    ]
    return sum(diffs) / len(diffs) if diffs else None


def _peak_diff(reference: CurveSeries, candidate: CurveSeries) -> float | None:
    ref_peak = peak_value(reference)
    cand_peak = peak_value(candidate)
    if ref_peak is None or cand_peak is None:
        return None
    return cand_peak[0] - ref_peak[0]


def _clear_diff(reference: CurveSeries, candidate: CurveSeries) -> float | None:
    ref_clear = clear_time(reference)
    cand_clear = clear_time(candidate)
    if ref_clear is None or cand_clear is None:
        return None
    return cand_clear - ref_clear
