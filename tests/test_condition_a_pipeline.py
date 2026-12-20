"""Tests of condition A (prompt-only). The model is never called: Ollama is faked or the adapter is a stub."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts import condition_a_pipeline as a_module
from scripts import experiment_adapter, model_setup
from scripts.condition_a_pipeline import ConditionAError, ConditionAPipeline

ROOT = Path(__file__).resolve().parents[1]
QUERY = "Two travellers from Lyon to Alger, one way, 2027-01-15, 500 EUR each."


class RecordingAdapter:
    def __init__(self, status="ok", error=None):
        self.calls: list[dict] = []
        self.status, self.error = status, error

    def run(self, query_text, **kwargs):
        self.calls.append({"query_text": query_text, **kwargs})
        if self.error is not None:
            raise self.error
        return SimpleNamespace(status=self.status, schema_valid=self.status == "ok", prompt_hash="h",
                               selected_demo_ids=[], parsed_output={})


class ConditionAPipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.traces = Path(self.temp.name) / "traces"

    def pipeline(self, adapter):
        return ConditionAPipeline(adapter=adapter, trace_dir=self.traces)

    def run_query(self, pipeline, **overrides):
        values = dict(experiment_id="exp-a", query_id="val-0001", reference_date="2026-12-18")
        values.update(overrides)
        return pipeline.run(QUERY, **values)

    # 1-2. no retrieval component is imported nor reachable
    def test_importing_condition_a_loads_no_retrieval_component(self):
        code = (
            "import sys; import scripts.condition_a_pipeline, scripts.run_condition_a_validation; "
            "bad = [m for m in ('scripts.dense_retriever','scripts.dense_retrieval','scripts.bm25_retriever',"
            "'scripts.rrf_fusion','scripts.demo_packer','scripts.gguf_token_counter','scripts.condition_c_pipeline')"
            " if m in sys.modules]; "
            "print(bad); sys.exit(1 if bad else 0)"
        )
        done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_pipeline_source_names_no_gold_store_or_retriever(self):
        names = set(vars(a_module))
        for forbidden in ("DenseRetriever", "BM25Retriever", "demo_packer", "FrozenCorpusGoldStore", "reciprocal_rank_fusion"):
            self.assertNotIn(forbidden, names)

    # 3. the adapter is called with condition A and no demonstration
    def test_adapter_receives_condition_a_and_no_demonstration(self):
        adapter = RecordingAdapter()
        result = self.run_query(self.pipeline(adapter))
        call = adapter.calls[0]
        self.assertEqual((call["condition"], call["demonstrations"]), ("A", []))
        self.assertEqual((call["experiment_id"], call["query_id"], call["reference_date"]),
                         ("exp-a", "val-0001", "2026-12-18"))
        self.assertEqual(call["query_text"], QUERY)
        self.assertEqual(result.pipeline_trace["selected_demo_ids"], [])

    # 4. same real adapter, same frozen prompt as the other conditions, no demonstration in the messages
    def test_real_adapter_with_faked_ollama_sends_the_frozen_prompt_without_demonstrations(self):
        gold = json.loads((ROOT / "corpus/data/annotated_examples_v0.2.1.jsonl").read_text(encoding="utf-8")
                          .splitlines()[0])["gold_output"]
        response = {"model": model_setup.MANIFEST["ollama_name"],
                    "message": {"content": json.dumps(gold, ensure_ascii=False)}}
        pipeline = ConditionAPipeline(adapter=experiment_adapter.ExperimentAdapter(Path(self.temp.name) / "ad"),
                                      trace_dir=self.traces)
        with (
            patch.object(model_setup, "configured_model", return_value=model_setup.MANIFEST["ollama_name"]),
            patch.object(model_setup, "check_runtime", return_value="ollama"),
            patch.object(model_setup, "verify_registered_model", return_value={}),
            patch.object(model_setup, "api", side_effect=[response]) as api,
        ):
            result = self.run_query(pipeline)
        payload = api.call_args.args[1]
        self.assertEqual(payload["messages"][0]["content"], experiment_adapter.SYSTEM_PROMPT)
        self.assertEqual(len(payload["messages"]), 2)
        user = payload["messages"][1]["content"]
        self.assertNotIn("Selected demonstrations", user)   # empty knowledge context
        self.assertNotIn("gold_output", user)
        self.assertEqual(user, experiment_adapter.build_messages(QUERY, "2026-12-18", [])[1]["content"])
        self.assertEqual(payload["options"], model_setup.generation_options())
        self.assertIs(payload["stream"], False)
        self.assertEqual(result.adapter_trace.selected_demo_ids, [])
        self.assertEqual(result.adapter_trace.status, "ok")

    # 5. input validation identical to B/C, before any model call
    def test_caller_errors_are_raised_before_any_model_call(self):
        adapter = RecordingAdapter()
        pipeline = self.pipeline(adapter)
        with self.assertRaises(ValueError):
            pipeline.run("   ", experiment_id="e", query_id="q", reference_date="2026-12-18")
        with self.assertRaises(ValueError):
            pipeline.run(QUERY, experiment_id="", query_id="q", reference_date="2026-12-18")
        with self.assertRaises(experiment_adapter.ExperimentInputError):
            pipeline.run("x" * (experiment_adapter.MAX_QUERY_CHARS + 1), experiment_id="e", query_id="q",
                         reference_date="2026-12-18")
        with self.assertRaises(Exception):
            pipeline.run(QUERY, experiment_id="e", query_id="q", reference_date="not-a-date")
        self.assertEqual(adapter.calls, [])

    # 6. adapter failure is explicit, traced, never replaced by an empty answer
    def test_adapter_exception_is_persisted_and_raised_as_condition_error(self):
        pipeline = self.pipeline(RecordingAdapter(error=RuntimeError("boom")))
        with self.assertRaises(ConditionAError) as caught:
            self.run_query(pipeline)
        self.assertEqual(caught.exception.stage, "adapter")
        lines = [json.loads(line) for path in self.traces.glob("*.jsonl") for line in path.read_text().splitlines()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["status"], "adapter_error")
        self.assertEqual(lines[0]["error"]["message"], "boom")

    def test_non_ok_adapter_status_is_kept_not_hidden(self):
        result = self.run_query(self.pipeline(RecordingAdapter(status="invalid_json")))
        self.assertEqual(result.pipeline_trace["status"], "adapter_invalid_json")

    # 7. traceability without text or gold
    def test_pipeline_trace_is_traceable_and_holds_neither_query_text_nor_gold(self):
        self.run_query(self.pipeline(RecordingAdapter()))
        text = "".join(path.read_text() for path in self.traces.glob("*.jsonl"))
        trace = json.loads(text.splitlines()[0])
        for key in ("experiment_id", "query_id", "condition", "reference_date", "query_text_sha256", "latency_ms"):
            self.assertIn(key, trace)
        self.assertEqual(trace["condition"], "A")
        self.assertNotIn(QUERY, text)
        self.assertNotIn("gold_output", text)

    def test_static_description_declares_no_retrieval_no_packing(self):
        description = self.pipeline(RecordingAdapter()).static_description()
        self.assertEqual((description["retrieval"], description["packing"], description["demonstrations"]),
                         (None, None, 0))


if __name__ == "__main__":
    unittest.main()
