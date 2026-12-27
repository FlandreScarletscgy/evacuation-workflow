from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import webbrowser


ROOT = Path(__file__).resolve().parent
BACKEND_DIR = ROOT / "backend"
VENV_DIR = ROOT / ".venv"


def _venv_python() -> Path:
    if os.name == "nt":
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def _run(command: list[str], *, cwd: Path | None = None) -> None:
    result = subprocess.run(command, cwd=str(cwd or ROOT))
    if result.returncode != 0:
        raise SystemExit(result.returncode)


def _ensure_venv() -> Path:
    python = _venv_python()
    if python.exists():
        return python

    print("Creating local Python virtual environment...")
    _run([sys.executable, "-m", "venv", str(VENV_DIR)])
    return python


def _install_requirements(python: Path) -> None:
    print("Installing/checking Python dependencies...")
    _run([str(python), "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")])
    shared_project = ROOT.parent / "ntca-evac-desktop"
    if shared_project.is_dir():
        _run([str(python), "-m", "pip", "install", "-e", str(shared_project)])


def _open_browser_later(url: str) -> None:
    def open_browser() -> None:
        time.sleep(1.2)
        webbrowser.open(url)

    threading.Thread(target=open_browser, daemon=True).start()


def main() -> int:
    parser = argparse.ArgumentParser(description="Start the pf-evac local web app.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=os.environ.get("PF_EVAC_PORT", "8330"))
    parser.add_argument("--reload", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--skip-install", action="store_true")
    args = parser.parse_args()

    python = _ensure_venv()
    if not args.skip_install:
        _install_requirements(python)

    url = f"http://{args.host}:{args.port}/"
    print()
    print(f"Starting pf-evac at {url}")
    print("Keep this window open while using the app.")
    print()
    if not args.no_browser:
        _open_browser_later(url)

    command = [
        str(python),
        "-m",
        "uvicorn",
        "api.server:app",
        "--host",
        args.host,
        "--port",
        str(args.port),
    ]
    if args.reload:
        command.append("--reload")
    return subprocess.call(command, cwd=str(BACKEND_DIR))


if __name__ == "__main__":
    raise SystemExit(main())
