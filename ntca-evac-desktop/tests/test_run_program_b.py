from __future__ import annotations

import importlib.util
from pathlib import Path


def _load_entry_module():
    path = Path(__file__).resolve().parents[1] / "run_program_b.py"
    spec = importlib.util.spec_from_file_location("run_program_b_under_test", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_run_program_b_entrypoint_delegates_to_launcher() -> None:
    module = _load_entry_module()
    calls = []

    def fake_launch_program_b():
        calls.append(True)
        return 19

    module.launch_program_b = fake_launch_program_b

    assert module.main() == 19
    assert calls == [True]
