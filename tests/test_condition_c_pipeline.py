"""Pipeline and anti-leakage tests of condition C.

Test doubles sit at the interface level (a canned ``retrieve``, a fake adapter, a character counter).
No second E5 implementation is created; BM25 and RRF are the real components.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

from scripts import condition_c_pipeline as pipeline_module
from scripts.bm25_retriever import BM25Retriever
from scripts.condition_c_pipeline import ConditionCError, ConditionCPipeline
from scripts.demo_packer import serialize_demo
from scripts.dense_retriever import CorpusExample, DenseResult

TEXTS = [
    "Deux voyageurs de Lyon vers Alger le 2027-02-15, budget 500 EUR",
    "Trois personnes Paris Rome aller-retour juin 2027",
    "Un voyage Lisbonne Madrid en mai",
    "Quatre amis de Lille à Porto, vol direct exigé",
    "Alger Lyon retour le 2027-02-25 pour deux personnes",
    "Vacances en famille, destination à préciser",
    "Rome en octobre avec un budget de 800 EUR par personne",
    "Un seul sens Marseille Tunis 2027-03-04",
]
CORPUS = [CorpusExample(f"train-{index:04d}", text) for index, text in enumerate(TEXTS, start=1)]
QUERY = "Deux personnes de Lyon à Alger le 2027-02-15"


class FakeDense:
    """Canned Dense: same corpus object as production, ranking decided by the test."""

    def __init__(self, ids, log=None):
        self.corpus = tuple(CORPUS)
        self.ids = list(ids)
        self.log = log if log is not None else []
        self.queries: list[str] = []

    def retrieve(self, query_text):
        self.queries.append(query_text)
        self.log.append("dense")
        by_id = {c.example_id: c for c in self.corpus}
        return [
            DenseResult(example_id=i, query_text=by_id[i].query_text, score=0.9 - 0.01 * n, rank=n)
            for n, i in enumerate(self.ids, start=1)
        ]


class SpyGold:
    def __init__(self, gold, log):
        self.gold = dict(gold)
        self.log = log
        self.requested: list[str] = []

    def get(self, example_id):
        self.requested.append(example_id)
        self.log.append(f"gold:{example_id}")
        return self.gold[example_id]


class CharCounter:
    def count_tokens(self, text):
        return len(text)

    def identity(self):
        return {"counter": "test-double"}


@dataclass
class FakeTrace:
    status: str = "ok"
    prompt_hash: str = "hash"
    selected_demo_ids: tuple = ()


class FakeAdapter:
    def __init__(self, log, status="ok"):
        self.log = log
        self.status = status
        self.calls: list[dict] = []

    def run(self, query_text, *, experiment_id, condition, query_id, reference_date, demonstrations=None):
        self.log.append("adapter")
        self.calls.append(
            dict(
                query_text=query_text, experiment_id=experiment_id, condition=condition,
                query_id=query_id, reference_date=reference_date, demonstrations=demonstrations,
            )
        )
        return FakeTrace(self.status, "prompt-hash", tuple(d["example_id"] for d in demonstrations or []))


def make_gold(length_by_id=None):
    length_by_id = length_by_id or {}
    return {
        c.example_id: {"destination": "Alger", "note": "x" * length_by_id.get(c.example_id, 3)}
        for c in CORPUS
    }


class PipelineBase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.log: list[str] = []

    def build(self, *, dense_ids=("train-0005", "train-0001", "train-0002"), gold=None, counter=None,
              adapter=None, dense=None):
        dense = dense or FakeDense(dense_ids, self.log)
        self.spy = SpyGold(gold or make_gold(), self.log)
        self.adapter = adapter or FakeAdapter(self.log)
        self.pipeline = ConditionCPipeline(
            dense=dense,
            bm25=BM25Retriever(CORPUS),
            gold_source=self.spy,
            token_counter=counter or CharCounter(),
            adapter=self.adapter,
            trace_dir=self.temp.name,
        )
        return self.pipeline

    def run_query(self, **kwargs):
        return self.pipeline.run(
            QUERY, experiment_id="exp-c", query_id="q-1", reference_date="2026-12-18", **kwargs
        )


class OrderAndWiringTests(PipelineBase):
    def test_components_are_called_in_the_required_order(self):
        events: list[str] = []
        self.log = events
        self.build()
        original = pipeline_module.fuse_rrf

        def logged_fuse(*args, **kwargs):
            events.append("fusion")
            return original(*args, **kwargs)

        with patch.object(pipeline_module, "fuse_rrf", logged_fuse):
            self.run_query()
        names = [e.split(":")[0] for e in events]
        self.assertEqual(names[:2], ["dense", "fusion"])  # BM25 is real and silent
        fusion_at = events.index("fusion")
        gold_events = [i for i, e in enumerate(events) if e.startswith("gold:")]
        self.assertTrue(gold_events)
        self.assertTrue(all(i > fusion_at for i in gold_events))  # gold only after the order is final
        self.assertEqual(events[-1], "adapter")
        self.assertTrue(all(i < len(events) - 1 for i in gold_events))

    def test_adapter_receives_condition_c_and_exactly_the_accepted_demonstrations(self):
        self.build()
        result = self.run_query()
        call = self.adapter.calls[0]
        self.assertEqual(call["condition"], "C")
        self.assertEqual((call["experiment_id"], call["query_id"]), ("exp-c", "q-1"))
        self.assertEqual(call["reference_date"], "2026-12-18")
        sent = [d["example_id"] for d in call["demonstrations"]]
        self.assertEqual(sent, result.packed.accepted_ids)
        self.assertEqual(sent, result.retrieval_trace["accepted_ids"])
        self.assertEqual(set(call["demonstrations"][0]), {"example_id", "query_text", "gold_output"})

    def test_final_order_is_the_rrf_order_and_packing_never_reorders_it(self):
        self.build(gold=make_gold({"train-0005": 10_000}))  # first candidate far too long
        result = self.run_query()
        fused_ids = [c.example_id for c in result.fused]
        self.assertEqual(result.retrieval_trace["rrf_ranking"][0]["example_id"], fused_ids[0])
        self.assertEqual(fused_ids, [row["example_id"] for row in result.retrieval_trace["rrf_ranking"]])
        accepted = result.packed.accepted_ids
        self.assertEqual(accepted, [i for i in fused_ids if i in accepted])  # same relative order
        self.assertIn("train-0005", result.packed.skipped_ids)
        self.assertNotIn("train-0005", result.packed.accepted_ids)

    def test_dense_and_bm25_search_the_same_candidates(self):
        dense = FakeDense(("train-0001",), self.log)
        other = BM25Retriever(CORPUS[:-1])
        with self.assertRaisesRegex(ValueError, "same candidates"):
            ConditionCPipeline(
                dense=dense, bm25=other, gold_source=SpyGold(make_gold(), self.log),
                token_counter=CharCounter(), adapter=FakeAdapter(self.log), trace_dir=self.temp.name,
            )

    def test_runs_when_bm25_finds_nothing_and_when_dense_finds_nothing(self):
        self.build()
        result = self.pipeline.run(
            "zzz qqq inconnu", experiment_id="e", query_id="q", reference_date="2026-12-18"
        )
        self.assertEqual(result.bm25_hits, ())
        self.assertTrue(result.fused)  # Dense alone still fuses
        self.build(dense_ids=())
        result = self.run_query()
        self.assertTrue(all(c.dense_rank is None for c in result.fused))


class TraceTests(PipelineBase):
    def test_trace_has_all_required_evidence_and_no_gold(self):
        self.build(gold={c.example_id: {"destination": "SECRET-GOLD-MARKER"} for c in CORPUS})
        result = self.run_query()
        trace = result.retrieval_trace
        for key in (
            "experiment_id", "query_id", "condition", "corpus_sha256", "retrieval_spec_version",
            "bm25", "dense", "rrf", "dense_top20", "bm25_top20", "rrf_ranking", "packing_decisions",
            "accepted_ids", "skipped_ids", "demo_token_count", "demo_block_sha256", "latency_ms",
            "adapter_status", "status",
        ):
            self.assertIn(key, trace)
        self.assertEqual(trace["condition"], "C")
        self.assertEqual((trace["bm25"]["k1"], trace["bm25"]["b"], trace["bm25"]["epsilon"]), (1.5, 0.75, 0.25))
        self.assertEqual(trace["dense"]["revision"], "d128750597153bb5987e10b1c3493a34e5a4502a")
        self.assertEqual(trace["rrf"]["k"], 60)
        self.assertEqual(trace["status"], "ok")
        self.assertEqual(set(trace["latency_ms"]), {"dense", "bm25", "fusion", "packing", "adapter", "total"})
        rendered = json.dumps(trace, ensure_ascii=False)
        self.assertNotIn("SECRET-GOLD-MARKER", rendered)
        self.assertNotIn("gold_output", rendered)
        saved = (Path(self.temp.name)).glob("*.jsonl")
        self.assertEqual(json.loads(next(saved).read_text(encoding="utf-8").splitlines()[0])["query_id"], "q-1")

    def test_block_hash_and_token_count_describe_the_text_that_was_sent(self):
        self.build()
        result = self.run_query()
        sent = "".join(
            serialize_demo(d["example_id"], d["query_text"], d["gold_output"])
            for d in self.adapter.calls[0]["demonstrations"]
        )
        self.assertEqual(result.packed.concatenated_text, sent)
        self.assertEqual(result.retrieval_trace["demo_token_count"], len(sent))  # CharCounter
        import hashlib

        self.assertEqual(result.retrieval_trace["demo_block_sha256"], hashlib.sha256(sent.encode()).hexdigest())

    def test_skipped_candidates_are_explained(self):
        self.build(gold=make_gold({"train-0005": 10_000}), dense_ids=("train-0005", "train-0001"))
        trace = self.run_query().retrieval_trace
        decisions = {row["example_id"]: row for row in trace["packing_decisions"]}
        self.assertIn("train-0005", trace["skipped_ids"])
        self.assertFalse(decisions["train-0005"]["accepted"])
        self.assertGreater(decisions["train-0005"]["tokens_if_added"], 2000)

    def test_non_ok_adapter_status_is_visible_in_the_trace(self):
        self.build(adapter=FakeAdapter(self.log, status="provider_error"))
        trace = self.run_query().retrieval_trace
        self.assertEqual((trace["adapter_status"], trace["status"]), ("provider_error", "adapter_provider_error"))


class AntiLeakageTests(PipelineBase):
    def test_gold_is_untouched_until_packing_and_only_for_visited_candidates(self):
        self.build(dense_ids=tuple(f"train-{i:04d}" for i in range(1, 9)))
        result = self.run_query()
        self.assertTrue(self.spy.requested)
        self.assertEqual(self.spy.requested, [d.example_id for d in result.packed.decisions])
        self.assertLessEqual(len(self.spy.requested), 8)
        # every gold access happened after "dense" and before "adapter"
        first_gold = next(i for i, e in enumerate(self.log) if e.startswith("gold:"))
        self.assertLess(self.log.index("dense"), first_gold)
        self.assertLess(first_gold, self.log.index("adapter"))

    def test_nothing_is_read_from_gold_when_retrieval_fails(self):
        class BrokenDense(FakeDense):
            def retrieve(self, query_text):
                raise RuntimeError("encoder failed")

        self.build(dense=BrokenDense((), self.log))
        with self.assertRaises(ConditionCError):
            self.run_query()
        self.assertEqual(self.spy.requested, [])

    def test_replacing_gold_changes_only_packing_never_retrieval_or_fusion(self):
        results = []
        for lengths in ({}, {"train-0005": 10_000, "train-0001": 10_000}):
            self.log = []
            self.build(gold=make_gold(lengths))
            results.append(self.run_query())
        short, long = results
        self.assertEqual(short.dense_hits, long.dense_hits)
        self.assertEqual(short.bm25_hits, long.bm25_hits)
        self.assertEqual(short.fused, long.fused)
        for key in ("dense_top20", "bm25_top20", "rrf_ranking"):
            self.assertEqual(short.retrieval_trace[key], long.retrieval_trace[key])
        self.assertNotEqual(short.packed.accepted_ids, long.packed.accepted_ids)
        self.assertEqual(short.retrieval_trace["bm25"], long.retrieval_trace["bm25"])

    def test_bm25_tokens_and_scores_do_not_depend_on_gold(self):
        retriever = BM25Retriever(CORPUS)
        before = retriever.retrieve(QUERY)
        self.build(gold=make_gold({"train-0001": 5000}))
        after = BM25Retriever(CORPUS).retrieve(QUERY)
        self.assertEqual(before, after)
        self.assertEqual(self.spy.requested, [])  # building/using BM25 never touches the store


class ErrorTests(PipelineBase):
    def failing_stage(self, **overrides):
        class Dense(FakeDense):
            pass

        return Dense(("train-0001",), self.log)

    def assert_visible(self, stage):
        with self.assertRaises(ConditionCError) as caught:
            self.run_query()
        self.assertEqual(caught.exception.stage, stage)
        saved = json.loads(next(Path(self.temp.name).glob("*.jsonl")).read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(saved["status"], f"{stage}_error")
        self.assertEqual(saved["error"]["stage"], stage)
        self.assertIn(stage, saved["latency_ms"])
        self.assertEqual(self.adapter.calls, [])  # no LLM call after a failed stage

    def test_dense_failure_is_visible_and_not_replaced_by_bm25(self):
        class BrokenDense(FakeDense):
            def retrieve(self, query_text):
                raise RuntimeError("encoder failed")

        self.build(dense=BrokenDense((), self.log))
        self.assert_visible("dense")

    def test_bm25_failure_is_visible(self):
        self.build()
        with patch.object(self.pipeline.bm25, "retrieve", side_effect=RuntimeError("bm25 failed")):
            self.assert_visible("bm25")

    def test_tokenizer_failure_is_visible_and_not_approximated(self):
        class BrokenCounter(CharCounter):
            def count_tokens(self, text):
                raise RuntimeError("llama-tokenize unavailable")

        self.build(counter=BrokenCounter())
        self.assert_visible("packing")

    def test_adapter_exception_is_visible(self):
        class BrokenAdapter(FakeAdapter):
            def run(self, *args, **kwargs):
                raise OSError("adapter down")

        self.build(adapter=BrokenAdapter(self.log))
        with self.assertRaises(ConditionCError) as caught:
            self.run_query()
        self.assertEqual(caught.exception.stage, "adapter")

    def test_caller_errors_are_raised_before_any_retrieval(self):
        dense = FakeDense(("train-0001",), self.log)
        self.build(dense=dense)
        for kwargs in (
            dict(query_text="  ", experiment_id="e", query_id="q", reference_date="2026-12-18"),
            dict(query_text="ok", experiment_id="", query_id="q", reference_date="2026-12-18"),
            dict(query_text="ok", experiment_id="e", query_id="q", reference_date="18/12/2026"),
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.pipeline.run(**{**kwargs, "query_text": kwargs["query_text"]})
        self.assertEqual(dense.queries, [])


class QueryLengthTests(PipelineBase):
    def test_too_long_query_is_rejected_before_any_component_runs(self):
        from scripts import experiment_adapter

        dense = FakeDense(("train-0001",), self.log)
        self.build(dense=dense)
        too_long = "a" * (experiment_adapter.MAX_QUERY_CHARS + 1)
        with self.assertRaises(experiment_adapter.ExperimentInputError) as caught:
            self.pipeline.run(too_long, experiment_id="e", query_id="q", reference_date="2026-12-18")
        # same exception type and message as the adapter itself
        with self.assertRaises(experiment_adapter.ExperimentInputError) as adapter_error:
            experiment_adapter._validate_call_inputs("e", "C", "q", too_long, "2026-12-18", None)
        self.assertEqual(str(caught.exception), str(adapter_error.exception))
        self.assertEqual(self.log, [])  # no dense, bm25-side effect, gold read or adapter call
        self.assertEqual(dense.queries, [])
        self.assertEqual(self.spy.requested, [])
        self.assertEqual(self.adapter.calls if hasattr(self.adapter, "calls") else [], [])
        self.assertEqual(list(Path(self.temp.name).iterdir()), [])  # not a pipeline failure: no trace

    def test_query_at_the_limit_is_accepted(self):
        from scripts import experiment_adapter

        self.build()
        at_limit = "a" * experiment_adapter.MAX_QUERY_CHARS
        result = self.pipeline.run(at_limit, experiment_id="e", query_id="q", reference_date="2026-12-18")
        self.assertEqual(result.adapter_trace.status, "ok")


class HighLevelApiTests(PipelineBase):
    def test_run_condition_c_uses_the_given_pipeline(self):
        self.build()
        result = pipeline_module.run_condition_c(
            QUERY, experiment_id="exp-c", query_id="q-9", reference_date="2026-12-18",
            pipeline=self.pipeline,
        )
        self.assertEqual(result.retrieval_trace["query_id"], "q-9")
        self.assertEqual(self.adapter.calls[0]["condition"], "C")


class RealAdapterCompatibilityTests(unittest.TestCase):
    """The unchanged ``ExperimentAdapter`` accepts condition C; only the Ollama HTTP layer is faked."""

    def test_real_adapter_receives_the_counted_demonstrations(self):
        from scripts import experiment_adapter as adapter_module
        from scripts import model_setup
        from scripts.demo_packer import FrozenCorpusGoldStore, demonstrations_region
        from scripts.dense_retriever import load_frozen_corpus

        corpus = load_frozen_corpus()[:60]
        store = FrozenCorpusGoldStore()
        gold_of_first = store.get("train-0001")

        class Dense(FakeDense):
            def __init__(self):
                self.corpus = tuple(corpus)
                self.ids = [c.example_id for c in corpus[3:9]]
                self.log = []
                self.queries = []

        with tempfile.TemporaryDirectory() as directory:
            adapter = adapter_module.ExperimentAdapter(trace_dir=Path(directory) / "adapter")
            pipeline = ConditionCPipeline(
                dense=Dense(),
                bm25=BM25Retriever(corpus),
                gold_source=store,
                token_counter=CharCounter(),
                adapter=adapter,
                trace_dir=Path(directory) / "retrieval",
            )
            reply = {"model": model_setup.MANIFEST["ollama_name"], "message": {"content": json.dumps(gold_of_first)}}
            with (
                patch.object(model_setup, "configured_model", return_value=model_setup.MANIFEST["ollama_name"]),
                patch.object(model_setup, "check_runtime", return_value="ollama"),
                patch.object(model_setup, "verify_registered_model", return_value={}),
                patch.object(model_setup, "api", return_value=reply) as api_call,
            ):
                result = pipeline.run(
                    "Un voyage Lyon Alger pour deux personnes",
                    experiment_id="exp-real-adapter", query_id="q-1", reference_date="2026-12-18",
                )
            sent = api_call.call_args.args[1]["messages"]
            self.assertEqual(demonstrations_region(sent), result.packed.concatenated_text)
            self.assertEqual(result.adapter_trace.condition, "C")
            self.assertEqual(result.adapter_trace.status, "ok")
            self.assertEqual(result.adapter_trace.selected_demo_ids, result.packed.accepted_ids)
            self.assertEqual(result.adapter_trace.prompt_hash, result.retrieval_trace["adapter_prompt_hash"])
            self.assertEqual(result.retrieval_trace["status"], "ok")
            self.assertTrue(list((Path(directory) / "adapter").glob("*.jsonl")))  # LLM traces kept apart
            self.assertTrue(list((Path(directory) / "retrieval").glob("*.jsonl")))


if __name__ == "__main__":
    unittest.main()
