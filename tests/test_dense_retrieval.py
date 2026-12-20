"""Pipeline and anti-leakage tests of condition B.

Test doubles sit at the interface level (a canned ``retrieve``, a fake adapter, a character counter),
exactly like the condition C tests. No second E5 implementation exists: Dense is the shared
``DenseRetriever``, packing is the common ``demo_packer``. The character counter only exercises the
packing logic; it is not a validation of the real token budget (see ``tests/integration``).
"""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

from scripts import dense_retrieval as b_module
from scripts import demo_packer, experiment_adapter
from scripts.demo_packer import DemoPackingError, FrozenCorpusGoldStore, serialize_demo
from scripts.dense_retrieval import ConditionBError, ConditionBPipeline
from scripts.dense_retriever import CorpusExample, CorpusIntegrityError, DenseResult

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

    def __init__(self, ids, log=None, corpus=CORPUS):
        self.corpus = tuple(corpus)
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
    """A gold source that records every gold access; membership tests never read gold."""

    def __init__(self, gold, log):
        self.gold = dict(gold)
        self.log = log
        self.requested: list[str] = []

    def get(self, example_id):
        self.requested.append(example_id)
        self.log.append(f"gold:{example_id}")
        return self.gold[example_id]

    def __contains__(self, example_id):
        return example_id in self.gold

    def __len__(self):
        return len(self.gold)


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
        self.pipeline = ConditionBPipeline(
            dense=dense,
            gold_source=self.spy,
            token_counter=counter or CharCounter(),
            adapter=self.adapter,
            trace_dir=self.temp.name,
        )
        return self.pipeline

    def run_query(self, **kwargs):
        return self.pipeline.run(
            QUERY, experiment_id="exp-b", query_id="q-1", reference_date="2026-12-18", **kwargs
        )


class OrderAndWiringTests(PipelineBase):
    def test_components_are_called_in_the_required_order(self):
        self.build()
        self.run_query()
        self.assertEqual(self.log[0], "dense")
        self.assertEqual(self.log[-1], "adapter")
        self.assertTrue(all(entry.startswith("gold:") for entry in self.log[1:-1]))

    def test_b_uses_exactly_the_dense_ranking_and_the_adapter_receives_condition_b(self):
        self.build(dense_ids=("train-0005", "train-0001", "train-0002", "train-0003"))
        result = self.run_query()
        self.assertEqual([hit.example_id for hit in result.dense_hits],
                         ["train-0005", "train-0001", "train-0002", "train-0003"])
        # packing never reorders the Dense order
        self.assertEqual(result.packed.accepted_ids, ["train-0005", "train-0001", "train-0002", "train-0003"])
        call = self.adapter.calls[0]
        self.assertEqual(call["condition"], "B")
        self.assertEqual([d["example_id"] for d in call["demonstrations"]], result.packed.accepted_ids)
        self.assertEqual(call["query_text"], QUERY)

    def test_b_has_no_lexical_branch_and_no_fusion(self):
        self.build()
        self.assertFalse(hasattr(self.pipeline, "bm25"))
        trace = self.run_query().retrieval_trace
        for key in ("bm25", "bm25_top20", "rrf", "rrf_ranking"):
            self.assertNotIn(key, trace)

    def test_packing_is_the_common_packer(self):
        self.assertIs(b_module.demo_packer, demo_packer)
        self.build(dense_ids=tuple(f"train-{i:04d}" for i in range(1, 8)), gold=make_gold({"train-0002": 10_000}))
        result = self.run_query()
        direct = demo_packer.pack_demonstrations(
            result.dense_hits,
            candidate_texts={c.example_id: c.query_text for c in CORPUS},
            gold_source=SpyGold(make_gold({"train-0002": 10_000}), []),
            token_counter=CharCounter(),
        )
        self.assertEqual(result.packed, direct)
        self.assertIn("train-0002", result.packed.skipped_ids)
        self.assertEqual(len(result.packed.accepted_ids), 5)


