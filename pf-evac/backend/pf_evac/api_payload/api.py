"""API payload conversion helpers."""

from __future__ import annotations

from api.schemas import ParallelSimulationResponse
from pf_evac.data_structure import ParallelSimulationResult


def parallel_simulation_response(
    result: ParallelSimulationResult,
) -> ParallelSimulationResponse:
    return ParallelSimulationResponse(
        grid_size=result.grid_size,
        steps=result.steps,
        initial_count=result.initial_count,
        evac_time=result.evac_time,
        compute_seconds=result.compute_seconds,
        paths=result.paths,
        exit_steps=result.exit_steps,
        per_step=result.per_step,
        directed_edges=result.directed_edges,
        buffer_transfers=result.buffer_transfers,
        max_buffered=result.max_buffered,
        region_series=result.region_series,
        connector_series=result.connector_series,
        state_matrix_series=result.state_matrix_series,
        shared_node_schedules=result.shared_node_schedules,
        summary=result.summary,
        phase_analysis=result.phase_analysis,
    )
