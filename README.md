# Evacuation Workflow

Annotate Pathfinder floor plans, simulate pedestrian movement, and compare evacuation curves across models.

![Workflow](assets/workflow.png)

## Run locally

Use Python 3.11+ with Tk. Start from the repository root.

1. Run `python3 pf-evac/run.py`. Open the local editor on port 8330, import a Pathfinder TXT map, mark regions and connections, then export the annotated TXT.
2. Install the desktop suite in a virtual environment and build both engines. On Linux with GCC and OpenMP, run the following commands.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e ./ntca-evac-desktop
cd ntca-evac-desktop
mkdir -p c_engine/bin
for engine in ntca_c_engine ntca_traditional_ca; do
  gcc -O3 -fopenmp "c_engine/src/$engine.c" -o "c_engine/bin/${engine}_linux" -lm
done
python run_program_a.py
```

3. Load the annotated TXT in Program A. Run C-NTCA and conventional CA on the same scenario and save the results.
4. Run `python run_program_b.py` from the desktop directory. Select the simulation outputs and a Pathfinder results folder to compare cumulative exits, remaining occupants, and clearance times.

On Windows, use the MinGW-w64 build script in `c_engine` instead of the GCC loop.

## Optional 3D replay

![Two-floor replay with English labels](assets/replay-en.png)

The Vue and Three.js viewer runs separately on Linux. It requires Node.js 22.12+, npm, GCC, and a compiled scenario. From the repository root with the desktop environment active, run:

```sh
python compile_replay.py /path/to/annotated.txt
python ntca-evac-web/run.py
```

Open the local viewer on port 8340. Set `NTCA_WEB_SCENARIO` to use an existing compiled JSON file.

## Tests

From the desktop directory, install pytest and run the self-contained checks.

```sh
python -m pip install pytest
python -m pytest -q tests/test_scenario_file.py tests/test_program_a_export.py tests/test_program_a_parameters.py tests/test_program_b_results.py
```

Supply your own building plans and simulation outputs. Private case files, Pathfinder software, and packaged runtimes are excluded. Some integration tests require external fixtures.
