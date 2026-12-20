"""Tests of the condition B validation runner (bookkeeping, manifest, resume guard, scoring parity).

Scoring tests use the official CoalitionTravel evaluator and are skipped unless
``RIFT_COALITIONTRAVEL_ROOT`` points to a CoalitionTravel checkout (pydantic>=2.8 required).
No test calls a model.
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

from scripts import run_condition_b_validation as runner_b
from scripts import run_condition_c_validation as runner_c
from scripts.dense_retrieval import ConditionBError

SOURCE_ROOT = os.environ.get("RIFT_COALITIONTRAVEL_ROOT")
RECORD = {"id": "val-0001", "reference_date": "2026-12-18", "text": "Lyon Alger"}


@dataclass
class FakeAdapterTrace:
    status: str = "ok"
    schema_valid: bool = True
    parsed_output: dict | None = field(default_factory=lambda: {"destination": "Alger"})
    validation_errors: list = field(default_factory=list)
    latency_ms: float = 12.0


def fake_result(adapter_trace=None, accepted=("train-0001",), skipped=()):
    trace = {
        "accepted_ids": list(accepted), "skipped_ids": list(skipped), "demo_token_count": 120,
        "demo_block_sha256": "ab" * 32,
        "latency_ms": {"dense": 10.0, "packing": 5.0, "adapter": 100.0, "total": 115.0},
    }
    return SimpleNamespace(
        adapter_trace=adapter_trace or FakeAdapterTrace(), retrieval_trace=trace, dense_hits=[1] * 20,
    )


class ExecutionTests(unittest.TestCase):
    def test_outcome_rows_keep_failures_visible_and_hold_no_gold_text(self):
        ok = runner_b.outcome_row(RECORD, result=fake_result())
        self.assertIsNone(ok["error"])
        self.assertEqual(ok["parsed_output"], {"destination": "Alger"})
        self.assertNotIn("gold_output", json.dumps(ok))
        for lexical_key in ("bm25_hits", "fused_candidates"):
            self.assertNotIn(lexical_key, ok)
        bad = runner_b.outcome_row(RECORD, result=fake_result(FakeAdapterTrace("invalid_json", False, None)))
        self.assertEqual(bad["error"], "adapter_invalid_json")
        self.assertIsNone(bad["parsed_output"])
        failed = runner_b.outcome_row(RECORD, error=ConditionBError("packing", RuntimeError("no tokenizer")))
        self.assertEqual(failed["error"], "condition_b_packing_error")
        self.assertIn("no tokenizer", failed["error_detail"])

    def test_run_queries_records_errors_and_supports_resume(self):
        calls: list[str] = []

        class Pipeline:
            def run(self, text, *, experiment_id, query_id, reference_date):
                calls.append(query_id)
                if query_id == "val-0002":
                    raise ConditionBError("dense", RuntimeError("encoder failed"))
                return fake_result()

        records = [{**RECORD, "id": f"val-{i:04d}"} for i in range(1, 4)]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "out" / "results.jsonl"
            rows = runner_b.run_queries(Pipeline(), records, experiment_id="e", results_path=path,
                                        resume=False, log=lambda *_: None)
            self.assertEqual(calls, ["val-0001", "val-0002", "val-0003"])
            self.assertEqual(rows["val-0002"]["error"], "condition_b_dense_error")
            self.assertEqual(len(path.read_text(encoding="utf-8").splitlines()), 3)
            with self.assertRaisesRegex(runner_b.RunnerError, "already exists"):
                runner_b.run_queries(Pipeline(), records, experiment_id="e", results_path=path,
                                     resume=False, log=lambda *_: None)
            calls.clear()
            runner_b.run_queries(Pipeline(), records, experiment_id="e", results_path=path,
                                 resume=True, log=lambda *_: None)
            self.assertEqual(calls, [])  # everything was already done

    def test_aggregates(self):
        records = [{**RECORD, "id": f"val-{i:04d}"} for i in range(1, 4)]
        rows = {
            "val-0001": runner_b.outcome_row(records[0], result=fake_result(skipped=("train-0002",))),
            "val-0002": runner_b.outcome_row(records[1], result=fake_result()),
            "val-0003": runner_b.outcome_row(records[2], error=ConditionBError("dense", RuntimeError("x"))),
        }
        summary = runner_b.aggregate_rows(records, rows)
        self.assertEqual(summary["queries_with_error"], 1)
        self.assertEqual(summary["retrieval"]["queries_with_skipped_demos"], 1)
        self.assertEqual(summary["retrieval"]["queries_with_empty_dense"], 0)
        self.assertEqual(summary["latency"]["total"]["n"], 2)
        self.assertEqual(summary["latency"]["dense"]["p50_ms"], 10.0)
        self.assertNotIn("queries_with_empty_bm25", summary["retrieval"])


class CommandLineGuardTests(unittest.TestCase):
    def test_test_split_needs_an_explicit_confirmation_before_anything_is_read(self):
        error = io.StringIO()
        with contextlib.redirect_stderr(error):
            code = runner_b.main(["--split", "test", "--source-root", "/nonexistent"])
        self.assertEqual(code, 2)
        self.assertIn("--confirm-final-test", error.getvalue())

    def test_source_root_is_required(self):
        error = io.StringIO()
        with contextlib.redirect_stderr(error), unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(runner_b.ENV_SOURCE_ROOT, None)
            code = runner_b.main(["--split", "validation"])
        self.assertEqual(code, 2)
        self.assertIn("--source-root", error.getvalue())

    def test_default_output_and_experiment_names_are_independent_of_condition_c(self):
        """Run ``main`` up to the pipeline construction and look at what it actually decides."""
        captured: dict = {}

        def fake_from_defaults(**kwargs):
            captured.update(kwargs)
            raise runner_b.RunnerError("stop before building anything heavy")

        with (
            unittest.mock.patch.object(runner_b, "load_eval_records", return_value=([RECORD], {"sha256": "x"})),
            unittest.mock.patch("scripts.dense_retrieval.ConditionBPipeline.from_defaults", fake_from_defaults),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            code = runner_b.main(["--split", "validation", "--source-root", "/unused", "--retrieval-only"])
        self.assertEqual(code, 2)
        trace_dir = Path(captured["trace_dir"])
        self.assertEqual(trace_dir.name, "retrieval_traces")
        self.assertEqual(trace_dir.parent.parent, runner_b.ROOT / "runs" / "condition_b")
        self.assertTrue(trace_dir.parent.name.startswith("condition-b-validation-"))
        self.assertNotIn("condition_c", str(trace_dir))
        self.assertNotIn("condition-c", str(trace_dir))


def manifest_b(**overrides):
    values = dict(
        experiment_id="exp-b", split="validation", dataset_sha256="d" * 64, git_commit="c" * 40,
        model_digest="m" * 64, parameters={"generation": {"seed": 0}, "pipeline": {"k": 20}},
        retrieval_only=False,
    )
    values.update(overrides)
    return runner_b.build_run_manifest_b(**values)


class RunManifestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name) / "run"

    def test_manifest_identifies_condition_b_and_every_required_field(self):
        manifest = manifest_b()
        self.assertEqual(manifest["condition"], "B")
        for name in ("experiment_id", "split", "dataset_sha256", "git_commit", "model_digest",
                     "parameters_sha256", "retrieval_only", "parameters"):
            self.assertIn(name, manifest)
        self.assertEqual(manifest["parameters_sha256"], runner_c.parameters_hash(manifest["parameters"]))

    def test_manifest_records_date_environment_and_hashes_without_comparing_them_on_resume(self):
        parameters = {"system_prompt_sha256": "p" * 64, "output_schema_sha256": "s" * 64,
                      "pipeline": {"corpus_sha256": "c" * 64}}
        first = manifest_b(parameters=parameters, runtime={"python": "3.14.0"})
        self.assertEqual((first["system_prompt_sha256"], first["output_schema_sha256"], first["corpus_sha256"]),
                         ("p" * 64, "s" * 64, "c" * 64))
        self.assertEqual(first["runtime"], {"python": "3.14.0"})
        self.assertTrue(first["created_utc"])
        runner_b.prepare_run_manifest(self.directory, first, resume=False)
        later = manifest_b(parameters=parameters, runtime={"python": "3.14.1"})  # other session, other date
        later["created_utc"] = "2099-01-01T00:00:00+00:00"
        runner_b.prepare_run_manifest(self.directory, later, resume=True)  # accepted: same experiment

    def test_valid_resume_is_accepted(self):
        runner_b.prepare_run_manifest(self.directory, manifest_b(), resume=False)
        runner_b.prepare_run_manifest(self.directory, manifest_b(), resume=True)

    def test_resume_without_manifest_or_with_a_corrupt_one_is_refused(self):
        self.directory.mkdir(parents=True)
        (self.directory / "results.jsonl").write_text('{"id": "val-0001"}\n', encoding="utf-8")
        with self.assertRaisesRegex(runner_b.RunnerError, "missing"):
            runner_b.prepare_run_manifest(self.directory, manifest_b(), resume=True)
        (self.directory / runner_c.RUN_MANIFEST_NAME).write_text("{not json", encoding="utf-8")
        with self.assertRaisesRegex(runner_b.RunnerError, "unreadable"):
            runner_b.prepare_run_manifest(self.directory, manifest_b(), resume=True)

    def test_resume_is_refused_on_every_divergence_including_the_condition(self):
        runner_b.prepare_run_manifest(self.directory, manifest_b(), resume=False)
        cases = {
            "split": dict(split="test"),
            "dataset": dict(dataset_sha256="e" * 64),
            "commit": dict(git_commit="f" * 40),
            "model digest": dict(model_digest="n" * 64),
            "parameters": dict(parameters={"generation": {"seed": 1}, "pipeline": {"k": 20}}),
            "experiment id": dict(experiment_id="exp-2"),
        }
        for label, overrides in cases.items():
            with self.subTest(label), self.assertRaisesRegex(runner_b.RunnerError, "cannot resume"):
                runner_b.prepare_run_manifest(self.directory, manifest_b(**overrides), resume=True)
        c_manifest = runner_c.build_run_manifest(
            experiment_id="exp-b", split="validation", dataset_sha256="d" * 64, git_commit="c" * 40,
            model_digest="m" * 64, parameters={"generation": {"seed": 0}, "pipeline": {"k": 20}},
            retrieval_only=False,
        )
        with self.assertRaisesRegex(runner_b.RunnerError, "condition"):
            runner_b.prepare_run_manifest(self.directory, c_manifest, resume=True)  # never mix B and C

    def test_a_new_run_never_overwrites_an_existing_one(self):
        runner_b.prepare_run_manifest(self.directory, manifest_b(), resume=False)
        before = (self.directory / runner_c.RUN_MANIFEST_NAME).read_bytes()
        with self.assertRaisesRegex(runner_b.RunnerError, "already holds a run"):
            runner_b.prepare_run_manifest(self.directory, manifest_b(experiment_id="exp-2"), resume=False)
        self.assertEqual((self.directory / runner_c.RUN_MANIFEST_NAME).read_bytes(), before)

    def test_building_a_b_manifest_does_not_alter_the_c_manifest_contract(self):
        manifest_b()
        c_manifest = runner_c.build_run_manifest(
            experiment_id="e", split="validation", dataset_sha256="d" * 64, git_commit="c" * 40,
            model_digest="m" * 64, parameters={"a": 1}, retrieval_only=False,
        )
        self.assertEqual(c_manifest["condition"], "C")

    def test_experimental_parameters_describe_the_b_pipeline_without_runtime(self):
        pipeline = SimpleNamespace(
            static_description=lambda: {"condition": "B", "dense": {"top_k": 20}, "runtime": {"python": "3.14"}}
        )
        parameters = runner_c.experimental_parameters(pipeline)
        self.assertEqual(parameters["pipeline"], {"condition": "B", "dense": {"top_k": 20}})
        self.assertEqual(parameters["generation"]["seed"], 0)
        self.assertEqual(parameters["generation"]["repeat_penalty"], 1.05)
        self.assertEqual((parameters["generation"]["top_k"], parameters["generation"]["top_p"]), (20, 0.8))


@unittest.skipUnless(SOURCE_ROOT, "set RIFT_COALITIONTRAVEL_ROOT to the CoalitionTravel checkout")
class ScoringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ct = runner_c.load_coalitiontravel(Path(SOURCE_ROOT))
        cls.records = runner_c.load_eval_records(Path(SOURCE_ROOT), "validation")[0][:6]

    def rows(self, status="ok"):
        return {
            record["id"]: {
                "id": record["id"], "error": None, "adapter_status": status, "schema_valid": True,
                "parsed_output": dict(record["expected"]),
            }
            for record in self.records
        }

    def test_the_official_scorer_is_the_one_of_condition_c(self):
        self.assertIs(runner_b.score_rows, runner_c.score_rows)
        metrics = runner_b.score_rows(self.records, self.rows(), self.ct)
        self.assertEqual(metrics["request_exact_match"], 1.0)
        self.assertEqual(metrics["json_valid_rate"], 1.0)

    def test_provider_errors_and_invalid_responses_are_never_valid_json(self):
        statuses = ["ok", "schema_invalid", "provider_error", "model_unavailable", "invalid_json", "bad_response",
                    None, "brand_new_status"]
        records = [{**self.records[0], "id": f"val-x{i}"} for i in range(len(statuses))]
        rows = {}
        for record, status in zip(records, statuses):
            produced = status in ("ok", "schema_invalid")
            rows[record["id"]] = {
                "id": record["id"], "error": None if produced else f"adapter_{status}",
                "adapter_status": status, "schema_valid": status == "ok",
                "parsed_output": dict(record["expected"]) if produced else None,
            }
        metrics = runner_b.score_rows(records, rows, self.ct)
        self.assertEqual(metrics["json_valid_rate"], 2 / len(statuses))


if __name__ == "__main__":
    unittest.main()
