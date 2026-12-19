"""RIFT condition C end to end: Dense Top-20 + BM25 Top-20 -> RRF -> frozen order -> packing -> LLM.

Reconstructed pipeline. It COMPOSES existing components and implements no retrieval algorithm of
its own:

1. ``scripts.dense_retriever.DenseRetriever`` (shared E5 Dense, the canonical B/C/D component);
2. ``scripts.bm25_retriever.BM25Retriever`` over the SAME candidate objects;
3. ``scripts.rrf_fusion.fuse_rrf``;
4. ``scripts.demo_packer.pack_demonstrations`` with the frozen-GGUF token counter;
5. ``scripts.experiment_adapter.ExperimentAdapter`` with ``condition="C"`` (unchanged).

Order of operations, enforced by construction and checked by tests: Dense and BM25 are computed
from the query text only; the fused order is frozen into a tuple; only then does the packer ask the
gold source for the candidates it visits; the demonstrations it accepted are sent to the adapter. A
failure of any component is raised as :class:`ConditionCError` after a trace carrying the stage and
the error has been written: there is no fallback to another retriever, tokenizer or model.

The retrieval trace (``runs/retrieval_traces/``) explains why each candidate was ranked, retained or
skipped. It never contains ``gold_output`` nor the serialized block text (only its SHA-256).
"""

from __future__ import annotations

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
from scripts.bm25_retriever import BM25Retriever
from scripts.demo_packer import FrozenCorpusGoldStore, GoldSource, PackedDemos, TokenCounter
from scripts.dense_retriever import (
    E5_MODEL_ID,
    E5_REVISION,
    EMBEDDING_DIMENSION,
    FROZEN_CORPUS_SHA256,
    MAX_INPUT_TOKENS,
    DenseResult,
    DenseRetriever,
    load_shared_dense_retriever,
)
from scripts.rrf_fusion import RRF_K, FusedCandidate, fuse_rrf

ROOT = Path(__file__).resolve().parents[1]
RETRIEVAL_SPEC_VERSION = "rift-condition-c-v1"
SPEC_SOURCE = "C_PREPARATION.md (commit 5fe19eb)"
DEFAULT_TRACE_DIR = ROOT / "runs" / "retrieval_traces"
CONDITION = "C"


class ConditionCError(RuntimeError):
    """A pipeline stage failed; ``stage`` names it and the trace has been persisted."""

    def __init__(self, stage: str, cause: BaseException):
        super().__init__(f"condition C failed at stage '{stage}': {type(cause).__name__}: {cause}")
        self.stage = stage
        self.cause = cause


@dataclass(frozen=True)
class ConditionCResult:
    adapter_trace: Any
    retrieval_trace: dict[str, Any]
    dense_hits: tuple[DenseResult, ...]
    bm25_hits: tuple[Any, ...]
    fused: tuple[FusedCandidate, ...]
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
        "rank_bm25": _version("rank-bm25"),
    }


def _as_rows(items: Sequence[Any], fields: Sequence[str]) -> list[dict[str, Any]]:
    return [{field: getattr(item, field) for field in fields} for item in items]


