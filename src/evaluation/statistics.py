from __future__ import annotations

import random
import statistics

from .schemas import CaseResult


def paired_differences(results: list[CaseResult], left: str, right: str):
    values = {}
    for result in results:
        values[(result.case_id, result.seed, result.baseline)] = int(result.case_success)
    return [
        values[(case, seed, left)] - values[(case, seed, right)]
        for case, seed, baseline in values
        if baseline == left and (case, seed, right) in values
    ]


def bootstrap_ci(values: list[float], seed: int = 17,
                 samples: int = 1000) -> tuple[float | None, float | None]:
    if not values:
        return None, None
    rng = random.Random(seed)
    means = sorted(
        statistics.mean(rng.choice(values) for _ in values)
        for _ in range(samples)
    )
    return means[int(.025 * samples)], means[min(samples - 1, int(.975 * samples))]
