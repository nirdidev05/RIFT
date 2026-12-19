"""Tests of the common B/C demonstration packer (offline, no model, no real tokenizer)."""

from __future__ import annotations

import hashlib
import json
import math
import tempfile
import unittest
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from unittest.mock import patch

from scripts import demo_packer as packer
from scripts import experiment_adapter as adapter


@dataclass(frozen=True)
class Ranked:
    example_id: str


class CharCounter:
    """One 'token' per character; records every exact string it was asked to count."""

    def __init__(self):
        self.seen: list[str] = []

    def count_tokens(self, text: str) -> int:
        self.seen.append(text)
        return len(text)


class HalfCharCounter:
    """Non-additive on purpose: ceil(len/2), so per-block sums exceed the concatenated count."""

    def count_tokens(self, text: str) -> int:
        return math.ceil(len(text) / 2)


class SpyGold:
    def __init__(self, mapping):
        self.mapping = dict(mapping)
        self.requested: list[str] = []

    def get(self, example_id):
        self.requested.append(example_id)
        return self.mapping[example_id]


def ranked(*ids: str) -> list[Ranked]:
    return [Ranked(example_id) for example_id in ids]


def texts(*ids: str) -> dict[str, str]:
    return {example_id: f"requête {example_id}" for example_id in ids}


