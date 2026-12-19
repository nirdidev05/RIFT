"""Lexical branch of RIFT condition C: ``rank_bm25.BM25Okapi`` over the frozen train corpus.

Reconstructed implementation of the contract frozen in ``C_PREPARATION.md``:

* one normative tokenizer, :func:`tokenize_bm25`, applied unchanged to every document and to
  every incoming request (``rank_bm25`` performs no preprocessing of its own);
* ``BM25Okapi`` with ``k1=1.5`` and ``b=0.75``; ``epsilon=0.25`` is the default of the pinned
  ``rank-bm25==0.2.2`` and is made explicit, it is not a tuned parameter;
* only strictly positive finite scores are returned, at most 20, ordered by descending score
  then ascending ``example_id``; no positive score gives an empty list and nothing is padded.

The retriever only ever sees ``example_id`` and ``query_text`` (``CorpusExample``). ``gold_output``
is never loaded here.

Note on ``epsilon``: ``rank_bm25`` replaces a negative IDF (a token present in more than half of
the documents) by ``epsilon * average_idf``. Such very frequent tokens therefore keep a small
positive weight instead of being ignored, so a request made only of frequent tokens can still
obtain strictly positive scores. This follows from the pinned library and is intentionally left
untouched (no stop-word list, per the frozen specification).
"""

from __future__ import annotations

import importlib.metadata
import math
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

from scripts.dense_retriever import (
    DEFAULT_CORPUS_PATH,
    FROZEN_CORPUS_SHA256,
    CorpusExample,
    load_frozen_corpus,
)

RANK_BM25_DISTRIBUTION = "rank-bm25"
RANK_BM25_VERSION = "0.2.2"
BM25_K1 = 1.5
BM25_B = 0.75
BM25_EPSILON = 0.25  # default of rank-bm25 0.2.2, recorded for traceability, not optimized
BM25_TOP_K = 20
TOKENIZER_SPEC_VERSION = "rift-bm25-tokenizer-v1"

# Three-component numeric date, lexical only: no calendar validation, no interpretation.
_NUMERIC_DATE = re.compile(r"(?<!\d)\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}(?!\d)")


class BM25RetrievalError(RuntimeError):
    """Explicit BM25 configuration or retrieval failure; there is no silent fallback."""


@dataclass(frozen=True)
class BM25Result:
    """One strictly positive BM25 hit. ``rank`` starts at 1."""

    example_id: str
    score: float
    rank: int


def _normalise(text: str) -> str:
    """NFKD, then ``casefold()``, then drop every character of Unicode category ``Mn``."""
    decomposed = unicodedata.normalize("NFKD", text)
    folded = decomposed.casefold()
    return "".join(char for char in folded if unicodedata.category(char) != "Mn")


def _letter_number_runs(segment: str) -> list[str]:
    """Maximal contiguous runs of characters whose category starts with ``L`` or ``N``."""
    runs: list[str] = []
    current: list[str] = []
    for char in segment:
        if unicodedata.category(char)[0] in ("L", "N"):
            current.append(char)
        elif current:
            runs.append("".join(current))
            current = []
    if current:
        runs.append("".join(current))
    return runs


def tokenize_bm25(text: str) -> list[str]:
    """Normative BM25 tokenizer for documents and queries (specification ``C_PREPARATION.md``).

    1. NFKD, 2. ``casefold()``, 3. remove ``Mn`` characters, 4. emit each numeric date
    (``\\d{1,4}[-/.]\\d{1,2}[-/.]\\d{1,4}``, bounded by non-digits) as ONE token with its
    separators, 5. in the remaining intervals emit maximal ``L``/``N`` runs, 6. keep order.
    No stop-word removal, no lemmatization, no stemming, no number removal, no date rewriting.
    """
    if not isinstance(text, str):
        raise TypeError("tokenize_bm25 expects a string")
    normalised = _normalise(text)
    tokens: list[str] = []
    position = 0
    for match in _NUMERIC_DATE.finditer(normalised):
        tokens.extend(_letter_number_runs(normalised[position : match.start()]))
        tokens.append(match.group(0))
        position = match.end()
    tokens.extend(_letter_number_runs(normalised[position:]))
    return tokens


def _default_factory(tokenized_corpus: list[list[str]]) -> Any:
    try:
        from rank_bm25 import BM25Okapi
    except ImportError as exc:  # pragma: no cover - exercised only without the dependency
        raise BM25RetrievalError(
            f"{RANK_BM25_DISTRIBUTION}=={RANK_BM25_VERSION} is required for BM25 retrieval"
        ) from exc
    return BM25Okapi(tokenized_corpus, k1=BM25_K1, b=BM25_B, epsilon=BM25_EPSILON)


