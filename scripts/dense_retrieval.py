#!/usr/bin/env python3
"""Condition B (Dense Retrieval) orchestrator for RIFT.

Uses the shared, exact Dense retriever from scripts.dense_retriever
(load_shared_dense_retriever, DenseRetriever, DenseResult) for embedding,
scoring, and Top-20 candidate selection.

Only condition B orchestration, gold_output resolution/packing, and execution
against experiment_adapter.py are implemented here.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Mapping, Protocol, Sequence

from scripts import dense_retriever
from scripts.dense_retriever import (
    DEFAULT_CORPUS_PATH,
    DenseResult,
    DenseRetriever,
    load_shared_dense_retriever,
)
from scripts.experiment_adapter import ExperimentAdapter, _neutralise_delimiters

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_MAX_DEMOS = 5
DEFAULT_MAX_TOKENS = 2000


class ConditionBError(RuntimeError):
    """Raised when any Condition B execution constraint or packing rule fails."""


@dataclass(frozen=True)
class PackedResult:
    """Result of packing complete demonstrations in frozen rank order."""

    demonstrations: list[dict[str, Any]]
    accepted_ids: list[str]
    skipped_ids: list[str]
    token_count: int
    concatenated_text: str


class TokenCounter(Protocol):
    """Authoritative token counter for exact concatenated demo blocks."""

    def count_tokens(self, text: str) -> int: ...


class GoldStore:
    """Separate store for gold_output, consulted strictly after ranking is frozen."""

    def __init__(self, mapping: Mapping[str, dict[str, Any]]):
        self._mapping = dict(mapping)

    @classmethod
    def load(cls, corpus_path: Path | str = DEFAULT_CORPUS_PATH) -> "GoldStore":
        """Load gold_output for post-ranking serialization and packing only."""
        path = Path(corpus_path)
        if not path.is_file():
            raise ConditionBError(f"Corpus file missing: {path}")
        mapping: dict[str, dict[str, Any]] = {}
        with path.open("r", encoding="utf-8") as stream:
            for line_no, line in enumerate(stream, start=1):
                line_str = line.strip()
                if not line_str:
                    continue
                try:
                    row = json.loads(line_str)
                except json.JSONDecodeError as exc:
                    raise ConditionBError(f"Malformed JSON at line {line_no}: {exc}") from exc
                example_id = row.get("example_id")
                gold = row.get("gold_output")
                if not isinstance(example_id, str) or not example_id:
                    raise ConditionBError(f"Line {line_no}: missing example_id")
                if not isinstance(gold, dict):
                    raise ConditionBError(f"Line {line_no} ({example_id}): gold_output must be an object")
                mapping[example_id] = gold
        return cls(mapping)

    def get(self, example_id: str) -> dict[str, Any]:
        if example_id not in self._mapping:
            raise ConditionBError(f"Unknown example_id in GoldStore: {example_id}")
        return self._mapping[example_id]

    def __len__(self) -> int:
        return len(self._mapping)

    def __contains__(self, example_id: object) -> bool:
        return example_id in self._mapping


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
    ranked: Sequence[DenseResult],
    *,
    gold_store: GoldStore,
    token_counter: TokenCounter,
    max_demos: int = DEFAULT_MAX_DEMOS,
    max_tokens: int = DEFAULT_MAX_TOKENS,
) -> PackedResult:
    """Pack up to max_demos complete demonstrations in frozen rank order within max_tokens.

    Gold outputs are resolved strictly here (after ranking is frozen). Token count is
    evaluated on the exact concatenated block string so token boundaries are preserved.
    Overlong blocks are skipped without truncation; later candidates are still tried.
    """
    if max_demos < 0:
        raise ConditionBError("max_demos must be >= 0")
    if max_tokens < 0:
        raise ConditionBError("max_tokens must be >= 0")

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
        query_text = hit.query_text
        gold_output = gold_store.get(example_id)
        block = serialize_demo(example_id, query_text, gold_output)
        trial_concat = current_concat + block
        trial_tokens = token_counter.count_tokens(trial_concat)
        if not isinstance(trial_tokens, int) or isinstance(trial_tokens, bool) or trial_tokens < 0:
            raise ConditionBError(f"TokenCounter returned invalid count: {trial_tokens!r}")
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
    retriever: DenseRetriever,
    gold_store: GoldStore,
    token_counter: TokenCounter,
    adapter: ExperimentAdapter | None = None,
    max_demos: int = DEFAULT_MAX_DEMOS,
    max_tokens: int = DEFAULT_MAX_TOKENS,
):
    """Run Condition B end-to-end: shared Dense search -> frozen order -> gold packing -> LLM adapter."""
    ranked = retriever.retrieve(query_text)
    packed = pack_demonstrations(
        ranked,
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


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RIFT Condition B (Dense Retrieval) orchestrator.")
    parser.add_argument("query", type=str, help="Travel request query text")
    parser.add_argument("--experiment-id", type=str, default="cli-condition-b")
    parser.add_argument("--query-id", type=str, default="cli-query-001")
    parser.add_argument("--reference-date", type=str, default="2026-12-01")
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_PATH)
    parser.add_argument("--local-files-only", action="store_true")
    args = parser.parse_args(argv)

    try:
        retriever = load_shared_dense_retriever(args.corpus, local_files_only=args.local_files_only)
        results = retriever.retrieve(args.query)
        output = [
            {
                "rank": r.rank,
                "example_id": r.example_id,
                "score": r.score,
                "query_text": r.query_text,
            }
            for r in results
        ]
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
