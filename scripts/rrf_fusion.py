"""Unweighted Reciprocal Rank Fusion for RIFT condition C (reconstructed).

``RRF(d) = 1 / (60 + rank_dense(d)) + 1 / (60 + rank_bm25(d))``; a branch that does not return a
document contributes zero. Ranks are 1-based and only RANKS are fused: raw scores are never mixed,
normalized or weighted, there is no reranker, no query expansion and no routing.

The ordering is decided with exact rational arithmetic (``fractions.Fraction``), so two candidates
are tied only when their RRF values are mathematically equal; ties are broken by ascending
``example_id``. The float ``rrf_score`` stored in each result is derived from that exact value and
is meant for traces only.

This module knows nothing about gold outputs: it receives and returns identifiers, ranks and scores.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Protocol, Sequence

RRF_K = 60
BRANCH_TOP_K = 20  # frozen Top-20 of each branch, so the union holds at most 40 candidates


class RRFInputError(ValueError):
    """A branch list violates the fusion contract; nothing is repaired."""


class RankedHit(Protocol):
    """Any ranked branch result (Dense ``DenseResult``, ``BM25Result``...)."""

    example_id: str
    score: float
    rank: int


@dataclass(frozen=True)
class FusedCandidate:
    """One candidate of the fused list, with the evidence of both branches."""

    example_id: str
    dense_rank: int | None
    dense_score: float | None
    bm25_rank: int | None
    bm25_score: float | None
    rrf_score: float
    rank: int


def _validate_branch(name: str, hits: Sequence[Any], limit: int) -> None:
    if len(hits) > limit:
        raise RRFInputError(f"{name}: {len(hits)} hits exceed the frozen Top-{limit}")
    seen: set[str] = set()
    for position, hit in enumerate(hits, start=1):
        example_id = hit.example_id
        if not isinstance(example_id, str) or not example_id:
            raise RRFInputError(f"{name}: hit {position} has an invalid example_id")
        if example_id in seen:
            raise RRFInputError(f"{name}: duplicate example_id {example_id}")
        seen.add(example_id)
        rank = hit.rank
        if isinstance(rank, bool) or not isinstance(rank, int) or rank < 1:
            raise RRFInputError(f"{name}: {example_id} has a non-positive or non-integer rank")
        if rank != position:
            raise RRFInputError(
                f"{name}: ranks must be 1..n in list order; {example_id} has rank {rank} "
                f"at position {position}"
            )
        score = hit.score
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score):
            raise RRFInputError(f"{name}: {example_id} has a non-finite score")


def fuse_rrf(
    dense_hits: Sequence[RankedHit],
    bm25_hits: Sequence[RankedHit],
    *,
    k: int = RRF_K,
    branch_limit: int = BRANCH_TOP_K,
) -> list[FusedCandidate]:
    """Fuse the Dense Top-20 and the BM25 positive Top-20 by rank (union, deduplicated)."""
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise RRFInputError("k must be a positive integer")
    _validate_branch("dense", dense_hits, branch_limit)
    _validate_branch("bm25", bm25_hits, branch_limit)

    dense = {hit.example_id: hit for hit in dense_hits}
    lexical = {hit.example_id: hit for hit in bm25_hits}
    exact: dict[str, Fraction] = {}
    for example_id in dense.keys() | lexical.keys():
        value = Fraction(0)
        if example_id in dense:
            value += Fraction(1, k + dense[example_id].rank)
        if example_id in lexical:
            value += Fraction(1, k + lexical[example_id].rank)
        exact[example_id] = value

    ordered = sorted(exact, key=lambda example_id: (-exact[example_id], example_id))
    fused: list[FusedCandidate] = []
    for rank, example_id in enumerate(ordered, start=1):
        dense_hit = dense.get(example_id)
        lexical_hit = lexical.get(example_id)
        fused.append(
            FusedCandidate(
                example_id=example_id,
                dense_rank=dense_hit.rank if dense_hit else None,
                dense_score=float(dense_hit.score) if dense_hit else None,
                bm25_rank=lexical_hit.rank if lexical_hit else None,
                bm25_score=float(lexical_hit.score) if lexical_hit else None,
                rrf_score=float(exact[example_id]),
                rank=rank,
            )
        )
    return fused


__all__ = [
    "BRANCH_TOP_K",
    "FusedCandidate",
    "RRFInputError",
    "RRF_K",
    "RankedHit",
    "fuse_rrf",
]
