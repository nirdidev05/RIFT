"""Tests of the condition C validation runner (inputs, execution bookkeeping, scoring).

Scoring tests use the official CoalitionTravel evaluator and are skipped unless
``RIFT_COALITIONTRAVEL_ROOT`` points to a CoalitionTravel checkout (pydantic>=2.8 required).
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
import unittest.mock
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

from scripts import run_condition_c_validation as runner
from scripts.condition_c_pipeline import ConditionCError

SOURCE_ROOT = os.environ.get("RIFT_COALITIONTRAVEL_ROOT")


class InputTests(unittest.TestCase):
    def test_eval_file_hash_mismatch_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / runner.DATASET_RELATIVE_DIRECTORY
            target.mkdir(parents=True)
            (target / "eval_validation.jsonl").write_text('{"id":"val-0001"}\n', encoding="utf-8")
            with self.assertRaisesRegex(runner.RunnerError, "SHA-256 mismatch"):
                runner.load_eval_records(Path(directory), "validation")

    def test_missing_file_and_unknown_split(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(runner.RunnerError, "missing"):
                runner.load_eval_records(Path(directory), "validation")
        with self.assertRaisesRegex(runner.RunnerError, "split must be"):
            runner.load_eval_records(Path("/nonexistent"), "train")

    @unittest.skipUnless(SOURCE_ROOT, "set RIFT_COALITIONTRAVEL_ROOT")
    def test_official_views_load_with_their_pinned_hashes(self):
        validation, info = runner.load_eval_records(Path(SOURCE_ROOT), "validation")
        test, _ = runner.load_eval_records(Path(SOURCE_ROOT), "test")
        self.assertEqual((len(validation), len(test)), (150, 300))
        self.assertEqual(info["sha256"][:12], "d35f46fcc11b")
        self.assertTrue(all(r["id"].startswith("val-") for r in validation))
        self.assertTrue(all(r["id"].startswith("test-") for r in test))
        self.assertFalse({r["id"] for r in validation} & {r["id"] for r in test})

    def test_selection_by_limit_and_ids(self):
        records = [{"id": f"val-{i:04d}"} for i in range(1, 6)]
        self.assertEqual([r["id"] for r in runner.select_records(records, limit=2, ids=None)], ["val-0001", "val-0002"])
        self.assertEqual([r["id"] for r in runner.select_records(records, limit=None, ids=["val-0004"])], ["val-0004"])
        with self.assertRaisesRegex(runner.RunnerError, "unknown query ids"):
            runner.select_records(records, limit=None, ids=["val-9999"])
        with self.assertRaisesRegex(runner.RunnerError, "positive"):
            runner.select_records(records, limit=0, ids=None)

    def test_test_split_needs_an_explicit_confirmation_before_anything_is_read(self):
        error = io.StringIO()
        with contextlib.redirect_stderr(error):
            code = runner.main(["--split", "test", "--source-root", "/nonexistent"])
        self.assertEqual(code, 2)
        self.assertIn("--confirm-final-test", error.getvalue())

    def test_source_root_is_required(self):
        error = io.StringIO()
        with contextlib.redirect_stderr(error), unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(runner.ENV_SOURCE_ROOT, None)
            code = runner.main(["--split", "validation"])
        self.assertEqual(code, 2)
        self.assertIn("--source-root", error.getvalue())


@dataclass
class FakeAdapterTrace:
    status: str = "ok"
    schema_valid: bool = True
    parsed_output: dict | None = field(default_factory=lambda: {"destination": "Alger"})
    validation_errors: list = field(default_factory=list)
    latency_ms: float = 12.0


def fake_result(adapter_trace=None, accepted=("train-0001",), skipped=(), bm25=3):
    trace = {
        "accepted_ids": list(accepted), "skipped_ids": list(skipped), "demo_token_count": 120,
        "demo_block_sha256": "ab" * 32,
        "latency_ms": {"dense": 10.0, "bm25": 2.0, "fusion": 0.1, "packing": 5.0, "adapter": 100.0, "total": 117.1},
    }
    return SimpleNamespace(
        adapter_trace=adapter_trace or FakeAdapterTrace(),
        retrieval_trace=trace,
        dense_hits=[1] * 20,
        bm25_hits=[1] * bm25,
        fused=[1] * 22,
    )


RECORD = {"id": "val-0001", "reference_date": "2026-12-18", "text": "Lyon Alger"}


class ExecutionTests(unittest.TestCase):
    def test_outcome_rows_keep_failures_visible_and_hold_no_gold_text(self):
        ok = runner.outcome_row(RECORD, result=fake_result())
        self.assertIsNone(ok["error"])
        self.assertEqual(ok["parsed_output"], {"destination": "Alger"})
        self.assertNotIn("gold_output", json.dumps(ok))
        bad = runner.outcome_row(RECORD, result=fake_result(FakeAdapterTrace("invalid_json", False, None)))
        self.assertEqual(bad["error"], "adapter_invalid_json")
        self.assertIsNone(bad["parsed_output"])
        failed = runner.outcome_row(RECORD, error=ConditionCError("packing", RuntimeError("no tokenizer")))
        self.assertEqual(failed["error"], "condition_c_packing_error")
        self.assertIn("no tokenizer", failed["error_detail"])

    def test_retrieval_only_adapter_is_explicit_and_not_an_error(self):
        trace = runner.RetrievalOnlyAdapter().run(
            "q", experiment_id="e", condition="C", query_id="q", reference_date="2026-12-18",
            demonstrations=[{"example_id": "train-0001"}],
        )
        self.assertEqual((trace.status, trace.selected_demo_ids), ("skipped", ["train-0001"]))
        row = runner.outcome_row(RECORD, result=fake_result(FakeAdapterTrace("skipped", False, None)))
        self.assertIsNone(row["error"])

    def test_run_queries_records_errors_and_supports_resume(self):
        calls: list[str] = []

        class Pipeline:
            def run(self, text, *, experiment_id, query_id, reference_date):
                calls.append(query_id)
                if query_id == "val-0002":
                    raise ConditionCError("dense", RuntimeError("encoder failed"))
                return fake_result()

        records = [{**RECORD, "id": f"val-{i:04d}"} for i in range(1, 4)]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "out" / "results.jsonl"
            rows = runner.run_queries(Pipeline(), records, experiment_id="e", results_path=path,
                                      resume=False, log=lambda *_: None)
            self.assertEqual(calls, ["val-0001", "val-0002", "val-0003"])
            self.assertEqual(rows["val-0002"]["error"], "condition_c_dense_error")
            self.assertEqual(len(path.read_text(encoding="utf-8").splitlines()), 3)
            with self.assertRaisesRegex(runner.RunnerError, "already exists"):
                runner.run_queries(Pipeline(), records, experiment_id="e", results_path=path,
                                   resume=False, log=lambda *_: None)
            calls.clear()
            runner.run_queries(Pipeline(), records, experiment_id="e", results_path=path,
                               resume=True, log=lambda *_: None)
            self.assertEqual(calls, [])  # everything was already done

    def test_aggregates(self):
        records = [{**RECORD, "id": f"val-{i:04d}"} for i in range(1, 4)]
        rows = {
            "val-0001": runner.outcome_row(records[0], result=fake_result(skipped=("train-0002",))),
            "val-0002": runner.outcome_row(records[1], result=fake_result(bm25=0)),
            "val-0003": runner.outcome_row(records[2], error=ConditionCError("bm25", RuntimeError("x"))),
        }
        summary = runner.aggregate_rows(records, rows)
        self.assertEqual(summary["queries_with_error"], 1)
        self.assertEqual(summary["retrieval"]["queries_with_empty_bm25"], 1)
        self.assertEqual(summary["retrieval"]["queries_with_skipped_demos"], 1)
        self.assertEqual(summary["latency"]["total"]["n"], 2)
        self.assertEqual(summary["latency"]["dense"]["p50_ms"], 10.0)


def make_manifest(**overrides):
    values = dict(
        experiment_id="exp-1", split="validation", dataset_sha256="d" * 64, git_commit="c" * 40,
        model_digest="m" * 64, parameters={"generation": {"seed": 0}, "pipeline": {"k": 60}},
        retrieval_only=False,
    )
    values.update(overrides)
    return runner.build_run_manifest(**values)


class RunManifestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name) / "run"

    def start(self, **overrides):
        runner.prepare_run_manifest(self.directory, make_manifest(**overrides), resume=False)

    def test_new_run_writes_a_complete_manifest(self):
        self.start()
        stored = json.loads((self.directory / runner.RUN_MANIFEST_NAME).read_text(encoding="utf-8"))
        for name in runner.MANIFEST_IDENTITY_FIELDS:
            self.assertIn(name, stored)
        self.assertEqual(stored["split"], "validation")
        self.assertEqual(stored["model_digest"], "m" * 64)
        self.assertEqual(stored["parameters_sha256"], runner.parameters_hash(stored["parameters"]))
        self.assertEqual([p.name for p in self.directory.iterdir()], [runner.RUN_MANIFEST_NAME])  # no temp file

    def test_valid_resume_is_accepted_and_leaves_the_manifest_untouched(self):
        self.start()
        path = self.directory / runner.RUN_MANIFEST_NAME
        before = path.read_bytes()
        runner.prepare_run_manifest(self.directory, make_manifest(), resume=True)
        self.assertEqual(path.read_bytes(), before)

    def test_resume_without_manifest_is_refused(self):
        self.directory.mkdir(parents=True)
        (self.directory / "results.jsonl").write_text('{"id": "val-0001"}\n', encoding="utf-8")
        with self.assertRaisesRegex(runner.RunnerError, "manifest|missing"):
            runner.prepare_run_manifest(self.directory, make_manifest(), resume=True)

    def test_resume_is_refused_on_every_divergence(self):
        self.start()
        cases = {
            "split": dict(split="test"),
            "dataset": dict(dataset_sha256="e" * 64),
            "commit": dict(git_commit="f" * 40),
            "model digest": dict(model_digest="n" * 64),
            "parameters": dict(parameters={"generation": {"seed": 1}, "pipeline": {"k": 60}}),
            "experiment id": dict(experiment_id="exp-2"),
            "retrieval only": dict(retrieval_only=True, model_digest=None),
        }
        for label, overrides in cases.items():
            with self.subTest(label):
                with self.assertRaisesRegex(runner.RunnerError, "cannot resume"):
                    runner.prepare_run_manifest(self.directory, make_manifest(**overrides), resume=True)

    def test_corrupt_manifest_is_refused(self):
        self.start()
        (self.directory / runner.RUN_MANIFEST_NAME).write_text("{not json", encoding="utf-8")
        with self.assertRaisesRegex(runner.RunnerError, "unreadable"):
            runner.prepare_run_manifest(self.directory, make_manifest(), resume=True)

    def test_new_run_never_overwrites_an_existing_run(self):
        self.start()
        before = (self.directory / runner.RUN_MANIFEST_NAME).read_bytes()
        with self.assertRaisesRegex(runner.RunnerError, "already holds a run"):
            self.start(experiment_id="exp-2")
        self.assertEqual((self.directory / runner.RUN_MANIFEST_NAME).read_bytes(), before)
        other = Path(self.temp.name) / "legacy"
        other.mkdir()
        (other / "results.jsonl").write_text("", encoding="utf-8")  # results without manifest
        with self.assertRaisesRegex(runner.RunnerError, "already holds a run"):
            runner.prepare_run_manifest(other, make_manifest(), resume=False)

    def test_manifest_requires_a_known_commit(self):
        with self.assertRaisesRegex(runner.RunnerError, "commit"):
            make_manifest(git_commit=None)

    def test_atomic_write_leaves_the_old_file_if_the_replace_fails(self):
        target = Path(self.temp.name) / "m.json"
        runner.write_json_atomic(target, {"v": 1})
        with unittest.mock.patch.object(runner.os, "replace", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                runner.write_json_atomic(target, {"v": 2})
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"v": 1})
        self.assertEqual([p.name for p in Path(self.temp.name).iterdir() if p.name != "run"], ["m.json"])

    def test_parameters_hash_depends_on_content_not_on_key_order(self):
        self.assertEqual(runner.parameters_hash({"a": 1, "b": 2}), runner.parameters_hash({"b": 2, "a": 1}))
        self.assertNotEqual(runner.parameters_hash({"a": 1}), runner.parameters_hash({"a": 2}))

    def test_experimental_parameters_cover_generation_prompt_schema_and_pipeline_without_runtime(self):
        pipeline = SimpleNamespace(static_description=lambda: {"rrf": {"k": 60}, "runtime": {"python": "3.14"}})
        parameters = runner.experimental_parameters(pipeline)
        self.assertEqual(parameters["generation"]["seed"], 0)
        self.assertEqual(parameters["pipeline"], {"rrf": {"k": 60}})
        for key in ("model_name", "prompt_version", "system_prompt_sha256", "output_schema_sha256"):
            self.assertTrue(parameters[key])

    def test_model_digest_comes_from_the_verified_runtime_and_is_never_invented(self):
        from scripts import model_setup

        with unittest.mock.patch.object(model_setup, "check_runtime", return_value="ollama"), \
                unittest.mock.patch.object(model_setup, "verify_registered_model", return_value={"digest": "abc"}):
            self.assertEqual(runner.verified_model_digest(), "abc")
        with unittest.mock.patch.object(model_setup, "check_runtime", return_value="ollama"), \
                unittest.mock.patch.object(model_setup, "verify_registered_model", return_value={}):
            with self.assertRaisesRegex(runner.RunnerError, "digest"):
                runner.verified_model_digest()
        with unittest.mock.patch.object(model_setup, "check_runtime", side_effect=model_setup.SetupError("down")):
            with self.assertRaisesRegex(runner.RunnerError, "cannot verify"):
                runner.verified_model_digest()


class JsonValidStatusTests(unittest.TestCase):
    def test_only_ok_and_schema_invalid_produce_valid_json(self):
        self.assertEqual(runner.JSON_PRODUCING_STATUSES, {"ok", "schema_invalid"})


@unittest.skipUnless(SOURCE_ROOT, "set RIFT_COALITIONTRAVEL_ROOT to the CoalitionTravel checkout")
class ScoringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ct = runner.load_coalitiontravel(Path(SOURCE_ROOT))
        cls.records = runner.load_eval_records(Path(SOURCE_ROOT), "validation")[0][:6]

    def rows(self, mutate=None):
        rows = {}
        for index, record in enumerate(self.records):
            rows[record["id"]] = {
                "id": record["id"], "error": None, "adapter_status": "ok", "schema_valid": True,
                "parsed_output": dict(record["expected"]),
                "latency_ms": {"total": 1.0},
            }
        if mutate:
            mutate(rows)
        return rows

    def test_perfect_predictions_score_one(self):
        metrics = runner.score_rows(self.records, self.rows(), self.ct)
        self.assertEqual(metrics["request_exact_match"], 1.0)
        self.assertEqual((metrics["failed_calls"], metrics["successful_calls"]), (0, 6))
        self.assertEqual(metrics["status_exact_match"], 1.0)
        self.assertEqual(metrics["schema_valid_rate"], 1.0)
        self.assertEqual(metrics["invented_value_rate"]["overall"], 0.0)

    def test_failures_and_wrong_values_are_counted_not_dropped(self):
        def mutate(rows):
            first, second, third = (r["id"] for r in self.records[:3])
            rows[first].update(error="adapter_provider_error", parsed_output=None, schema_valid=False,
                               adapter_status="provider_error")
            rows[second]["parsed_output"] = {**rows[second]["parsed_output"], "destination": "Atlantis"}
            rows[third]["parsed_output"] = {**rows[third]["parsed_output"], "origin": "Nulle-Part"}

        metrics = runner.score_rows(self.records, self.rows(mutate), self.ct)
        self.assertEqual(metrics["samples"], 6)
        self.assertEqual(metrics["failed_calls"], 1)
        self.assertLess(metrics["request_exact_match"], 4 / 6 + 1e-9)
        self.assertEqual(metrics["errors"][0]["error"], "adapter_provider_error")
        self.assertEqual(metrics["field_exact_match"]["destination"] <= 4 / 6 + 1e-9, True)
        self.assertEqual(sum(metrics["status_confusion_matrix"][s]["extraction_error"] for s in ("invalid", "needs_clarification", "ready")), 1)

    def test_json_valid_rate_counts_only_statuses_that_produced_json(self):
        statuses = ["ok", "schema_invalid", "provider_error", "model_unavailable", "invalid_json", "bad_response",
                    None, "brand_new_status"]
        records = [{**self.records[0], "id": f"val-x{i}"} for i in range(len(statuses))]
        rows = {}
        for record, status in zip(records, statuses):
            rows[record["id"]] = {
                "id": record["id"], "error": None if status in ("ok", "schema_invalid") else f"adapter_{status}",
                "adapter_status": status, "schema_valid": status == "ok",
                "parsed_output": dict(record["expected"]) if status in ("ok", "schema_invalid") else None,
            }
        metrics = runner.score_rows(records, rows, self.ct)
        self.assertEqual(metrics["json_valid_rate"], 2 / len(statuses))
        self.assertEqual(metrics["schema_valid_rate"], 1 / len(statuses))  # unchanged definition
        for status in statuses[2:]:
            single = [{**self.records[0], "id": "val-s"}]
            row = {"val-s": {"id": "val-s", "error": "x", "adapter_status": status, "schema_valid": False,
                             "parsed_output": None}}
            self.assertEqual(runner.score_rows(single, row, self.ct)["json_valid_rate"], 0.0, status)

    def test_invented_values_are_measured_where_the_reference_is_null(self):
        everything = runner.load_eval_records(Path(SOURCE_ROOT), "validation")[0]
        target = next(r for r in everything if r["expected"].get("origin") is None)
        records = [target]

        def rows():
            return {
                target["id"]: {
                    "id": target["id"], "error": None, "adapter_status": "ok", "schema_valid": True,
                    "parsed_output": {**target["expected"], "origin": "Paris"},
                }
            }

        metrics = runner.score_rows(records, rows(), self.ct)
        self.assertEqual(metrics["invented_value_rate"]["by_field"]["origin"], 1.0)
        self.assertGreater(metrics["invented_value_rate"]["overall"], 0)


if __name__ == "__main__":
    unittest.main()
