"""Block-local CA movement proposal helpers."""

from __future__ import annotations

import hashlib
import os
import random
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from pf_evac.data_structure import ParallelAgent, ParallelPlan


@dataclass(frozen=True)
class BlockProposalBatch:
    block_id: str
    proposals: dict[str, tuple[int, int]]
    blocked: int


def resolve_parallel_workers(plan: ParallelPlan, requested_workers: int | None) -> int:
    block_count = max(1, len(plan.block_runtimes) or len(plan.blocks) or 1)
    if requested_workers is not None:
        return max(1, min(int(requested_workers), block_count))
    cpu_count = os.cpu_count() or 1
    return max(1, min(cpu_count, block_count, 32))


def single_thread_proposals(
    moving_agents: list[ParallelAgent],
    start_occupied: frozenset[str],
    move_options: dict[str, tuple[tuple[str, ...], ...]],
    rng: random.Random,
) -> tuple[dict[str, tuple[int, int]], int]:
    proposals: dict[str, tuple[int, int]] = {}
    blocked = 0
    for agent in moving_agents:
        assert agent.cell_key is not None
        candidate_groups = move_options.get(agent.cell_key, ())
        best_key: str | None = None
        for group in candidate_groups:
            if len(group) == 1:
                nkey = group[0]
                if nkey not in start_occupied:
                    best_key = nkey
                    break
                continue
            open_keys = [nkey for nkey in group if nkey not in start_occupied]
            if len(open_keys) == 1:
                best_key = open_keys[0]
                break
            if open_keys:
                best_key = open_keys[rng.randrange(len(open_keys))]
                break
        if best_key is not None:
            current = proposals.get(best_key)
            if current is None:
                proposals[best_key] = (agent.id, 1)
            else:
                winner_id = agent.id if agent.id < current[0] else current[0]
                proposals[best_key] = (winner_id, current[1] + 1)
        else:
            blocked += 1
    return proposals, blocked


def merge_proposal_batch(
    proposals: dict[str, tuple[int, int]],
    batch: BlockProposalBatch,
) -> None:
    for target_key, (agent_id, contender_count) in batch.proposals.items():
        current = proposals.get(target_key)
        if current is None:
            proposals[target_key] = (agent_id, contender_count)
            continue
        winner_id = agent_id if agent_id < current[0] else current[0]
        proposals[target_key] = (winner_id, current[1] + contender_count)


def proposal_batches_for_step(
    executor: ThreadPoolExecutor | None,
    block_agent_views: dict[str, list[tuple[int, str]]],
    start_occupied: frozenset[str],
    move_options: dict[str, tuple[tuple[str, ...], ...]],
    choice_seed: int,
    step_index: int,
) -> list[BlockProposalBatch]:
    sorted_items = [
        (block_id, tuple(agent_views))
        for block_id, agent_views in sorted(block_agent_views.items())
        if agent_views
    ]
    if executor is None or len(sorted_items) <= 1:
        return [
            _compute_block_proposals(
                block_id,
                agent_views,
                start_occupied,
                move_options,
                choice_seed,
                step_index,
            )
            for block_id, agent_views in sorted_items
        ]
    futures = [
        executor.submit(
            _compute_block_proposals,
            block_id,
            agent_views,
            start_occupied,
            move_options,
            choice_seed,
            step_index,
        )
        for block_id, agent_views in sorted_items
    ]
    return [future.result() for future in futures]


def _compute_block_proposals(
    block_id: str,
    agent_views: tuple[tuple[int, str], ...],
    start_occupied: frozenset[str],
    move_options: dict[str, tuple[tuple[str, ...], ...]],
    choice_seed: int,
    step_index: int,
) -> BlockProposalBatch:
    proposals: dict[str, tuple[int, int]] = {}
    blocked = 0
    for agent_id, cell_key in agent_views:
        best_key = _choose_move_target(
            agent_id,
            block_id,
            cell_key,
            move_options.get(cell_key, ()),
            start_occupied,
            choice_seed,
            step_index,
        )
        if best_key is None:
            blocked += 1
            continue
        current = proposals.get(best_key)
        if current is None:
            proposals[best_key] = (agent_id, 1)
            continue
        winner_id = agent_id if agent_id < current[0] else current[0]
        proposals[best_key] = (winner_id, current[1] + 1)
    return BlockProposalBatch(block_id=block_id, proposals=proposals, blocked=blocked)


def _choose_move_target(
    agent_id: int,
    block_id: str,
    cell_key: str,
    candidate_groups: tuple[tuple[str, ...], ...],
    start_occupied: frozenset[str],
    choice_seed: int,
    step_index: int,
) -> str | None:
    for group in candidate_groups:
        if len(group) == 1:
            nkey = group[0]
            if nkey not in start_occupied:
                return nkey
            continue
        open_keys = [nkey for nkey in group if nkey not in start_occupied]
        if len(open_keys) == 1:
            return open_keys[0]
        if open_keys:
            index = _stable_choice_index(
                choice_seed,
                step_index,
                block_id,
                agent_id,
                cell_key,
                len(open_keys),
            )
            return open_keys[index]
    return None


def _stable_choice_index(
    choice_seed: int,
    step_index: int,
    block_id: str,
    agent_id: int,
    cell_key: str,
    option_count: int,
) -> int:
    payload = f"{choice_seed}:{step_index}:{block_id}:{agent_id}:{cell_key}".encode()
    digest = hashlib.blake2b(payload, digest_size=8).digest()
    return int.from_bytes(digest, "big") % option_count
