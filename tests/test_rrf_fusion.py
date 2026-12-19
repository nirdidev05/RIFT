"""Tests of the condition C Reciprocal Rank Fusion."""

from __future__ import annotations

import unittest
from dataclasses import dataclass
from fractions import Fraction

from scripts import rrf_fusion as rrf


@dataclass(frozen=True)
class Hit:
    example_id: str
    score: float
    rank: int


def branch(*ids: str, base: float = 1.0) -> list[Hit]:
    return [Hit(example_id, base - 0.01 * index, index) for index, example_id in enumerate(ids, 1)]


class FusionTests(unittest.TestCase):
    def test_candidate_in_both_branches_appears_once_with_both_evidence(self):
        fused = rrf.fuse_rrf(branch("train-0001", "train-0002"), branch("train-0002", "train-0003"))
        self.assertEqual(sorted(c.example_id for c in fused), ["train-0001", "train-0002", "train-0003"])
        both = next(c for c in fused if c.example_id == "train-0002")
        self.assertEqual((both.dense_rank, both.bm25_rank), (2, 1))
        self.assertAlmostEqual(both.rrf_score, 1 / 62 + 1 / 61, places=15)
        self.assertEqual(fused[0].example_id, "train-0002")  # present in both branches wins

    def test_dense_only_and_bm25_only_candidates(self):
        fused = rrf.fuse_rrf(branch("train-0001"), branch("train-0009"))
        by_id = {c.example_id: c for c in fused}
        self.assertEqual((by_id["train-0001"].dense_rank, by_id["train-0001"].bm25_rank), (1, None))
        self.assertIsNone(by_id["train-0001"].bm25_score)
        self.assertAlmostEqual(by_id["train-0001"].rrf_score, 1 / 61, places=15)
        self.assertEqual((by_id["train-0009"].dense_rank, by_id["train-0009"].bm25_rank), (None, 1))
        self.assertIsNone(by_id["train-0009"].dense_score)
        self.assertAlmostEqual(by_id["train-0009"].rrf_score, 1 / 61, places=15)

    def test_exact_formula_for_every_rank_combination(self):
        for dense_rank in range(1, 21):
            for bm25_rank in range(1, 21):
                dense = [Hit(f"d{i:02d}", 1.0, i) for i in range(1, dense_rank + 1)]
                lexical = [Hit(f"b{i:02d}", 1.0, i) for i in range(1, bm25_rank + 1)]
                shared_dense = dense[:-1] + [Hit("shared", 1.0, dense_rank)]
                shared_bm25 = lexical[:-1] + [Hit("shared", 1.0, bm25_rank)]
                fused = {c.example_id: c for c in rrf.fuse_rrf(shared_dense, shared_bm25)}
                expected = Fraction(1, 60 + dense_rank) + Fraction(1, 60 + bm25_rank)
                self.assertEqual(fused["shared"].rrf_score, float(expected))

    def test_exact_ties_are_ordered_by_example_id(self):
        # train-0002 is dense #1 only, train-0001 is bm25 #1 only: both 1/61 exactly.
        fused = rrf.fuse_rrf(branch("train-0002"), branch("train-0001"))
        self.assertEqual([c.example_id for c in fused], ["train-0001", "train-0002"])
        self.assertEqual(fused[0].rrf_score, fused[1].rrf_score)

    def test_swapped_ranks_are_an_exact_tie(self):
        # (dense 1, bm25 2) and (dense 2, bm25 1) have the same exact RRF value.
        dense = [Hit("train-0009", 1.0, 1), Hit("train-0003", 0.9, 2)]
        lexical = [Hit("train-0003", 1.0, 1), Hit("train-0009", 0.9, 2)]
        fused = rrf.fuse_rrf(dense, lexical)
        self.assertEqual([c.example_id for c in fused], ["train-0003", "train-0009"])
        self.assertEqual(fused[0].rrf_score, fused[1].rrf_score)

    def test_ranks_are_one_based_and_final_ranks_are_consecutive(self):
        fused = rrf.fuse_rrf(branch("train-0001", "train-0002"), branch("train-0003"))
        self.assertEqual([c.rank for c in fused], [1, 2, 3])

    def test_one_empty_branch(self):
        only_dense = rrf.fuse_rrf(branch("train-0001", "train-0002"), [])
        self.assertEqual([c.example_id for c in only_dense], ["train-0001", "train-0002"])
        self.assertTrue(all(c.bm25_rank is None for c in only_dense))
        only_bm25 = rrf.fuse_rrf([], branch("train-0005", "train-0004"))
        self.assertEqual([c.example_id for c in only_bm25], ["train-0005", "train-0004"])
        self.assertTrue(all(c.dense_rank is None for c in only_bm25))

    def test_two_empty_branches(self):
        self.assertEqual(rrf.fuse_rrf([], []), [])

    def test_union_is_at_most_forty(self):
        dense = branch(*[f"train-{i:04d}" for i in range(1, 21)])
        lexical = branch(*[f"train-{i:04d}" for i in range(21, 41)])
        fused = rrf.fuse_rrf(dense, lexical)
        self.assertEqual(len(fused), 40)
        self.assertEqual(len({c.example_id for c in fused}), 40)
        full_overlap = rrf.fuse_rrf(dense, dense)
        self.assertEqual(len(full_overlap), 20)

    def test_inputs_are_validated_and_never_repaired(self):
        with self.assertRaisesRegex(rrf.RRFInputError, "duplicate"):
            rrf.fuse_rrf([Hit("train-0001", 1.0, 1), Hit("train-0001", 0.5, 2)], [])
        with self.assertRaisesRegex(rrf.RRFInputError, "non-positive"):
            rrf.fuse_rrf([Hit("train-0001", 1.0, 0)], [])
        with self.assertRaisesRegex(rrf.RRFInputError, "non-positive"):
            rrf.fuse_rrf([Hit("train-0001", 1.0, True)], [])  # type: ignore[arg-type]
        with self.assertRaisesRegex(rrf.RRFInputError, "ranks must be 1..n"):
            rrf.fuse_rrf([Hit("train-0001", 1.0, 2)], [])
        with self.assertRaisesRegex(rrf.RRFInputError, "ranks must be 1..n"):
            rrf.fuse_rrf([Hit("train-0001", 1.0, 1), Hit("train-0002", 0.5, 3)], [])
        for bad in (float("nan"), float("inf")):
            with self.assertRaisesRegex(rrf.RRFInputError, "non-finite"):
                rrf.fuse_rrf([], [Hit("train-0001", bad, 1)])
        with self.assertRaisesRegex(rrf.RRFInputError, "Top-20"):
            rrf.fuse_rrf(branch(*[f"train-{i:04d}" for i in range(1, 22)]), [])
        with self.assertRaisesRegex(rrf.RRFInputError, "k must be"):
            rrf.fuse_rrf([], [], k=0)

    def test_raw_scores_never_influence_the_order(self):
        low = [Hit("train-0001", -50.0, 1), Hit("train-0002", -60.0, 2)]
        high = [Hit("train-0001", 1e9, 1), Hit("train-0002", 5e-9, 2)]
        lexical = branch("train-0002", "train-0001")
        self.assertEqual(
            [c.example_id for c in rrf.fuse_rrf(low, lexical)],
            [c.example_id for c in rrf.fuse_rrf(high, lexical)],
        )

    def test_fusion_is_deterministic_and_leaves_inputs_untouched(self):
        dense, lexical = branch("train-0003", "train-0001"), branch("train-0001", "train-0002")
        snapshot = (list(dense), list(lexical))
        self.assertEqual(rrf.fuse_rrf(dense, lexical), rrf.fuse_rrf(dense, lexical))
        self.assertEqual((dense, lexical), snapshot)

    def test_result_exposes_no_gold(self):
        fused = rrf.fuse_rrf(branch("train-0001"), branch("train-0001"))
        self.assertEqual(
            set(fused[0].__dataclass_fields__),
            {"example_id", "dense_rank", "dense_score", "bm25_rank", "bm25_score", "rrf_score", "rank"},
        )


if __name__ == "__main__":
    unittest.main()