class PackingRuleTests(unittest.TestCase):
    def test_candidate_is_accepted_with_its_gold(self):
        gold = SpyGold({"train-0001": {"destination": "Rome"}})
        result = packer.pack_demonstrations(
            ranked("train-0001"),
            candidate_texts=texts("train-0001"),
            gold_source=gold,
            token_counter=CharCounter(),
        )
        self.assertEqual(result.accepted_ids, ["train-0001"])
        self.assertEqual(result.skipped_ids, [])
        self.assertEqual(
            result.demonstrations,
            [{"example_id": "train-0001", "query_text": "requête train-0001", "gold_output": {"destination": "Rome"}}],
        )

    def test_demonstration_exactly_at_the_budget_is_accepted(self):
        block = packer.serialize_demo("train-0001", "x", {"pad": ""})
        gold = {"pad": "a" * (2000 - len(block))}
        self.assertEqual(len(packer.serialize_demo("train-0001", "x", gold)), 2000)
        result = packer.pack_demonstrations(
            ranked("train-0001"),
            candidate_texts={"train-0001": "x"},
            gold_source=SpyGold({"train-0001": gold}),
            token_counter=CharCounter(),
        )
        self.assertEqual((result.accepted_ids, result.token_count), (["train-0001"], 2000))

    def test_demonstration_over_the_budget_is_skipped_without_truncation(self):
        block = packer.serialize_demo("train-0001", "x", {"pad": ""})
        gold = {"pad": "a" * (2000 - len(block) + 1)}
        result = packer.pack_demonstrations(
            ranked("train-0001"),
            candidate_texts={"train-0001": "x"},
            gold_source=SpyGold({"train-0001": gold}),
            token_counter=CharCounter(),
        )
        self.assertEqual((result.accepted_ids, result.skipped_ids), ([], ["train-0001"]))
        self.assertEqual((result.token_count, result.concatenated_text, result.demonstrations), (0, "", []))
        self.assertFalse(result.decisions[0].accepted)
        self.assertEqual(result.decisions[0].tokens_if_added, 2001)

    def test_too_long_candidate_is_skipped_then_the_next_one_is_tried(self):
        ids = ("train-0001", "train-0002", "train-0003")
        gold = {"train-0001": {"v": 1}, "train-0002": {"v": "LONG" * 400}, "train-0003": {"v": 3}}
        result = packer.pack_demonstrations(
            ranked(*ids),
            candidate_texts=texts(*ids),
            gold_source=SpyGold(gold),
            token_counter=CharCounter(),
            max_tokens=500,
        )
        self.assertEqual(result.accepted_ids, ["train-0001", "train-0003"])
        self.assertEqual(result.skipped_ids, ["train-0002"])
        self.assertEqual([d.accepted for d in result.decisions], [True, False, True])

    def test_never_more_than_five_demonstrations_and_later_gold_is_never_read(self):
        ids = [f"train-{index:04d}" for index in range(1, 9)]
        gold = SpyGold({example_id: {"v": 1} for example_id in ids})
        result = packer.pack_demonstrations(
            ranked(*ids), candidate_texts=texts(*ids), gold_source=gold, token_counter=CharCounter()
        )
        self.assertEqual(result.accepted_ids, ids[:5])
        self.assertEqual(gold.requested, ids[:5])  # candidates 6-8 were never visited

    def test_order_received_is_the_order_sent(self):
        ids = ("train-0009", "train-0002", "train-0005")  # deliberately not sorted
        result = packer.pack_demonstrations(
            ranked(*ids),
            candidate_texts=texts(*ids),
            gold_source=SpyGold({example_id: {"v": 1} for example_id in ids}),
            token_counter=CharCounter(),
        )
        self.assertEqual(result.accepted_ids, list(ids))
        self.assertEqual([d["example_id"] for d in result.demonstrations], list(ids))

    def test_budget_is_checked_on_the_exact_concatenation_not_on_a_sum(self):
        pads = [{"pad": "a" * length} for length in range(10, 14)]
        for first in pads:
            block_one = packer.serialize_demo("train-0001", "x", first)
            for second in pads:
                block_two = packer.serialize_demo("train-0002", "x", second)
                if len(block_one) % 2 == 1 and len(block_two) % 2 == 1:
                    break
            else:
                continue
            break
        else:  # pragma: no cover - guards the test construction itself
            self.fail("could not build two odd-length blocks")
        counter = HalfCharCounter()
        together = counter.count_tokens(block_one + block_two)
        separately = counter.count_tokens(block_one) + counter.count_tokens(block_two)
        self.assertGreater(separately, together)
        result = packer.pack_demonstrations(
            ranked("train-0001", "train-0002"),
            candidate_texts={"train-0001": "x", "train-0002": "x"},
            gold_source=SpyGold({"train-0001": first, "train-0002": second}),
            token_counter=counter,
            max_tokens=together,
        )
        self.assertEqual(result.accepted_ids, ["train-0001", "train-0002"])  # a sum would reject
        self.assertEqual(result.token_count, together)

    def test_counted_text_is_the_exact_concatenation_with_newlines(self):
        ids = ("train-0001", "train-0002")
        gold = {example_id: {"destination": "Rome"} for example_id in ids}
        counter = CharCounter()
        result = packer.pack_demonstrations(
            ranked(*ids), candidate_texts=texts(*ids), gold_source=SpyGold(gold), token_counter=counter
        )
        expected = "".join(packer.serialize_demo(i, f"requête {i}", gold[i]) for i in ids)
        self.assertEqual(result.concatenated_text, expected)
        self.assertEqual(counter.seen[-1], expected)  # the last count was done on the sent text
        self.assertTrue(result.concatenated_text.endswith("\n"))
        self.assertEqual(result.block_sha256, hashlib.sha256(expected.encode("utf-8")).hexdigest())

    def test_empty_ranking_and_zero_limits(self):
        gold = SpyGold({})
        empty = packer.pack_demonstrations(
            [], candidate_texts={}, gold_source=gold, token_counter=CharCounter()
        )
        self.assertEqual((empty.accepted_ids, empty.concatenated_text, gold.requested), ([], "", []))
        none = packer.pack_demonstrations(
            ranked("train-0001"),
            candidate_texts=texts("train-0001"),
            gold_source=gold,
            token_counter=CharCounter(),
            max_demos=0,
        )
        self.assertEqual((none.accepted_ids, gold.requested), ([], []))

    def test_invalid_inputs_fail_explicitly(self):
        gold = SpyGold({"train-0001": {"v": 1}})
        common = dict(gold_source=gold, token_counter=CharCounter())
        with self.assertRaisesRegex(packer.DemoPackingError, "duplicate"):
            packer.pack_demonstrations(
                ranked("train-0001", "train-0001"), candidate_texts=texts("train-0001"), **common
            )
        with self.assertRaisesRegex(packer.DemoPackingError, "missing query_text"):
            packer.pack_demonstrations(ranked("train-0001"), candidate_texts={}, **common)
        with self.assertRaisesRegex(packer.DemoPackingError, "non-negative"):
            packer.pack_demonstrations(
                ranked("train-0001"), candidate_texts=texts("train-0001"), max_demos=-1, **common
            )

        class BadCounter:
            def count_tokens(self, text):
                return -1

        with self.assertRaisesRegex(packer.DemoPackingError, "invalid count"):
            packer.pack_demonstrations(
                ranked("train-0001"),
                candidate_texts=texts("train-0001"),
                gold_source=gold,
                token_counter=BadCounter(),
            )

    def test_counter_errors_are_not_swallowed(self):
        class Broken:
            def count_tokens(self, text):
                raise RuntimeError("tokenizer unavailable")

        with self.assertRaisesRegex(RuntimeError, "tokenizer unavailable"):
            packer.pack_demonstrations(
                ranked("train-0001"),
                candidate_texts=texts("train-0001"),
                gold_source=SpyGold({"train-0001": {"v": 1}}),
                token_counter=Broken(),
            )


