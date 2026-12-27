from __future__ import annotations

import os
import tkinter as tk
from tkinter import ttk


class ControlPanel(ttk.Frame):
    def __init__(self, master: tk.Misc, callbacks: dict[str, object]) -> None:
        super().__init__(master, padding=(10, 8))
        self.callbacks = callbacks
        self.cpu_count = max(1, os.cpu_count() or 1)
        self._updating_timeline = False

        self.count_var = tk.StringVar(value="80")
        self.seed_var = tk.StringVar(value="7")
        self.max_steps_var = tk.StringVar(value="5000")
        self.grid_size_var = tk.StringVar(value="0.5")
        self.seconds_var = tk.StringVar(value="1.0")
        self.speed_var = tk.StringVar(value="8")
        self.workers_var = tk.StringVar(value="Auto")
        self.engine_var = tk.StringVar(value="Python")
        self.timeline_var = tk.DoubleVar(value=0.0)
        self.timeline_text = tk.StringVar(value="0 / 0")
        worker_limit = min(self.cpu_count, 32)
        self.worker_values = ("Auto",) + tuple(str(n) for n in range(1, worker_limit + 1))
        self.engine_values = ("Python", "C-NTCA", "C-传统CA")

        ttk.Button(self, text="加载场景", command=self._call("load")).grid(row=0, column=0, sticky="ew", padx=3)
        ttk.Button(self, text="重新计算", command=self._call("reset")).grid(row=0, column=1, sticky="ew", padx=3)
        ttk.Button(self, text="单步", command=self._call("step")).grid(row=0, column=2, sticky="ew", padx=3)
        ttk.Button(self, text="运行 / 暂停", command=self._call("run_pause")).grid(row=0, column=3, sticky="ew", padx=3)

        self._labeled_entry("人数", self.count_var, 1, 0)
        self._labeled_entry("种子", self.seed_var, 1, 1)
        self._labeled_entry("最大步数", self.max_steps_var, 1, 2)
        self.grid_size_entry = self._labeled_entry("格子(m)", self.grid_size_var, 1, 3)
        self._labeled_entry("秒/步", self.seconds_var, 1, 4)
        self._labeled_entry("FPS", self.speed_var, 1, 5)
        self._labeled_combo(f"线程 ({self.cpu_count})", self.workers_var, self.worker_values, 1, 6)
        self._labeled_combo("引擎", self.engine_var, self.engine_values, 1, 7)

        ttk.Label(self, text="时间步").grid(row=2, column=0, sticky="w", padx=3, pady=(8, 0))
        self.timeline = ttk.Scale(
            self,
            from_=0,
            to=0,
            variable=self.timeline_var,
            command=self._on_timeline,
        )
        self.timeline.grid(row=2, column=1, columnspan=6, sticky="ew", padx=3, pady=(8, 0))
        ttk.Label(self, textvariable=self.timeline_text, width=12, anchor="e").grid(row=2, column=7, sticky="e", padx=3, pady=(8, 0))

        for col in range(8):
            self.columnconfigure(col, weight=1)

    def settings(self) -> dict[str, object]:
        grid_size = float(self.grid_size_var.get() or 0.5)
        if not (0.2 <= grid_size <= 5.0):
            raise ValueError("格子尺寸需在 0.2 到 5.0 之间")
        return {
            "count": max(0, int(float(self.count_var.get() or 0))),
            "seed": int(float(self.seed_var.get())) if self.seed_var.get().strip() else None,
            "max_steps": max(0, int(float(self.max_steps_var.get() or 0))),
            "grid_size": grid_size,
            "seconds_per_step": max(0.0, float(self.seconds_var.get() or 0.0)),
            "fps": max(1, int(float(self.speed_var.get() or 1))),
            "workers": None if self.workers_var.get() == "Auto" else int(self.workers_var.get()),
            "engine": self.engine_var.get(),
        }

    def set_settings(
        self,
        count: int | None,
        seed: int | None,
        max_steps: int,
        seconds_per_step: float,
        grid_size: float,
    ) -> None:
        self.count_var.set(str(80 if count is None else count))
        self.seed_var.set("" if seed is None else str(seed))
        self.max_steps_var.set(str(max_steps))
        self.seconds_var.set(str(seconds_per_step))
        self.grid_size_var.set(str(grid_size))

    def set_timeline(self, index: int, frame_count: int) -> None:
        self._updating_timeline = True
        upper = max(0, frame_count - 1)
        self.timeline.configure(to=upper)
        self.timeline_var.set(float(min(index, upper)))
        shown_index = index + 1 if frame_count else 0
        self.timeline_text.set(f"{shown_index} / {frame_count}")
        self._updating_timeline = False

    def set_grid_size_locked(self, locked: bool) -> None:
        if locked:
            self.grid_size_entry.state(["disabled"])
        else:
            self.grid_size_entry.state(["!disabled"])

    def _on_timeline(self, value: str) -> None:
        if self._updating_timeline:
            return
        callback = self.callbacks.get("timeline")
        if callback is not None:
            callback(int(round(float(value))))

    def _call(self, name: str):
        return self.callbacks[name]

    def _labeled_entry(
        self,
        label: str,
        variable: tk.StringVar,
        row: int,
        col: int,
    ) -> ttk.Entry:
        frame = ttk.Frame(self)
        frame.grid(row=row, column=col, sticky="ew", padx=3, pady=(8, 0))
        ttk.Label(frame, text=label).pack(anchor="w")
        entry = ttk.Entry(frame, textvariable=variable, width=10)
        entry.pack(fill="x")
        return entry

    def _labeled_combo(
        self,
        label: str,
        variable: tk.StringVar,
        values: tuple[str, ...],
        row: int,
        col: int,
    ) -> None:
        frame = ttk.Frame(self)
        frame.grid(row=row, column=col, sticky="ew", padx=3, pady=(8, 0))
        ttk.Label(frame, text=label).pack(anchor="w")
        ttk.Combobox(frame, textvariable=variable, values=values, width=10, state="readonly").pack(fill="x")