def _check_library_version() -> str:
    try:
        installed = importlib.metadata.version(RANK_BM25_DISTRIBUTION)
    except importlib.metadata.PackageNotFoundError as exc:
        raise BM25RetrievalError(
            f"{RANK_BM25_DISTRIBUTION}=={RANK_BM25_VERSION} is not installed"
        ) from exc
    if installed != RANK_BM25_VERSION:
        raise BM25RetrievalError(
            f"{RANK_BM25_DISTRIBUTION} must be {RANK_BM25_VERSION}, found {installed}"
        )
    return installed


class BM25Retriever:
    """Exact BM25Okapi Top-20 (strictly positive scores) over the frozen train candidates.

    ``bm25_factory`` is a test seam: it receives the tokenized corpus and returns an object with
    ``get_scores(tokens)``. Production code never passes it. When it is omitted the pinned
    ``rank-bm25`` version is enforced.
    """

    def __init__(
        self,
        corpus: Sequence[CorpusExample],
        *,
        corpus_sha256: str = FROZEN_CORPUS_SHA256,
        bm25_factory: Callable[[list[list[str]]], Any] | None = None,
    ):
        self.corpus = tuple(corpus)
        if not self.corpus:
            raise BM25RetrievalError("BM25 corpus must not be empty")
        if any(not isinstance(record, CorpusExample) for record in self.corpus):
            raise TypeError("corpus items must be CorpusExample instances")
        ids = [record.example_id for record in self.corpus]
        if len(set(ids)) != len(ids):
            raise BM25RetrievalError("BM25 corpus contains duplicate example_id values")
        if any(not record.example_id.startswith("train-") for record in self.corpus):
            raise BM25RetrievalError("only train-* examples may be BM25 candidates")
        for record in self.corpus:
            if not isinstance(record.query_text, str) or not record.query_text.strip():
                raise BM25RetrievalError(f"{record.example_id}: query_text must be non-empty")
        self.corpus_sha256 = corpus_sha256
        self.library_version = (
            _check_library_version() if bm25_factory is None else "injected-test-double"
        )
        self._ids = tuple(ids)
        self._tokenized = [tokenize_bm25(record.query_text) for record in self.corpus]
        self._index = (bm25_factory or _default_factory)(self._tokenized)

    @classmethod
    def from_frozen_corpus(
        cls, corpus_path: Path | str = DEFAULT_CORPUS_PATH
    ) -> "BM25Retriever":
        """Load the hash-verified corpus (gold skipped, never decoded) and index it once."""
        return cls(load_frozen_corpus(corpus_path))

    def manifest(self) -> dict[str, Any]:
        """Static description recorded in every retrieval trace."""
        return {
            "algorithm": "BM25Okapi",
            "library": f"{RANK_BM25_DISTRIBUTION}=={self.library_version}",
            "k1": BM25_K1,
            "b": BM25_B,
            "epsilon": BM25_EPSILON,
            "epsilon_note": "rank-bm25 0.2.2 default, recorded for traceability, not tuned",
            "tokenizer_spec": TOKENIZER_SPEC_VERSION,
            "top_k": BM25_TOP_K,
            "positive_scores_only": True,
            "tie_break": "example_id_asc_unicode",
            "corpus_sha256": self.corpus_sha256,
            "records": len(self._ids),
        }

    def retrieve(self, query_text: str) -> list[BM25Result]:
        """Return up to 20 strictly positive hits, or ``[]`` when no score is positive."""
        if not isinstance(query_text, str) or not query_text.strip():
            raise ValueError("query_text must be a non-empty string")
        tokens = tokenize_bm25(query_text)
        if not tokens:
            return []
        raw_scores = self._index.get_scores(tokens)
        scores = [float(score) for score in raw_scores]
        if len(scores) != len(self._ids):
            raise BM25RetrievalError(
                f"BM25 returned {len(scores)} scores for {len(self._ids)} candidates"
            )
        if not all(math.isfinite(score) for score in scores):
            raise BM25RetrievalError("BM25 produced a non-finite score")
        positive = [(score, example_id) for score, example_id in zip(scores, self._ids) if score > 0]
        positive.sort(key=lambda item: (-item[0], item[1]))
        return [
            BM25Result(example_id=example_id, score=score, rank=rank)
            for rank, (score, example_id) in enumerate(positive[:BM25_TOP_K], start=1)
        ]


__all__ = [
    "BM25Result",
    "BM25RetrievalError",
    "BM25Retriever",
    "BM25_B",
    "BM25_EPSILON",
    "BM25_K1",
    "BM25_TOP_K",
    "FROZEN_CORPUS_SHA256",
    "RANK_BM25_VERSION",
    "TOKENIZER_SPEC_VERSION",
    "tokenize_bm25",
]
