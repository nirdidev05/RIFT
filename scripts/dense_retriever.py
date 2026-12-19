"""Shared, exact Dense retriever for RIFT conditions B and C.

This module intentionally has no condition-specific behavior. It reads only the
frozen corpus IDs and query text; gold outputs remain outside this component.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CORPUS_PATH = ROOT / "corpus" / "data" / "annotated_examples_v0.2.1.jsonl"
FROZEN_CORPUS_SHA256 = "a12829c7a2edadc19730e8f0b71c9503c133f6c561b38bed77a9a7603c3ec42b"
FROZEN_CORPUS_RECORDS = 1250
E5_MODEL_ID = "intfloat/multilingual-e5-base"
E5_REVISION = "d128750597153bb5987e10b1c3493a34e5a4502a"
EMBEDDING_DIMENSION = 768
MAX_INPUT_TOKENS = 512
DEFAULT_BATCH_SIZE = 32
_RECORD_FIELDS = (
    "example_id",
    "query_text",
    "gold_output",
    "source_split",
    "source_dataset_version",
    "source_record_hash",
)


class DenseRetrievalError(RuntimeError):
    """Base class for explicit Dense setup and retrieval failures."""


class CorpusIntegrityError(DenseRetrievalError):
    """The frozen corpus is absent, malformed, or differs from its freeze."""


class InputTooLongError(DenseRetrievalError):
    """An E5 input exceeds the frozen 512-token limit and was not truncated."""


class InvalidEmbeddingError(DenseRetrievalError):
    """An embedding is malformed or cannot safely participate in ranking."""


@dataclass(frozen=True)
class CorpusExample:
    """The only corpus fields exposed to retrieval code."""

    example_id: str
    query_text: str


@dataclass(frozen=True)
class DenseResult:
    """One selected training query; gold output is deliberately absent."""

    example_id: str
    query_text: str
    score: float
    rank: int


def _skip_json_value(source: str, position: int) -> int:
    """Return the end of one JSON value without decoding/materializing it."""
    length = len(source)
    while position < length and source[position].isspace():
        position += 1
    if position >= length:
        raise ValueError("missing JSON value")

    first = source[position]
    if first == '"':
        position += 1
        while position < length:
            if source[position] == "\\":
                position += 2
            elif source[position] == '"':
                return position + 1
            else:
                position += 1
        raise ValueError("unterminated JSON string")

    if first in "[{":
        stack = ["}" if first == "{" else "]"]
        position += 1
        in_string = False
        while position < length:
            char = source[position]
            if in_string:
                if char == "\\":
                    position += 2
                    continue
                if char == '"':
                    in_string = False
            elif char == '"':
                in_string = True
            elif char == "{":
                stack.append("}")
            elif char == "[":
                stack.append("]")
            elif char in "}]":
                if not stack or char != stack.pop():
                    raise ValueError("mismatched JSON container")
                if not stack:
                    return position + 1
            position += 1
        raise ValueError("unterminated JSON container")

    while position < length and source[position] not in ",}] \t\r\n":
        position += 1
    if position == length and first not in "0123456789-tfn":
        raise ValueError("invalid JSON primitive")
    return position


def _load_retrieval_fields(line: str, line_number: int) -> CorpusExample:
    """Decode only `example_id` and `query_text`; skip all other JSON values."""
    decoder = json.JSONDecoder()
    position = 0
    while position < len(line) and line[position].isspace():
        position += 1
    if position >= len(line) or line[position] != "{":
        raise CorpusIntegrityError(f"line {line_number}: expected a JSON object")
    position += 1
    found: dict[str, Any] = {}
    keys: list[str] = []
    try:
        while True:
            while position < len(line) and line[position].isspace():
                position += 1
            if position < len(line) and line[position] == "}":
                position += 1
                break
            key, position = decoder.raw_decode(line, position)
            if not isinstance(key, str):
                raise ValueError("object key is not a string")
            if key in keys:
                raise ValueError(f"duplicate object key {key!r}")
            keys.append(key)
            while position < len(line) and line[position].isspace():
                position += 1
            if position >= len(line) or line[position] != ":":
                raise ValueError("expected colon after object key")
            position += 1
            value_start = position
            value_end = _skip_json_value(line, value_start)
            if key in {"example_id", "query_text"}:
                value, decoded_end = decoder.raw_decode(line, value_start)
                if decoded_end != value_end:
                    raise ValueError(f"could not parse {key!r} cleanly")
                found[key] = value
            position = value_end
            while position < len(line) and line[position].isspace():
                position += 1
            if position < len(line) and line[position] == ",":
                position += 1
                continue
            if position < len(line) and line[position] == "}":
                position += 1
                break
            raise ValueError("expected comma or object end")
        if line[position:].strip():
            raise ValueError("trailing content after JSON object")
        if tuple(keys) != _RECORD_FIELDS:
            raise ValueError("record keys/order differ from the frozen canonical record")
    except (ValueError, json.JSONDecodeError) as exc:
        raise CorpusIntegrityError(f"line {line_number}: malformed canonical record: {exc}") from exc

    example_id = found.get("example_id")
    query_text = found.get("query_text")
    if not isinstance(example_id, str) or not example_id.startswith("train-"):
        raise CorpusIntegrityError(f"line {line_number}: expected a train-* example_id")
    if not isinstance(query_text, str) or not query_text.strip():
        raise CorpusIntegrityError(f"line {line_number}: query_text must be a non-empty string")
    return CorpusExample(example_id=example_id, query_text=query_text)


def load_frozen_corpus(
    path: Path | str = DEFAULT_CORPUS_PATH,
) -> tuple[CorpusExample, ...]:
    """Verify and load the frozen train corpus without decoding gold values."""
    source = Path(path)
    if not source.is_file():
        raise CorpusIntegrityError(f"frozen corpus does not exist: {source}")
    digest = hashlib.sha256()
    raw_records: list[bytes] = []
    try:
        with source.open("rb") as stream:
            for raw_line in stream:
                digest.update(raw_line)
                if raw_line.strip():
                    raw_records.append(raw_line)
    except OSError as exc:
        raise CorpusIntegrityError(f"cannot read frozen corpus {source}: {exc}") from exc
    actual_hash = digest.hexdigest()
    if actual_hash != FROZEN_CORPUS_SHA256:
        raise CorpusIntegrityError(
            f"frozen corpus SHA-256 mismatch: expected {FROZEN_CORPUS_SHA256}, got {actual_hash}"
        )
    if len(raw_records) != FROZEN_CORPUS_RECORDS:
        raise CorpusIntegrityError(
            f"frozen corpus record count mismatch: expected {FROZEN_CORPUS_RECORDS}, got {len(raw_records)}"
        )

    records: list[CorpusExample] = []
    seen_ids: set[str] = set()
    for line_number, raw in enumerate(raw_records, start=1):
        try:
            line = raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise CorpusIntegrityError(f"line {line_number}: invalid UTF-8") from exc
        record = _load_retrieval_fields(line, line_number)
        if record.example_id in seen_ids:
            raise CorpusIntegrityError(f"duplicate example_id: {record.example_id}")
        seen_ids.add(record.example_id)
        records.append(record)
    return tuple(records)


def _configure_torch_runtime(torch_module: Any) -> None:
    """Apply the approved deterministic single-thread CPU/FP32 policy."""
    try:
        torch_module.set_num_threads(1)
        torch_module.set_num_interop_threads(1)
        torch_module.manual_seed(0)
        torch_module.use_deterministic_algorithms(True)
    except RuntimeError as exc:
        raise DenseRetrievalError(
            "could not establish the frozen CPU deterministic PyTorch runtime; "
            "initialize the Dense embedder before other PyTorch work"
        ) from exc


class E5Embedder:
    """Pinned E5 CPU/FP32 encoder with masked mean pooling and L2 normalization."""

    def __init__(self, tokenizer: Any, model: Any, *, batch_size: int = DEFAULT_BATCH_SIZE):
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        self.tokenizer = tokenizer
        self.model = model
        self.batch_size = batch_size

    @classmethod
    def from_pretrained(
        cls,
        *,
        batch_size: int = DEFAULT_BATCH_SIZE,
        local_files_only: bool = False,
    ) -> "E5Embedder":
        try:
            import torch
            from transformers import AutoModel, AutoTokenizer
        except ImportError as exc:
            raise DenseRetrievalError(
                "E5 runtime dependencies are unavailable; use the pinned E5 runtime lock"
            ) from exc

        _configure_torch_runtime(torch)
        try:
            tokenizer = AutoTokenizer.from_pretrained(
                E5_MODEL_ID,
                revision=E5_REVISION,
                use_fast=True,
                trust_remote_code=False,
                local_files_only=local_files_only,
            )
            if not getattr(tokenizer, "is_fast", False):
                raise DenseRetrievalError("the pinned E5 tokenizer did not load as a fast tokenizer")
            model = AutoModel.from_pretrained(
                E5_MODEL_ID,
                revision=E5_REVISION,
                trust_remote_code=False,
                use_safetensors=True,
                dtype=torch.float32,
                local_files_only=local_files_only,
            )
        except DenseRetrievalError:
            raise
        except Exception as exc:
            raise DenseRetrievalError(
                f"could not load {E5_MODEL_ID} at pinned revision {E5_REVISION}: {exc}"
            ) from exc

        model.to("cpu")
        model.eval()
        if getattr(model.config, "hidden_size", None) != EMBEDDING_DIMENSION:
            raise DenseRetrievalError("pinned E5 model hidden size is not 768")
        if any(parameter.device.type != "cpu" for parameter in model.parameters()):
            raise DenseRetrievalError("E5 model contains parameters outside the CPU")
        if any(parameter.dtype != torch.float32 for parameter in model.parameters()):
            raise DenseRetrievalError("E5 model parameters are not FP32")
        if getattr(tokenizer, "model_max_length", None) != MAX_INPUT_TOKENS:
            raise DenseRetrievalError(
                f"pinned tokenizer max length changed: {tokenizer.model_max_length!r}"
            )
        return cls(tokenizer, model, batch_size=batch_size)

    @staticmethod
    def _masked_mean_l2(hidden_states: Any, attention_mask: Any) -> Any:
        import torch.nn.functional as functional

        mask = attention_mask.unsqueeze(-1).to(dtype=hidden_states.dtype)
        denominator = mask.sum(dim=1)
        if bool((denominator <= 0).any()):
            raise InvalidEmbeddingError("tokenizer produced an empty attention mask")
        pooled = (hidden_states * mask).sum(dim=1) / denominator
        vectors = functional.normalize(pooled, p=2, dim=1)
        if not bool(torch_all_finite(vectors)):
            raise InvalidEmbeddingError("embedding output contains non-finite values")
        return vectors

    def _encode(self, texts: Sequence[str], *, prefix: str) -> np.ndarray:
        if not texts:
            return np.empty((0, EMBEDDING_DIMENSION), dtype=np.float32)
        for index, text in enumerate(texts):
            if not isinstance(text, str) or not text.strip():
                raise ValueError(f"input {index} must be a non-empty string")
        prefixed = [prefix + text for text in texts]
        outputs: list[np.ndarray] = []
        for start in range(0, len(prefixed), self.batch_size):
            batch_texts = prefixed[start : start + self.batch_size]
            tokenized = self.tokenizer(
                batch_texts,
                add_special_tokens=True,
                truncation=False,
                padding=False,
                return_attention_mask=True,
                return_token_type_ids=False,
            )
            input_ids = tokenized["input_ids"]
            lengths = [len(ids) for ids in input_ids]
            for offset, length in enumerate(lengths):
                if length > MAX_INPUT_TOKENS:
                    original_index = start + offset
                    raise InputTooLongError(
                        f"input {original_index} with prefix {prefix!r} has {length} tokens; "
                        f"maximum is {MAX_INPUT_TOKENS}; truncation is disabled"
                    )
                if length == 0:
                    raise InvalidEmbeddingError("tokenizer produced an empty token sequence")
            padded = self.tokenizer.pad(
                tokenized,
                padding=True,
                return_attention_mask=True,
                return_tensors="pt",
            )
            input_ids_tensor = padded["input_ids"].to("cpu")
            attention_mask = padded["attention_mask"].to("cpu")
            with torch_inference_mode():
                hidden_states = self.model(
                    input_ids=input_ids_tensor,
                    attention_mask=attention_mask,
                ).last_hidden_state
                vectors = self._masked_mean_l2(hidden_states, attention_mask)
            batch_vectors = vectors.detach().to("cpu").numpy().astype(np.float32, copy=False)
            outputs.append(batch_vectors)
        result = np.concatenate(outputs, axis=0).astype(np.float32, copy=False)
        _validate_embedding_matrix(result, expected_rows=len(texts))
        return result

    def encode_queries(self, texts: Sequence[str]) -> np.ndarray:
        """Encode incoming requests with the exact E5 `query: ` prefix."""
        return self._encode(texts, prefix="query: ")

    def encode_passages(self, texts: Sequence[str]) -> np.ndarray:
        """Encode training examples with the exact E5 `passage: ` prefix."""
        return self._encode(texts, prefix="passage: ")


def torch_all_finite(tensor: Any) -> Any:
    """Lazy torch helper keeps package imports straightforward for corpus tooling."""
    import torch

    return torch.isfinite(tensor).all()


def torch_inference_mode():
    """Use inference mode without making torch a module-import side effect."""
    import torch

    return torch.inference_mode()


def _validate_embedding_matrix(matrix: np.ndarray, *, expected_rows: int) -> None:
    if not isinstance(matrix, np.ndarray) or matrix.dtype != np.float32:
        raise InvalidEmbeddingError("embeddings must be a NumPy float32 array")
    if matrix.shape != (expected_rows, EMBEDDING_DIMENSION):
        raise InvalidEmbeddingError(
            f"expected embedding shape ({expected_rows}, {EMBEDDING_DIMENSION}), got {matrix.shape}"
        )
    if not np.isfinite(matrix).all():
        raise InvalidEmbeddingError("embeddings contain non-finite values")
    norms = np.linalg.norm(matrix, axis=1)
    if np.any(norms == 0) or not np.all(np.abs(norms - 1.0) <= 1e-6):
        raise InvalidEmbeddingError("embeddings must be non-zero and L2-normalized")


class DenseRetriever:
    """Reusable exact Top-20 Dense search shared without B/C branches."""

    def __init__(self, corpus: Sequence[CorpusExample], embedder: E5Embedder):
        self.corpus = tuple(corpus)
        if not self.corpus:
            raise CorpusIntegrityError("retrieval corpus must not be empty")
        if any(not isinstance(record, CorpusExample) for record in self.corpus):
            raise TypeError("corpus items must be CorpusExample instances")
        for record in self.corpus:
            if not isinstance(record.example_id, str) or not record.example_id:
                raise CorpusIntegrityError("candidate example_id must be a non-empty string")
            if not isinstance(record.query_text, str) or not record.query_text.strip():
                raise CorpusIntegrityError(f"{record.example_id}: query_text must be non-empty")
        ids = [record.example_id for record in self.corpus]
        if len(set(ids)) != len(ids):
            raise CorpusIntegrityError("retrieval corpus contains duplicate example_id values")
        if any(not record.example_id.startswith("train-") for record in self.corpus):
            raise CorpusIntegrityError("only train-* examples may be Dense candidates")
        self.embedder = embedder
        matrix = embedder.encode_passages([record.query_text for record in self.corpus])
        _validate_embedding_matrix(matrix, expected_rows=len(self.corpus))
        self._corpus_embeddings = matrix.copy()

    @classmethod
    def from_pretrained(
        cls,
        corpus_path: Path | str = DEFAULT_CORPUS_PATH,
        *,
        batch_size: int = DEFAULT_BATCH_SIZE,
        local_files_only: bool = False,
    ) -> "DenseRetriever":
        corpus = load_frozen_corpus(corpus_path)
        embedder = E5Embedder.from_pretrained(
            batch_size=batch_size,
            local_files_only=local_files_only,
        )
        return cls(corpus, embedder)

    def retrieve(self, query_text: str) -> list[DenseResult]:
        """Return exact Dense Top 20, score-descending and ID-ascending on ties."""
        if not isinstance(query_text, str) or not query_text.strip():
            raise ValueError("query_text must be a non-empty string")
        query_vector = self.embedder.encode_queries([query_text])
        _validate_embedding_matrix(query_vector, expected_rows=1)
        scores = np.matmul(self._corpus_embeddings, query_vector[0]).astype(np.float32, copy=False)
        if not np.isfinite(scores).all():
            raise InvalidEmbeddingError("cosine scores contain non-finite values")
        order = sorted(
            range(len(self.corpus)),
            key=lambda index: (-float(scores[index]), self.corpus[index].example_id),
        )[:20]
        return [
            DenseResult(
                example_id=self.corpus[index].example_id,
                query_text=self.corpus[index].query_text,
                score=float(scores[index]),
                rank=rank,
            )
            for rank, index in enumerate(order, start=1)
        ]


def load_shared_dense_retriever(
    corpus_path: Path | str = DEFAULT_CORPUS_PATH,
    *,
    batch_size: int = DEFAULT_BATCH_SIZE,
    local_files_only: bool = False,
) -> DenseRetriever:
    """Canonical factory for both B and C; no condition-specific settings."""
    return DenseRetriever.from_pretrained(
        corpus_path,
        batch_size=batch_size,
        local_files_only=local_files_only,
    )
