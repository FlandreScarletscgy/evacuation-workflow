from __future__ import annotations

import tkinter as tk
from tkinter import ttk


class InfoPanel(ttk.Frame):
    GROUPS = (
        ("场景", (
            ("scenario", "场景"),
            ("grid_size", "格子尺寸"),
            ("blocks", "Block"),
            ("connectors", "ConnectGrid"),
            ("buffers", "BufferGrid"),
        )),
        ("仿真", (
            ("initial", "初始人数"),
            ("step", "当前步"),
            ("evacuated", "已疏散"),
            ("active", "活动中"),
            ("buffered", "缓冲中"),
            ("evac_steps", "疏散步数"),
            ("evac_seconds", "疏散秒数"),
        )),
        ("计算", (
            ("engine", "引擎"),
            ("cpu_threads", "本机线程"),
            ("workers", "仿真线程"),
            ("compute", "计算秒数"),
            ("max_buffered", "最大缓冲"),
            ("transfers", "缓冲转移"),
        )),
    )

    LAYER_GROUPS = (
        ("CA 层", (
            ("people", "人员"),
            ("obstacles", "障碍物"),
            ("block_bounds", "Block 边界"),
            ("grid", "格线"),
            ("block_labels", "Block 名称"),
        )),
        ("交换层", (
            ("connectors", "ConnectGrid 格点"),
        )),
        ("拓扑层", (
            ("nodes", "拓扑节点"),
            ("edges", "拓扑边"),
        )),
    )

    LEGEND = (
        ("可通行元胞", "#ffffff"),
        ("障碍物", "#151515"),
        ("人员", "#ff0000"),
        ("ConnectGrid 格点", "#b7d6a3"),
        ("拓扑边", "#6d7680"),
        ("连接节点", "#ed7d31"),
        ("出口节点", "#00b050"),
        ("其他节点", "#0000ff"),
    )

    def __init__(self, master: tk.Misc, layer_callback=None, floor_callback=None) -> None:
        super().__init__(master)
        self.layer_callback = layer_callback
        self.floor_callback = floor_callback
        self.values: dict[str, tk.StringVar] = {}
        self.layer_vars: dict[str, tk.BooleanVar] = {}
        self.floor_var = tk.StringVar(value="全部")
        self.floor_lookup = {"全部": "all"}
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.content = ttk.Frame(self.canvas)
        self.window_id = self.canvas.create_window((0, 0), window=self.content, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")
        self.content.bind("<Configure>", self._on_content_configured)
        self.canvas.bind("<Configure>", self._on_canvas_configured)

        for title, fields in self.GROUPS:
            group = ttk.LabelFrame(self.content, text=title, padding=8)
            group.pack(fill="x", pady=(0, 8))
            for row, (key, label) in enumerate(fields):
                ttk.Label(group, text=label).grid(row=row, column=0, sticky="w", pady=2)
                value = tk.StringVar(value="-")
                self.values[key] = value
                ttk.Label(group, textvariable=value).grid(row=row, column=1, sticky="e", pady=2)
            group.columnconfigure(1, weight=1)

        self._build_legend()
        self._build_floor_selector()
        self._build_layers()

    def update_info(self, values: dict[str, object]) -> None:
        for key, value in values.items():
            if key in self.values:
                self.values[key].set(str(value))

    def layer_values(self) -> dict[str, bool]:
        return {key: bool(var.get()) for key, var in self.layer_vars.items()}

    def current_floor_id(self) -> str:
        return self.floor_lookup.get(self.floor_var.get(), "all")

    def set_floor_options(self, options: list[tuple[str, str]]) -> None:
        values = [(floor_id, label) for floor_id, label in options] or [("all", "全部")]
        self.floor_lookup = {label: floor_id for floor_id, label in values}
        labels = [label for _floor_id, label in values]
        self.floor_combo.configure(values=labels)
        if self.floor_var.get() not in self.floor_lookup or self.current_floor_id() == "all":
            self.floor_var.set(labels[1] if len(labels) > 1 else labels[0])
        self._floor_changed()

    def _build_legend(self) -> None:
        frame = ttk.LabelFrame(self.content, text="图例", padding=8)
        frame.pack(fill="x", pady=(0, 8))
        for row, (label, color) in enumerate(self.LEGEND):
            swatch = tk.Canvas(frame, width=18, height=14, highlightthickness=0)
            swatch.grid(row=row, column=0, sticky="w", pady=2)
            swatch.create_rectangle(2, 2, 16, 12, fill=color, outline="#777777")
            ttk.Label(frame, text=label).grid(row=row, column=1, sticky="w", padx=(6, 0), pady=2)
        frame.columnconfigure(1, weight=1)

    def _build_floor_selector(self) -> None:
        frame = ttk.LabelFrame(self.content, text="楼层", padding=8)
        frame.pack(fill="x", pady=(0, 8))
        self.floor_combo = ttk.Combobox(
            frame,
            textvariable=self.floor_var,
            values=("全部",),
            state="readonly",
        )
        self.floor_combo.pack(fill="x")
        self.floor_combo.bind("<<ComboboxSelected>>", lambda _event: self._floor_changed())

    def _floor_changed(self) -> None:
        if self.floor_callback is not None:
            self.floor_callback(self.current_floor_id())

    def _build_layers(self) -> None:
        frame = ttk.LabelFrame(self.content, text="图层", padding=8)
        frame.pack(fill="x")
        defaults = {
            "people": True,
            "obstacles": True,
            "connectors": False,
            "nodes": False,
            "edges": False,
            "block_bounds": False,
            "block_labels": False,
            "grid": False,
        }
        row = 0
        for title, layers in self.LAYER_GROUPS:
            ttk.Label(frame, text=title).grid(row=row, column=0, sticky="w", pady=(6 if row else 0, 2))
            row += 1
            for key, label in layers:
                var = tk.BooleanVar(value=defaults[key])
                self.layer_vars[key] = var
                ttk.Checkbutton(
                    frame,
                    text=label,
                    variable=var,
                    command=self._layers_changed,
                ).grid(row=row, column=0, sticky="w", padx=(12, 0), pady=1)
                row += 1

    def _layers_changed(self) -> None:
        if self.layer_callback is not None:
            self.layer_callback(self.layer_values())

    def _on_content_configured(self, _event) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configured(self, event) -> None:
        self.canvas.itemconfigure(self.window_id, width=event.width)
