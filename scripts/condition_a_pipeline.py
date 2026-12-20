#!/usr/bin/env python3
"""RIFT condition A (prompt-only): frozen system prompt + user query, no retrieval, no demonstration.

Condition A is the reference arm. It composes exactly one component, the shared
``scripts.experiment_adapter.ExperimentAdapter`` (same frozen model, prompt, schema and generation
parameters as conditions B and C), called with ``condition="A"`` and an empty demonstration list.

By construction this module imports neither the Dense retriever, BM25, RRF, the demonstration packer,
the GGUF token counter nor any gold store: it cannot select, rank, read or pack a demonstration.
``tests/test_condition_a_pipeline.py`` checks this on the imports and on the behaviour.

Caller errors (blank or too long query, bad identifiers or date) are raised before any model call with
the same exception types and messages as conditions B and C. A failure of the adapter is raised as
:class:`ConditionAError` after a trace carrying the stage and the error has been written; there is no
fallback and no empty answer standing in for a failure.
"""

from __future__ import annotations

import hashlib
import json
import platform
import sys
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from scripts import experiment_adapter

ROOT = Path(__file__).resolve().parents[1]
CONDITION = "A"
SPEC_VERSION = "rift-condition-a-v1"
DEFAULT_TRACE_DIR = ROOT / "runs" / "pipeline_traces_a"


class ConditionAError(RuntimeError):
    """The adapter call failed; ``stage`` names it and the trace has been persisted."""

    def __init__(self, stage: str, cause: BaseException):
        super().__init__(f"condition A failed at stage '{stage}': {type(cause).__name__}: {cause}")
        self.stage = stage
        self.cause = cause


@dataclass(frozen=True)
class ConditionAResult:
    adapter_trace: Any
    pipeline_trace: dict[str, Any]


class ConditionAPipeline:
    """Prompt-only pipeline: validate the input, call the shared adapter with no demonstration."""

    def __init__(self, *, adapter: Any | None = None, trace_dir: Path | str | None = None):
        self.adapter = adapter if adapter is not None else experiment_adapter.ExperimentAdapter()
        self.trace_dir = Path(trace_dir) if trace_dir is not None else DEFAULT_TRACE_DIR
        self.runtime = {"python": sys.version.split()[0], "platform": platform.platform()}

    def static_description(self) -> dict[str, Any]:
        return {
            "condition": CONDITION,
            "spec_version": SPEC_VERSION,
            "retrieval": None,
            "packing": None,
            "demonstrations": 0,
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
    ) -> ConditionAResult:
        # Caller errors are raised before any model call; they are not pipeline failures.
        for name, value in (("experiment_id", experiment_id), ("query_id", query_id)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if not isinstance(query_text, str) or not query_text.strip():
            raise ValueError("query_text must not be blank")
        if len(query_text) > experiment_adapter.MAX_QUERY_CHARS:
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
        started = time.perf_counter()
        try:
            adapter_trace = self.adapter.run(
                query_text,
                experiment_id=experiment_id,
                condition=CONDITION,
                query_id=query_id,
                reference_date=reference,
                demonstrations=[],
            )
        except Exception as exc:
            trace["status"] = "adapter_error"
            trace["error"] = {"stage": "adapter", "type": type(exc).__name__, "message": str(exc)}
            trace["latency_ms"] = {"adapter": round((time.perf_counter() - started) * 1000, 3)}
            trace["latency_ms"]["total"] = trace["latency_ms"]["adapter"]
            self._persist(trace)
            raise ConditionAError("adapter", exc) from exc
        elapsed = round((time.perf_counter() - started) * 1000, 3)
        trace["latency_ms"] = {"adapter": elapsed, "total": elapsed}
        trace["adapter_status"] = getattr(adapter_trace, "status", None)
        trace["adapter_prompt_hash"] = getattr(adapter_trace, "prompt_hash", None)
        trace["selected_demo_ids"] = list(getattr(adapter_trace, "selected_demo_ids", []))
        trace["status"] = "ok" if trace["adapter_status"] == "ok" else f"adapter_{trace['adapter_status']}"
        self._persist(trace)
        return ConditionAResult(adapter_trace, trace)


__all__ = ["CONDITION", "ConditionAError", "ConditionAPipeline", "ConditionAResult", "SPEC_VERSION"]