class ConditionCPipeline:
    """Condition C components wired once and reused for every query."""

    def __init__(
        self,
        *,
        dense: DenseRetriever,
        bm25: BM25Retriever,
        gold_source: GoldSource,
        token_counter: TokenCounter,
        adapter: Any | None = None,
        trace_dir: Path | str | None = None,
    ):
        dense_candidates = [(c.example_id, c.query_text) for c in dense.corpus]
        bm25_candidates = [(c.example_id, c.query_text) for c in bm25.corpus]
        if dense_candidates != bm25_candidates:
            raise ValueError("Dense and BM25 must search exactly the same candidates, in order")
        self.dense = dense
        self.bm25 = bm25
        self.gold_source = gold_source
        self.token_counter = token_counter
        self.adapter = adapter if adapter is not None else experiment_adapter.ExperimentAdapter()
        self.trace_dir = Path(trace_dir) if trace_dir is not None else DEFAULT_TRACE_DIR
        self.candidate_texts: Mapping[str, str] = dict(dense_candidates)
        self.runtime = runtime_versions()

    @classmethod
    def from_defaults(
        cls,
        *,
        gguf_path: Path | str | None = None,
        tokenizer_binary: Path | str | None = None,
        adapter: Any | None = None,
        trace_dir: Path | str | None = None,
        local_files_only: bool = True,
    ) -> "ConditionCPipeline":
        """Build the production wiring. The corpus is read and embedded ONCE, by the shared Dense.

        ``local_files_only=True`` forbids any network access to the pinned E5 snapshot.
        """
        from scripts.gguf_token_counter import GGUFTokenCounter

        dense = load_shared_dense_retriever(local_files_only=local_files_only)
        return cls(
            dense=dense,
            bm25=BM25Retriever(dense.corpus),
            gold_source=FrozenCorpusGoldStore(),
            token_counter=GGUFTokenCounter(gguf_path, tokenizer_binary),
            adapter=adapter,
            trace_dir=trace_dir,
        )

    def static_description(self) -> dict[str, Any]:
        counter_identity = getattr(self.token_counter, "identity", None)
        return {
            "retrieval_spec_version": RETRIEVAL_SPEC_VERSION,
            "spec_source": SPEC_SOURCE,
            "reconstructed_code": True,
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
            "bm25": self.bm25.manifest(),
            "rrf": {"k": RRF_K, "weighted": False, "rank_base": 1, "reranker": None},
            "packing": {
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
    ) -> ConditionCResult:
        # Caller errors are raised before any retrieval work; they are not pipeline failures.
        for name, value in (("experiment_id", experiment_id), ("query_id", query_id)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if not isinstance(query_text, str) or not query_text.strip():
            raise ValueError("query_text must not be blank")
        if len(query_text) > experiment_adapter.MAX_QUERY_CHARS:
            # Same limit, exception type and message as the adapter, but raised before any retrieval.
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
                raise ConditionCError(name, exc) from exc
            latency[name] = round((time.perf_counter() - begin) * 1000, 3)
            return outcome

        dense_hits = tuple(stage("dense", self.dense.retrieve, query_text))
        bm25_hits = tuple(stage("bm25", self.bm25.retrieve, query_text))
        fused = tuple(stage("fusion", fuse_rrf, dense_hits, bm25_hits))
        frozen_order = [candidate.example_id for candidate in fused]  # order is final from here
        trace["dense_top20"] = _as_rows(dense_hits, ("example_id", "rank", "score"))
        trace["bm25_top20"] = _as_rows(bm25_hits, ("example_id", "rank", "score"))
        trace["rrf_ranking"] = _as_rows(
            fused,
            ("example_id", "rank", "rrf_score", "dense_rank", "dense_score", "bm25_rank", "bm25_score"),
        )

        def pack_and_verify() -> PackedDemos:
            packed = demo_packer.pack_demonstrations(
                fused,
                candidate_texts=self.candidate_texts,
                gold_source=self.gold_source,
                token_counter=self.token_counter,
            )
            demo_packer.assert_matches_adapter_prompt(packed, query_text, reference)
            return packed

        packed = stage("packing", pack_and_verify)
        if [candidate.example_id for candidate in fused] != frozen_order:  # pragma: no cover
            raise AssertionError("the fused order changed during packing")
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
            raise ConditionCError("adapter", exc) from exc
        latency["adapter"] = round((time.perf_counter() - adapter_begin) * 1000, 3)
        latency["total"] = round((time.perf_counter() - started) * 1000, 3)
        trace["adapter_status"] = getattr(adapter_trace, "status", None)
        trace["adapter_prompt_hash"] = getattr(adapter_trace, "prompt_hash", None)
        trace["selected_demo_ids"] = list(getattr(adapter_trace, "selected_demo_ids", []))
        trace["status"] = "ok" if trace["adapter_status"] == "ok" else f"adapter_{trace['adapter_status']}"
        self._persist(trace)
        return ConditionCResult(adapter_trace, trace, dense_hits, bm25_hits, fused, packed)


def run_condition_c(
    query_text: str,
    *,
    experiment_id: str,
    query_id: str,
    reference_date: date | str,
    pipeline: ConditionCPipeline | None = None,
    **pipeline_options: Any,
) -> ConditionCResult:
    """Run one query through condition C.

    Pass a ready ``pipeline`` for repeated calls: building it loads E5 and embeds the 1,250 corpus
    texts once. Without one, a pipeline is built from the defaults for this single call.
    """
    active = pipeline if pipeline is not None else ConditionCPipeline.from_defaults(**pipeline_options)
    return active.run(
        query_text, experiment_id=experiment_id, query_id=query_id, reference_date=reference_date
    )


__all__ = [
    "CONDITION",
    "ConditionCError",
    "ConditionCPipeline",
    "ConditionCResult",
    "RETRIEVAL_SPEC_VERSION",
    "run_condition_c",
    "runtime_versions",
]
