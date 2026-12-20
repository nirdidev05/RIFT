"""Consolidation tests on fabricated runs (fake scorer, no model, no test split)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts import protocol_common as common
from scripts import protocol_consolidate as consolidate

FIELDS = ("destination", "origin", "departure_after")


def fake_scorer(record, parsed):
    if not isinstance(parsed, dict) or "destination" not in parsed:
        raise ValueError("contract violated")
    expected = record["expected"]
    fields = {f: int(parsed.get(f) == expected.get(f)) for f in FIELDS}
    kinds = {}
    for f in FIELDS:
        want, got = expected.get(f), parsed.get(f)
        kinds[f] = "correct" if fields[f] else "invented" if want is None else "omitted" if got is None else "incorrect"
    return {"exact": int(all(fields.values())), "fields": fields, "kinds": kinds,
            "expected_status": "ready", "actual_status": "ready"}


def records(n=6):
    return [{"id": f"val-{i:04d}", "case_type": "a_injection" if i == 1 else "x", "reference_date": "2026-12-18",
             "expected": {"destination": "Alger", "origin": "Lyon", "departure_after": "2027-01-15"}}
            for i in range(1, n + 1)]


GOOD = {"destination": "Alger", "origin": "Lyon", "departure_after": "2027-01-15"}


def row(i, parsed=GOOD, status="ok", valid=True, error=None, latency=100.0, accepted=None):
    return {"id": f"val-{i:04d}", "adapter_status": status, "schema_valid": valid, "error": error,
            "parsed_output": parsed if error is None and status == "ok" else None,
            "latency_ms": {"adapter": latency, "total": latency + 5}, "accepted_ids": accepted or []}


def pipeline_block(label):
    if label == "A":
        return {"retrieval": None, "packing": None, "demonstrations": 0}
    block = {"corpus_sha256": "cs", "corpus_records": 1250, "dense": {"model": "e5", "revision": "r1"},
             "packing": {"max_demos": 5, "max_tokens": 2000, "token_counter": {"counter": "gguf", "sha": "g"}}}
    if label == "C":
        block.update(bm25={"k1": 1.5}, rrf={"k": 60})
    return block


def write_run(directory: Path, label: str, rows, **manifest_overrides):
    directory.mkdir(parents=True)
    parameters = {"model_name": "m", "generation": {"seed": 0}, "prompt_version": "v3",
                  "system_prompt_sha256": "p", "output_schema_sha256": "s", "pipeline": pipeline_block(label)}
    manifest = {"condition": label, "split": "validation", "dataset_sha256": "d", "model_digest": "md",
                "git_commit": "c", "retrieval_only": False, "parameters": parameters}
    manifest.update(manifest_overrides)
    (directory / "run_manifest.json").write_text(json.dumps(manifest))
    (directory / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return directory


class ConsolidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def runs(self, a_rows, b_rows, c_rows, **overrides):
        return {
            "A": write_run(self.root / "a", "A", a_rows, **overrides.get("A", {})),
            "B": write_run(self.root / "b", "B", b_rows, **overrides.get("B", {})),
            "C": write_run(self.root / "c", "C", c_rows, **overrides.get("C", {})),
        }

    def good_rows(self, n=6):
        return [row(i) for i in range(1, n + 1)]

    def test_outputs_are_written_and_failures_are_never_dropped(self):
        wrong = dict(GOOD, destination="Oran")
        a = self.good_rows()
        b = [row(1, wrong), row(2, status="invalid_json", valid=False, error="adapter_invalid_json")] + self.good_rows()[2:]
        c = [row(1), row(2), row(3, status="provider_error", valid=False, error="adapter_provider_error")] + self.good_rows()[3:]
        out = self.root / "cmp"
        result = consolidate.consolidate(self.runs(a, b, c), records(), fake_scorer, out, simulated=True)
        for name in ("paired_results.jsonl", "metrics.json", "statistical_tests.json", "report.md"):
            self.assertTrue((out / name).is_file(), name)
        lines = [json.loads(l) for l in (out / "paired_results.jsonl").read_text().splitlines()]
        self.assertEqual([l["id"] for l in lines], [r["id"] for r in records()])
        self.assertEqual(lines[1]["B"]["status"], "parse_error")
        self.assertEqual(lines[2]["C"]["status"], "generation_error")
        metrics = result["metrics"]["conditions"]
        self.assertEqual(metrics["A"]["exact_match"]["count"], 6)
        self.assertEqual(metrics["B"]["exact_match"]["count"], 4)   # wrong value + invalid json count as misses
        self.assertEqual(metrics["B"]["queries"], 6)
        self.assertEqual(metrics["B"]["states"]["parse_error"], 1)
        self.assertEqual(metrics["C"]["states"]["generation_error"], 1)
        self.assertEqual(metrics["B"]["hallucination_taxonomy"]["measurable"]["incorrect"], 1)
        self.assertEqual(metrics["B"]["injection"]["cases"], 1)
        self.assertIn("SIMULÉ", (out / "report.md").read_text(encoding="utf-8"))

    def test_missing_row_is_interrupted_and_scoring_failure_is_scoring_error(self):
        a = self.good_rows()
        b = self.good_rows()[:5]                                  # val-0006 never ran
        c = self.good_rows()[:5] + [row(6, {"unexpected": 1})]    # accepted by the adapter, refused by the contract
        result = consolidate.consolidate(self.runs(a, b, c), records(), fake_scorer, self.root / "cmp")
        states = {k: v["states"] for k, v in result["metrics"]["conditions"].items()}
        self.assertEqual(states["B"]["interrupted"], 1)
        self.assertEqual(states["C"]["scoring_error"], 1)
        self.assertEqual(result["metrics"]["conditions"]["B"]["queries"], 6)

    def test_discordant_pairs_and_tests_link_to_query_ids(self):
        wrong = dict(GOOD, destination="Oran")
        a = [row(1, wrong)] + self.good_rows()[1:]
        b = self.good_rows()
        c = self.good_rows()
        result = consolidate.consolidate(self.runs(a, b, c), records(), fake_scorer, self.root / "cmp")
        pairs = result["metrics"]["error_analysis"]["discordant_pairs"]
        self.assertEqual(pairs["B_ok_A_fail"], ["val-0001"])
        self.assertEqual(pairs["A_ok_B_fail"], [])
        comparison = result["tests"]["exact_match"]["comparisons"]["A-B"]
        self.assertEqual((comparison["left_wins"], comparison["right_wins"]), (0, 1))
        self.assertEqual(comparison["right_only_ids"], ["val-0001"])

    def test_inconsistent_runs_are_refused(self):
        cases = {
            "digest": {"B": {"model_digest": "other"}},
            "dataset": {"C": {"dataset_sha256": "other"}},
            "commit": {"C": {"git_commit": "other"}},
            "retrieval-only": {"B": {"retrieval_only": True}},
            "condition label": {"A": {"condition": "B"}},
        }
        for name, overrides in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as directory:
                self.root = Path(directory)
                with self.assertRaises(consolidate.ConsolidationError):
                    consolidate.consolidate(self.runs(*[self.good_rows()] * 3, **overrides), records(), fake_scorer,
                                            self.root / "cmp")

    def test_frozen_parameter_divergence_is_refused(self):
        bad = write_run(self.root / "b", "B", self.good_rows())
        manifest = json.loads((bad / "run_manifest.json").read_text())
        manifest["parameters"]["generation"] = {"seed": 1}
        (bad / "run_manifest.json").write_text(json.dumps(manifest))
        runs = {"A": write_run(self.root / "a", "A", self.good_rows()), "B": bad,
                "C": write_run(self.root / "c", "C", self.good_rows())}
        with self.assertRaisesRegex(consolidate.ConsolidationError, "generation"):
            consolidate.consolidate(runs, records(), fake_scorer, self.root / "cmp")

    def test_duplicate_rows_and_foreign_ids_are_refused(self):
        duplicated = self.good_rows() + [row(1)]
        result = consolidate.consolidate(self.runs(self.good_rows(), duplicated, self.good_rows()), records(), fake_scorer,
                                         self.root / "cmp")  # diagnostic: reported, never silently merged
        self.assertEqual(result["metrics"]["diagnostics"]["B"]["duplicated_ids"], ["val-0001"])
        self.assertFalse(result["metrics"]["official"])
        self.root = Path(tempfile.mkdtemp(dir=self.temp.name))
        foreign = self.good_rows() + [row(99)]
        with self.assertRaisesRegex(consolidate.ConsolidationError, "outside"):
            consolidate.consolidate(self.runs(self.good_rows(), foreign, self.good_rows()), records(), fake_scorer,
                                    self.root / "cmp")

    def test_all_three_conditions_are_required(self):
        runs = self.runs(*[self.good_rows()] * 3)
        del runs["C"]
        with self.assertRaises(consolidate.ConsolidationError):
            consolidate.consolidate(runs, records(), fake_scorer, self.root / "cmp")

    def test_latency_components_and_temporal_bias_are_exploratory(self):
        b = [row(i, accepted=["train-1"]) for i in range(1, 7)]
        result = consolidate.consolidate(self.runs(self.good_rows(), b, b), records(), fake_scorer, self.root / "cmp",
                                         demo_years=lambda demo: [2028, 2028, 2027])
        self.assertEqual(result["metrics"]["conditions"]["B"]["latency"]["components_ms"]["adapter"]["n"], 6)
        temporal = result["metrics"]["error_analysis"]["temporal_bias"]
        self.assertEqual((temporal["status"], temporal["causal_claim"]), ("exploratory", False))


    def test_report_uses_real_ollama_counters_when_the_context_log_exists(self):
        runs = self.runs(*[self.good_rows()] * 3)
        for directory in runs.values():
            entries = [{"type": "request", "prompt_tokens": 900, "required_tokens": 1900, "num_ctx": 4096},
                       {"type": "response", "messages_sha256": "ab" * 32, "num_ctx": 4096, "prompt_eval_count": 500,
                        "eval_count": 100, "done_reason": "stop", "chat_tokens": 600}]
            (Path(directory) / "context_checks.jsonl").write_text("\n".join(json.dumps(e) for e in entries) + "\n")
        result = consolidate.consolidate(runs, records(), fake_scorer, self.root / "cmp", simulated=True)
        stats = result["metrics"]["conditions"]["B"]["ollama_token_statistics"]
        self.assertEqual((stats["max_prompt_eval_count"], stats["max_total_tokens"], stats["violations"]), (500, 600, 0))
        self.assertEqual(stats["done_reasons"], {"stop": 1})
        report = (self.root / "cmp" / "report.md").read_text(encoding="utf-8")
        self.assertIn("compteurs réels", report)
        self.assertNotIn("non disponibles", report)

    def test_report_says_unavailable_when_a_context_log_is_missing(self):
        result = consolidate.consolidate(self.runs(*[self.good_rows()] * 3), records(), fake_scorer, self.root / "cmp",
                                         simulated=True)
        self.assertIsInstance(result["metrics"]["conditions"]["A"]["ollama_token_statistics"], str)
        self.assertIn("non disponibles", (self.root / "cmp" / "report.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
