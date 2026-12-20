"""Statistics tests: known values, invariants, determinism."""

import unittest
from math import isclose

from scripts import protocol_stats as stats


class StatsTests(unittest.TestCase):
    def test_mcnemar_known_values(self):
        self.assertEqual(stats.mcnemar_exact(0, 0), 1.0)
        self.assertTrue(isclose(stats.mcnemar_exact(5, 5), 1.0))
        self.assertTrue(isclose(stats.mcnemar_exact(0, 5), 2 / 32))          # 2 * (1/32)
        self.assertTrue(isclose(stats.mcnemar_exact(5, 0), 2 / 32))
        self.assertTrue(isclose(stats.mcnemar_exact(1, 9), 2 * (1 + 10) / 1024))
        # the audit case of condition C vs proxy A: 23 vs 5 discordant, p ~ 0.0009
        self.assertTrue(0.0005 < stats.mcnemar_exact(5, 23) < 0.0015)

    def test_mcnemar_is_symmetric_and_bounded(self):
        for b, c in ((0, 1), (3, 7), (10, 10), (2, 40)):
            self.assertEqual(stats.mcnemar_exact(b, c), stats.mcnemar_exact(c, b))
            self.assertTrue(0 < stats.mcnemar_exact(b, c) <= 1)

    def test_holm_known_values_and_order(self):
        adjusted = stats.holm({"AB": 0.01, "AC": 0.04, "BC": 0.03})
        self.assertTrue(isclose(adjusted["AB"], 0.03))
        self.assertTrue(isclose(adjusted["BC"], 0.06))
        self.assertTrue(isclose(adjusted["AC"], 0.06))   # monotone: max(0.06, 0.04*1)
        self.assertEqual(list(adjusted), ["AB", "AC", "BC"])
        self.assertTrue(all(adjusted[k] >= p for k, p in {"AB": 0.01, "AC": 0.04, "BC": 0.03}.items()))
        self.assertEqual(stats.holm({"x": 0.9})["x"], 0.9)
        self.assertEqual(stats.holm({"a": 0.6, "b": 0.7, "c": 0.9})["a"], 1.0)

    def test_contingency_counts(self):
        table = stats.contingency([1, 1, 0, 0, 1], [1, 0, 1, 0, 0])
        self.assertEqual(table, {"both": 1, "first_only": 2, "second_only": 1, "neither": 1})
        with self.assertRaises(ValueError):
            stats.contingency([1], [1, 0])

    def test_bootstrap_is_deterministic_and_contains_the_mean(self):
        scores = {"A": [1] * 80 + [0] * 70, "B": [1] * 90 + [0] * 60, "C": [1] * 85 + [0] * 65}
        first = stats.paired_bootstrap(scores, replications=2000)
        second = stats.paired_bootstrap(scores, replications=2000)
        self.assertEqual(first, second)
        for name in scores:
            low, high = first["scores"][name]["ci"]
            self.assertTrue(low <= first["scores"][name]["mean"] <= high)
            self.assertTrue(0 <= low <= high <= 1)
        difference = first["differences"]["A-B"]
        self.assertTrue(isclose(difference["mean_pp"], (80 - 90) / 150 * 100))
        self.assertEqual(first["unit"], "query")
        self.assertEqual(first["n_queries"], 150)
        self.assertEqual(stats.BOOTSTRAP_REPLICATIONS, 10_000)

    def test_bootstrap_preserves_pairing(self):
        """Identical conditions must give a difference that is exactly zero in every replication."""
        same = [1, 0, 1, 1, 0, 1, 0, 0, 1, 1] * 10
        result = stats.paired_bootstrap({"A": same, "B": same, "C": same}, replications=500)
        for key, value in result["differences"].items():
            self.assertEqual(value["ci"], [0.0, 0.0], key)

    def test_bootstrap_refuses_unequal_or_empty_inputs(self):
        with self.assertRaises(ValueError):
            stats.paired_bootstrap({"A": [1, 0], "B": [1]})
        with self.assertRaises(ValueError):
            stats.paired_bootstrap({"A": [], "B": []})

    def test_pairwise_tests_wins_losses_and_ids(self):
        ids = [f"q{i}" for i in range(6)]
        em = {"A": [1, 1, 1, 0, 0, 0], "B": [1, 0, 0, 1, 1, 0], "C": [1, 1, 1, 1, 1, 0]}
        result = stats.pairwise_tests(em, ids)["comparisons"]
        self.assertEqual((result["A-B"]["left_wins"], result["A-B"]["right_wins"]), (2, 2))
        self.assertEqual(result["A-B"]["left_only_ids"], ["q1", "q2"])
        self.assertEqual(result["A-B"]["right_only_ids"], ["q3", "q4"])
        self.assertEqual(result["A-C"]["left_wins"], 0)
        self.assertTrue(result["A-C"]["p_holm"] >= result["A-C"]["p_raw"])
        self.assertTrue(isclose(result["A-C"]["difference_pp"], (3 - 5) / 6 * 100))


if __name__ == "__main__":
    unittest.main()
