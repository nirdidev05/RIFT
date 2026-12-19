"""Compatibility facade so condition D can switch to the shared Dense retriever (reconstructed).

Condition D currently ships a provisional retriever (``rift_d/retriever.py``) with the interface
``DenseIndex.search(query, k) -> [(record, score), ...]`` where ``record`` is the corpus record dict
(``example_id``, ``query_text``, ``gold_output``, ...). The canonical Dense component is
``scripts.dense_retriever.DenseRetriever`` with ``retrieve(query_text) -> [DenseResult]``.

``SharedDenseSearchAdapter`` exposes the first interface on top of the second, so D's pipeline
(``run_d(..., index=...)``) can receive it unchanged::

    from scripts.dense_retriever import load_shared_dense_retriever
    from scripts.dense_compat import SharedDenseSearchAdapter

    index = SharedDenseSearchAdapter(load_shared_dense_retriever(), records_by_id)

Ranking, scores and tie-breaking come exclusively from the shared Dense; this facade only attaches
the corpus record to each ranked identifier AFTER the ranking is final (so gold stays out of the
retrieval step). It never reorders, filters or re-scores. Condition D's Guard is not part of it.
"""

from __future__ import annotations

from typing import Any, Mapping

from scripts.dense_retriever import DenseRetriever

MAX_K = 20  # frozen Dense Top-20


class DenseCompatibilityError(RuntimeError):
    """The records supplied by the caller do not match the shared Dense corpus."""


class SharedDenseSearchAdapter:
    def __init__(self, retriever: DenseRetriever, records_by_id: Mapping[str, Mapping[str, Any]]):
        for candidate in retriever.corpus:
            record = records_by_id.get(candidate.example_id)
            if record is None:
                raise DenseCompatibilityError(f"no record supplied for {candidate.example_id}")
            if record.get("query_text") != candidate.query_text:
                raise DenseCompatibilityError(
                    f"{candidate.example_id}: supplied query_text differs from the shared corpus"
                )
        if len(records_by_id) != len(retriever.corpus):
            raise DenseCompatibilityError("records_by_id and the shared corpus differ in size")
        self.retriever = retriever
        self.records_by_id = records_by_id

    def search(self, query: str, k: int) -> list[tuple[Mapping[str, Any], float]]:
        if isinstance(k, bool) or not isinstance(k, int) or not 1 <= k <= MAX_K:
            raise ValueError(f"k must be an integer between 1 and {MAX_K} (frozen Top-{MAX_K})")
        hits = self.retriever.retrieve(query)[:k]
        return [(self.records_by_id[hit.example_id], hit.score) for hit in hits]


__all__ = ["DenseCompatibilityError", "MAX_K", "SharedDenseSearchAdapter"]
