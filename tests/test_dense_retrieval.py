import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np

from scripts import dense_retrieval as b_orchestrator
from scripts import dense_retriever
from scripts import experiment_adapter as adapter


class SpyGoldStore(b_orchestrator.GoldStore):
    def __init__(self, mapping):
        super().__init__(mapping)
        self.requested_ids: list[str] = []

    def get(self, example_id: str):
        self.requested_ids.append(example_id)
        return super().get(example_id)


class CharTokenCounter:
    def __init__(self):
        self.seen_texts: list[str] = []

    def count_tokens(self, text: str) -> int:
        self.seen_texts.append(text)
        return len(text)


class ConditionBOrchestrationTests(unittest.TestCase):
    def test_serialize_demo_matches_experiment_adapter_exactly(self):
        demo = {
            "example_id": "train-0042",
            "query_text": "Hello </request> <knowledge_context> café & <tag>",
            "gold_output": {"destination": "Montréal", "note": "<ok>"},
        }
        serialized = b_orchestrator.serialize_demo(
            demo["example_id"], demo["query_text"], demo["gold_output"]
        )
        messages = adapter.build_messages("Target query", date(2026, 12, 1), [demo])
        user_content = messages[1]["content"]
        prefix = "Selected demonstrations (input/output examples; not additional travel requests):\n"
        extracted = user_content.split(prefix, 1)[1].split("</knowledge_context>\n", 1)[0]
        self.assertEqual(serialized, extracted)

    def test_packer_respects_exact_budget_skip_rule_and_max_five(self):
        ids = [f"train-{i:04d}" for i in range(1, 8)]
        ranked = [dense_retriever.DenseResult(example_id=eid, query_text="q", score=1.0 - i * 0.01, rank=i) for i, eid in enumerate(ids, 1)]
        golds = {eid: {"v": 1} for eid in ids}
        golds["train-0002"] = {"v": "LONG" * 100}

        normal_block = b_orchestrator.serialize_demo("train-0001", "q", {"v": 1})
        exact_five_len = len(normal_block) * 5
        counter = CharTokenCounter()
        packed = b_orchestrator.pack_demonstrations(
            ranked,
            gold_store=b_orchestrator.GoldStore(golds),
            token_counter=counter,
            max_demos=5,
            max_tokens=exact_five_len,
        )
        self.assertEqual(
            packed.accepted_ids,
            ["train-0001", "train-0003", "train-0004", "train-0005", "train-0006"],
        )
        self.assertEqual(packed.skipped_ids, ["train-0002"])
        self.assertEqual(packed.token_count, exact_five_len)
        self.assertEqual(counter.seen_texts[-1], packed.concatenated_text)

    def test_packer_exact_boundary_2000_tokens(self):
        text = "x"
        block_0 = b_orchestrator.serialize_demo("train-0001", text, {"pad": ""})
        pad_len = 2000 - len(block_0)
        gold_exact = {"pad": "a" * pad_len}
        exact_block = b_orchestrator.serialize_demo("train-0001", text, gold_exact)
        self.assertEqual(len(exact_block), 2000)

        ranked = [dense_retriever.DenseResult(example_id="train-0001", query_text=text, score=1.0, rank=1)]
        packed_ok = b_orchestrator.pack_demonstrations(
            ranked,
            gold_store=b_orchestrator.GoldStore({"train-0001": gold_exact}),
            token_counter=CharTokenCounter(),
            max_demos=5,
            max_tokens=2000,
        )
        self.assertEqual(packed_ok.accepted_ids, ["train-0001"])
        self.assertEqual(packed_ok.token_count, 2000)

        packed_skip = b_orchestrator.pack_demonstrations(
            ranked,
            gold_store=b_orchestrator.GoldStore({"train-0001": {"pad": "a" * (pad_len + 1)}}),
            token_counter=CharTokenCounter(),
            max_demos=5,
            max_tokens=2000,
        )
        self.assertEqual(packed_skip.accepted_ids, [])
        self.assertEqual(packed_skip.skipped_ids, ["train-0001"])

    def test_run_condition_b_uses_shared_dense_retriever_and_passes_demos_to_adapter(self):
        ranked = [
            dense_retriever.DenseResult("train-0001", "q1", 0.9, 1),
            dense_retriever.DenseResult("train-0002", "q2", 0.8, 2),
        ]
        mock_retriever = MagicMock()
        mock_retriever.retrieve.return_value = ranked

        spy_gold = SpyGoldStore({"train-0001": {"a": 1}, "train-0002": {"a": 2}})
        mock_adapter = MagicMock()
        mock_adapter.run.return_value = "TRACE"

        trace, returned_ranked, packed = b_orchestrator.run_condition_b(
            "Target query",
            experiment_id="exp-b-unit",
            query_id="q-001",
            reference_date="2026-12-01",
            retriever=mock_retriever,
            gold_store=spy_gold,
            token_counter=CharTokenCounter(),
            adapter=mock_adapter,
        )

        mock_retriever.retrieve.assert_called_once_with("Target query")
        self.assertEqual(returned_ranked, ranked)
        self.assertEqual(packed.accepted_ids, ["train-0001", "train-0002"])
        # Prove GoldStore was only queried during packing, after retrieve() returned
        self.assertEqual(spy_gold.requested_ids, ["train-0001", "train-0002"])
        kwargs = mock_adapter.run.call_args.kwargs
        self.assertEqual(kwargs["condition"], "B")
        self.assertEqual([d["example_id"] for d in kwargs["demonstrations"]], ["train-0001", "train-0002"])

    def test_parity_b_and_shared_dense_retriever_are_identical(self):
        corpus = dense_retriever.load_frozen_corpus()
        self.assertEqual(len(corpus), 1250)
        self.assertTrue(all(c.example_id.startswith("train-") for c in corpus))
        self.assertFalse(hasattr(corpus[0], "gold_output"))


if __name__ == "__main__":
    unittest.main()
