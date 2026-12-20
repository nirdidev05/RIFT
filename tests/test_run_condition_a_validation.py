"""Tests of the condition A runner: rows and statuses, resume, manifest, split guard. No model call."""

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

from scripts import run_condition_a_validation as runner_a
from scripts import run_condition_c_validation as runner_c
from scripts.condition_a_pipeline import ConditionAError

RECORD = {"id": "val-0001", "reference_date": "2026-12-18", "text": "Lyon Alger"}


@dataclass
class FakeTrace:
    status: str = "ok"
    schema_valid: bool = True
    parsed_output: dict | None = field(default_factory=lambda: {"destination": "Alger"})
    validation_errors: list = field(default_factory=list)
    latency_ms: float = 12.0


def fake_result(trace=None):
    return SimpleNamespace(adapter_trace=trace or FakeTrace(),
                           pipeline_trace={"latency_ms": {"adapter": 100.0, "total": 100.0}})


def manifest_a(**overrides):
    values = dict(experiment_id="exp-a", split="validation", dataset_sha256="d" * 64, git_commit="c" * 40,
                  model_digest="m" * 64, parameters={"generation": {"seed": 0}, "pipeline": {"condition": "A"}},
                  retrieval_only=False)
    values.update(overrides)
    return runner_a.build_run_manifest_a(**values)


class RowTests(unittest.TestCase):
    def test_rows_carry_explicit_statuses_and_no_gold(self):
        ok = runner_a.outcome_row(RECORD, result=fake_result())
        self.assertEqual((ok["status"], ok["error"], ok["accepted_ids"]), ("success", None, []))
        self.assertNotIn("gold", json.dumps(ok))
        bad = runner_a.outcome_row(RECORD, result=fake_result(FakeTrace("invalid_json", False, None)))
        self.assertEqual((bad["status"], bad["error"]), ("parse_error", "adapter_invalid_json"))
        down = runner_a.outcome_row(RECORD, result=fake_result(FakeTrace("provider_error", False, None)))
        self.assertEqual(down["status"], "generation_error")
        failed = runner_a.outcome_row(RECORD, error=ConditionAError("adapter", RuntimeError("boom")))
        self.assertEqual((failed["status"], failed["error"]), ("generation_error", "condition_a_adapter_error"))
        self.assertIn("boom", failed["error_detail"])


class ExecutionTests(unittest.TestCase):
    def test_failures_are_recorded_never_dropped_and_resume_skips_done_queries(self):
        calls: list[str] = []

        class Pipeline:
            def run(self, text, *, experiment_id, query_id, reference_date):
                calls.append(query_id)
                if query_id == "val-0002":
                    raise ConditionAError("adapter", RuntimeError("down"))
                return fake_result()

        records = [{**RECORD, "id": f"val-{i:04d}"} for i in range(1, 4)]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "out" / "results.jsonl"
            rows = runner_a.run_queries(Pipeline(), records, experiment_id="e", results_path=path,
                                        resume=False, log=lambda *_: None)
            self.assertEqual(calls, ["val-0001", "val-0002", "val-0003"])  # sequential, in order
            self.assertEqual(rows["val-0002"]["status"], "generation_error")
            self.assertEqual(len(path.read_text().splitlines()), 3)
            with self.assertRaisesRegex(runner_a.RunnerError, "already exists"):
                runner_a.run_queries(Pipeline(), records, experiment_id="e", results_path=path,
                                     resume=False, log=lambda *_: None)
            calls.clear()
            runner_a.run_queries(Pipeline(), records, experiment_id="e", results_path=path,
                                 resume=True, log=lambda *_: None)
            self.assertEqual(calls, [])

    def test_aggregates_count_statuses_and_latency(self):
        records = [{**RECORD, "id": f"val-{i:04d}"} for i in range(1, 4)]
        rows = {
            "val-0001": runner_a.outcome_row(records[0], result=fake_result()),
            "val-0002": runner_a.outcome_row(records[1], result=fake_result(FakeTrace("schema_invalid", False, None))),
            "val-0003": runner_a.outcome_row(records[2], error=ConditionAError("adapter", RuntimeError("x"))),
        }
        summary = runner_a.aggregate_rows(records, rows)
        self.assertEqual(summary["queries_with_error"], 2)
        self.assertEqual(summary["statuses"], {"generation_error": 1, "parse_error": 1, "success": 1})
        self.assertEqual(summary["latency"]["total"]["n"], 2)