class TraceTests(PipelineBase):
    def test_trace_has_the_required_evidence_and_no_gold(self):
        self.build(gold={c.example_id: {"destination": "SECRET-GOLD-MARKER"} for c in CORPUS})
        result = self.run_query()
        trace = result.retrieval_trace
        for key in (
            "experiment_id", "query_id", "condition", "corpus_sha256", "retrieval_spec_version", "dense",
            "dense_top20", "packing", "packing_decisions", "accepted_ids", "skipped_ids",
            "demo_token_count", "demo_block_sha256", "latency_ms", "adapter_status", "status",
        ):
            self.assertIn(key, trace)
        self.assertEqual(trace["condition"], "B")
        self.assertEqual(trace["dense"]["revision"], "d128750597153bb5987e10b1c3493a34e5a4502a")
        self.assertEqual(trace["dense"]["top_k"], 20)
        self.assertEqual((trace["packing"]["max_demos"], trace["packing"]["max_tokens"]), (5, 2000))
        self.assertEqual(trace["status"], "ok")
        self.assertEqual(set(trace["latency_ms"]), {"dense", "packing", "adapter", "total"})
        rendered = json.dumps(trace, ensure_ascii=False)
        self.assertNotIn("SECRET-GOLD-MARKER", rendered)
        self.assertNotIn("gold_output", rendered)
        saved = Path(self.temp.name).glob("*.jsonl")
        self.assertEqual(json.loads(next(saved).read_text(encoding="utf-8").splitlines()[0])["query_id"], "q-1")

    def test_block_hash_and_token_count_describe_the_text_that_was_sent(self):
        self.build()
        result = self.run_query()
        sent = "".join(
            serialize_demo(d["example_id"], d["query_text"], d["gold_output"])
            for d in self.adapter.calls[0]["demonstrations"]
        )
        self.assertEqual(result.packed.concatenated_text, sent)
        self.assertEqual(result.retrieval_trace["demo_token_count"], len(sent))
        self.assertEqual(result.retrieval_trace["demo_block_sha256"], hashlib.sha256(sent.encode()).hexdigest())

    def test_non_ok_adapter_status_is_visible_in_the_trace(self):
        self.build(adapter=FakeAdapter(self.log, status="provider_error"))
        trace = self.run_query().retrieval_trace
        self.assertEqual((trace["adapter_status"], trace["status"]), ("provider_error", "adapter_provider_error"))


class AntiLeakageTests(PipelineBase):
    def test_gold_is_untouched_until_packing_and_only_for_visited_candidates(self):
        self.build(dense_ids=tuple(f"train-{i:04d}" for i in range(1, 9)))
        result = self.run_query()
        self.assertEqual(self.spy.requested, [d.example_id for d in result.packed.decisions])
        self.assertLessEqual(len(self.spy.requested), 8)
        first_gold = next(i for i, e in enumerate(self.log) if e.startswith("gold:"))
        self.assertLess(self.log.index("dense"), first_gold)
        self.assertLess(first_gold, self.log.index("adapter"))

    def test_only_the_gold_of_retained_candidates_is_read(self):
        # 8 ranked candidates, the packer stops at 5 accepted: the 3 others are never read
        self.build(dense_ids=tuple(f"train-{i:04d}" for i in range(1, 9)))
        self.run_query()
        self.assertEqual(self.spy.requested, [f"train-{i:04d}" for i in range(1, 6)])

    def test_building_the_pipeline_reads_no_gold(self):
        self.build()
        self.assertEqual(self.spy.requested, [])

    def test_nothing_is_read_from_gold_when_retrieval_fails(self):
        class BrokenDense(FakeDense):
            def retrieve(self, query_text):
                raise RuntimeError("encoder failed")

        self.build(dense=BrokenDense((), self.log))
        with self.assertRaises(ConditionBError):
            self.run_query()
        self.assertEqual(self.spy.requested, [])

    def test_replacing_gold_never_changes_retrieval_scores_or_order(self):
        results = []
        for lengths in ({}, {"train-0005": 10_000, "train-0001": 10_000}):
            self.log = []
            self.build(gold=make_gold(lengths))
            results.append(self.run_query())
        short, long = results
        self.assertEqual(short.dense_hits, long.dense_hits)
        self.assertEqual(short.retrieval_trace["dense_top20"], long.retrieval_trace["dense_top20"])
        self.assertNotEqual(short.packed.accepted_ids, long.packed.accepted_ids)  # gold only drives packing


