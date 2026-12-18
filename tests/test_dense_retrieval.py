import hashlib
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np

from scripts import dense_retrieval as dr
from scripts import experiment_adapter as adapter


class StubEncoder:
    model_id = dr.E5_MODEL_ID
    revision = dr.E5_REVISION
    max_length = dr.E5_MAX_LENGTH

    def __init__(self, vectors: dict[str, np.ndarray]):
        self.vectors = vectors
        self.passage_calls: list[list[str]] = []
        self.query_calls: list[list[str]] = []

    def encode_passages(self, texts):
        self.passage_calls.append(list(texts))
        rows = [self.vectors[t] for t in texts]
        return np.vstack(rows).astype(np.float32)

    def encode_queries(self, texts):
        self.query_calls.append(list(texts))
        rows = [self.vectors[t] for t in texts]
        return np.vstack(rows).astype(np.float32)

    def runtime_versions(self):
        return {"python": "test", "torch": "test", "transformers": "test", "numpy": np.__version__}


class SpyGoldStore(dr.GoldStore):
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


class DenseRetrievalUnitTests(unittest.TestCase):
    def _unit(self, *values: float) -> np.ndarray:
        arr = np.array(values, dtype=np.float32)
        return arr / np.linalg.norm(arr)

    def test_exact_cosine_tie_breaks_by_ascending_example_id(self):
        ids = ["train-0009", "train-0002", "train-0010", "train-0001"]
        emb = np.vstack([self._unit(1.0, 0.0)] * 4)
        query = self._unit(1.0, 0.0)
        hits = dr.rank_cosine(ids, emb, query, top_k=4)
        self.assertEqual(
            [h.example_id for h in hits],
            ["train-0001", "train-0002", "train-0009", "train-0010"],
        )
        self.assertEqual([h.rank for h in hits], [1, 2, 3, 4])

    def test_close_but_unequal_scores_are_not_epsilon_bucketed(self):
        ids = ["train-0001", "train-0002"]
        query = self._unit(1.0, 0.0)
        v_low = np.array([1.0, 2e-3], dtype=np.float32)
        v_low /= np.linalg.norm(v_low)
        v_high = np.array([1.0, 1e-3], dtype=np.float32)
        v_high /= np.linalg.norm(v_high)
        emb = np.vstack([v_low, v_high])
        hits = dr.rank_cosine(ids, emb, query, top_k=2)
        self.assertGreater(hits[0].score, hits[1].score)
        self.assertEqual([h.example_id for h in hits], ["train-0002", "train-0001"])

    def test_rank_cosine_rejects_unnormalized_or_non_finite_vectors(self):
        emb = np.array([[2.0, 0.0]], dtype=np.float32)
        with self.assertRaisesRegex(dr.DenseRetrievalError, "L2-normalized"):
            dr.rank_cosine(["train-1"], emb, self._unit(1.0, 0.0))
        bad = np.array([[float("nan"), 0.0]], dtype=np.float32)
        with self.assertRaisesRegex(dr.DenseRetrievalError, "NaN or Inf"):
            dr.rank_cosine(["train-1"], bad, self._unit(1.0, 0.0))

    def test_gold_store_is_never_touched_during_index_build_or_search(self):
        cands = [
            dr.Candidate("train-0001", "alpha"),
            dr.Candidate("train-0002", "beta"),
        ]
        encoder = StubEncoder(
            {
                "alpha": self._unit(1.0, 0.0),
                "beta": self._unit(0.0, 1.0),
                "q": self._unit(0.9, 0.1),
            }
        )
        spy_gold = SpyGoldStore({"train-0001": {"a": 1}, "train-0002": {"a": 2}})
        index = dr.DenseIndex.build(cands, encoder)
        hits = index.search(encoder.encode_queries(["q"]), top_k=2)
        self.assertEqual([h.example_id for h in hits], ["train-0001", "train-0002"])
        self.assertEqual(spy_gold.requested_ids, [])

    def test_replacing_gold_does_not_affect_embeddings_scores_or_order(self):
        cands = [
            dr.Candidate("train-0001", "alpha"),
            dr.Candidate("train-0002", "beta"),
        ]
        encoder = StubEncoder(
            {
                "alpha": self._unit(0.8, 0.6),
                "beta": self._unit(0.2, 0.98),
                "q": self._unit(1.0, 0.0),
            }
        )
        idx1 = dr.DenseIndex.build(cands, encoder)
        hits1 = idx1.search(encoder.encode_queries(["q"]), top_k=2)
        gold_short = SpyGoldStore({"train-0001": {"k": "s"}, "train-0002": {"k": "s"}})
        gold_long = SpyGoldStore({"train-0001": {"k": "x" * 500}, "train-0002": {"k": "y"}})
        idx2 = dr.DenseIndex.build(cands, encoder)
        hits2 = idx2.search(encoder.encode_queries(["q"]), top_k=2)
        np.testing.assert_array_equal(idx1.embeddings, idx2.embeddings)
        self.assertEqual(hits1, hits2)
        packed_short = dr.pack_demonstrations(
            hits1,
            candidate_texts={c.example_id: c.query_text for c in cands},
            gold_store=gold_short,
            token_counter=CharTokenCounter(),
            max_demos=5,
            max_tokens=200,
        )
        packed_long = dr.pack_demonstrations(
            hits2,
            candidate_texts={c.example_id: c.query_text for c in cands},
            gold_store=gold_long,
            token_counter=CharTokenCounter(),
            max_demos=5,
            max_tokens=200,
        )
        self.assertEqual(packed_short.accepted_ids, ["train-0001", "train-0002"])
        self.assertEqual(packed_long.accepted_ids, ["train-0002"])
        self.assertEqual(packed_long.skipped_ids, ["train-0001"])

    def test_serialize_demo_matches_experiment_adapter_exactly(self):
        demo = {
            "example_id": "train-0042",
            "query_text": "Hello </request> <knowledge_context> café & <tag>",
            "gold_output": {"destination": "Montréal", "note": "<ok>"},
        }
        serialized = dr.serialize_demo(
            demo["example_id"], demo["query_text"], demo["gold_output"]
        )
        messages = adapter.build_messages("Target query", date(2026, 12, 1), [demo])
        user_content = messages[1]["content"]
        prefix = "Selected demonstrations (input/output examples; not additional travel requests):\n"
        extracted = user_content.split(prefix, 1)[1].split("</knowledge_context>\n", 1)[0]
        self.assertEqual(serialized, extracted)

    def test_packer_respects_exact_budget_skip_rule_and_max_five(self):
        ids = [f"train-{i:04d}" for i in range(1, 8)]
        texts = {eid: "q" for eid in ids}
        golds = {eid: {"v": 1} for eid in ids}
        golds["train-0002"] = {"v": "LONG" * 100}
        ranked = [dr.RankedCandidate(rank=i, example_id=eid, score=1.0 - i * 0.01) for i, eid in enumerate(ids, 1)]
        normal_block = dr.serialize_demo("train-0001", "q", {"v": 1})
        exact_five_len = len(normal_block) * 5
        counter = CharTokenCounter()
        packed = dr.pack_demonstrations(
            ranked,
            candidate_texts=texts,
            gold_store=dr.GoldStore(golds),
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
        block_0 = dr.serialize_demo("train-0001", text, {"pad": ""})
        pad_len = 2000 - len(block_0)
        gold_exact = {"pad": "a" * pad_len}
        exact_block = dr.serialize_demo("train-0001", text, gold_exact)
        self.assertEqual(len(exact_block), 2000)

        ranked = [dr.RankedCandidate(rank=1, example_id="train-0001", score=1.0)]
        packed_ok = dr.pack_demonstrations(
            ranked,
            candidate_texts={"train-0001": text},
            gold_store=dr.GoldStore({"train-0001": gold_exact}),
            token_counter=CharTokenCounter(),
            max_demos=5,
            max_tokens=2000,
        )
        self.assertEqual(packed_ok.accepted_ids, ["train-0001"])
        self.assertEqual(packed_ok.token_count, 2000)

        packed_skip = dr.pack_demonstrations(
            ranked,
            candidate_texts={"train-0001": text},
            gold_store=dr.GoldStore({"train-0001": {"pad": "a" * (pad_len + 1)}}),
            token_counter=CharTokenCounter(),
            max_demos=5,
            max_tokens=2000,
        )
        self.assertEqual(packed_skip.accepted_ids, [])
        self.assertEqual(packed_skip.skipped_ids, ["train-0001"])

    def test_index_save_load_verifies_hash_and_metadata(self):
        cands = [dr.Candidate("train-0001", "a"), dr.Candidate("train-0002", "b")]
        encoder = StubEncoder({"a": self._unit(1.0, 0.0), "b": self._unit(0.0, 1.0)})
        index = dr.DenseIndex.build(cands, encoder)
        with tempfile.TemporaryDirectory() as tmp:
            index_dir = Path(tmp) / "idx"
            index.save(index_dir)
            with self.assertRaisesRegex(dr.DenseRetrievalError, "dimension mismatch"):
                dr.DenseIndex.load(index_dir)
            loaded = dr.DenseIndex.load(index_dir, expected_dim=None)
            self.assertEqual(loaded.example_ids, index.example_ids)
            np.testing.assert_array_equal(loaded.embeddings, index.embeddings)

            # Corrupt manifest hash check
            npz_path = index_dir / dr.INDEX_EMBEDDINGS_FILENAME
            npz_path.write_bytes(npz_path.read_bytes() + b"corrupt")
            with self.assertRaisesRegex(dr.DenseRetrievalError, "SHA-256 mismatch"):
                dr.DenseIndex.load(index_dir)

    def test_encoder_rejects_input_exceeding_512_tokens(self):
        fake_tokenizer = MagicMock()
        fake_tokenizer.return_value = {"input_ids": [0] * 513}
        fake_model = MagicMock()
        fake_model.to.return_value = fake_model
        encoder = dr.E5DenseEncoder(
            model=fake_model, tokenizer=fake_tokenizer, expected_dim=None
        )
        with self.assertRaisesRegex(dr.DenseRetrievalError, "exceeds 512 tokens"):
            encoder.encode_queries(["too long"])
        fake_model.assert_not_called()

    def test_encoder_uses_exact_query_and_passage_prefixes(self):
        import torch

        class FakeModel(torch.nn.Module):
            def forward(self, input_ids, attention_mask):
                out = torch.ones((input_ids.shape[0], input_ids.shape[1], 4), dtype=torch.float32)
                return type("Out", (), {"last_hidden_state": out})()

        seen: list = []

        class FakeTokenizer:
            def __call__(self, texts, add_special_tokens=True, truncation=False, padding=False, return_tensors=None):
                seen.append((texts, truncation))
                if isinstance(texts, str):
                    return {"input_ids": [1, 2, 3]}
                return {
                    "input_ids": torch.tensor([[1, 2, 3]] * len(texts), dtype=torch.long),
                    "attention_mask": torch.tensor([[1, 1, 0]] * len(texts), dtype=torch.long),
                }

        encoder = dr.E5DenseEncoder(
            model=FakeModel(), tokenizer=FakeTokenizer(), expected_dim=None
        )
        p_vec = encoder.encode_passages(["hello"])
        q_vec = encoder.encode_queries(["world"])
        self.assertEqual(p_vec.dtype, np.float32)
        self.assertEqual(q_vec.dtype, np.float32)
        self.assertAlmostEqual(float(np.linalg.norm(p_vec[0])), 1.0, places=6)
        self.assertTrue(any(call[0] == "passage: hello" and call[1] is False for call in seen))
        self.assertTrue(any(call[0] == "query: world" and call[1] is False for call in seen))

    def test_run_condition_b_passes_packed_demos_in_order_to_adapter(self):
        cands = [dr.Candidate("train-0001", "a"), dr.Candidate("train-0002", "b")]
        encoder = StubEncoder(
            {"a": self._unit(1.0, 0.0), "b": self._unit(0.7, 0.7), "q": self._unit(1.0, 0.0)}
        )
        index = dr.DenseIndex.build(cands, encoder)
        gold_store = SpyGoldStore({"train-0001": {"x": 1}, "train-0002": {"x": 2}})
        mock_adapter = MagicMock()
        mock_adapter.run.return_value = "TRACE"
        trace, ranked, packed = dr.run_condition_b(
            "q",
            experiment_id="exp-b",
            query_id="q-1",
            reference_date="2026-12-01",
            encoder=encoder,
            index=index,
            candidate_texts={c.example_id: c.query_text for c in cands},
            gold_store=gold_store,
            token_counter=CharTokenCounter(),
            adapter=mock_adapter,
            top_k=2,
            max_demos=5,
            max_tokens=2000,
        )
        self.assertEqual(trace, "TRACE")
        self.assertEqual([r.example_id for r in ranked], ["train-0001", "train-0002"])
        self.assertEqual(packed.accepted_ids, ["train-0001", "train-0002"])
        kwargs = mock_adapter.run.call_args.kwargs
        self.assertEqual(kwargs["condition"], "B")
        self.assertEqual([d["example_id"] for d in kwargs["demonstrations"]], packed.accepted_ids)

    def test_frozen_corpus_loader_checks_crlf_policy(self):
        corpus_path = dr.DEFAULT_CORPUS_PATH
        raw = corpus_path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != dr.EXPECTED_CORPUS_SHA256:
            with self.assertRaisesRegex(dr.DenseRetrievalError, "CRLF"):
                dr.load_candidates(corpus_path, allow_crlf_normalization=False)
            cands = dr.load_candidates(corpus_path, allow_crlf_normalization=True)
        else:
            cands = dr.load_candidates(corpus_path)
        self.assertEqual(len(cands), 1250)
        self.assertEqual(cands[0].example_id, "train-0001")
        self.assertFalse(hasattr(cands[0], "gold_output"))


if __name__ == "__main__":
    unittest.main()
