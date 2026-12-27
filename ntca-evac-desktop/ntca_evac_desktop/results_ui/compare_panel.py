from __future__ import annotations

import math
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .results import (
    PROGRAM_B_SOURCE_ORDER,
    CurveSeries,
    EvacRunData,
    component_labels,
    load_ntca_result_directory,
    load_pathfinder_run,
    selected_component_series,
    series_for_metric,
    source_label,
)


def ProgramBResultComparePanel(master, **kwargs):
    """Create Program B's native result-directory comparison panel."""
    return NativeProgramBResultComparePanel(master, **kwargs)


class NativeProgramBResultComparePanel(ttk.Frame):
    """Compare Pathfinder result folders with Program A's exported C result folders."""

    def __init__(self, master: tk.Misc, *, project_root: str | Path | None = None, **_kwargs) -> None:
        super().__init__(master, padding=8)
        self.project_root = Path(project_root) if project_root is not None else Path.cwd()
        self.runs: dict[str, EvacRunData] = {}

        self.status_var = tk.StringVar(value="加载 Pathfinder 和 NTCA 结果目录后开始对比")
        self.pathfinder_status_var = tk.StringVar(value="未选择")
        self.ntca_status_var = tk.StringVar(value="未加载")
        self.analysis_var = tk.StringVar(value="global")
        self.metric_var = tk.StringVar(value="exited")
        self.component_mode_var = tk.StringVar(value="room")
        self.component_var = tk.StringVar(value="")
        self.source_vars = {
            "pathfinder": tk.BooleanVar(value=True),
            "c_ntca": tk.BooleanVar(value=False),
            "c_traditional_ca": tk.BooleanVar(value=False),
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

    def load_pathfinder_directory(self, path: str | Path) -> None:
        run = load_pathfinder_run(path)
        self._store_run(run)
        self.pathfinder_status_var.set(f"{Path(path).name}: {run.summary.initial_count} 人")
        self.status_var.set("已加载 Pathfinder 结果")
        self.redraw_chart()

    def load_ntca_directory(self, path: str | Path) -> None:
        run = load_ntca_result_directory(path)
        self._store_run(run)
        self.ntca_status_var.set(f"{Path(path).name}: {source_label(run.source)}, {run.summary.initial_count} 人")
        self.status_var.set(f"已加载 {source_label(run.source)} 结果")
        self.redraw_chart()

    def redraw_chart(self) -> None:
        self._draw_chart()
        self._update_summary()

    def _store_run(self, run: EvacRunData) -> None:
        self.runs[run.source] = run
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
        ttk.Button(ntca, text="加载结果目录", command=self._choose_ntca_directory).pack(fill="x")
        ttk.Label(ntca, textvariable=self.ntca_status_var, wraplength=260).pack(fill="x", pady=(6, 0))

        sources = ttk.LabelFrame(content, text="显示曲线", padding=8)
        sources.pack(fill="x", pady=(0, 8))
        for source in PROGRAM_B_SOURCE_ORDER:
            ttk.Checkbutton(
                sources,
                text=source_label(source),
                variable=self.source_vars[source],
                command=self.redraw_chart,
            ).pack(anchor="w")

        domain = ttk.LabelFrame(content, text="统计范围", padding=8)
        domain.pack(fill="x", pady=(0, 8))
        ttk.Radiobutton(domain, text="全局", variable=self.analysis_var, value="global", command=self.redraw_chart).pack(anchor="w")
        ttk.Radiobutton(domain, text="房间 / Block", variable=self.analysis_var, value="component", command=self.redraw_chart).pack(anchor="w")

        components = ttk.LabelFrame(content, text="房间 / Block", padding=8)
        components.pack(fill="x", pady=(0, 8))
        ttk.Radiobutton(components, text="房间结果", variable=self.component_mode_var, value="room", command=self._on_component_mode_changed).pack(anchor="w")
        ttk.Radiobutton(components, text="Block 结果", variable=self.component_mode_var, value="block", command=self._on_component_mode_changed).pack(anchor="w")
        self.component_combo = ttk.Combobox(components, textvariable=self.component_var, state="readonly", values=[])
        self.component_combo.pack(fill="x", pady=(6, 0))
        self.component_combo.bind("<<ComboboxSelected>>", lambda _event: self.redraw_chart())

        metrics = ttk.LabelFrame(content, text="全局数据", padding=8)
        metrics.pack(fill="x", pady=(0, 8))
        ttk.Radiobutton(metrics, text="累计疏散人数 Exited (Total)", variable=self.metric_var, value="exited", command=self.redraw_chart).pack(anchor="w")
        ttk.Radiobutton(metrics, text="剩余总人数 Remaining (Total)", variable=self.metric_var, value="remaining", command=self.redraw_chart).pack(anchor="w")

    def _build_chart(self) -> None:
        toolbar = ttk.Frame(self.center)
        toolbar.pack(fill="x", pady=(0, 6))
        ttk.Label(toolbar, text="曲线图").pack(side="left")
        ttk.Label(toolbar, textvariable=self.status_var).pack(side="right")
        self.chart = tk.Canvas(self.center, bg="white", highlightthickness=1, highlightbackground="#c8cdd2")
        self.chart.pack(fill="both", expand=True)
        self.chart.bind("<Configure>", lambda _event: self._draw_chart())

    def _build_right(self) -> None:
        summary = ttk.LabelFrame(self.right, text="摘要", padding=8)
        summary.pack(fill="both", expand=True)
        self.summary_text = tk.Text(summary, height=28, wrap="word", borderwidth=0)
        self.summary_text.pack(fill="both", expand=True)
        self.summary_text.configure(state="disabled")

    def _choose_pathfinder_directory(self) -> None:
        selected = filedialog.askdirectory(
            title="选择 Pathfinder 结果目录",
            initialdir=str(self._default_pathfinder_directory()),
        )
        if not selected:
            return
        try:
            self.load_pathfinder_directory(selected)
        except Exception as exc:
            self.status_var.set(str(exc))
            messagebox.showerror("Pathfinder 结果读取失败", str(exc))

    def _choose_ntca_directory(self) -> None:
        initial = self._default_ntca_results_directory()
        selected = filedialog.askdirectory(
            title="选择 NTCA 结果目录",
            initialdir=str(initial),
        )
        if not selected:
            return
        try:
            self.load_ntca_directory(selected)
        except Exception as exc:
            self.status_var.set(str(exc))
            messagebox.showerror("NTCA 结果读取失败", str(exc))

    def _default_pathfinder_directory(self) -> Path:
        candidate = self.project_root / "references" / "pathfinder-runs" / "一教1000人"
        return candidate if candidate.exists() else self.project_root

    def _default_ntca_results_directory(self) -> Path:
        candidate = self.project_root / "results"
        candidate.mkdir(parents=True, exist_ok=True)
        return candidate

    def _selected_runs(self) -> list[EvacRunData]:
        return [
            self.runs[source]
            for source in PROGRAM_B_SOURCE_ORDER
            if self.source_vars[source].get() and source in self.runs
        ]

    def _on_component_mode_changed(self) -> None:
        self._refresh_component_choices()
        self.redraw_chart()

    def _refresh_component_choices(self) -> None:
        if not hasattr(self, "component_combo"):
            return
        values = component_labels(self.runs.values(), self.component_mode_var.get())
        self.component_combo.configure(values=values)
        if values and self.component_var.get() not in values:
            self.component_var.set(values[0])
        elif not values:
            self.component_var.set("")

    def _selected_component_series(self) -> list[CurveSeries]:
        return selected_component_series(
            self._selected_runs(),
            selected_label=self.component_var.get(),
            mode=self.component_mode_var.get(),
        )

    def _chart_series(self) -> tuple[list[CurveSeries], str]:
        if self.analysis_var.get() == "component":
            return self._selected_component_series(), "persons"
        metric = self.metric_var.get()
        return [series_for_metric(run, metric) for run in self._selected_runs()], "persons"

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

        for tick in range(6):
            x = left + plot_w * tick / 5
            y = top + plot_h - plot_h * tick / 5
            if tick:
                canvas.create_line(x, top, x, top + plot_h, fill="#eef1f4")
                canvas.create_line(left, y, left + plot_w, y, fill="#eef1f4")

        canvas.create_line(left, top, left, top + plot_h, fill="#89919c")
        canvas.create_line(left, top + plot_h, left + plot_w, top + plot_h, fill="#89919c")
        for tick in range(6):
            x = left + plot_w * tick / 5
            y = top + plot_h - plot_h * tick / 5
            canvas.create_line(x, top + plot_h, x, top + plot_h + 4, fill="#89919c")
            canvas.create_text(x, top + plot_h + 18, text=f"{max_time * tick / 5:.0f}", fill="#475467", font=("TkDefaultFont", 8))
            canvas.create_line(left - 4, y, left, y, fill="#89919c")
            canvas.create_text(left - 8, y, text=f"{max_value * tick / 5:.0f}", anchor="e", fill="#475467", font=("TkDefaultFont", 8))

        canvas.create_text(left + plot_w / 2, height - 10, text="time(s)", fill="#475467")
        canvas.create_text(18, top + plot_h / 2, text=y_label, fill="#475467", angle=90)

        legend_x = left + 8
        legend_y = top + 8
        for index, series in enumerate(series_list):
            raw_points = _chart_points(series, left, top, plot_w, plot_h, max_time, max_value)
            dash = (6, 4) if series.style == "dash" else None
            if len(raw_points) == 1:
                x, y = raw_points[0]
                canvas.create_oval(x - 3, y - 3, x + 3, y + 3, fill=series.color, outline="")
            elif len(raw_points) >= 2:
                canvas.create_line(
                    *_flatten_points(_step_points(raw_points)),
                    fill=series.color,
                    width=2,
                    dash=dash,
                )
            y = legend_y + index * 18
            canvas.create_line(legend_x, y, legend_x + 22, y, fill=series.color, width=2, dash=dash)
            canvas.create_text(legend_x + 28, y, text=series.label, anchor="w", fill="#344054")

    def _update_summary(self) -> None:
        lines = self._component_summary_lines() if self.analysis_var.get() == "component" else self._global_summary_lines()
        self.summary_text.configure(state="normal")
        self.summary_text.delete("1.0", "end")
        self.summary_text.insert("1.0", "\n".join(lines).strip() or "暂无数据")
        self.summary_text.configure(state="disabled")

    def _global_summary_lines(self) -> list[str]:
        metric_label = {
            "exited": "累计疏散人数 Exited (Total)",
            "remaining": "剩余总人数 Remaining (Total)",
        }.get(self.metric_var.get(), "累计疏散人数 Exited (Total)")
        lines = [f"当前数据: {metric_label}", ""]
        for source in PROGRAM_B_SOURCE_ORDER:
            run = self.runs.get(source)
            if run is None:
                continue
            total = "-" if run.summary.total_evac_time is None else f"{run.summary.total_evac_time:.2f}s"
            lines.extend([
                source_label(source),
                f"  初始人数: {run.summary.initial_count}",
                f"  总疏散时间: {total}",
                "",
            ])

        return lines

    def _component_summary_lines(self) -> list[str]:
        selected = self.component_var.get() or "-"
        mode_label = "Block 结果" if self.component_mode_var.get() == "block" else "房间结果"
        lines = [f"当前对象: {selected}", f"对象类型: {mode_label}", "当前数据: 人数 Occupant Count", ""]
        series_list = self._selected_component_series()
        lines.append("显示曲线:")
        if not series_list:
            lines.append("  无可用局部序列")
        for series in series_list:
            lines.append(f"  {series.label}")
        lines.append("")

        if "pathfinder" not in {series.source for series in series_list} and any(
            series.source != "pathfinder" for series in series_list
        ):
            lines.append("未匹配到 Pathfinder 房间，当前只显示已加载结果。")
        return lines


def _chart_points(
    series: CurveSeries,
    left: float,
    top: float,
    plot_w: float,
    plot_h: float,
    max_time: float,
    max_value: float,
) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    if max_time <= 0 or max_value <= 0:
        return points
    for time_value, value in zip(series.times, series.values):
        if not math.isfinite(time_value) or not math.isfinite(value):
            continue
        x = left + (time_value / max_time) * plot_w
        y = top + plot_h - (value / max_value) * plot_h
        points.append((x, y))
    return points


def _step_points(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if len(points) <= 1:
        return list(points)
    stepped = [points[0]]
    previous_y = points[0][1]
    for x, y in points[1:]:
        stepped.append((x, previous_y))
        stepped.append((x, y))
        previous_y = y
    return stepped


def _flatten_points(points: list[tuple[float, float]]) -> list[float]:
    flat: list[float] = []
    for x, y in points:
        flat.extend([x, y])
    return flat
