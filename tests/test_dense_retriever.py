"""Focused tests for the shared B/C E5 Dense implementation."""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import torch

from scripts import dense_retriever as dense


def canonical_line(example_id: str, query_text: str, gold_output=None, source_split="train") -> bytes:
    row = {
        "example_id": example_id,
        "query_text": query_text,
        "gold_output": {"private_marker": gold_output if gold_output is not None else "not-read"},
        "source_split": source_split,
        "source_dataset_version": "0.2.1",
        "source_record_hash": "0" * 64,
    }
    return (json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


class FakeTokenizer:
    is_fast = True
    model_max_length = 512

    def __init__(self):
        self.seen_texts: list[str] = []

    def __call__(self, texts, **kwargs):
        self.seen_texts.extend(texts)
        self.last_kwargs = kwargs
        return {"input_ids": [[index + 1 for index, _ in enumerate(text.split())] for text in texts]}

    def pad(self, encoded, **kwargs):
        rows = encoded["input_ids"]
        width = max(len(row) for row in rows)
        ids = torch.zeros((len(rows), width), dtype=torch.long)
        mask = torch.zeros((len(rows), width), dtype=torch.long)
        for index, row in enumerate(rows):
            ids[index, : len(row)] = torch.tensor(row, dtype=torch.long)
            mask[index, : len(row)] = 1
        self.pad_kwargs = kwargs
        return {"input_ids": ids, "attention_mask": mask}


class FakeModel:
    def __call__(self, *, input_ids, attention_mask):
        values = input_ids.to(torch.float32).unsqueeze(-1)
        dimensions = torch.arange(1, dense.EMBEDDING_DIMENSION + 1, dtype=torch.float32)
        hidden = values * dimensions
        return type("Output", (), {"last_hidden_state": hidden})()


class FakeEmbedder:
    def __init__(self, passage_vectors: dict[str, np.ndarray], query_vector: np.ndarray):
        self.passage_vectors = passage_vectors
        self.query_vector = query_vector
        self.passage_calls = 0
        self.query_calls = 0

    def encode_passages(self, texts):
        self.passage_calls += 1
        return np.stack([self.passage_vectors[text] for text in texts]).astype(np.float32)

    def encode_queries(self, texts):
        self.query_calls += 1
        return np.stack([self.query_vector for _ in texts]).astype(np.float32)


def unit_vector(x: float, y: float = 0.0) -> np.ndarray:
    vector = np.zeros(dense.EMBEDDING_DIMENSION, dtype=np.float32)
    vector[0] = x
    vector[1] = y
    norm = np.linalg.norm(vector)
    return vector / norm


class CorpusLoaderTests(unittest.TestCase):
    def test_loads_exact_frozen_train_corpus_without_gold_field(self):
        records = dense.load_frozen_corpus()
        self.assertEqual(len(records), 1250)
        self.assertEqual(len({record.example_id for record in records}), 1250)
        self.assertEqual(records[0].example_id, "train-0001")
        self.assertTrue(all(record.example_id.startswith("train-") for record in records))
        self.assertTrue(all(not hasattr(record, "gold_output") for record in records))

    def test_gold_values_are_skipped_not_decoded(self):
        raw = canonical_line("train-0001", "Demande", gold_output={"nested": [1, 2, 3]})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "corpus.jsonl"
            path.write_bytes(raw)
            digest = hashlib.sha256(raw).hexdigest()
            original = json.JSONDecoder.raw_decode
            decoded_values = []

            def recording_decode(decoder, source, index=0):
                value, end = original(decoder, source, index)
                decoded_values.append(value)
                return value, end

            with patch.object(json.JSONDecoder, "raw_decode", recording_decode):
                with patch.object(dense, "FROZEN_CORPUS_SHA256", digest), patch.object(
                    dense, "FROZEN_CORPUS_RECORDS", 1
                ):
                    records = dense.load_frozen_corpus(path)
        self.assertEqual(records, (dense.CorpusExample("train-0001", "Demande"),))
        self.assertFalse(any(isinstance(value, dict) for value in decoded_values))
        self.assertNotIn({"nested": [1, 2, 3]}, decoded_values)

    def test_rejects_hash_mismatch(self):
        raw = canonical_line("train-0001", "Demande")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "corpus.jsonl"
            path.write_bytes(raw)
            with patch.object(dense, "FROZEN_CORPUS_SHA256", "0" * 64), patch.object(
                dense, "FROZEN_CORPUS_RECORDS", 1
            ):
                with self.assertRaisesRegex(dense.CorpusIntegrityError, "SHA-256 mismatch"):
                    dense.load_frozen_corpus(path)

    def test_rejects_duplicate_ids_and_non_train_ids(self):
        cases = [
            (canonical_line("train-0001", "A") + canonical_line("train-0001", "B"), "duplicate"),
            (canonical_line("validation-0001", "A"), r"train-\*"),
        ]
        for raw, message in cases:
            with self.subTest(message=message), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "corpus.jsonl"
                path.write_bytes(raw)
                with patch.object(dense, "FROZEN_CORPUS_SHA256", hashlib.sha256(raw).hexdigest()), patch.object(
                    dense, "FROZEN_CORPUS_RECORDS", raw.count(b"\n")
                ):
                    with self.assertRaisesRegex(dense.CorpusIntegrityError, message):
                        dense.load_frozen_corpus(path)

    def test_rejects_wrong_count_and_malformed_record(self):
        raw = b'{"example_id":"train-0001","query_text":"x"}\n'
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "corpus.jsonl"
            path.write_bytes(raw)
            with patch.object(dense, "FROZEN_CORPUS_SHA256", hashlib.sha256(raw).hexdigest()), patch.object(
                dense, "FROZEN_CORPUS_RECORDS", 2
            ):
                with self.assertRaisesRegex(dense.CorpusIntegrityError, "record count mismatch"):
                    dense.load_frozen_corpus(path)
            with patch.object(dense, "FROZEN_CORPUS_SHA256", hashlib.sha256(raw).hexdigest()), patch.object(
                dense, "FROZEN_CORPUS_RECORDS", 1
            ):
                with self.assertRaisesRegex(dense.CorpusIntegrityError, "canonical record"):
                    dense.load_frozen_corpus(path)


class EmbedderTests(unittest.TestCase):
    def setUp(self):
        self.tokenizer = FakeTokenizer()
        self.embedder = dense.E5Embedder(self.tokenizer, FakeModel(), batch_size=4)

    def test_uses_exact_query_and_passage_prefixes_and_no_truncation(self):
        query = self.embedder.encode_queries(["Paris demain"])
        passage = self.embedder.encode_passages(["Paris demain"])
        self.assertEqual(self.tokenizer.seen_texts, ["query: Paris demain", "passage: Paris demain"])
        self.assertFalse(self.tokenizer.last_kwargs["truncation"])
        self.assertTrue(self.tokenizer.last_kwargs["add_special_tokens"])
        self.assertEqual(query.shape, (1, 768))
        self.assertEqual(passage.shape, (1, 768))
        self.assertEqual(query.dtype, np.float32)
        self.assertTrue(np.isfinite(query).all())
        self.assertAlmostEqual(float(np.linalg.norm(query[0])), 1.0, places=6)

    def test_masked_mean_excludes_padding_then_normalizes(self):
        hidden = torch.tensor([[[2.0, 0.0], [4.0, 0.0], [100.0, 100.0]]])
        mask = torch.tensor([[1, 1, 0]])
        result = dense.E5Embedder._masked_mean_l2(hidden, mask)
        self.assertTrue(torch.allclose(result, torch.tensor([[1.0, 0.0]])))

    def test_rejects_overlength_without_truncating(self):
        query = " ".join(["x"] * 512)
        with self.assertRaisesRegex(dense.InputTooLongError, "truncation is disabled"):
            self.embedder.encode_queries([query])
        self.assertFalse(self.tokenizer.last_kwargs["truncation"])

    def test_rejects_empty_query(self):
        with self.assertRaisesRegex(ValueError, "non-empty"):
            self.embedder.encode_queries(["  "])

    def test_pinned_model_contract_is_explicit(self):
        self.assertEqual(dense.E5_MODEL_ID, "intfloat/multilingual-e5-base")
        self.assertEqual(dense.E5_REVISION, "d128750597153bb5987e10b1c3493a34e5a4502a")
        self.assertEqual(dense.MAX_INPUT_TOKENS, 512)
        self.assertEqual(dense.EMBEDDING_DIMENSION, 768)

    def test_missing_pinned_snapshot_has_an_explicit_error(self):
        with patch("scripts.dense_retriever._configure_torch_runtime"), patch(
            "transformers.AutoTokenizer.from_pretrained",
            side_effect=OSError("snapshot is missing"),
        ) as load_tokenizer:
            with self.assertRaisesRegex(dense.DenseRetrievalError, "pinned revision"):
                dense.E5Embedder.from_pretrained(local_files_only=True)
        self.assertEqual(load_tokenizer.call_args.kwargs["revision"], dense.E5_REVISION)
        self.assertIs(load_tokenizer.call_args.kwargs["trust_remote_code"], False)


class RankingTests(unittest.TestCase):
    def build(self, examples, passage_vectors, query_vector):
        return dense.DenseRetriever(
            examples,
            FakeEmbedder(passage_vectors, query_vector),
        )

    def test_exact_cosine_ties_use_example_id_ascending(self):
        examples = [dense.CorpusExample("train-0002", "B"), dense.CorpusExample("train-0001", "A")]
        retriever = self.build(
            examples,
            {"A": unit_vector(1), "B": unit_vector(1)},
            unit_vector(1),
        )
        results = retriever.retrieve("query")
        self.assertEqual([result.example_id for result in results], ["train-0001", "train-0002"])
        self.assertEqual([result.rank for result in results], [1, 2])
        self.assertEqual(results[0].score, results[1].score)
        self.assertAlmostEqual(results[0].score, 1.0, places=6)

    def test_close_unequal_scores_are_sorted_without_epsilon(self):
        examples = [dense.CorpusExample("train-0001", "lower"), dense.CorpusExample("train-0002", "higher")]
        retriever = self.build(
            examples,
            {"lower": unit_vector(0.9999, math.sqrt(1 - 0.9999**2)), "higher": unit_vector(1)},
            unit_vector(1),
        )
        results = retriever.retrieve("query")
        self.assertEqual([result.example_id for result in results], ["train-0002", "train-0001"])
        self.assertGreater(results[0].score, results[1].score)

    def test_top_20_and_small_corpus_behavior(self):
        examples = [dense.CorpusExample(f"train-{index:04d}", str(index)) for index in range(1, 26)]
        vectors = {
            record.query_text: unit_vector(1.0 - index * 0.0001, math.sqrt(1 - (1.0 - index * 0.0001) ** 2))
            for index, record in enumerate(examples)
        }
        results = self.build(examples, vectors, unit_vector(1)).retrieve("query")
        self.assertEqual(len(results), 20)
        self.assertEqual([result.rank for result in results], list(range(1, 21)))
        self.assertEqual(results[0].example_id, "train-0001")

        small = examples[:2]
        small_results = self.build(small, vectors, unit_vector(1)).retrieve("query")
        self.assertEqual(len(small_results), 2)

    def test_repeat_queries_have_identical_rankings_and_no_gold_output(self):
        examples = [dense.CorpusExample("train-0001", "A"), dense.CorpusExample("train-0002", "B")]
        retriever = self.build(
            examples,
            {"A": unit_vector(0.8, 0.6), "B": unit_vector(0.6, 0.8)},
            unit_vector(1),
        )
        first = retriever.retrieve("same")
        second = retriever.retrieve("same")
        self.assertEqual(first, second)
        self.assertAlmostEqual(first[0].score, 0.8, places=6)
        self.assertTrue(all(not hasattr(result, "gold_output") for result in first))

    def test_invalid_query_is_rejected_without_embedding(self):
        examples = [dense.CorpusExample("train-0001", "A")]
        embedder = FakeEmbedder({"A": unit_vector(1)}, unit_vector(1))
        retriever = dense.DenseRetriever(examples, embedder)
        calls_before = embedder.query_calls
        with self.assertRaisesRegex(ValueError, "non-empty"):
            retriever.retrieve(" ")
        self.assertEqual(embedder.query_calls, calls_before)

    def test_b_and_c_use_the_same_condition_agnostic_interface(self):
        examples = [dense.CorpusExample("train-0001", "A"), dense.CorpusExample("train-0002", "B")]
        retriever = self.build(
            examples,
            {"A": unit_vector(0.8, 0.6), "B": unit_vector(0.6, 0.8)},
            unit_vector(1),
        )
        # Both call sites use the same object and method; the retriever accepts no arm flag.
        condition_b_results = retriever.retrieve("same request")
        condition_c_dense_branch_results = retriever.retrieve("same request")
        self.assertEqual(condition_b_results, condition_c_dense_branch_results)
        self.assertNotIn("condition", dense.DenseRetriever.retrieve.__code__.co_varnames)

    def test_invalid_embedding_is_refused_before_ranking(self):
        examples = [dense.CorpusExample("train-0001", "A")]
        bad = np.zeros(768, dtype=np.float32)
        with self.assertRaisesRegex(dense.InvalidEmbeddingError, "non-zero and L2-normalized"):
            dense.DenseRetriever(examples, FakeEmbedder({"A": bad}, unit_vector(1)))

    def test_non_train_or_duplicate_candidates_are_rejected(self):
        embedder = FakeEmbedder({"A": unit_vector(1), "B": unit_vector(1)}, unit_vector(1))
        with self.assertRaisesRegex(dense.CorpusIntegrityError, r"train-\*"):
            dense.DenseRetriever([dense.CorpusExample("test-0001", "A")], embedder)
        with self.assertRaisesRegex(dense.CorpusIntegrityError, "duplicate"):
            dense.DenseRetriever(
                [dense.CorpusExample("train-0001", "A"), dense.CorpusExample("train-0001", "B")],
                embedder,
            )


@unittest.skipUnless(
    os.environ.get("RIFT_RUN_E5_DENSE_INTEGRATION") == "1",
    "set RIFT_RUN_E5_DENSE_INTEGRATION=1 to load the cached pinned E5 snapshot",
)
class E5IntegrationTests(unittest.TestCase):
    def test_cached_pinned_model_encodes_query_and_passage(self):
        embedder = dense.E5Embedder.from_pretrained(local_files_only=True)
        query = embedder.encode_queries(["Paris à Rome le 14 juin"])
        passage = embedder.encode_passages(["Paris à Rome le 14 juin"])
        self.assertEqual(query.shape, (1, 768))
        self.assertEqual(passage.shape, (1, 768))
        self.assertTrue(np.isfinite(query).all())
        self.assertTrue(np.isfinite(passage).all())
        self.assertAlmostEqual(float(np.linalg.norm(query[0])), 1.0, places=6)
        self.assertAlmostEqual(float(np.linalg.norm(passage[0])), 1.0, places=6)


if __name__ == "__main__":
    unittest.main()
