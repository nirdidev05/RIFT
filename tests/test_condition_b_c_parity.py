"""Non-regression and parity tests between conditions B and C.

B and C must share the Dense retriever, the corpus and gold policy, the packer, the GGUF token counter,
the adapter and the frozen generation parameters. The only algorithmic difference is the ranking:
Dense only for B, Dense + BM25 + RRF for C. No test calls a model or the real tokenizer.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import condition_c_pipeline as c_module
from scripts import dense_retrieval as b_module
from scripts import experiment_adapter, model_setup
from scripts import run_condition_b_validation as runner_b
from scripts import run_condition_c_validation as runner_c
from scripts.bm25_retriever import BM25Retriever
from scripts.condition_c_pipeline import ConditionCPipeline
from scripts.demo_packer import FrozenCorpusGoldStore
from scripts.dense_retrieval import ConditionBPipeline
from scripts.dense_retriever import DEFAULT_CORPUS_PATH, CorpusExample, DenseResult, load_frozen_corpus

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
GOLD = {c.example_id: {"destination": "Alger", "note": f"gold-{c.example_id}"} for c in CORPUS}
# Shares no token with any corpus text: the BM25 branch of C is empty, so RRF keeps the Dense order.
NO_LEXICAL_MATCH_QUERY = "zzqxv wwyyk"


class FixedDense:
    def __init__(self, ids, corpus=CORPUS):
        self.corpus = tuple(corpus)
        self.ids = list(ids)

    def retrieve(self, query_text):
        by_id = {c.example_id: c for c in self.corpus}
        return [
            DenseResult(example_id=i, query_text=by_id[i].query_text, score=0.9 - 0.01 * n, rank=n)
            for n, i in enumerate(self.ids, start=1)
        ]


class MembershipGold:
    def __init__(self, gold):
        self.gold = dict(gold)

    def get(self, example_id):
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


def run_through_real_adapter(pipeline, directory, query):
    """Run one query through the unchanged adapter with only the Ollama HTTP layer faked."""
    reply = {"model": model_setup.MANIFEST["ollama_name"], "message": {"content": json.dumps(GOLD["train-0001"])}}
    with (
        patch.object(model_setup, "configured_model", return_value=model_setup.MANIFEST["ollama_name"]),
        patch.object(model_setup, "check_runtime", return_value="ollama"),
        patch.object(model_setup, "verify_registered_model", return_value={}),
        patch.object(model_setup, "api", return_value=reply) as api_call,
    ):
        result = pipeline.run(query, experiment_id="exp-parity", query_id="q-1", reference_date="2026-12-18")
    return result, api_call.call_args.args[1]


class SharedComponentsTests(unittest.TestCase):
    def test_both_conditions_build_the_same_shared_components(self):
        ranked_ids = [c.example_id for c in load_frozen_corpus()[:8]]
        corpus = load_frozen_corpus()
        built = {}

        class RecordingCounter:
            def __init__(self, *args):
                self.args = args

        for label, module, cls in (("B", b_module, ConditionBPipeline), ("C", c_module, ConditionCPipeline)):
            with (
                patch.object(module, "load_shared_dense_retriever", return_value=FixedDense(ranked_ids, corpus)) as dense_factory,
                patch("scripts.gguf_token_counter.GGUFTokenCounter", RecordingCounter),
            ):
                with tempfile.TemporaryDirectory() as directory:
                    pipeline = cls.from_defaults(gguf_path="/gguf", tokenizer_binary="/tok", trace_dir=directory)
            built[label] = (pipeline, dense_factory)
        b_pipeline, b_dense_factory = built["B"]
        c_pipeline, c_dense_factory = built["C"]
        self.assertIs(type(b_pipeline.token_counter), type(c_pipeline.token_counter))
        self.assertEqual(b_pipeline.token_counter.args, c_pipeline.token_counter.args)
        self.assertIsInstance(b_pipeline.gold_source, FrozenCorpusGoldStore)
        self.assertIsInstance(c_pipeline.gold_source, FrozenCorpusGoldStore)
        self.assertEqual(len(b_pipeline.gold_source), len(c_pipeline.gold_source))
        self.assertEqual(b_dense_factory.call_args.kwargs["local_files_only"], True)
        self.assertEqual(c_dense_factory.call_args.kwargs["local_files_only"], True)
        self.assertEqual(b_dense_factory.call_args.args[0], DEFAULT_CORPUS_PATH)
        self.assertIs(b_module.load_shared_dense_retriever, c_module.load_shared_dense_retriever)
        self.assertIs(b_module.demo_packer, c_module.demo_packer)
        self.assertIs(b_module.experiment_adapter, c_module.experiment_adapter)

    def test_the_two_static_descriptions_agree_on_every_shared_parameter(self):
        ranked = FixedDense([])
        b = ConditionBPipeline(dense=ranked, gold_source=MembershipGold(GOLD), token_counter=CharCounter(),
                               adapter=object()).static_description()
        c = ConditionCPipeline(dense=ranked, bm25=BM25Retriever(CORPUS), gold_source=MembershipGold(GOLD),
                               token_counter=CharCounter(), adapter=object()).static_description()
        self.assertEqual(b["corpus_sha256"], c["corpus_sha256"])
        self.assertEqual(b["corpus_records"], c["corpus_records"])
        self.assertEqual({k: v for k, v in b["dense"].items() if k != "component"},
                         {k: v for k, v in c["dense"].items() if k != "component"})
        self.assertEqual(b["packing"]["max_demos"], c["packing"]["max_demos"])
        self.assertEqual(b["packing"]["max_tokens"], c["packing"]["max_tokens"])
        self.assertEqual(b["packing"]["token_counter"], c["packing"]["token_counter"])
        self.assertEqual((b["condition"], "bm25" in b, "rrf" in b), ("B", False, False))
        self.assertTrue("bm25" in c and "rrf" in c)


class SamePackingAndSamePromptTests(unittest.TestCase):
    def build_pair(self, directory):
        ids = ("train-0005", "train-0001", "train-0002", "train-0003", "train-0004", "train-0006")
        b = ConditionBPipeline(
            dense=FixedDense(ids), gold_source=MembershipGold(GOLD), token_counter=CharCounter(),
            adapter=experiment_adapter.ExperimentAdapter(trace_dir=Path(directory) / "adapter-b"),
            trace_dir=Path(directory) / "retrieval-b",
        )
        c = ConditionCPipeline(
            dense=FixedDense(ids), bm25=BM25Retriever(CORPUS), gold_source=MembershipGold(GOLD),
            token_counter=CharCounter(),
            adapter=experiment_adapter.ExperimentAdapter(trace_dir=Path(directory) / "adapter-c"),
            trace_dir=Path(directory) / "retrieval-c",
        )
        return b, c

    def test_same_order_gives_the_same_blocks_and_the_same_ollama_request(self):
        with tempfile.TemporaryDirectory() as directory:
            b, c = self.build_pair(directory)
            b_result, b_payload = run_through_real_adapter(b, directory, NO_LEXICAL_MATCH_QUERY)
            c_result, c_payload = run_through_real_adapter(c, directory, NO_LEXICAL_MATCH_QUERY)
        self.assertEqual(len(c_result.bm25_hits), 0)  # C is Dense-only here: same order by construction
        self.assertEqual(b_result.packed.accepted_ids, c_result.packed.accepted_ids)
        self.assertEqual(b_result.packed.concatenated_text, c_result.packed.concatenated_text)
        self.assertEqual(b_result.packed.block_sha256, c_result.packed.block_sha256)
        self.assertEqual(b_result.packed.token_count, c_result.packed.token_count)
        # model, frozen sampling options, schema and both messages are identical byte for byte
        self.assertEqual(json.dumps(b_payload, sort_keys=True), json.dumps(c_payload, sort_keys=True))
        self.assertEqual(b_result.adapter_trace.condition, "B")
        self.assertEqual(c_result.adapter_trace.condition, "C")
        self.assertEqual(b_result.adapter_trace.prompt_hash, c_result.adapter_trace.prompt_hash)

    def test_generation_parameters_are_the_frozen_ones_for_both_conditions(self):
        with tempfile.TemporaryDirectory() as directory:
            b, c = self.build_pair(directory)
            _, b_payload = run_through_real_adapter(b, directory, NO_LEXICAL_MATCH_QUERY)
            _, c_payload = run_through_real_adapter(c, directory, NO_LEXICAL_MATCH_QUERY)
        expected = {"temperature": 0, "seed": 0, "repeat_penalty": 1.05, "top_k": 20, "top_p": 0.8}
        for payload in (b_payload, c_payload):
            self.assertEqual(payload["options"], expected)
            self.assertIs(payload["stream"], False)
            self.assertEqual(payload["model"], model_setup.MANIFEST["ollama_name"])
            self.assertEqual(payload["messages"][0]["content"], experiment_adapter.SYSTEM_PROMPT)
        self.assertEqual(experiment_adapter.SYSTEM_PROMPT_SHA256,
                         "c075402832cf6e86c383d3b3c2df4712395a6352d605ad1af79db2067bde126d")

    def test_c_still_differs_from_b_by_its_lexical_branch_and_fusion(self):
        query = "Deux personnes de Lyon à Alger le 2027-02-15"
        ids = ("train-0003", "train-0006", "train-0008")  # Dense order unrelated to the lexical overlap
        b = ConditionBPipeline(dense=FixedDense(ids), gold_source=MembershipGold(GOLD), token_counter=CharCounter(),
                               adapter=_NoopAdapter())
        c = ConditionCPipeline(dense=FixedDense(ids), bm25=BM25Retriever(CORPUS), gold_source=MembershipGold(GOLD),
                               token_counter=CharCounter(), adapter=_NoopAdapter())
        with tempfile.TemporaryDirectory() as directory:
            b.trace_dir = c.trace_dir = Path(directory)
            b_result = b.run(query, experiment_id="e", query_id="q", reference_date="2026-12-18")
            c_result = c.run(query, experiment_id="e", query_id="q", reference_date="2026-12-18")
        self.assertEqual([h.example_id for h in b_result.dense_hits], list(ids))
        self.assertEqual([h.example_id for h in c_result.dense_hits], list(ids))  # same Dense component
        self.assertTrue(c_result.bm25_hits)
        self.assertNotEqual(b_result.packed.accepted_ids, c_result.packed.accepted_ids)  # fusion changes the order


class _NoopAdapter:
    def run(self, query_text, *, experiment_id, condition, query_id, reference_date, demonstrations=None):
        return type("T", (), {"status": "ok", "prompt_hash": "h", "selected_demo_ids": ()})()


class ManifestIdentityTests(unittest.TestCase):
    def test_b_and_c_manifests_identify_their_own_experiments(self):
        common = dict(experiment_id="exp", split="validation", dataset_sha256="d" * 64, git_commit="c" * 40,
                      model_digest="m" * 64, parameters={"x": 1}, retrieval_only=False)
        self.assertEqual(runner_b.build_run_manifest_b(**common)["condition"], "B")
        self.assertEqual(runner_c.build_run_manifest(**common)["condition"], "C")

    def test_the_two_runners_use_distinct_default_locations_and_names(self):
        self.assertIn("condition_b", Path(runner_b.__file__).read_text(encoding="utf-8"))
        self.assertIn("condition_c", Path(runner_c.__file__).read_text(encoding="utf-8"))


class ConditionCHardeningStillPresentTests(unittest.TestCase):
    """The fixes of commit 3485657 must survive the integration of B."""

    def test_json_valid_rate_uses_the_allow_list(self):
        self.assertEqual(runner_c.JSON_PRODUCING_STATUSES, frozenset({"ok", "schema_invalid"}))
        self.assertIs(runner_b.score_rows, runner_c.score_rows)

    def test_the_run_manifest_guard_is_present(self):
        self.assertEqual(runner_c.RUN_MANIFEST_NAME, "run_manifest.json")
        for name in ("build_run_manifest", "prepare_run_manifest", "write_json_atomic", "verified_model_digest",
                     "experimental_parameters", "parameters_hash"):
            self.assertTrue(callable(getattr(runner_c, name)), name)

    def test_c_rejects_a_too_long_query_before_any_component_runs(self):
        calls: list[str] = []

        class Dense(FixedDense):
            def retrieve(self, query_text):
                calls.append("dense")
                return super().retrieve(query_text)

        pipeline = ConditionCPipeline(dense=Dense(["train-0001"]), bm25=BM25Retriever(CORPUS),
                                      gold_source=MembershipGold(GOLD), token_counter=CharCounter(),
                                      adapter=_NoopAdapter())
        too_long = "a" * (experiment_adapter.MAX_QUERY_CHARS + 1)
        with self.assertRaises(experiment_adapter.ExperimentInputError):
            pipeline.run(too_long, experiment_id="e", query_id="q", reference_date="2026-12-18")
        self.assertEqual(calls, [])

    def test_c_conditions_and_labels_are_unchanged(self):
        self.assertEqual(c_module.CONDITION, "C")
        self.assertEqual(c_module.RETRIEVAL_SPEC_VERSION, "rift-condition-c-v1")
        row = runner_c.outcome_row({"id": "val-1", "reference_date": "2026-12-18"},
                                   error=c_module.ConditionCError("dense", RuntimeError("x")))
        self.assertEqual(row["error"], "condition_c_dense_error")


if __name__ == "__main__":
    unittest.main()