class GoldSourceValidationTests(PipelineBase):
    def test_a_gold_source_that_does_not_cover_the_candidates_is_refused(self):
        partial = {k: v for k, v in make_gold().items() if k != "train-0003"}
        with self.assertRaisesRegex(ValueError, "does not cover exactly"):
            ConditionBPipeline(dense=FakeDense(("train-0001",)), gold_source=SpyGold(partial, []),
                               token_counter=CharCounter(), adapter=FakeAdapter([]), trace_dir=self.temp.name)
        extra = {**make_gold(), "train-9999": {"destination": "X"}}
        with self.assertRaisesRegex(ValueError, "does not cover exactly"):
            ConditionBPipeline(dense=FakeDense(("train-0001",)), gold_source=SpyGold(extra, []),
                               token_counter=CharCounter(), adapter=FakeAdapter([]), trace_dir=self.temp.name)

    def test_a_gold_source_that_cannot_be_checked_is_refused(self):
        class Opaque:
            def get(self, example_id):
                return {}

        with self.assertRaises(TypeError):
            ConditionBPipeline(dense=FakeDense(("train-0001",)), gold_source=Opaque(),
                               token_counter=CharCounter(), adapter=FakeAdapter([]), trace_dir=self.temp.name)

    def test_the_validation_reads_no_gold_value(self):
        spy = SpyGold(make_gold(), self.log)
        ConditionBPipeline(dense=FakeDense(("train-0001",)), gold_source=spy, token_counter=CharCounter(),
                           adapter=FakeAdapter(self.log), trace_dir=self.temp.name)
        self.assertEqual(spy.requested, [])

    def test_a_non_conforming_corpus_file_is_refused_by_the_production_gold_store(self):
        with tempfile.TemporaryDirectory() as directory:
            other = Path(directory) / "corpus.jsonl"
            other.write_text(
                json.dumps({"example_id": "train-0001", "query_text": "q", "gold_output": {}}) + "\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(DemoPackingError, "SHA-256 mismatch"):
                FrozenCorpusGoldStore(other)
            with self.assertRaisesRegex(CorpusIntegrityError, "SHA-256 mismatch"):
                ConditionBPipeline.from_defaults(corpus_path=other)


class ErrorTests(PipelineBase):
    def assert_visible(self, stage):
        with self.assertRaises(ConditionBError) as caught:
            self.run_query()
        self.assertEqual(caught.exception.stage, stage)
        trace = json.loads(next(Path(self.temp.name).glob("*.jsonl")).read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual(trace["status"], f"{stage}_error")
        self.assertEqual(trace["error"]["stage"], stage)
        self.assertEqual(self.adapter.calls, [])  # no LLM call after a failure, no fallback

    def test_dense_failure_is_visible_and_not_replaced_by_anything(self):
        class BrokenDense(FakeDense):
            def retrieve(self, query_text):
                raise RuntimeError("encoder failed")

        self.build(dense=BrokenDense((), self.log))
        self.assert_visible("dense")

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
        with self.assertRaises(ConditionBError) as caught:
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
                self.pipeline.run(**kwargs)
        self.assertEqual(dense.queries, [])

    def test_too_long_query_is_rejected_before_any_component_runs(self):
        dense = FakeDense(("train-0001",), self.log)
        self.build(dense=dense)
        too_long = "a" * (experiment_adapter.MAX_QUERY_CHARS + 1)
        with self.assertRaises(experiment_adapter.ExperimentInputError) as caught:
            self.pipeline.run(too_long, experiment_id="e", query_id="q", reference_date="2026-12-18")
        with self.assertRaises(experiment_adapter.ExperimentInputError) as adapter_error:
            experiment_adapter._validate_call_inputs("e", "B", "q", too_long, "2026-12-18", None)
        self.assertEqual(str(caught.exception), str(adapter_error.exception))
        self.assertEqual(self.log, [])
        self.assertEqual(self.spy.requested, [])
        self.assertEqual(self.adapter.calls, [])
        self.assertEqual(list(Path(self.temp.name).iterdir()), [])

    def test_query_at_the_limit_is_accepted(self):
        self.build()
        at_limit = "a" * experiment_adapter.MAX_QUERY_CHARS
        result = self.pipeline.run(at_limit, experiment_id="e", query_id="q", reference_date="2026-12-18")
        self.assertEqual(result.adapter_trace.status, "ok")


class HighLevelApiTests(PipelineBase):
    def test_run_condition_b_uses_the_given_pipeline(self):
        self.build()
        result = b_module.run_condition_b(
            QUERY, experiment_id="exp-b", query_id="q-9", reference_date="2026-12-18", pipeline=self.pipeline
        )
        self.assertEqual(result.retrieval_trace["query_id"], "q-9")
        self.assertEqual(self.adapter.calls[0]["condition"], "B")

    def test_static_description_identifies_the_condition_and_the_shared_components(self):
        self.build()
        description = self.pipeline.static_description()
        self.assertEqual(description["condition"], "B")
        self.assertEqual(description["corpus_sha256"], "a12829c7a2edadc19730e8f0b71c9503c133f6c561b38bed77a9a7603c3ec42b")
        self.assertIn("shared", description["dense"]["component"])
        self.assertIn("shared with condition C", description["packing"]["component"])


class RealAdapterCompatibilityTests(unittest.TestCase):
    """The unchanged ``ExperimentAdapter`` accepts condition B; only the Ollama HTTP layer is faked."""

    def test_real_adapter_receives_the_counted_demonstrations(self):
        from scripts import model_setup
        from scripts.dense_retriever import load_frozen_corpus

        corpus = load_frozen_corpus()
        store = FrozenCorpusGoldStore()
        gold_of_first = store.get("train-0001")
        ranked_ids = [c.example_id for c in corpus[3:9]]

        with tempfile.TemporaryDirectory() as directory:
            adapter = experiment_adapter.ExperimentAdapter(trace_dir=Path(directory) / "adapter")
            pipeline = ConditionBPipeline(
                dense=FakeDense(ranked_ids, corpus=corpus),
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
                    experiment_id="exp-real-adapter-b", query_id="q-1", reference_date="2026-12-18",
                )
            sent = api_call.call_args.args[1]["messages"]
            self.assertEqual(demo_packer.demonstrations_region(sent), result.packed.concatenated_text)
            self.assertEqual(result.adapter_trace.condition, "B")
            self.assertEqual(result.adapter_trace.status, "ok")
            self.assertEqual(result.adapter_trace.selected_demo_ids, result.packed.accepted_ids)
            self.assertEqual(result.adapter_trace.prompt_hash, result.retrieval_trace["adapter_prompt_hash"])
            self.assertTrue(list((Path(directory) / "adapter").glob("*.jsonl")))
            self.assertTrue(list((Path(directory) / "retrieval").glob("*.jsonl")))


class ModuleSurfaceTests(unittest.TestCase):
    def test_the_old_b_specific_packing_and_gold_code_is_gone(self):
        for name in ("GoldStore", "pack_demonstrations", "serialize_demo", "PackedResult"):
            self.assertFalse(hasattr(b_module, name), name)

    def test_the_module_does_not_reimplement_the_dense_encoder(self):
        source = Path(b_module.__file__).read_text(encoding="utf-8")
        for forbidden in ("AutoModel", "AutoTokenizer", "masked_mean", "torch.", "np.matmul", "normalize("):
            self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main()
