"""Tests of the facade that lets condition D use the shared Dense retriever."""

from __future__ import annotations

import unittest

from scripts import dense_compat as compat
from scripts.dense_retriever import CorpusExample, DenseResult

CORPUS = [CorpusExample(f"train-{i:04d}", f"texte {i}") for i in range(1, 5)]
RECORDS = {
    c.example_id: {"example_id": c.example_id, "query_text": c.query_text, "gold_output": {"v": c.example_id}}
    for c in CORPUS
}


class FakeShared:
    corpus = tuple(CORPUS)

    def __init__(self):
        self.queries = []

    def retrieve(self, query_text):
        self.queries.append(query_text)
        order = ["train-0003", "train-0001", "train-0004", "train-0002"]
        return [
            DenseResult(i, RECORDS[i]["query_text"], 0.9 - 0.1 * n, n) for n, i in enumerate(order, 1)
        ]


class AdapterTests(unittest.TestCase):
    def test_returns_records_and_scores_in_the_shared_order(self):
        shared = FakeShared()
        hits = compat.SharedDenseSearchAdapter(shared, RECORDS).search("requête", 3)
        self.assertEqual([record["example_id"] for record, _ in hits], ["train-0003", "train-0001", "train-0004"])
        self.assertEqual([round(score, 1) for _, score in hits], [0.8, 0.7, 0.6])
        self.assertEqual(shared.queries, ["requête"])  # the query text alone reaches the retriever
        self.assertIs(hits[0][0], RECORDS["train-0003"])  # the caller's own record object

    def test_k_is_bounded_by_the_frozen_top_20(self):
        adapter = compat.SharedDenseSearchAdapter(FakeShared(), RECORDS)
        for bad in (0, 21, True, "5"):
            with self.subTest(k=bad), self.assertRaises(ValueError):
                adapter.search("q", bad)  # type: ignore[arg-type]
        self.assertEqual(len(adapter.search("q", 20)), 4)  # a small corpus returns what exists

    def test_mismatching_records_are_refused(self):
        with self.assertRaisesRegex(compat.DenseCompatibilityError, "no record"):
            compat.SharedDenseSearchAdapter(FakeShared(), {k: v for k, v in RECORDS.items() if k != "train-0002"})
        altered = {**RECORDS, "train-0002": {**RECORDS["train-0002"], "query_text": "autre"}}
        with self.assertRaisesRegex(compat.DenseCompatibilityError, "differs"):
            compat.SharedDenseSearchAdapter(FakeShared(), altered)
        with self.assertRaisesRegex(compat.DenseCompatibilityError, "size"):
            compat.SharedDenseSearchAdapter(FakeShared(), {**RECORDS, "train-9999": RECORDS["train-0001"]})


if __name__ == "__main__":
    unittest.main()