class GuardTests(unittest.TestCase):
    def test_only_the_validation_split_is_accepted(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            runner_a.main(["--split", "test", "--source-root", "/nonexistent"])
        self.assertEqual(runner_a.SPLITS, ("validation",))

    def test_no_retrieval_only_and_no_final_test_option(self):
        parser = runner_a.build_parser()
        options = {opt for action in parser._actions for opt in action.option_strings}
        self.assertNotIn("--retrieval-only", options)
        self.assertNotIn("--confirm-final-test", options)

    def test_source_root_is_required(self):
        error = io.StringIO()
        with contextlib.redirect_stderr(error), unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(runner_a.ENV_SOURCE_ROOT, None)
            code = runner_a.main(["--split", "validation"])
        self.assertEqual(code, 2)
        self.assertIn("--source-root", error.getvalue())

    def test_default_output_is_the_condition_a_directory(self):
        captured: dict = {}

        def fake_pipeline(**kwargs):
            captured.update(kwargs)
            raise runner_a.RunnerError("stop")

        with (
            unittest.mock.patch.object(runner_a, "load_eval_records", return_value=([RECORD], {"sha256": "x"})),
            unittest.mock.patch.object(runner_a, "load_coalitiontravel", return_value=None),
            unittest.mock.patch("scripts.condition_a_pipeline.ConditionAPipeline", fake_pipeline),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            code = runner_a.main(["--split", "validation", "--source-root", "/unused"])
        self.assertEqual(code, 2)
        trace_dir = Path(captured["trace_dir"])
        self.assertEqual(trace_dir.name, "pipeline_traces")
        self.assertEqual(trace_dir.parent.parent, runner_a.ROOT / "runs" / "condition_a")
        self.assertTrue(trace_dir.parent.name.startswith("condition-a-validation-"))


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name) / "run"

    def test_manifest_identifies_condition_a_without_corpus(self):
        manifest = manifest_a()
        self.assertEqual(manifest["condition"], "A")
        self.assertIsNone(manifest["corpus_sha256"])
        self.assertEqual(manifest["parameters_sha256"], runner_c.parameters_hash(manifest["parameters"]))

    def test_resume_accepts_the_same_run_and_refuses_every_divergence(self):
        runner_a.prepare_run_manifest(self.directory, manifest_a(), resume=False)
        runner_a.prepare_run_manifest(self.directory, manifest_a(), resume=True)
        for name, override in {
            "split": dict(split="test"), "dataset": dict(dataset_sha256="e" * 64),
            "commit": dict(git_commit="f" * 40), "digest": dict(model_digest="n" * 64),
            "experiment": dict(experiment_id="other"),
            "parameters": dict(parameters={"generation": {"seed": 1}, "pipeline": {"condition": "A"}}),
        }.items():
            with self.subTest(name), self.assertRaises(runner_a.RunnerError):
                runner_a.prepare_run_manifest(self.directory, manifest_a(**override), resume=True)
        other_condition = manifest_a()
        other_condition["condition"] = "B"
        with self.assertRaises(runner_a.RunnerError):
            runner_a.prepare_run_manifest(self.directory, other_condition, resume=True)

    def test_a_second_fresh_run_in_the_same_directory_is_refused(self):
        runner_a.prepare_run_manifest(self.directory, manifest_a(), resume=False)
        with self.assertRaises(runner_a.RunnerError):
            runner_a.prepare_run_manifest(self.directory, manifest_a(), resume=False)

    def test_frozen_parameters_are_those_of_the_other_conditions(self):
        from scripts.condition_a_pipeline import ConditionAPipeline
        params = runner_c.experimental_parameters(ConditionAPipeline(adapter=object()))
        from scripts import experiment_adapter, model_setup
        self.assertEqual(params["generation"], model_setup.MANIFEST["ollama"]["generation"])
        self.assertEqual(params["system_prompt_sha256"], experiment_adapter.SYSTEM_PROMPT_SHA256)
        self.assertEqual(params["prompt_version"], experiment_adapter.PROMPT_VERSION)


if __name__ == "__main__":
    unittest.main()
