#!/usr/bin/env python3
"""RIFT condition B end to end: shared Dense Top-20 -> frozen order -> packing -> LLM.

Condition B composes the components it shares with condition C and implements no retrieval,
packing, tokenization or serialization logic of its own:

1. ``scripts.dense_retriever.DenseRetriever`` (shared E5 Dense, exact cosine, Top 20) ranks the
   frozen corpus from the query text only;
2. the ranking is frozen as a tuple of identifiers (no BM25, no fusion: that is the only
   algorithmic difference with condition C);
3. ``scripts.demo_packer.pack_demonstrations`` (the packer common to B and C) asks the gold source for
   the candidates it visits, after the order is final;
4. the token budget is counted by ``scripts.gguf_token_counter.GGUFTokenCounter`` (frozen GGUF
   vocabulary); there is no character-count or approximate fallback;
5. ``scripts.experiment_adapter.ExperimentAdapter`` runs the frozen model with ``condition="B"``.

A failure of any stage is raised as :class:`ConditionBError` after a trace carrying the stage and the
error has been written: there is no fallback to another retriever, tokenizer or model.

Gold separation: the Dense retriever only sees ``example_id`` and ``query_text``. The gold store is a
:class:`scripts.demo_packer.FrozenCorpusGoldStore` (hash-verified, decoded lazily, one candidate at a
time, only while packing). The pipeline refuses a gold source that does not cover exactly the
candidates of the Dense retriever. The retrieval trace never contains ``gold_output`` nor the
serialized block text (only its SHA-256).

The command line of this module only prints the Dense Top 20 of a query (no LLM call). The experiment
runner is ``scripts/run_condition_b_validation.py``.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import platform
import sys
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Mapping, Sequence

from scripts import demo_packer, experiment_adapter
from scripts.demo_packer import FrozenCorpusGoldStore, GoldSource, PackedDemos, TokenCounter
from scripts.dense_retriever import (
    DEFAULT_CORPUS_PATH,
    E5_MODEL_ID,
    E5_REVISION,
    EMBEDDING_DIMENSION,
    FROZEN_CORPUS_SHA256,
    MAX_INPUT_TOKENS,
    DenseResult,
    DenseRetriever,
    load_shared_dense_retriever,
)

ROOT = Path(__file__).resolve().parents[1]
RETRIEVAL_SPEC_VERSION = "rift-condition-b-v1"
SPEC_SOURCE = "EXPERIMENT_PLAN.md and B_IMPLEMENTATION.md"
DEFAULT_TRACE_DIR = ROOT / "runs" / "retrieval_traces_b"
CONDITION = "B"


class ConditionBError(RuntimeError):
    """A pipeline stage failed; ``stage`` names it and the trace has been persisted."""

    def __init__(self, stage: str, cause: BaseException):
        super().__init__(f"condition B failed at stage '{stage}': {type(cause).__name__}: {cause}")
        self.stage = stage
        self.cause = cause


@dataclass(frozen=True)
class ConditionBResult:
    adapter_trace: Any
    retrieval_trace: dict[str, Any]
    dense_hits: tuple[DenseResult, ...]
    packed: PackedDemos


def _version(distribution: str) -> str | None:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return None


def runtime_versions() -> dict[str, str | None]:
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "numpy": _version("numpy"),
        "torch": _version("torch"),
        "transformers": _version("transformers"),
    }


def _as_rows(items: Sequence[Any], fields: Sequence[str]) -> list[dict[str, Any]]:
    return [{field: getattr(item, field) for field in fields} for item in items]


def _check_gold_covers_candidates(dense: DenseRetriever, gold_source: GoldSource) -> None:
    """The gold source must hold exactly the candidates the Dense retriever ranks (no gold read)."""
    if not (hasattr(gold_source, "__contains__") and hasattr(gold_source, "__len__")):
        raise TypeError("the gold source must support membership tests and len() to be checked")
    candidate_ids = [candidate.example_id for candidate in dense.corpus]
    missing = [example_id for example_id in candidate_ids if example_id not in gold_source]
    if missing or len(gold_source) != len(candidate_ids):  # type: ignore[arg-type]
        raise ValueError(
            "the gold source does not cover exactly the Dense candidates "
            f"({len(gold_source)} gold entries, {len(candidate_ids)} candidates, "  # type: ignore[arg-type]
            f"{len(missing)} candidates without gold)"
        )


class ConditionBPipeline:
    """Condition B components wired once and reused for every query."""

    def __init__(
        self,
        *,
        dense: DenseRetriever,
        gold_source: GoldSource,
        token_counter: TokenCounter,
        adapter: Any | None = None,
        trace_dir: Path | str | None = None,
    ):
        _check_gold_covers_candidates(dense, gold_source)
        self.dense = dense
        self.gold_source = gold_source
        self.token_counter = token_counter
        self.adapter = adapter if adapter is not None else experiment_adapter.ExperimentAdapter()
        self.trace_dir = Path(trace_dir) if trace_dir is not None else DEFAULT_TRACE_DIR
        self.candidate_texts: Mapping[str, str] = {c.example_id: c.query_text for c in dense.corpus}
        self.runtime = runtime_versions()

    @classmethod
    def from_defaults(
        cls,
        *,
        gguf_path: Path | str | None = None,
        tokenizer_binary: Path | str | None = None,
        adapter: Any | None = None,
        trace_dir: Path | str | None = None,
        corpus_path: Path | str = DEFAULT_CORPUS_PATH,
        local_files_only: bool = True,
    ) -> "ConditionBPipeline":
        """Production wiring. Dense and the gold store read the same frozen corpus path, and both
        verify its SHA-256, so a different gold file cannot be supplied unnoticed.

        ``local_files_only=True`` forbids any network access to the pinned E5 snapshot.
        """
        from scripts.gguf_token_counter import GGUFTokenCounter

        dense = load_shared_dense_retriever(corpus_path, local_files_only=local_files_only)
        return cls(
            dense=dense,
            gold_source=FrozenCorpusGoldStore(corpus_path),
            token_counter=GGUFTokenCounter(gguf_path, tokenizer_binary),
            adapter=adapter,
            trace_dir=trace_dir,
        )

    def static_description(self) -> dict[str, Any]:
        counter_identity = getattr(self.token_counter, "identity", None)
        return {
            "condition": CONDITION,
            "retrieval_spec_version": RETRIEVAL_SPEC_VERSION,
            "spec_source": SPEC_SOURCE,
            "corpus_sha256": FROZEN_CORPUS_SHA256,
            "corpus_records": len(self.dense.corpus),
            "dense": {
                "component": "scripts.dense_retriever.DenseRetriever (shared)",
                "model": E5_MODEL_ID,
                "revision": E5_REVISION,
                "dimension": EMBEDDING_DIMENSION,
                "max_input_tokens": MAX_INPUT_TOKENS,
                "device": "cpu",
                "dtype": "float32",
                "top_k": 20,
                "tie_break": "example_id_asc_unicode",
            },
            "packing": {
                "component": "scripts.demo_packer (shared with condition C)",
                "max_demos": demo_packer.MAX_DEMOS,
                "max_tokens": demo_packer.MAX_DEMO_TOKENS,
                "token_counter": counter_identity() if callable(counter_identity) else None,
            },
            "runtime": self.runtime,
        }

    def _persist(self, trace: dict[str, Any]) -> Path:
        key = hashlib.sha256(trace["experiment_id"].encode("utf-8")).hexdigest()
        path = self.trace_dir / f"{key}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(trace, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
        return path

    def run(
        self,
        query_text: str,
        *,
        experiment_id: str,
        query_id: str,
        reference_date: date | str,
    ) -> ConditionBResult:
        # Caller errors are raised before any retrieval work; they are not pipeline failures.
        for name, value in (("experiment_id", experiment_id), ("query_id", query_id)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if not isinstance(query_text, str) or not query_text.strip():
            raise ValueError("query_text must not be blank")
        if len(query_text) > experiment_adapter.MAX_QUERY_CHARS:
            # Same limit, exception type and message as the adapter, raised before any retrieval.
            raise experiment_adapter.ExperimentInputError(
                f"query_text exceeds {experiment_adapter.MAX_QUERY_CHARS} characters"
            )
        reference = experiment_adapter._reference_date(reference_date)

        trace: dict[str, Any] = {
            "experiment_id": experiment_id,
            "query_id": query_id,
            "condition": CONDITION,
            "reference_date": reference,
            "query_text_sha256": hashlib.sha256(query_text.encode("utf-8")).hexdigest(),
            "status": "started",
            "error": None,
            **self.static_description(),
        }
        latency: dict[str, float] = {}
        trace["latency_ms"] = latency
        started = time.perf_counter()

        def stage(name: str, function, *args, **kwargs):
            begin = time.perf_counter()
            try:
                outcome = function(*args, **kwargs)
            except Exception as exc:
                trace["status"] = f"{name}_error"
                trace["error"] = {"stage": name, "type": type(exc).__name__, "message": str(exc)}
                latency[name] = round((time.perf_counter() - begin) * 1000, 3)
                latency["total"] = round((time.perf_counter() - started) * 1000, 3)
                self._persist(trace)
                raise ConditionBError(name, exc) from exc
            latency[name] = round((time.perf_counter() - begin) * 1000, 3)
            return outcome

        dense_hits = tuple(stage("dense", self.dense.retrieve, query_text))
        frozen_order = [hit.example_id for hit in dense_hits]  # order is final from here
        trace["dense_top20"] = _as_rows(dense_hits, ("example_id", "rank", "score"))

        def pack_and_verify() -> PackedDemos:
            packed = demo_packer.pack_demonstrations(
                dense_hits,
                candidate_texts=self.candidate_texts,
                gold_source=self.gold_source,
                token_counter=self.token_counter,
            )
            demo_packer.assert_matches_adapter_prompt(packed, query_text, reference)
            return packed

        packed = stage("packing", pack_and_verify)
        if [hit.example_id for hit in dense_hits] != frozen_order:  # pragma: no cover
            raise AssertionError("the Dense order changed during packing")
        trace["packing_decisions"] = _as_rows(packed.decisions, ("example_id", "tokens_if_added", "accepted"))
        trace["accepted_ids"] = list(packed.accepted_ids)
        trace["skipped_ids"] = list(packed.skipped_ids)
        trace["demo_token_count"] = packed.token_count
        trace["demo_block_sha256"] = packed.block_sha256

        adapter_begin = time.perf_counter()
        try:
            adapter_trace = self.adapter.run(
                query_text,
                experiment_id=experiment_id,
                condition=CONDITION,
                query_id=query_id,
                reference_date=reference,
                demonstrations=packed.demonstrations,
            )
        except Exception as exc:
            trace["status"] = "adapter_error"
            trace["error"] = {"stage": "adapter", "type": type(exc).__name__, "message": str(exc)}
            latency["adapter"] = round((time.perf_counter() - adapter_begin) * 1000, 3)
            latency["total"] = round((time.perf_counter() - started) * 1000, 3)
            self._persist(trace)
            raise ConditionBError("adapter", exc) from exc
        latency["adapter"] = round((time.perf_counter() - adapter_begin) * 1000, 3)
        latency["total"] = round((time.perf_counter() - started) * 1000, 3)
        trace["adapter_status"] = getattr(adapter_trace, "status", None)
        trace["adapter_prompt_hash"] = getattr(adapter_trace, "prompt_hash", None)
        trace["selected_demo_ids"] = list(getattr(adapter_trace, "selected_demo_ids", []))
        trace["status"] = "ok" if trace["adapter_status"] == "ok" else f"adapter_{trace['adapter_status']}"
        self._persist(trace)
        return ConditionBResult(adapter_trace, trace, dense_hits, packed)


def run_condition_b(
    query_text: str,
    *,
    experiment_id: str,
    query_id: str,
    reference_date: date | str,
    pipeline: ConditionBPipeline | None = None,
    **pipeline_options: Any,
) -> ConditionBResult:
    """Run one query through condition B.

    Pass a ready ``pipeline`` for repeated calls: building it loads E5 and embeds the 1,250 corpus
    texts once. Without one, a pipeline is built from the defaults for this single call.
    """
    active = pipeline if pipeline is not None else ConditionBPipeline.from_defaults(**pipeline_options)
    return active.run(
        query_text, experiment_id=experiment_id, query_id=query_id, reference_date=reference_date
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Print the shared Dense Top 20 of a query (no LLM call). "
        "The condition B experiment runner is scripts/run_condition_b_validation.py."
    )
    parser.add_argument("query", type=str, help="Travel request query text")
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_PATH)
    parser.add_argument("--local-files-only", action="store_true")
    args = parser.parse_args(argv)

    try:
        retriever = load_shared_dense_retriever(args.corpus, local_files_only=args.local_files_only)
        results = retriever.retrieve(args.query)
        output = [
            {"rank": r.rank, "example_id": r.example_id, "score": r.score, "query_text": r.query_text}
            for r in results
        ]
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


__all__ = [
    "CONDITION",
    "ConditionBError",
    "ConditionBPipeline",
    "ConditionBResult",
    "RETRIEVAL_SPEC_VERSION",
    "run_condition_b",
    "runtime_versions",
]


if __name__ == "__main__":
    raise SystemExit(main())
