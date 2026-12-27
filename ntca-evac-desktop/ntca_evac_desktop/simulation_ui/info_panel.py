from __future__ import annotations

try:
    from ntca_gui.info_panel import InfoPanel
except ModuleNotFoundError:
    class InfoPanel:
        pass


class ProgramAInfoPanel(InfoPanel):
    GROUPS = (
        ("场景", (
            ("scenario", "场景"),
            ("grid_size", "格子尺寸"),
        )),
        ("仿真", (
            ("initial", "初始人数"),
            ("step", "当前步"),
            ("evacuated", "已疏散"),
            ("active", "剩余人数"),
            ("buffered", "边界等待"),
            ("evac_seconds", "疏散秒数"),
        )),
        ("计算", (
            ("engine", "引擎"),
            ("workers", "线程"),
            ("compute", "计算秒数"),
        )),
    )
