from __future__ import annotations

from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("name", ("migrate_annotation_v2.py", "validate_scenario.py"))
def test_formal_tool_direct_script_entrypoint_bootstraps_project_imports(
    tmp_path: Path,
    name: str,
) -> None:
    completed = subprocess.run(
        [sys.executable, str(ROOT / "tools" / name), "--help"],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert "usage:" in completed.stdout
