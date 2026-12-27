from __future__ import annotations

from pathlib import Path
import subprocess
import tempfile

from app.c_playback_runner import _write_c_plan
from app.main import adapter, settings
from ntca_core.ca_simulation import spawn_parallel_random


def _run_with_frames(executable: Path, plan_path: Path, frames_path: Path) -> str:
    completed = subprocess.run(
        [
            str(executable),
            str(plan_path),
            "1",
            "--samples",
            "1",
            "--warmup",
            "0",
            "--frames",
            str(frames_path),
        ],
        text=True,
        capture_output=True,
        check=True,
    )
    return completed.stdout


def _physical_frame_records(path: Path) -> list[str]:
    records: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("step "):
            records.append(line.split(" tracks ", 1)[0])
        elif line.startswith("summary "):
            # Runtime seconds vary; all simulation-state summary fields must not.
            records.append(" ".join(line.split()[:-1]))
    return records


def _state_summary(stdout: str) -> str:
    line = next(
        line for line in stdout.splitlines() if line.startswith("threads=")
    )
    values = {
        token.split("=", 1)[0]: token.split("=", 1)[1]
        for token in line.split()
        if "=" in token
    }
    keys = (
        "steps",
        "evac",
        "evacuated",
        "active",
        "transfers",
        "dispatched",
        "max_buffered",
    )
    return " ".join(f"{key}={values[key]}" for key in keys)


def test_local_frames_v2_is_output_only_equivalent_to_frozen_c_v1() -> None:
    agents = spawn_parallel_random(adapter.plan, 493, 17)
    id_to_cell = tuple(sorted(adapter.plan.cells))
    cell_to_id = {key: index for index, key in enumerate(id_to_cell)}

    with tempfile.TemporaryDirectory(prefix="ntca_v1_v2_parity_") as tmp:
        directory = Path(tmp)
        plan_path = directory / "plan.txt"
        v1_frames_path = directory / "frames-v1.txt"
        v2_frames_path = directory / "frames-v2.txt"
        _write_c_plan(
            adapter.plan,
            agents,
            500,
            plan_path,
            id_to_cell,
            cell_to_id,
        )
        reference_engine = (
            settings.ntca_root
            / "c_engine"
            / "bin"
            / "ntca_c_engine_linux"
        )
        v1_stdout = _run_with_frames(
            reference_engine,
            plan_path,
            v1_frames_path,
        )
        v2_stdout = _run_with_frames(
            adapter.c_engine_path,
            plan_path,
            v2_frames_path,
        )

        assert v1_frames_path.read_text(encoding="utf-8").startswith(
            "# ntca c frames v1 "
        )
        assert v2_frames_path.read_text(encoding="utf-8").startswith(
            "# ntca c frames v2 "
        )
        assert _physical_frame_records(v2_frames_path) == _physical_frame_records(
            v1_frames_path
        )
        assert _state_summary(v2_stdout) == _state_summary(v1_stdout)
