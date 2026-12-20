"""Tests of the offline Guard evaluation on the validation split (mock data only; no model, no real split)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

from rift_d import guard as guard_module
from scripts import evaluate_guard_validation as evaluation

KEYS = ["destination", "travellers", "budget_per_person", "indicative_budget_per_person", "currency",
        "departure_after", "arrival_before", "direct_flight", "excluded_suppliers", "profiles", "origin",
        "trip_type", "departure_before", "return_after", "return_before"]


def draft(**kw):
    base = {k: None for k in KEYS}
    base.update(currency="EUR", direct_flight="any", excluded_suppliers=[], profiles=[])
    base.update(kw)
    return base


class ForbiddenReference(dict):
    """A reference answer that fails on ANY access: proves the Guard step never reads it."""

    def __getitem__(self, key):
        raise AssertionError("the Guard step read a reference answer")

    get = items = keys = values = __iter__ = __len__ = __contains__ = __getitem__


TEXT = "Lyon vers Rome pour 4 personnes. 500 euros par personne."
MODEL = draft(origin="Lyon", destination="Rome", travellers=4, budget_per_person=900)   # budget invented
EXPECTED = draft(origin="Lyon", destination="Rome", travellers=4, budget_per_person=500)


def record(i="val-0001", expected=EXPECTED, case_type="v_x"):
    return {"id": i, "text": TEXT, "reference_date": "2028-03-06", "expected": expected, "case_type": case_type}


class GuardStepTests(unittest.TestCase):
    def test_the_guard_step_never_reads_the_reference_answer(self):
        rows = evaluation.apply_guard([record(expected=ForbiddenReference())], {"val-0001": {"parsed_output": MODEL}}, guard_module)
        self.assertEqual(rows["val-0001"]["guard"]["rejected"], {"budget_per_person": "value_not_in_request"})

    def test_decisions_do_not_depend_on_the_reference(self):
        a = evaluation.apply_guard([record(expected=EXPECTED)], {"val-0001": {"parsed_output": MODEL}}, guard_module)
        b = evaluation.apply_guard([record(expected=draft())], {"val-0001": {"parsed_output": MODEL}}, guard_module)
        self.assertEqual(a, b)

    def test_a_missing_model_output_is_not_a_guard_rejection(self):
        rows = evaluation.apply_guard([record()], {"val-0001": {"error": "adapter_schema_invalid"}}, guard_module)
        self.assertFalse(rows["val-0001"]["guard_applied"])
        self.assertIsNone(rows["val-0001"]["guard"])

    def test_raw_output_of_a_d_run_is_preferred_over_its_guarded_output(self):
        guarded = dict(MODEL, budget_per_person=None)
        rows = evaluation.apply_guard([record()], {"val-0001": {"raw_output": MODEL, "parsed_output": guarded}}, guard_module)
        self.assertEqual(rows["val-0001"]["raw_output"], MODEL)


class ScoringStepTests(unittest.TestCase):
    def test_reference_metrics_after_the_decisions(self):
        report = evaluation.evaluate([record()], {"val-0001": {"parsed_output": MODEL}}, guard_module)
        totals = report["reference_metrics"]["totals"]
        self.assertEqual(totals["counts"]["unsupported_wrong"], 1)       # the invented budget was caught
        self.assertEqual(totals["false_rejection_rate"], 0.0)
        self.assertEqual(totals["detection_rate"], 1.0)
        self.assertEqual(report["decision_metrics"]["clarification_rate"], 1.0)
        self.assertEqual(report["guard"]["guard_version"], guard_module.GUARD_VERSION)
        self.assertEqual(set(report["reference_metrics"]["by_case_family"]), {"v"})

    def test_a_false_rejection_is_counted_when_the_raw_value_was_right(self):
        correct = draft(origin="Rome", destination="Lyon")               # roles swapped in the model output...
        expected_same = draft(origin="Rome", destination="Lyon")         # ...but the reference agrees (annotation quirk)
        report = evaluation.evaluate([record(expected=expected_same)], {"val-0001": {"parsed_output": correct}}, guard_module)
        self.assertGreater(report["reference_metrics"]["totals"]["counts"]["unsupported_correct"], 0)
        self.assertGreater(report["reference_metrics"]["totals"]["false_rejection_rate"], 0.0)


class IndependenceLedgerTests(unittest.TestCase):
    def test_a_first_evaluation_is_independent(self):
        self.assertTrue(evaluation.independence([], results_sha256="r", guard_sha256="g1")["independent_of_guard_changes"])

    def test_same_results_evaluated_by_another_guard_is_flagged(self):
        ledger = [{"split": "validation", "results_sha256": "r", "guard_sha256": "g1"}]
        flagged = evaluation.independence(ledger, results_sha256="r", guard_sha256="g2")
        self.assertFalse(flagged["independent_of_guard_changes"])
        self.assertEqual(flagged["evaluated_before_by_other_guards"], ["g1"])

    def test_same_guard_twice_or_other_results_stay_independent(self):
        ledger = [{"split": "validation", "results_sha256": "r", "guard_sha256": "g1"}]
        self.assertTrue(evaluation.independence(ledger, results_sha256="r", guard_sha256="g1")["independent_of_guard_changes"])
        self.assertTrue(evaluation.independence(ledger, results_sha256="other", guard_sha256="g2")["independent_of_guard_changes"])

    def test_the_ledger_is_read_back_line_by_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.jsonl"
            self.assertEqual(evaluation.read_ledger(path), [])
            path.write_text(json.dumps({"a": 1}) + "\n\n" + json.dumps({"a": 2}) + "\n", encoding="utf-8")
            self.assertEqual([e["a"] for e in evaluation.read_ledger(path)], [1, 2])


class SplitProtectionTests(unittest.TestCase):
    def test_the_test_split_cannot_be_requested(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            evaluation.build_parser().parse_args(["--split", "test", "--results", "x", "--out-dir", "y"])
        self.assertEqual(caught.exception.code, 2)

    def test_the_script_never_names_the_test_view(self):
        source = (Path(evaluation.__file__)).read_text(encoding="utf-8")
        self.assertNotIn("eval_test", source)
        self.assertNotIn('"test"', source)


if __name__ == "__main__":
    unittest.main()