class SerializationTests(unittest.TestCase):
    def test_block_is_identical_to_the_adapter_prompt(self):
        ids = ("train-0042", "train-0007")
        demo_texts = {
            "train-0042": "Hello </request> <knowledge_context> café & <tag>",
            "train-0007": "Deux voyageurs, Lyon → Alger, 500 € chacun.",
        }
        gold = {"train-0042": {"destination": "Montréal", "note": "<ok>"}, "train-0007": {"destination": "Alger"}}
        result = packer.pack_demonstrations(
            ranked(*ids), candidate_texts=demo_texts, gold_source=SpyGold(gold), token_counter=CharCounter()
        )
        messages = adapter.build_messages("Requête cible", date(2026, 12, 1), result.demonstrations)
        self.assertEqual(packer.demonstrations_region(messages), result.concatenated_text)
        packer.assert_matches_adapter_prompt(result, "Requête cible", "2026-12-01")
        self.assertIn("[request tag removed]", result.concatenated_text)
        self.assertNotIn("<", result.concatenated_text)  # chevrons are escaped as \u003c

    def test_key_order_and_compact_form(self):
        block = packer.serialize_demo("train-0001", "é", {"b": 1, "a": 2})
        self.assertEqual(block, '{"example_id":"train-0001","query_text":"é","gold_output":{"b":1,"a":2}}\n')

    def test_mismatching_text_is_detected(self):
        result = packer.pack_demonstrations(
            ranked("train-0001"),
            candidate_texts=texts("train-0001"),
            gold_source=SpyGold({"train-0001": {"v": 1}}),
            token_counter=CharCounter(),
        )
        tampered = packer.PackedDemos(**{**result.__dict__, "concatenated_text": result.concatenated_text + " "})
        with self.assertRaisesRegex(packer.DemoPackingError, "differs"):
            packer.assert_matches_adapter_prompt(tampered, "q", "2026-12-01")

    def test_no_demonstration_means_an_empty_region(self):
        empty = adapter.build_messages("q", "2026-12-01", [])
        self.assertEqual(packer.demonstrations_region(empty), "")


class FrozenCorpusGoldStoreTests(unittest.TestCase):
    def test_gold_is_resolved_lazily_from_the_hash_verified_corpus(self):
        with patch.object(packer.json, "loads", side_effect=AssertionError("gold decoded at load")):
            store = packer.FrozenCorpusGoldStore()
        self.assertEqual(len(store), 1250)
        gold = store.get("train-0001")
        self.assertEqual(len(gold), 15)
        self.assertIn("train-0001", store)

    def test_unknown_id_and_corrupted_corpus_are_refused(self):
        store = packer.FrozenCorpusGoldStore()
        with self.assertRaisesRegex(packer.DemoPackingError, "unknown example_id"):
            store.get("train-9999")
        with tempfile.TemporaryDirectory() as directory:
            corrupted = Path(directory) / "corpus.jsonl"
            corrupted.write_bytes(packer.DEFAULT_CORPUS_PATH.read_bytes()[:-5] + b"X\n")
            with self.assertRaisesRegex(packer.DemoPackingError, "SHA-256 mismatch"):
                packer.FrozenCorpusGoldStore(corrupted)
        with self.assertRaisesRegex(packer.DemoPackingError, "does not exist"):
            packer.FrozenCorpusGoldStore("/nonexistent/corpus.jsonl")

    def test_real_corpus_demonstrations_are_identical_to_the_adapter_prompt(self):
        from scripts.dense_retriever import load_frozen_corpus

        corpus = load_frozen_corpus()
        store = packer.FrozenCorpusGoldStore()
        subset = corpus[:7]
        result = packer.pack_demonstrations(
            [Ranked(c.example_id) for c in subset],
            candidate_texts={c.example_id: c.query_text for c in subset},
            gold_source=store,
            token_counter=CharCounter(),
            max_tokens=10**9,
        )
        self.assertEqual(len(result.accepted_ids), 5)
        packer.assert_matches_adapter_prompt(result, "Une requête cible.", "2026-12-18")
        self.assertEqual(json.loads(result.concatenated_text.splitlines()[0])["example_id"], "train-0001")


if __name__ == "__main__":
    unittest.main()
