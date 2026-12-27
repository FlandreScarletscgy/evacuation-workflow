"""Evacuation result loading, comparison, and export interface."""

from .app import ProgramBApp as ResultsApp, create_program_b_app as create_results_app

__all__ = ["ResultsApp", "create_results_app"]
