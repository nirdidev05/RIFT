#!/usr/bin/env python3
"""Shared Dense Retrieval (condition B, reusable identically by condition C).

Implements the frozen retrieval contract specified in C_PREPARATION.md:
- Frozen corpus: corpus/data/annotated_examples_v0.2.1.jsonl (1,250 train records)
- Encoder: intfloat/multilingual-e5-base pinned to commit
  d128750597153bb5987e10b1c3493a34e5a4502a
- Exact prefixes: "query: " for queries and "passage: " for corpus passages
- Masked mean pooling + L2 normalization in strict FP32 on CPU (deterministic)
- Hard 512-token limit with zero silent truncation
- Strict separation: gold_output is never loaded into the index, encoded,
  scored, or used for ranking; it is resolved only inside pack_demonstrations
  after the candidate order is frozen.
- Packing: max 5 complete demonstrations within 2,000 tokens counted on the
  exact concatenation; overlong blocks are skipped, never truncated.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Mapping, Protocol, Sequence

import numpy as np

from scripts.experiment_adapter import ExperimentAdapter, _neutralise_delimiters

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CORPUS_PATH = ROOT / "corpus" / "data" / "annotated_examples_v0.2.1.jsonl"
DEFAULT_INDEX_DIR = ROOT / "var" / "indices" / "dense_e5_base_v0.2.1"

EXPECTED_CORPUS_RECORDS = 1250
EXPECTED_CORPUS_BYTES = 1_011_050
EXPECTED_CORPUS_SHA256 = "a12829c7a2edadc19730e8f0b71c9503c133f6c561b38bed77a9a7603c3ec42b"

E5_MODEL_ID = "intfloat/multilingual-e5-base"
E5_REVISION = "d128750597153bb5987e10b1c3493a34e5a4502a"
E5_EMBEDDING_DIM = 768
E5_MAX_LENGTH = 512
QUERY_PREFIX = "query: "
PASSAGE_PREFIX = "passage: "

DEFAULT_TOP_K = 20
DEFAULT_MAX_DEMOS = 5
DEFAULT_MAX_TOKENS = 2000
NORM_TOLERANCE = 1e-4

INDEX_EMBEDDINGS_FILENAME = "embeddings.npz"
INDEX_MANIFEST_FILENAME = "manifest.json"
INDEX_SCHEMA_VERSION = 1


class DenseRetrievalError(RuntimeError):
    """Raised when any frozen dense-retrieval contract check fails."""


@dataclass(frozen=True)
class Candidate:
    """Retrieval candidate carrying zero gold_output or audit metadata."""

    example_id: str
    query_text: str


@dataclass(frozen=True)
class RankedCandidate:
    """One ranked retrieval hit ordered by descending exact float32 score."""

    rank: int
    example_id: str
    score: float


@dataclass(frozen=True)
class PackedResult:
    """Result of packing complete demonstrations in frozen rank order."""

    demonstrations: list[dict[str, Any]]
    accepted_ids: list[str]
    skipped_ids: list[str]
    token_count: int
    concatenated_text: str


class DenseEncoderProtocol(Protocol):
    model_id: str
    revision: str
    max_length: int

    def encode_passages(self, texts: Sequence[str]) -> np.ndarray: ...

    def encode_queries(self, texts: Sequence[str]) -> np.ndarray: ...


class TokenCounter(Protocol):
    """Authoritative token counter for exact concatenated demo blocks."""

    def count_tokens(self, text: str) -> int: ...


class GoldStore:
    """Separate store for gold_output, consulted strictly after ranking."""

    def __init__(self, mapping: Mapping[str, dict[str, Any]]):
        self._mapping = dict(mapping)

    def get(self, example_id: str) -> dict[str, Any]:
        if example_id not in self._mapping:
            raise DenseRetrievalError(f"Unknown example_id in GoldStore: {example_id}")
        return self._mapping[example_id]

    def __len__(self) -> int:
        return len(self._mapping)

    def __contains__(self, example_id: object) -> bool:
        return example_id in self._mapping


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_verified_corpus_rows(
    corpus_path: Path | str = DEFAULT_CORPUS_PATH,
    *,
    allow_crlf_normalization: bool = False,
) -> list[dict[str, Any]]:
    path = Path(corpus_path)
    if not path.is_file():
        raise DenseRetrievalError(f"Frozen corpus file missing: {path}")
    raw = path.read_bytes()
    actual_hash = _sha256_bytes(raw)
    if actual_hash != EXPECTED_CORPUS_SHA256:
        normalized = raw.replace(b"\r\n", b"\n")
        if normalized != raw and _sha256_bytes(normalized) == EXPECTED_CORPUS_SHA256:
            if not allow_crlf_normalization:
                raise DenseRetrievalError(
                    "Frozen corpus SHA-256 mismatch due to CRLF line endings "
                    f"(got {len(raw)} bytes / {actual_hash}, expected LF "
                    f"{EXPECTED_CORPUS_BYTES} bytes / {EXPECTED_CORPUS_SHA256}). "
                    "Convert checkout to LF or pass allow_crlf_normalization=True."
                )
            raw = normalized
        else:
            raise DenseRetrievalError(
                f"Frozen corpus SHA-256 mismatch: expected {EXPECTED_CORPUS_SHA256}, "
                f"got {actual_hash}"
            )
    if len(raw) != EXPECTED_CORPUS_BYTES:
        raise DenseRetrievalError(
            f"Frozen corpus byte size mismatch: expected {EXPECTED_CORPUS_BYTES}, got {len(raw)}"
        )

    rows: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for line_no, line in enumerate(raw.splitlines(), start=1):
        try:
            row = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DenseRetrievalError(f"Malformed JSONL at line {line_no}: {exc}") from exc
        if not isinstance(row, dict):
            raise DenseRetrievalError(f"Non-object JSONL record at line {line_no}")
        if row.get("source_split") != "train":
            raise DenseRetrievalError(
                f"Line {line_no} ({row.get('example_id')}): refusing non-train record "
                f"{row.get('source_split')!r}"
            )
        example_id = row.get("example_id")
        query_text = row.get("query_text")
        if not isinstance(example_id, str) or not example_id:
            raise DenseRetrievalError(f"Line {line_no}: invalid example_id")
        if example_id in seen_ids:
            raise DenseRetrievalError(f"Duplicate example_id in corpus: {example_id}")
        if not isinstance(query_text, str) or not query_text.strip():
            raise DenseRetrievalError(f"Line {line_no} ({example_id}): blank query_text")
        seen_ids.add(example_id)
        rows.append(row)

    if len(rows) != EXPECTED_CORPUS_RECORDS:
        raise DenseRetrievalError(
            f"Expected {EXPECTED_CORPUS_RECORDS} corpus records, got {len(rows)}"
        )
    return rows


def load_candidates(
    corpus_path: Path | str = DEFAULT_CORPUS_PATH,
    *,
    allow_crlf_normalization: bool = False,
) -> list[Candidate]:
    """Load only (example_id, query_text) pairs from the frozen train corpus."""
    rows = _read_verified_corpus_rows(
        corpus_path, allow_crlf_normalization=allow_crlf_normalization
    )
    return [Candidate(example_id=row["example_id"], query_text=row["query_text"]) for row in rows]


def load_gold_store(
    corpus_path: Path | str = DEFAULT_CORPUS_PATH,
    *,
    allow_crlf_normalization: bool = False,
) -> GoldStore:
    """Load gold_output separately for post-ranking serialization and packing only."""
    rows = _read_verified_corpus_rows(
        corpus_path, allow_crlf_normalization=allow_crlf_normalization
    )
    mapping: dict[str, dict[str, Any]] = {}
    for row in rows:
        gold = row.get("gold_output")
        if not isinstance(gold, dict):
            raise DenseRetrievalError(f"{row['example_id']}: gold_output must be a JSON object")
        mapping[row["example_id"]] = gold
    return GoldStore(mapping)


def _linear_percentile(sorted_values: list[int], q: float) -> float:
    h = (len(sorted_values) - 1) * q
    lo = math.floor(h)
    hi = math.ceil(h)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (h - lo)


def load_e5_tokenizer(
    model_id: str = E5_MODEL_ID,
    revision: str = E5_REVISION,
    *,
    local_files_only: bool = False,
):
    from transformers import AutoTokenizer

    return AutoTokenizer.from_pretrained(
        model_id,
        revision=revision,
        use_fast=True,
        trust_remote_code=False,
        local_files_only=local_files_only,
    )


def audit_e5_lengths(
    candidates: Sequence[Candidate],
    tokenizer: Any,
    *,
    prefix: str = PASSAGE_PREFIX,
    max_length: int = E5_MAX_LENGTH,
    revision: str = E5_REVISION,
) -> dict[str, Any]:
    """Audit token lengths of prefixed candidate texts without truncation."""
    if not candidates:
        raise DenseRetrievalError("Cannot audit empty candidate list")
    pairs: list[tuple[str, int]] = []
    for candidate in candidates:
        encoded = tokenizer(
            prefix + candidate.query_text,
            add_special_tokens=True,
            truncation=False,
        )
        length = len(encoded["input_ids"])
        pairs.append((candidate.example_id, length))
    values = sorted(n for _, n in pairs)
    over = [(example_id, length) for example_id, length in pairs if length > max_length]
    return {
        "revision": revision,
        "prefix": prefix,
        "records": len(pairs),
        "tokenizer_class": type(tokenizer).__name__,
        "model_max_length": getattr(tokenizer, "model_max_length", None),
        "special_tokens_map": getattr(tokenizer, "special_tokens_map", None),
        "special_tokens_added_to_empty_input": (
            tokenizer.num_special_tokens_to_add(pair=False)
            if hasattr(tokenizer, "num_special_tokens_to_add")
            else None
        ),
        "over_512_count": len(over),
        "over_512_percent": 100.0 * len(over) / len(pairs),
        "min": min(values),
        "max": max(values),
        "p50": _linear_percentile(values, 0.50),
        "p95": _linear_percentile(values, 0.95),
        "p99": _linear_percentile(values, 0.99),
        "over_512_ids_and_lengths": over,
    }


def _configure_deterministic_cpu(torch_module: Any) -> None:
    torch_module.set_num_threads(1)
    try:
        torch_module.set_num_interop_threads(1)
    except RuntimeError:
        # PyTorch disallows changing inter-op threads once parallel work has started.
        pass
    torch_module.use_deterministic_algorithms(True)


def _check_and_normalize_embeddings(matrix: np.ndarray, *, label: str) -> np.ndarray:
    arr = np.asarray(matrix, dtype=np.float32)
    if arr.ndim != 2 or arr.shape[0] == 0 or arr.shape[1] == 0:
        raise DenseRetrievalError(f"{label}: expected non-empty 2D float32 array, got {arr.shape}")
    if not np.all(np.isfinite(arr)):
        raise DenseRetrievalError(f"{label}: embeddings contain NaN or Inf")
    norms = np.linalg.norm(arr, axis=1)
    if np.any(norms <= 0):
        raise DenseRetrievalError(f"{label}: encountered zero-norm embedding vector")
    if np.max(np.abs(norms - 1.0)) > NORM_TOLERANCE:
        raise DenseRetrievalError(
            f"{label}: embeddings are not L2-normalized (max |norm-1|="
            f"{float(np.max(np.abs(norms - 1.0))):.6e})"
        )
    return arr


class E5DenseEncoder:
    """Deterministic CPU/FP32 encoder for intfloat/multilingual-e5-base."""

    def __init__(
        self,
        *,
        model_id: str = E5_MODEL_ID,
        revision: str = E5_REVISION,
        max_length: int = E5_MAX_LENGTH,
        expected_dim: int | None = E5_EMBEDDING_DIM,
        batch_size: int = 32,
        local_files_only: bool = False,
        model: Any | None = None,
        tokenizer: Any | None = None,
    ):
        if model_id != E5_MODEL_ID or revision != E5_REVISION:
            raise DenseRetrievalError(
                f"Only pinned encoder {E5_MODEL_ID}@{E5_REVISION} is allowed; "
                f"got {model_id}@{revision}"
            )
        if batch_size < 1:
            raise DenseRetrievalError("batch_size must be >= 1")
        import torch

        self._torch = torch
        _configure_deterministic_cpu(torch)
        self.model_id = model_id
        self.revision = revision
        self.max_length = max_length
        self.expected_dim = expected_dim
        self.batch_size = batch_size
        self.device = torch.device("cpu")

        if tokenizer is None:
            tokenizer = load_e5_tokenizer(model_id, revision, local_files_only=local_files_only)
        self.tokenizer = tokenizer

        if model is None:
            from transformers import AutoModel

            model = AutoModel.from_pretrained(
                model_id,
                revision=revision,
                dtype=torch.float32,
                trust_remote_code=False,
                local_files_only=local_files_only,
            )
        self.model = model.to(device=self.device, dtype=torch.float32)
        self.model.eval()

    def _encode_prefixed(self, texts: Sequence[str], prefix: str) -> np.ndarray:
        if not texts:
            raise DenseRetrievalError("Cannot encode empty text sequence")
        torch = self._torch
        prefixed: list[str] = []
        for index, text in enumerate(texts):
            if not isinstance(text, str) or not text.strip():
                raise DenseRetrievalError(f"Input text at index {index} must be non-blank")
            full = prefix + text
            raw_ids = self.tokenizer(
                full,
                add_special_tokens=True,
                truncation=False,
            )["input_ids"]
            if len(raw_ids) > self.max_length:
                raise DenseRetrievalError(
                    f"Input at index {index} exceeds {self.max_length} tokens "
                    f"({len(raw_ids)} tokens); truncation is forbidden"
                )
            prefixed.append(full)

        chunks: list[np.ndarray] = []
        with torch.inference_mode():
            for start in range(0, len(prefixed), self.batch_size):
                batch_texts = prefixed[start : start + self.batch_size]
                encoded = self.tokenizer(
                    batch_texts,
                    padding=True,
                    truncation=False,
                    return_tensors="pt",
                )
                input_ids = encoded["input_ids"].to(self.device)
                attention_mask = encoded["attention_mask"].to(self.device)
                if input_ids.shape[1] > self.max_length:
                    raise DenseRetrievalError(
                        f"Padded batch length {input_ids.shape[1]} exceeds {self.max_length}"
                    )
                outputs = self.model(input_ids=input_ids, attention_mask=attention_mask)
                hidden = outputs.last_hidden_state.to(dtype=torch.float32)
                mask_expanded = attention_mask.unsqueeze(-1).to(dtype=torch.float32)
                token_sums = (hidden * mask_expanded).sum(dim=1)
                mask_sums = mask_expanded.sum(dim=1)
                if torch.any(mask_sums <= 0):
                    raise DenseRetrievalError("Encountered empty attention mask during pooling")
                pooled = token_sums / mask_sums
                norms = torch.linalg.vector_norm(pooled, ord=2, dim=1, keepdim=True)
                if torch.any(norms <= 0):
                    raise DenseRetrievalError("Encountered zero-norm vector during L2 normalization")
                normalized = pooled / norms
                chunks.append(normalized.cpu().numpy().astype(np.float32, copy=False))
        stacked = _check_and_normalize_embeddings(
            np.vstack(chunks), label=f"{prefix.strip()} embeddings"
        )
        if self.expected_dim is not None and stacked.shape[1] != self.expected_dim:
            raise DenseRetrievalError(
                f"Embedding dimension mismatch: expected {self.expected_dim}, "
                f"got {stacked.shape[1]}"
            )
        return stacked

    def encode_passages(self, texts: Sequence[str]) -> np.ndarray:
        return self._encode_prefixed(texts, PASSAGE_PREFIX)

    def encode_queries(self, texts: Sequence[str]) -> np.ndarray:
        return self._encode_prefixed(texts, QUERY_PREFIX)

    def runtime_versions(self) -> dict[str, str]:
        import transformers

        return {
            "python": sys.version.split()[0],
            "torch": str(self._torch.__version__),
            "transformers": str(transformers.__version__),
            "numpy": str(np.__version__),
        }


def rank_cosine(
    example_ids: Sequence[str],
    embeddings: np.ndarray,
    query_vector: np.ndarray,
    *,
    top_k: int = DEFAULT_TOP_K,
) -> list[RankedCandidate]:
    """Compute exact float32 cosine scores and sort by (-score, example_id)."""
    if top_k < 1:
        raise DenseRetrievalError("top_k must be >= 1")
    matrix = _check_and_normalize_embeddings(embeddings, label="index embeddings")
    if len(example_ids) != matrix.shape[0]:
        raise DenseRetrievalError(
            f"example_ids length ({len(example_ids)}) != embeddings rows ({matrix.shape[0]})"
        )
    if len(set(example_ids)) != len(example_ids):
        raise DenseRetrievalError("Duplicate example_ids in index")

    query = np.asarray(query_vector, dtype=np.float32)
    if query.ndim == 2 and query.shape[0] == 1:
        query = query[0]
    if query.ndim != 1 or query.shape[0] != matrix.shape[1]:
        raise DenseRetrievalError(
            f"query_vector shape {query.shape} does not match index dim {matrix.shape[1]}"
        )
    _check_and_normalize_embeddings(query.reshape(1, -1), label="query embedding")

    scores = np.asarray(matrix @ query, dtype=np.float32)
    if not np.all(np.isfinite(scores)):
        raise DenseRetrievalError("Cosine similarity produced non-finite values")

    # Exact float32 descending score; ties broken strictly by ascending Unicode example_id.
    ordered = sorted(
        zip(example_ids, (float(s) for s in scores)),
        key=lambda item: (-item[1], item[0]),
    )
    return [
        RankedCandidate(rank=rank, example_id=example_id, score=score)
        for rank, (example_id, score) in enumerate(ordered[:top_k], start=1)
    ]


class DenseIndex:
    """Persisted FP32 dense index shared by conditions B and C."""

    def __init__(
        self,
        example_ids: Sequence[str],
        embeddings: np.ndarray,
        metadata: Mapping[str, Any],
    ):
        ids = tuple(example_ids)
        matrix = _check_and_normalize_embeddings(embeddings, label="DenseIndex embeddings")
        if len(ids) != matrix.shape[0]:
            raise DenseRetrievalError("example_ids length does not match embeddings rows")
        if len(set(ids)) != len(ids):
            raise DenseRetrievalError("DenseIndex contains duplicate example_ids")
        self.example_ids = ids
        self.embeddings = np.ascontiguousarray(matrix, dtype=np.float32)
        self.metadata = dict(metadata)

    @classmethod
    def build(
        cls,
        candidates: Sequence[Candidate],
        encoder: DenseEncoderProtocol,
        *,
        corpus_sha256: str = EXPECTED_CORPUS_SHA256,
    ) -> "DenseIndex":
        if not candidates:
            raise DenseRetrievalError("Cannot build DenseIndex from empty candidates")
        ids = [candidate.example_id for candidate in candidates]
        if len(set(ids)) != len(ids):
            raise DenseRetrievalError("Duplicate example_id in candidates")
        # Only query_text is passed to the encoder; gold_output never enters here.
        texts = [candidate.query_text for candidate in candidates]
        vectors = encoder.encode_passages(texts)
        versions = encoder.runtime_versions() if hasattr(encoder, "runtime_versions") else {}
        metadata = {
            "schema_version": INDEX_SCHEMA_VERSION,
            "corpus_sha256": corpus_sha256,
            "record_count": len(ids),
            "embedding_dim": int(vectors.shape[1]),
            "dtype": "float32",
            "device": "cpu",
            "model_id": encoder.model_id,
            "revision": encoder.revision,
            "max_length": encoder.max_length,
            "query_prefix": QUERY_PREFIX,
            "passage_prefix": PASSAGE_PREFIX,
            "pooling": "masked_mean",
            "normalization": "l2",
            "tie_break": "example_id_asc_unicode",
            "runtime_versions": versions,
        }
        return cls(ids, vectors, metadata)

    def search(self, query_vector: np.ndarray, *, top_k: int = DEFAULT_TOP_K) -> list[RankedCandidate]:
        return rank_cosine(self.example_ids, self.embeddings, query_vector, top_k=top_k)

    def save(self, index_dir: Path | str = DEFAULT_INDEX_DIR) -> Path:
        directory = Path(index_dir)
        directory.mkdir(parents=True, exist_ok=True)
        npz_path = directory / INDEX_EMBEDDINGS_FILENAME
        manifest_path = directory / INDEX_MANIFEST_FILENAME
        np.savez(
            npz_path,
            example_ids=np.array(self.example_ids, dtype=str),
            embeddings=self.embeddings,
        )
        manifest = dict(self.metadata)
        manifest["embeddings_file"] = INDEX_EMBEDDINGS_FILENAME
        manifest["embeddings_sha256"] = _sha256_file(npz_path)
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        return directory

    @classmethod
    def load(
        cls,
        index_dir: Path | str = DEFAULT_INDEX_DIR,
        *,
        expected_dim: int | None = E5_EMBEDDING_DIM,
    ) -> "DenseIndex":
        directory = Path(index_dir)
        npz_path = directory / INDEX_EMBEDDINGS_FILENAME
        manifest_path = directory / INDEX_MANIFEST_FILENAME
        if not npz_path.is_file() or not manifest_path.is_file():
            raise DenseRetrievalError(f"DenseIndex incomplete or missing in {directory}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("model_id") != E5_MODEL_ID or manifest.get("revision") != E5_REVISION:
            raise DenseRetrievalError(
                f"Index model/revision mismatch: {manifest.get('model_id')}@{manifest.get('revision')}"
            )
        if manifest.get("corpus_sha256") != EXPECTED_CORPUS_SHA256:
            raise DenseRetrievalError(
                f"Index corpus_sha256 mismatch: {manifest.get('corpus_sha256')}"
            )
        if manifest.get("dtype") != "float32":
            raise DenseRetrievalError(f"Index dtype must be float32, got {manifest.get('dtype')!r}")
        expected_hash = manifest.get("embeddings_sha256")
        actual_hash = _sha256_file(npz_path)
        if actual_hash != expected_hash:
            raise DenseRetrievalError(
                f"Index embeddings SHA-256 mismatch: expected {expected_hash}, got {actual_hash}"
            )
        with np.load(npz_path, allow_pickle=False) as payload:
            example_ids = [str(item) for item in payload["example_ids"].tolist()]
            embeddings = payload["embeddings"]
        if len(example_ids) != manifest.get("record_count"):
            raise DenseRetrievalError(
                f"Index record count mismatch: manifest={manifest.get('record_count')}, "
                f"array={len(example_ids)}"
            )
        if expected_dim is not None and embeddings.shape[1] != expected_dim:
            raise DenseRetrievalError(
                f"Index embedding dimension mismatch: expected {expected_dim}, "
                f"got {embeddings.shape[1]}"
            )
        return cls(example_ids, embeddings, manifest)


def serialize_demo(example_id: str, query_text: str, gold_output: Mapping[str, Any]) -> str:
    """Serialize one demonstration identically to scripts/experiment_adapter.py."""
    encoded = (
        json.dumps(
            {
                "example_id": example_id,
                "query_text": _neutralise_delimiters(query_text),
                "gold_output": gold_output,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )
    return encoded + "\n"


def pack_demonstrations(
    ranked: Sequence[RankedCandidate],
    *,
    candidate_texts: Mapping[str, str],
    gold_store: GoldStore,
    token_counter: TokenCounter,
    max_demos: int = DEFAULT_MAX_DEMOS,
    max_tokens: int = DEFAULT_MAX_TOKENS,
) -> PackedResult:
    """Pack up to max_demos complete demonstrations in frozen order within max_tokens.

    Gold outputs are resolved strictly here (after ranking is frozen). Token count is
    evaluated on the exact concatenated block string so token boundaries are preserved.
    Overlong blocks are skipped without truncation; later candidates are still tried.
    """
    if max_demos < 0:
        raise DenseRetrievalError("max_demos must be >= 0")
    if max_tokens < 0:
        raise DenseRetrievalError("max_tokens must be >= 0")

    accepted_demos: list[dict[str, Any]] = []
    accepted_ids: list[str] = []
    skipped_ids: list[str] = []
    accepted_blocks: list[str] = []
    current_concat = ""
    current_tokens = 0

    for hit in ranked:
        if len(accepted_demos) >= max_demos:
            break
        example_id = hit.example_id
        if example_id not in candidate_texts:
            raise DenseRetrievalError(f"Missing query_text for ranked candidate {example_id}")
        query_text = candidate_texts[example_id]
        gold_output = gold_store.get(example_id)
        block = serialize_demo(example_id, query_text, gold_output)
        trial_concat = current_concat + block
        trial_tokens = token_counter.count_tokens(trial_concat)
        if not isinstance(trial_tokens, int) or isinstance(trial_tokens, bool) or trial_tokens < 0:
            raise DenseRetrievalError(f"TokenCounter returned invalid count: {trial_tokens!r}")
        if trial_tokens <= max_tokens:
            accepted_demos.append(
                {
                    "example_id": example_id,
                    "query_text": query_text,
                    "gold_output": gold_output,
                }
            )
            accepted_ids.append(example_id)
            accepted_blocks.append(block)
            current_concat = trial_concat
            current_tokens = trial_tokens
        else:
            skipped_ids.append(example_id)

    return PackedResult(
        demonstrations=accepted_demos,
        accepted_ids=accepted_ids,
        skipped_ids=skipped_ids,
        token_count=current_tokens,
        concatenated_text=current_concat,
    )


def run_condition_b(
    query_text: str,
    *,
    experiment_id: str,
    query_id: str,
    reference_date: date | str,
    encoder: DenseEncoderProtocol,
    index: DenseIndex,
    candidate_texts: Mapping[str, str],
    gold_store: GoldStore,
    token_counter: TokenCounter,
    adapter: ExperimentAdapter | None = None,
    top_k: int = DEFAULT_TOP_K,
    max_demos: int = DEFAULT_MAX_DEMOS,
    max_tokens: int = DEFAULT_MAX_TOKENS,
):
    """Run condition B end-to-end: Dense Top-K -> frozen order -> gold packing -> LLM."""
    query_vec = encoder.encode_queries([query_text])
    ranked = index.search(query_vec, top_k=top_k)
    packed = pack_demonstrations(
        ranked,
        candidate_texts=candidate_texts,
        gold_store=gold_store,
        token_counter=token_counter,
        max_demos=max_demos,
        max_tokens=max_tokens,
    )
    runner = adapter if adapter is not None else ExperimentAdapter()
    trace = runner.run(
        query_text,
        experiment_id=experiment_id,
        condition="B",
        query_id=query_id,
        reference_date=reference_date,
        demonstrations=packed.demonstrations,
    )
    return trace, ranked, packed


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="RIFT shared Dense Retrieval (condition B).")
    parser.add_argument(
        "--corpus",
        type=Path,
        default=DEFAULT_CORPUS_PATH,
        help="Path to frozen corpus JSONL",
    )
    parser.add_argument(
        "--allow-crlf",
        action="store_true",
        help="Normalize CRLF to LF before checking the frozen corpus SHA-256 (Windows git checkout)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    audit_cmd = sub.add_parser("audit", help="Run E5 tokenizer length audit on the frozen corpus")
    audit_cmd.add_argument("--local-files-only", action="store_true")
    audit_cmd.add_argument("--output", type=Path, default=None, help="Optional JSON report path")

    build_cmd = sub.add_parser("build-index", help="Build and persist the frozen E5 FP32 index")
    build_cmd.add_argument("--index-dir", type=Path, default=DEFAULT_INDEX_DIR)
    build_cmd.add_argument("--batch-size", type=int, default=32)
    build_cmd.add_argument("--local-files-only", action="store_true")

    search_cmd = sub.add_parser("search", help="Retrieve Top-K similar train candidates for a query")
    search_cmd.add_argument("query", type=str)
    search_cmd.add_argument("--index-dir", type=Path, default=DEFAULT_INDEX_DIR)
    search_cmd.add_argument("--top-k", type=int, default=DEFAULT_TOP_K)
    search_cmd.add_argument("--local-files-only", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "audit":
            candidates = load_candidates(
                args.corpus, allow_crlf_normalization=args.allow_crlf
            )
            tokenizer = load_e5_tokenizer(local_files_only=args.local_files_only)
            report = audit_e5_lengths(candidates, tokenizer)
            text = json.dumps(report, ensure_ascii=False, indent=2)
            if args.output is not None:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(text + "\n", encoding="utf-8")
            print(text)
            return 0

        if args.command == "build-index":
            candidates = load_candidates(
                args.corpus, allow_crlf_normalization=args.allow_crlf
            )
            encoder = E5DenseEncoder(
                batch_size=args.batch_size, local_files_only=args.local_files_only
            )
            index = DenseIndex.build(candidates, encoder)
            saved = index.save(args.index_dir)
            print(
                json.dumps(
                    {
                        "index_dir": str(saved.resolve()),
                        "records": len(index.example_ids),
                        "embedding_dim": int(index.embeddings.shape[1]),
                        "model_id": encoder.model_id,
                        "revision": encoder.revision,
                    },
                    indent=2,
                )
            )
            return 0

        if args.command == "search":
            candidates = load_candidates(
                args.corpus, allow_crlf_normalization=args.allow_crlf
            )
            by_id = {c.example_id: c.query_text for c in candidates}
            index = DenseIndex.load(args.index_dir)
            encoder = E5DenseEncoder(local_files_only=args.local_files_only)
            query_vec = encoder.encode_queries([args.query])
            hits = index.search(query_vec, top_k=args.top_k)
            output = [
                {
                    "rank": hit.rank,
                    "example_id": hit.example_id,
                    "score": hit.score,
                    "query_text": by_id.get(hit.example_id),
                }
                for hit in hits
            ]
            print(json.dumps(output, ensure_ascii=False, indent=2))
            return 0
    except DenseRetrievalError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    raise SystemExit(main())
