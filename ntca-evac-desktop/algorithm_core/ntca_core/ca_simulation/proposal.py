"""Block 内局部移动提案。"""

from __future__ import annotations

import hashlib
import os
import random
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from ntca_core.data_structure import ParallelAgent, ParallelPlan


@dataclass(frozen=True)
class BlockProposalBatch:
    """单个 Block 在某个时间步生成的移动提案批次。"""

    block_id: str
    proposals: dict[str, tuple[int, int]]
    blocked: int


def resolve_parallel_workers(plan: ParallelPlan, requested_workers: int | None) -> int:
    """根据请求值、CPU 数和 Block 数确定实际线程数。"""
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
    """单线程路径：按人员顺序直接生成移动提案。"""
    proposals: dict[str, tuple[int, int]] = {}
    blocked = 0
    for agent in moving_agents:
        assert agent.cell_key is not None
        candidate_groups = move_options.get(agent.cell_key, ())
        best_key: str | None = None
        # candidate_groups 已按静态场距离从小到大排序。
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
                # 多人竞争同一目标格时，先记录稳定胜者和竞争人数。
                winner_id = agent.id if agent.id < current[0] else current[0]
                proposals[best_key] = (winner_id, current[1] + 1)
        else:
            blocked += 1
    return proposals, blocked


def merge_proposal_batch(
    proposals: dict[str, tuple[int, int]],
    batch: BlockProposalBatch,
) -> None:
    """把某个 Block 的提案合并到全局目标格提案表。"""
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
    move_weights: dict[str, tuple[tuple[float, ...], ...]] | None = None,
) -> list[BlockProposalBatch]:
    """按 Block 生成本步移动提案，必要时提交到线程池。"""
    # 排序后提交任务，确保同样输入下返回批次顺序稳定。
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
                move_weights,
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
            move_weights,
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
    move_weights: dict[str, tuple[tuple[float, ...], ...]] | None = None,
) -> BlockProposalBatch:
    """在线程或单线程路径中计算一个 Block 的局部移动提案。"""
    proposals: dict[str, tuple[int, int]] = {}
    blocked = 0
    for agent_id, cell_key in agent_views:
        best_key = _choose_move_target(
            agent_id,
            block_id,
            cell_key,
            move_options.get(cell_key, ()),
            (move_weights or {}).get(cell_key, ()),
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
    weight_groups: tuple[tuple[float, ...], ...],
    start_occupied: frozenset[str],
    choice_seed: int,
    step_index: int,
) -> str | None:
    """从候选移动组中选择一个未被起始占用快照占据的目标格。"""
    for group_index, group in enumerate(candidate_groups):
        if len(group) == 1:
            nkey = group[0]
            if nkey not in start_occupied:
                return nkey
            continue
        open_keys = [nkey for nkey in group if nkey not in start_occupied]
        if len(open_keys) == 1:
            return open_keys[0]
        if open_keys:
            weights = weight_groups[group_index] if group_index < len(weight_groups) else ()
            if len(weights) == len(group):
                open_weights = [weights[index] for index, key in enumerate(group) if key in open_keys]
                total = sum(open_weights)
                if total > 0.0:
                    threshold = _stable_fraction(
                        choice_seed,
                        step_index,
                        block_id,
                        agent_id,
                        cell_key,
                    ) * total
                    for key, weight in zip(open_keys, open_weights):
                        threshold -= weight
                        if threshold <= 0.0:
                            return key
                    return open_keys[-1]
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


def _stable_fraction(
    choice_seed: int,
    step_index: int,
    block_id: str,
    agent_id: int,
    cell_key: str,
) -> float:
    payload = f"{choice_seed}:{step_index}:{block_id}:{agent_id}:{cell_key}".encode()
    digest = hashlib.blake2b(payload, digest_size=8).digest()
    return int.from_bytes(digest, "big") / 2**64


def _stable_choice_index(
    choice_seed: int,
    step_index: int,
    block_id: str,
    agent_id: int,
    cell_key: str,
    option_count: int,
) -> int:
    """用稳定哈希代替线程内随机数，避免并行执行顺序影响结果。"""
    payload = f"{choice_seed}:{step_index}:{block_id}:{agent_id}:{cell_key}".encode()
    digest = hashlib.blake2b(payload, digest_size=8).digest()
    return int.from_bytes(digest, "big") % option_count
