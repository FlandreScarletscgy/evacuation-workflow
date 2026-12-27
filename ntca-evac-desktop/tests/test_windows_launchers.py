from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_run_bat_is_simple_program_a_b_menu() -> None:
    text = (ROOT / "run.bat").read_text(encoding="utf-8")

    assert "run_program_a.py" in text
    assert "run_program_b.py" in text
    assert "tools\\package_self_check.py" not in text
    assert "1. Simulation" in text
    assert "2. Results" in text
    assert "Program A -" not in text
    assert "Program B -" not in text
    assert "self-check" not in text.lower()
    assert "check_runtime.bat" in text
    assert "runtime\\python.exe" in text


def test_windows_compatibility_launchers_remain_available() -> None:
    bat = (ROOT / "run_windows.bat").read_text(encoding="utf-8")
    ps1 = (ROOT / "run_windows.ps1").read_text(encoding="utf-8")

    assert "run_program_a.py" in bat
    assert "run_program_a.py" in ps1
    assert "check_runtime.bat" in bat
    assert "check_runtime.bat" in ps1
    assert "runtime\\python.exe" in bat
    assert "runtime\\python.exe" in ps1


def test_runtime_check_uses_prebuilt_python_and_dependencies() -> None:
    text = (ROOT / "check_runtime.bat").read_text(encoding="utf-8")

    assert "runtime\\python.exe" in text
    assert "runtime\\DLLs\\_tkinter.pyd" in text
    assert "import jsonschema, numpy, pydantic, tkinter" in text
    assert "python-3.12.10-amd64.exe" not in text
    assert "pip install" not in text
    assert "pause" in text
