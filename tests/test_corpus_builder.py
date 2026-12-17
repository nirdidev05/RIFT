import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import build_corpus as corpus


class FakeContract:
    @staticmethod
    def model_validate(value):
        if value.get("ok") is not True:
            raise ValueError("fixture contract rejection")
        return value


class CorpusBuilderUnitTests(unittest.TestCase):
    def test_source_file_hash_is_verified_and_mismatch_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "train.jsonl"
            path.write_bytes(b'{"messages":[]}\n')
            good_hash = hashlib.sha256(path.read_bytes()).hexdigest()
            corpus.verify_file_hash(path, good_hash, "train.jsonl")
            with self.assertRaisesRegex(corpus.CorpusBuildError, "SHA-256 mismatch"):
                corpus.verify_file_hash(path, "0" * 64, "train.jsonl")
            with self.assertRaisesRegex(corpus.CorpusBuildError, "Missing"):
                corpus.verify_file_hash(path.with_name("missing.jsonl"), good_hash, "missing file")

    def test_malformed_jsonl_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.jsonl"
            path.write_text('{broken json}\n', encoding="utf-8")
            with self.assertRaisesRegex(corpus.CorpusBuildError, "Malformed JSON"):
                corpus.read_jsonl(path, "bad.jsonl")

    def test_query_text_is_taken_only_from_one_request_block(self):
        wrapped = "reference date\n<context>ignored</context>\n<request>  Request only  </request>"
        self.assertEqual(corpus.extract_query_text(wrapped, example_id="train-1"), "Request only")
        for malformed in ("no request", "<request></request>", "<request>a</request><request>b</request>"):
            with self.subTest(malformed=malformed), self.assertRaises(corpus.CorpusBuildError):
                corpus.extract_query_text(malformed, example_id="train-1")

    def test_gold_must_match_schema_audit_and_existing_contract(self):
        keys = ["ok"]
        corpus.validate_gold_output({"ok": True}, {"ok": True}, keys, FakeContract, "train-1")
        cases = [
            ({"wrong": True}, {"wrong": True}, "schema"),
            ({"ok": True}, {"ok": False}, "audit label"),
            ({"ok": False}, {"ok": False}, "contract rejection"),
        ]
        for gold, expected, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(corpus.CorpusBuildError, message):
                corpus.validate_gold_output(gold, expected, keys, FakeContract, "train-1")

    def test_audit_ids_must_be_unique_and_split_sets_disjoint(self):
        rows = [
            {"id": "train-1", "split": "train"},
            {"id": "validation-1", "split": "validation"},
            {"id": "test-1", "split": "test"},
        ]
        ids = corpus.validate_ids_and_splits(rows)
        self.assertEqual(ids["train"], {"train-1"})
        self.assertFalse(ids["train"] & (ids["validation"] | ids["test"]))
        with self.assertRaisesRegex(corpus.CorpusBuildError, "Duplicate audit ID"):
            corpus.validate_ids_and_splits(rows + [{"id": "train-1", "split": "train"}])
        with self.assertRaisesRegex(corpus.CorpusBuildError, "Duplicate audit ID"):
            corpus.validate_ids_and_splits(
                [{"id": "same-id", "split": "train"}, {"id": "same-id", "split": "test"}]
            )

    def test_record_field_order_is_enforced(self):
        record = {
            "example_id": "train-1",
            "query_text": "request",
            "gold_output": {"ok": True},
            "source_split": "train",
            "source_dataset_version": "0.2.1",
            "source_record_hash": "a" * 64,
        }
        serialized = corpus.serialize_records([record])
        self.assertEqual(list(json.loads(serialized)), list(corpus.RECORD_FIELDS))
        reordered = dict(reversed(list(record.items())))
        with self.assertRaisesRegex(corpus.CorpusBuildError, "fields/order"):
            corpus.serialize_records([reordered])

    def test_canonical_record_count_and_checksum_are_hard_gates(self):
        with patch.object(corpus, "EXPECTED_RECORDS", 1), patch.object(corpus, "EXPECTED_CORPUS_BYTES", 3), patch.object(corpus, "EXPECTED_CORPUS_SHA256", "0" * 64):
            with self.assertRaisesRegex(corpus.CorpusBuildError, "SHA-256 mismatch"):
                corpus.verify_canonical_bytes(b"{}\n")
        with patch.object(corpus, "EXPECTED_RECORDS", 2):
            with self.assertRaisesRegex(corpus.CorpusBuildError, "Expected 2 records"):
                corpus.verify_canonical_bytes(b"{}\n")


class CorpusBuilderSourceIntegrationTests(unittest.TestCase):
    def test_real_v021_source_build_is_complete_train_only_and_frozen(self):
        source_root = os.environ.get("RIFT_COALITIONTRAVEL_ROOT")
        if not source_root:
            self.skipTest("set RIFT_COALITIONTRAVEL_ROOT to the CoalitionTravel checkout")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "annotated_examples_v0.2.1.jsonl"
            count, size, digest = corpus.build_corpus(Path(source_root), output)
            self.assertEqual(count, 1250)
            self.assertEqual(size, 1_011_050)
            self.assertEqual(digest, corpus.EXPECTED_CORPUS_SHA256)
            rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(rows), 1250)
            self.assertTrue(all(row["source_split"] == "train" for row in rows))
            row_ids = {row["example_id"] for row in rows}
            self.assertEqual(len(row_ids), 1250)
            self.assertTrue(all(tuple(row) == corpus.RECORD_FIELDS for row in rows))
            self.assertTrue(all(row["query_text"] and "<request>" not in row["query_text"] for row in rows))
            source_dir = Path(source_root) / "data/finetuning/v0.2.1"
            audit = [json.loads(line) for line in (source_dir / "audit_dataset.jsonl").read_text(encoding="utf-8").splitlines()]
            train_ids = {row["id"] for row in audit if row["split"] == "train"}
            validation_ids = {row["id"] for row in audit if row["split"] == "validation"}
            test_ids = {row["id"] for row in audit if row["split"] == "test"}
            self.assertEqual(row_ids, train_ids)
            self.assertFalse(row_ids & validation_ids)
            self.assertFalse(row_ids & test_ids)


if __name__ == "__main__":
    unittest.main()
