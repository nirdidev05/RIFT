#!/usr/bin/env python3
"""Build and verify RIFT's frozen CoalitionTravel v0.2.1 train corpus."""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CORPUS_MANIFEST_PATH = ROOT / "corpus" / "annotated_examples_v0.2.1.manifest.json"
EXPECTED_RECORDS = 1250
EXPECTED_CORPUS_SHA256 = "a12829c7a2edadc19730e8f0b71c9503c133f6c561b38bed77a9a7603c3ec42b"
EXPECTED_CORPUS_BYTES = 1_011_050
RECORD_FIELDS = (
    "example_id",
    "query_text",
    "gold_output",
    "source_split",
    "source_dataset_version",
    "source_record_hash",
)
REQUEST_TAGS = re.compile(r"<request>(.*?)</request>", re.DOTALL)


class CorpusBuildError(RuntimeError):
    """Raised when any frozen corpus integrity assertion fails."""


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def verify_file_hash(path: Path, expected: str, label: str) -> None:
    if not path.is_file():
        raise CorpusBuildError(f"Missing {label}: {path}")
    actual = sha256_bytes(path.read_bytes())
    if actual != expected:
        raise CorpusBuildError(
            f"SHA-256 mismatch for {label}: expected {expected}, got {actual}"
        )


def load_json(path: Path, label: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CorpusBuildError(f"Cannot read {label} as UTF-8 JSON: {exc}") from exc


def read_jsonl(path: Path, label: str) -> tuple[bytes, list[bytes], list[dict[str, Any]]]:
    try:
        raw = path.read_bytes()
        raw.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CorpusBuildError(f"Cannot read {label} as UTF-8: {exc}") from exc
    if not raw:
        raise CorpusBuildError(f"{label} is empty")
    raw_lines = raw.splitlines(keepends=True)
    records: list[dict[str, Any]] = []
    record_bytes: list[bytes] = []
    for number, line in enumerate(raw_lines, start=1):
        content = line.removesuffix(b"\n").removesuffix(b"\r")
        if not content.strip():
            raise CorpusBuildError(f"Blank record in {label} at line {number}")
        try:
            item = json.loads(content.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CorpusBuildError(f"Malformed JSON in {label} at line {number}: {exc}") from exc
        if not isinstance(item, dict):
            raise CorpusBuildError(f"Non-object JSON in {label} at line {number}")
        records.append(item)
        record_bytes.append(content)
    return raw, record_bytes, records


def load_validation_contract(source_root: Path) -> type:
    package_root = source_root / "Multi-Agent"
    if not (package_root / "coalition_travel" / "application" / "request_contracts.py").is_file():
        raise CorpusBuildError(
            "CoalitionTravel validation contract not found under "
            f"{package_root / 'coalition_travel' / 'application' / 'request_contracts.py'}"
        )
    sys.path.insert(0, str(package_root))
    try:
        module = importlib.import_module("coalition_travel.application.request_contracts")
    except Exception as exc:
        raise CorpusBuildError(
            "Could not import TravelRequestDraft; install the CoalitionTravel dependencies "
            f"in this Python environment: {exc}"
        ) from exc
    contract = getattr(module, "TravelRequestDraft", None)
    if contract is None or not callable(getattr(contract, "model_validate", None)):
        raise CorpusBuildError("Existing TravelRequestDraft Pydantic v2 contract is unavailable")
    return contract


def extract_query_text(user_message: str, *, example_id: str) -> str:
    matches = REQUEST_TAGS.findall(user_message)
    if len(matches) != 1:
        raise CorpusBuildError(
            f"{example_id}: expected exactly one <request> block, found {len(matches)}"
        )
    query_text = matches[0].strip()
    if not query_text:
        raise CorpusBuildError(f"{example_id}: request block is empty")
    return query_text


def validate_ids_and_splits(audit_rows: list[dict[str, Any]]) -> dict[str, set[str]]:
    ids: dict[str, set[str]] = {"train": set(), "validation": set(), "test": set()}
    seen: set[str] = set()
    for index, row in enumerate(audit_rows, start=1):
        row_id, split = row.get("id"), row.get("split")
        if not isinstance(row_id, str) or not row_id:
            raise CorpusBuildError(f"Audit row {index}: missing or invalid ID")
        if row_id in seen:
            raise CorpusBuildError(f"Duplicate audit ID: {row_id}")
        if split not in ids:
            raise CorpusBuildError(f"{row_id}: unexpected source split {split!r}")
        seen.add(row_id)
        ids[split].add(row_id)
    if ids["train"] & ids["validation"] or ids["train"] & ids["test"] or ids["validation"] & ids["test"]:
        raise CorpusBuildError("Audit IDs overlap across train, validation and test")
    return ids


def _check_eval_view(path: Path, label: str, audit_rows: list[dict[str, Any]], expected_split: str) -> None:
    _, _, rows = read_jsonl(path, label)
    expected = [row for row in audit_rows if row.get("split") == expected_split]
    if len(rows) != len(expected):
        raise CorpusBuildError(f"{label}: expected {len(expected)} rows, got {len(rows)}")
    for index, (item, audit) in enumerate(zip(rows, expected), start=1):
        if item.get("id") != audit.get("id") or item.get("text") != audit.get("text"):
            raise CorpusBuildError(f"{label} row {index}: evaluation/audit request mismatch")
        if item.get("expected") != audit.get("expected"):
            raise CorpusBuildError(f"{label} row {index}: evaluation/audit gold mismatch")


def _verify_all_declared_source_hashes(source_root: Path, source_manifest: dict, freeze: dict) -> None:
    paths: dict[str, str] = {}
    for filename, digest in source_manifest.get("files", {}).items():
        paths[f"data/finetuning/v0.2.1/{filename}"] = digest
    for filename, digest in freeze.get("files", {}).items():
        paths[f"data/finetuning/v0.2.1/{filename}"] = digest
    for relative_path, digest in paths.items():
        verify_file_hash(source_root / relative_path, digest, relative_path)


def validate_gold_output(
    gold_output: Any,
    audit_expected: Any,
    keys: list[str],
    contract: type,
    example_id: str,
) -> None:
    if not isinstance(gold_output, dict) or list(gold_output) != keys:
        raise CorpusBuildError(f"{example_id}: gold output does not match the ordered 15-field schema")
    if gold_output != audit_expected:
        raise CorpusBuildError(f"{example_id}: assistant gold output does not match audit label")
    try:
        contract.model_validate(gold_output)
    except Exception as exc:
        raise CorpusBuildError(
            f"{example_id}: gold output fails TravelRequestDraft validation: {exc}"
        ) from exc


def verify_canonical_bytes(canonical: bytes) -> str:
    record_count = len(canonical.splitlines())
    if record_count != EXPECTED_RECORDS:
        raise CorpusBuildError(f"Expected {EXPECTED_RECORDS} records, got {record_count}")
    if len(canonical) != EXPECTED_CORPUS_BYTES:
        raise CorpusBuildError(
            f"Canonical size mismatch: expected {EXPECTED_CORPUS_BYTES}, got {len(canonical)}"
        )
    actual_hash = sha256_bytes(canonical)
    if actual_hash != EXPECTED_CORPUS_SHA256:
        raise CorpusBuildError(
            f"Canonical SHA-256 mismatch: expected {EXPECTED_CORPUS_SHA256}, got {actual_hash}"
        )
    return actual_hash


def serialize_records(records: list[dict[str, Any]]) -> bytes:
    output = bytearray()
    for index, record in enumerate(records, start=1):
        if tuple(record) != RECORD_FIELDS:
            raise CorpusBuildError(f"Record {index}: fields/order do not match frozen record format")
        output.extend(json.dumps(record, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        output.extend(b"\n")
    return bytes(output)


def build_corpus(source_root: Path, output_path: Path) -> tuple[int, int, str]:
    source_root = Path(source_root).resolve()
    corpus_manifest = load_json(CORPUS_MANIFEST_PATH, "RIFT corpus manifest")
    if corpus_manifest.get("dataset", {}).get("version") != "0.2.1":
        raise CorpusBuildError("RIFT corpus manifest does not pin CoalitionTravel v0.2.1")
    if corpus_manifest.get("corpus_serialization", {}).get("records") != EXPECTED_RECORDS:
        raise CorpusBuildError("RIFT corpus manifest record count is not the frozen 1,250")
    if corpus_manifest.get("corpus_serialization", {}).get("sha256") != EXPECTED_CORPUS_SHA256:
        raise CorpusBuildError("RIFT corpus manifest canonical checksum differs from the frozen checksum")
    if corpus_manifest.get("corpus_serialization", {}).get("bytes") != EXPECTED_CORPUS_BYTES:
        raise CorpusBuildError("RIFT corpus manifest size differs from the frozen 1,011,050 bytes")

    source_manifest_path = source_root / corpus_manifest["dataset"]["source_repository_path"] / "manifest.json"
    freeze_path = source_root / corpus_manifest["dataset"]["dataset_freeze_path"]
    verify_file_hash(
        source_manifest_path,
        corpus_manifest["dataset"]["dataset_manifest_sha256"],
        "CoalitionTravel v0.2.1 manifest",
    )
    verify_file_hash(
        freeze_path,
        corpus_manifest["dataset"]["dataset_freeze_sha256"],
        "CoalitionTravel dataset freeze metadata",
    )
    source_manifest = load_json(source_manifest_path, "CoalitionTravel dataset manifest")
    freeze = load_json(freeze_path, "CoalitionTravel dataset freeze metadata")
    if source_manifest.get("version") != "0.2.1" or freeze.get("version") != "0.2.1":
        raise CorpusBuildError("Source dataset version is not exactly 0.2.1")
    _verify_all_declared_source_hashes(source_root, source_manifest, freeze)

    dataset_dir = source_root / corpus_manifest["dataset"]["source_repository_path"]
    _, train_line_bytes, train_rows = read_jsonl(dataset_dir / "train.jsonl", "train.jsonl")
    _, _, audit_rows = read_jsonl(dataset_dir / "audit_dataset.jsonl", "audit_dataset.jsonl")
    audit_ids = validate_ids_and_splits(audit_rows)
    if len(train_rows) != EXPECTED_RECORDS or len(audit_ids["train"]) != EXPECTED_RECORDS:
        raise CorpusBuildError(
            f"Expected exactly {EXPECTED_RECORDS} train records and IDs; got "
            f"{len(train_rows)} source rows and {len(audit_ids['train'])} IDs"
        )
    for split in ("validation", "test"):
        source_path = dataset_dir / f"{split}.jsonl"
        _, _, source_rows = read_jsonl(source_path, f"{split}.jsonl")
        expected_count = len(audit_ids[split])
        if len(source_rows) != expected_count:
            raise CorpusBuildError(f"{split}.jsonl: expected {expected_count} rows, got {len(source_rows)}")
        eval_path = dataset_dir / f"eval_{split}.jsonl"
        _check_eval_view(eval_path, f"eval_{split}.jsonl", audit_rows, split)

    keys = source_manifest.get("production_contract", {}).get("request_keys")
    if not isinstance(keys, list) or not all(isinstance(key, str) for key in keys):
        raise CorpusBuildError("Source manifest has no valid production request schema")
    if corpus_manifest.get("schema_audit", {}).get("top_level_fields") != keys or len(keys) != 15:
        raise CorpusBuildError("RIFT schema declaration differs from the pinned 15-field source schema")
    contract = load_validation_contract(source_root)

    train_audit = [row for row in audit_rows if row.get("split") == "train"]
    records: list[dict[str, Any]] = []
    included_ids: set[str] = set()
    for index, (raw_record, line_bytes, audit) in enumerate(zip(train_rows, train_line_bytes, train_audit), start=1):
        example_id = audit.get("id")
        if audit.get("split") != "train":
            raise CorpusBuildError(f"{example_id}: refusing non-train record")
        if example_id in included_ids:
            raise CorpusBuildError(f"Duplicate corpus ID: {example_id}")
        included_ids.add(example_id)
        messages = raw_record.get("messages")
        if not isinstance(messages, list) or len(messages) != 3:
            raise CorpusBuildError(f"{example_id}: malformed chat record; expected three messages")
        if [message.get("role") for message in messages if isinstance(message, dict)] != ["system", "user", "assistant"]:
            raise CorpusBuildError(f"{example_id}: malformed message roles")
        if any(not isinstance(message.get("content"), str) for message in messages):
            raise CorpusBuildError(f"{example_id}: message content must be text")
        query_text = extract_query_text(messages[1]["content"], example_id=example_id)
        if query_text != audit.get("text"):
            raise CorpusBuildError(f"{example_id}: request extraction does not match audit text")
        try:
            gold_output = json.loads(messages[2]["content"])
        except json.JSONDecodeError as exc:
            raise CorpusBuildError(f"{example_id}: malformed assistant gold JSON: {exc}") from exc
        validate_gold_output(gold_output, audit.get("expected"), keys, contract, example_id)
        record = {
            "example_id": example_id,
            "query_text": query_text,
            "gold_output": gold_output,
            "source_split": "train",
            "source_dataset_version": "0.2.1",
            "source_record_hash": sha256_bytes(line_bytes),
        }
        if record["example_id"] in audit_ids["validation"] | audit_ids["test"]:
            raise CorpusBuildError(f"{example_id}: validation/test ID leaked into train corpus")
        records.append(record)

    if len(records) != EXPECTED_RECORDS:
        raise CorpusBuildError(f"Expected {EXPECTED_RECORDS} records, got {len(records)}")
    if len(included_ids) != EXPECTED_RECORDS:
        raise CorpusBuildError(f"Expected {EXPECTED_RECORDS} unique train IDs, got {len(included_ids)}")
    if included_ids != audit_ids["train"]:
        raise CorpusBuildError("Corpus IDs do not equal the complete train ID set")
    if any(record["source_split"] != "train" for record in records):
        raise CorpusBuildError("Non-train record found in the candidate corpus")
    if included_ids & (audit_ids["validation"] | audit_ids["test"]):
        raise CorpusBuildError("Validation/test IDs found in the candidate corpus")

    canonical = serialize_records(records)
    actual_hash = verify_canonical_bytes(canonical)

    output_path = Path(output_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output_path.parent, prefix=f".{output_path.name}.", delete=False) as stream:
        temp_path = Path(stream.name)
        stream.write(canonical)
        stream.flush()
        os.fsync(stream.fileno())
    temp_path.replace(output_path)
    actual_artifact_hash = sha256_bytes(output_path.read_bytes())
    if output_path.stat().st_size != EXPECTED_CORPUS_BYTES or actual_artifact_hash != EXPECTED_CORPUS_SHA256:
        raise CorpusBuildError("Written corpus failed post-write size/checksum verification")
    return len(records), output_path.stat().st_size, actual_artifact_hash


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-root",
        type=Path,
        default=os.environ.get("RIFT_COALITIONTRAVEL_ROOT"),
        help="CoalitionTravel checkout root (or set RIFT_COALITIONTRAVEL_ROOT)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "corpus" / "data" / "annotated_examples_v0.2.1.jsonl",
        help="Output path (default: corpus/data/annotated_examples_v0.2.1.jsonl)",
    )
    args = parser.parse_args()
    if args.source_root is None:
        parser.error("--source-root is required (or set RIFT_COALITIONTRAVEL_ROOT)")
    try:
        count, size, digest = build_corpus(args.source_root, args.output)
    except CorpusBuildError as exc:
        parser.exit(2, f"Corpus build refused: {exc}\n")
    print(f"Verified corpus: {args.output.resolve()}")
    print(f"records={count} bytes={size} sha256={digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
