"""Paired statistics of the RIFT A/B/C protocol (numpy + stdlib; no scipy).

Unit of analysis: the query. Every condition is scored on the same query ids; a bootstrap replication
resamples query ids with replacement, once, and applies the same resample to every condition, so the
pairing is preserved. Fields inside a query are never resampled.

* ``mcnemar_exact``: two-sided exact binomial test on the discordant pairs (b, c), p = min(1, 2 P(X <= min(b, c))).
* ``holm``: Holm step-down correction over the three comparisons A-B, A-C, B-C.
* ``paired_bootstrap``: percentile intervals of each score and of each difference (default 10,000
  replications, fixed documented seed).

A non-significant result is never reported as equivalence: no equivalence margin is defined in this
protocol, so no equivalence claim can be made.
"""

from __future__ import annotations

from math import comb
from typing import Mapping, Sequence

import numpy as np

BOOTSTRAP_REPLICATIONS = 10_000
BOOTSTRAP_SEED = 20261219
CONFIDENCE = 0.95
COMPARISONS = (("A", "B"), ("A", "C"), ("B", "C"))


def contingency(first: Sequence[int], second: Sequence[int]) -> dict[str, int]:
    """2x2 paired table of two 0/1 vectors: both correct, only first, only second, neither."""
    if len(first) != len(second):
        raise ValueError("paired vectors must have the same length")
    table = {"both": 0, "first_only": 0, "second_only": 0, "neither": 0}
    for x, y in zip(first, second):
        table["both" if x and y else "first_only" if x else "second_only" if y else "neither"] += 1
    return table


def mcnemar_exact(first_only: int, second_only: int) -> float:
    """Exact two-sided McNemar p-value from the two discordant counts."""
    n = first_only + second_only
    if n == 0:
        return 1.0
    smaller = min(first_only, second_only)
    tail = sum(comb(n, k) for k in range(smaller + 1)) / 2**n
    return min(1.0, 2 * tail)


def holm(p_values: Mapping[str, float]) -> dict[str, float]:
    """Holm-Bonferroni adjusted p-values (monotone, capped at 1)."""
    ordered = sorted(p_values.items(), key=lambda item: item[1])
    m = len(ordered)
    adjusted: dict[str, float] = {}
    running = 0.0
    for rank, (name, p) in enumerate(ordered):
        running = max(running, min(1.0, (m - rank) * p))
        adjusted[name] = running
    return {name: adjusted[name] for name in p_values}


def paired_bootstrap(
    scores: Mapping[str, Sequence[float]],
    *,
    comparisons: Sequence[tuple[str, str]] = COMPARISONS,
    replications: int = BOOTSTRAP_REPLICATIONS,
    seed: int = BOOTSTRAP_SEED,
    confidence: float = CONFIDENCE,
) -> dict:
    """Percentile bootstrap over queries. ``scores[condition][i]`` is the score of query i (same order)."""
    names = list(scores)
    arrays = {name: np.asarray(scores[name], dtype=float) for name in names}
    sizes = {len(values) for values in arrays.values()}
    if len(sizes) != 1 or not sizes.pop():
        raise ValueError("every condition needs the same non-empty list of queries")
    n = len(arrays[names[0]])
    rng = np.random.default_rng(seed)
    indices = rng.integers(0, n, size=(replications, n))
    lower, upper = (1 - confidence) / 2 * 100, (1 + confidence) / 2 * 100
    means = {name: arrays[name][indices].mean(axis=1) for name in names}

    def interval(sample: np.ndarray) -> list[float]:
        return [float(np.percentile(sample, lower)), float(np.percentile(sample, upper))]

    result = {
        "replications": replications, "seed": seed, "confidence": confidence, "unit": "query",
        "n_queries": n,
        "scores": {name: {"mean": float(arrays[name].mean()), "ci": interval(means[name])} for name in names},
        "differences": {},
    }
    for left, right in comparisons:
        if left in arrays and right in arrays:
            sample = means[left] - means[right]
            result["differences"][f"{left}-{right}"] = {
                "mean": float(arrays[left].mean() - arrays[right].mean()),
                "mean_pp": float((arrays[left].mean() - arrays[right].mean()) * 100),
                "ci": interval(sample),
                "ci_pp": [bound * 100 for bound in interval(sample)],
            }
    return result


def pairwise_tests(exact_match: Mapping[str, Sequence[int]], ids: Sequence[str]) -> dict:
    """Contingency tables, wins/losses and McNemar (raw and Holm-corrected) for each comparison."""
    tables, raw = {}, {}
    for left, right in COMPARISONS:
        if left not in exact_match or right not in exact_match:
            continue
        table = contingency(exact_match[left], exact_match[right])
        key = f"{left}-{right}"
        p = mcnemar_exact(table["first_only"], table["second_only"])
        raw[key] = p
        tables[key] = {
            "table": table,
            "left_wins": table["first_only"],
            "right_wins": table["second_only"],
            "discordant": table["first_only"] + table["second_only"],
            "difference_pp": (sum(exact_match[left]) - sum(exact_match[right])) / len(ids) * 100,
            "p_raw": p,
            "left_only_ids": [i for i, x, y in zip(ids, exact_match[left], exact_match[right]) if x and not y],
            "right_only_ids": [i for i, x, y in zip(ids, exact_match[left], exact_match[right]) if y and not x],
        }
    corrected = holm(raw)
    for key, p in corrected.items():
        tables[key]["p_holm"] = p
    return {"test": "McNemar exact (two-sided binomial on discordant pairs)", "correction": "Holm over A-B, A-C, B-C",
            "comparisons": tables,
            "note": "A non-significant result does not show equivalence: no equivalence margin is defined."}
