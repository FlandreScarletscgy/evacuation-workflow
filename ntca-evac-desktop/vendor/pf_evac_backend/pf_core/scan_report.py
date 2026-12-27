"""Export helpers for parallel scan experiment artifacts."""
from __future__ import annotations

import csv
import json
from io import StringIO
from pathlib import Path
from typing import Any


PARALLEL_SCAN_RUN_COLUMNS = (
    "count",
    "seed",
    "initial_count",
    "steps",
    "evac_time",
    "completed",
    "phase",
    "selected_model",
    "blocked_ratio",
    "peak_region_density",
    "peak_buffered",
    "queue_ratio",
    "total_moves",
    "total_blocked",
    "total_transfers",
    "compute_seconds",
    "compute_ms",
)


PARALLEL_SCAN_AGGREGATE_COLUMNS = (
    "count",
    "runs",
    "completed_runs",
    "completion_rate",
    "avg_evac_time",
    "avg_blocked_ratio",
    "avg_peak_region_density",
    "max_peak_buffered",
    "avg_compute_seconds",
    "max_compute_seconds",
    "cases_per_second",
    "dominant_phase",
    "selected_model",
    "phase_counts",
    "selected_model_counts",
)


def _csv_value(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    return value


def _rows_for_columns(items: list[dict[str, Any]], columns: tuple[str, ...]) -> list[dict[str, Any]]:
    return [
        {column: _csv_value(item.get(column)) for column in columns}
        for item in items
    ]


def parallel_scan_run_rows(scan: dict[str, Any]) -> list[dict[str, Any]]:
    """Return CSV-ready per-run rows with stable columns."""
    return _rows_for_columns(
        [dict(item) for item in scan.get("runs", [])],
        PARALLEL_SCAN_RUN_COLUMNS,
    )


def parallel_scan_aggregate_rows(scan: dict[str, Any]) -> list[dict[str, Any]]:
    """Return CSV-ready per-count aggregate rows with stable columns."""
    return _rows_for_columns(
        [dict(item) for item in scan.get("aggregates", [])],
        PARALLEL_SCAN_AGGREGATE_COLUMNS,
    )


def _csv_text(columns: tuple[str, ...], rows: list[dict[str, Any]]) -> str:
    output = StringIO()
    writer = csv.DictWriter(output, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def parallel_scan_runs_csv(scan: dict[str, Any]) -> str:
    """Serialize per-run scan metrics as CSV."""
    return _csv_text(PARALLEL_SCAN_RUN_COLUMNS, parallel_scan_run_rows(scan))


def parallel_scan_aggregates_csv(scan: dict[str, Any]) -> str:
    """Serialize per-count scan aggregates as CSV."""
    return _csv_text(
        PARALLEL_SCAN_AGGREGATE_COLUMNS,
        parallel_scan_aggregate_rows(scan),
    )


def parallel_scan_report_payload(
    scan: dict[str, Any],
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a stable JSON report payload for a parallel scan."""
    return {
        "schema_version": "parallel_scan_report.v1",
        "metadata": dict(metadata or {}),
        "scan": {
            "grid_size": scan.get("grid_size"),
            "spawn_mode": scan.get("spawn_mode"),
            "counts": list(scan.get("counts", [])),
            "seeds": list(scan.get("seeds", [])),
            "max_steps": scan.get("max_steps"),
        },
        "runs": [dict(item) for item in scan.get("runs", [])],
        "aggregates": [dict(item) for item in scan.get("aggregates", [])],
        "stats": dict(scan.get("stats", {})),
        "timing": dict(scan.get("timing", {})),
    }


def write_parallel_scan_report(
    scan: dict[str, Any],
    output_dir: str | Path,
    basename: str = "parallel_scan",
    metadata: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Write JSON and CSV scan artifacts and return their paths."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    report_path = out_dir / f"{basename}.report.json"
    runs_path = out_dir / f"{basename}.runs.csv"
    aggregates_path = out_dir / f"{basename}.aggregates.csv"

    report_path.write_text(
        json.dumps(
            parallel_scan_report_payload(scan, metadata=metadata),
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        ) + "\n",
        encoding="utf-8",
    )
    runs_path.write_text(parallel_scan_runs_csv(scan), encoding="utf-8")
    aggregates_path.write_text(parallel_scan_aggregates_csv(scan), encoding="utf-8")

    return {
        "report_json": str(report_path),
        "runs_csv": str(runs_path),
        "aggregates_csv": str(aggregates_path),
    }
