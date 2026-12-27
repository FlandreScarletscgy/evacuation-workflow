from __future__ import annotations

import tkinter as tk
from typing import Callable

from .launcher import ProgramBShellSpec


PanelFactory = Callable[..., object]

PROGRAM_B_DEFAULT_GEOMETRY = "1500x860"
PROGRAM_B_MIN_SIZE = (1500, 680)


class ProgramBApp(tk.Tk):
    """Separate shell for Program B's native result comparison panel."""

    def __init__(
        self,
        shell_spec: ProgramBShellSpec,
        panel_factory: PanelFactory | None = None,
    ) -> None:
        super().__init__()
        self.shell_spec = shell_spec
        self.title(shell_spec.title)
        self.geometry(PROGRAM_B_DEFAULT_GEOMETRY)
        self.minsize(*PROGRAM_B_MIN_SIZE)

        factory = panel_factory or _default_panel_factory()
        self.result_compare = factory(
            self,
            project_root=shell_spec.project_root,
        )
        self.result_compare.pack(fill="both", expand=True)


def create_program_b_app(
    shell_spec: ProgramBShellSpec,
    *,
    app_class=ProgramBApp,
    panel_factory: PanelFactory | object | None = None,
):
    return app_class(shell_spec, panel_factory=panel_factory)


def _default_panel_factory() -> PanelFactory:
    from .compare_panel import ProgramBResultComparePanel

    return ProgramBResultComparePanel
