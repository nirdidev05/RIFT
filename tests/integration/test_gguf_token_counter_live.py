"""Opt-in smoke of the real GGUF vocabulary-only counter on a serialization built by the packer.

Reuses the four fixed training examples and the counts validated in phases 2.3.6 and 2.3.6.1
(GGUF tokenizer and Ollama ``prompt_eval_count`` agreed on them): 248, 237, 255 and 162 tokens for
the single blocks, 902 for their concatenation (2,969 UTF-8 bytes). The test does not repeat the
calibration; it proves that the production packer reproduces the same bytes and that the production
counter reproduces the same counts.

    RIFT_RUN_GGUF_COUNTER=1 RIFT_GGUF_PATH=/path/to/model-Q4_K_M.gguf \
        python3 -m unittest tests.integration.test_gguf_token_counter_live
"""

import hashlib
import os
import unittest
from dataclasses import dataclass

from scripts.demo_packer import FrozenCorpusGoldStore, pack_demonstrations, serialize_demo
from scripts.dense_retriever import load_frozen_corpus
from scripts.gguf_token_counter import GGUFTokenCounter

IDS = ("train-0001", "train-0626", "train-0909", "train-1250")
SINGLE_COUNTS = {"train-0001": 248, "train-0626": 237, "train-0909": 255, "train-1250": 162}
SINGLE_SHA256 = {
    "train-0001": "3b49781d4df113e8ebbb48f7c53d61023e6391c99f9137b0f7807afcbf3f8b96",
    "train-0626": "88993f7c539009d8ab7950e59332dd5943ce1f8396ad6228b9feaf87e8755f4f",
    "train-0909": "cf5eeed1d95a9fd4a3afb8f69fc832fd93163380bb7bca53d4c1ec48dd3c4402",
    "train-1250": "2b654369dcd0eba2cacee2a1127b5b8fadce1fc0ae86df09bf096c2bde6e529e",
}
CONCATENATION_SHA256 = "b3e3fae064e68c093e2ac33264814cb927b2f542324452b66fdb9315de198a18"


@dataclass(frozen=True)
class Ranked:
    example_id: str


@unittest.skipUnless(
    os.environ.get("RIFT_RUN_GGUF_COUNTER") == "1",
    "set RIFT_RUN_GGUF_COUNTER=1 (and RIFT_GGUF_PATH) to run the real GGUF counter smoke",
)
class GGUFCounterLiveTests(unittest.TestCase):
    def test_packer_bytes_and_counts_match_the_validated_calibration(self):
        counter = GGUFTokenCounter()
        corpus = {record.example_id: record.query_text for record in load_frozen_corpus()}
        store = FrozenCorpusGoldStore()
        for example_id in IDS:
            block = serialize_demo(example_id, corpus[example_id], store.get(example_id))
            self.assertEqual(hashlib.sha256(block.encode("utf-8")).hexdigest(), SINGLE_SHA256[example_id])
            self.assertEqual(counter.count_tokens(block), SINGLE_COUNTS[example_id])
        packed = pack_demonstrations(
            [Ranked(example_id) for example_id in IDS],
            candidate_texts=corpus,
            gold_source=store,
            token_counter=counter,
            max_demos=4,
            max_tokens=2000,
        )
        self.assertEqual(packed.accepted_ids, list(IDS))
        self.assertEqual(len(packed.concatenated_text.encode("utf-8")), 2969)
        self.assertEqual(packed.block_sha256, CONCATENATION_SHA256)
        self.assertEqual(packed.token_count, 902)


if __name__ == "__main__":
    unittest.main()
