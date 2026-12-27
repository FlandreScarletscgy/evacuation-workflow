from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
VENV = BACKEND / ".venv"
NATIVE_ENGINE = ROOT / "native" / "ntca_playback_engine"
NATIVE_BUILD = NATIVE_ENGINE / "build_linux.sh"
NATIVE_BINARY = NATIVE_ENGINE / "bin" / "ntca_c_playback_engine_linux"


def run(command: list[str], *, cwd: Path = ROOT) -> None:
    result = subprocess.run(command, cwd=str(cwd))
    if result.returncode != 0:
        raise SystemExit(result.returncode)


def venv_python() -> Path:
    return VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def ensure_environment(skip_install: bool) -> Path:
    python = venv_python()
    if not python.exists():
        run([sys.executable, "-m", "venv", str(VENV)])
    if not skip_install:
        run([str(python), "-m", "pip", "install", "-r", str(BACKEND / "requirements.txt")])
        run(["npm", "install"], cwd=FRONTEND)
    return python


def main() -> int:
    parser = argparse.ArgumentParser(description="Build and run the NTCA evacuation digital twin.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8340)
    parser.add_argument("--skip-install", action="store_true")
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--reload", action="store_true")
    args = parser.parse_args()

    python = ensure_environment(args.skip_install)
    if not args.skip_build:
        if os.name != "nt":
            run([str(NATIVE_BUILD)])
        run(["npm", "run", "build"], cwd=FRONTEND)
    if os.name != "nt" and not NATIVE_BINARY.is_file():
        raise SystemExit(
            f"missing native playback engine: {NATIVE_BINARY}; "
            "run without --skip-build"
        )

    command = [
        str(python),
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        args.host,
        "--port",
        str(args.port),
    ]
    if args.reload:
        command.append("--reload")
    return subprocess.call(command, cwd=str(BACKEND))


if __name__ == "__main__":
    raise SystemExit(main())
