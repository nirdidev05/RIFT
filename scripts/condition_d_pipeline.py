"""RIFT condition D: Dense retrieval (identical to B) followed by a deterministic evidence Guard.

Definition (EXPERIMENT_PLAN.md: "D, Guarded dense retrieval"; methode_D.md): D is condition B plus ONE added
step. Everything up to and including the model call is B itself:

* ``ConditionDPipeline`` SUBCLASSES ``scripts.dense_retrieval.ConditionBPipeline`` and overrides nothing of
  its retrieval, packing or adapter flow. The shared Dense retriever, the shared packer, the GGUF token
  counter, the common frozen prompt, schema and generation parameters are therefore exactly B's, so for the
  same query B and D send the model the SAME demonstrations and the SAME prompt. The only difference is the
  condition label (``D``) that the adapter records in its traces; it is not part of the prompt.
* AFTER the adapter, ``rift_d.guard.validate`` checks every non-empty, non-default field against the CURRENT
  request (and the explicit reference date). Retrieved demonstrations are other users' requests: they are never
  evidence. They are passed to the Guard only so that it can NAME the reason of a rejection it has already
  decided (``copied_from_example``); they never change an acceptance or a rejection.
* The Guard is a pure function. It does not call the model, does not read the clock, and never receives the
  reference ("gold") answer of the evaluated query: gold exists only in the scoring step, after the final
  output is written.

Three outputs are always kept and never merged silently:

``raw_output``      parsed model output before the Guard (same as what B would produce);
``guarded_output``  the final output of D, evaluated officially (``parsed_output`` of the result row);
``guard``           every Guard decision (field status, rejected fields and reasons, evidence, clarifications).

A model/parse failure is NOT a Guard rejection: when the adapter did not produce a schema-valid output the
Guard is not applied and the row says so (``guard_applied = false``). A Guard contract error (the guarded
output breaks the common schema or the "only rejected fields change" invariant) is surfaced as the status
``guard_contract_error`` with ``guarded_output = null``: it is never repaired.
"""

from __future__ import annotations

import copy
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from scripts import experiment_adapter
from scripts.demo_packer import FrozenCorpusGoldStore
from scripts.dense_retrieval import ConditionBError, ConditionBPipeline, ConditionBResult
from scripts.dense_retriever import DEFAULT_CORPUS_PATH, load_shared_dense_retriever

CONDITION = "D"
BASE_CONDITION = "B"
SPEC_SOURCE_D = "EXPERIMENT_PLAN.md (D, Guarded dense retrieval) + methode_D.md (D1: evidence derived after the adapter)"
GUARD_STATUSES = ("supported", "unverified", "unsupported")


class ConditionDError(ConditionBError):
    """A stage of condition D failed (same shape as the B/C pipeline errors)."""


class _ConditionLabelAdapter:
    """Forward every call to the common adapter, recording the condition as ``D``.

    The adapter validates and logs the condition label; it does not put it in the prompt, so this changes
    no input of the model. Anything else (``run`` arguments, return value, attributes) is forwarded as is.
    """

    def __init__(self, adapter: Any):
        self._adapter = adapter

    def run(self, query_text, *, experiment_id, condition, query_id, reference_date, demonstrations=None):
        if condition != BASE_CONDITION:
            raise ValueError(f"the D pipeline relabels the B call only, got condition {condition!r}")
        return self._adapter.run(
            query_text,
            experiment_id=experiment_id,
            condition=CONDITION,
            query_id=query_id,
            reference_date=reference_date,
            demonstrations=demonstrations,
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._adapter, name)


@dataclass(frozen=True)
class ConditionDResult:
    """Everything one D query produced. ``raw_output`` and ``guarded_output`` are kept apart."""

    adapter_trace: Any
    trace: dict[str, Any]
    dense_hits: tuple
    packed: Any
    guard_applied: bool
    raw_output: dict[str, Any] | None
    guarded_output: dict[str, Any] | None
    guard: dict[str, Any] | None
    status: str


def guard_configuration() -> dict[str, Any]:
    """Identity of the post-processing step: Guard version, SHA-256 of its code, and the fixed policy.

    Any change of the Guard code changes ``guard_sha256``, hence the hash of the run parameters, so two Guard
    versions can never be mixed inside one run (``--resume`` compares that hash).
    """
    from rift_d import guard

    return {
        **guard.guard_identity(),
        "component": "rift_d.guard (deterministic, no model call, no clock, no gold)",
        "evidence_source": "current request text and explicit reference date only",
        "retrieved_demonstrations_are_evidence": False,
        "unsupported_policy": "field reset to the schema unknown value and listed in `clarify`",
        "unverified_policy": "value kept, reported apart (never counted as support)",
        "defaults_are_evidence": False,
    }


class ConditionDPipeline(ConditionBPipeline):
    """Condition B components wired once, plus the Guard applied after the model call."""

    def __init__(self, *, adapter: Any | None = None, guard_module: Any | None = None, **kwargs: Any):
        base = adapter if adapter is not None else experiment_adapter.ExperimentAdapter()
        super().__init__(adapter=_ConditionLabelAdapter(base), **kwargs)
        if guard_module is None:
            from rift_d import guard as guard_module
        self.guard = guard_module

    @classmethod
    def from_defaults(  # type: ignore[override]
        cls,
        *,
        gguf_path: Path | str | None = None,
        tokenizer_binary: Path | str | None = None,
        adapter: Any | None = None,
        trace_dir: Path | str | None = None,
        corpus_path: Path | str = DEFAULT_CORPUS_PATH,
        local_files_only: bool = True,
    ) -> "ConditionDPipeline":
        """Production wiring: exactly ``ConditionBPipeline.from_defaults`` (same Dense, same frozen corpus
        verified by SHA-256, same gold store, same token counter); only the class differs."""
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
        description = super().static_description()
        description.update(
            {
                "condition": CONDITION,
                "base_condition": BASE_CONDITION,
                "base_retrieval": "identical to condition B (subclass, nothing overridden)",
                "spec_source_d": SPEC_SOURCE_D,
                "guard": guard_configuration(),
            }
        )
        return description

    def run(  # type: ignore[override]
        self,
        query_text: str,
        *,
        experiment_id: str,
        query_id: str,
        reference_date: date | str,
    ) -> ConditionDResult:
        base: ConditionBResult = super().run(
            query_text, experiment_id=experiment_id, query_id=query_id, reference_date=reference_date
        )
        adapter_trace = base.adapter_trace
        reference = experiment_adapter._reference_date(reference_date)
        trace = dict(base.retrieval_trace)
        trace["condition"] = CONDITION
        raw = getattr(adapter_trace, "parsed_output", None)
        usable = (
            getattr(adapter_trace, "status", None) == "ok"
            and bool(getattr(adapter_trace, "schema_valid", False))
            and isinstance(raw, dict)
        )
        if not usable:
            trace["guard_applied"] = False
            return ConditionDResult(adapter_trace, trace, base.dense_hits, base.packed, False, None, None, None,
                                    trace["status"])

        raw_output = copy.deepcopy(raw)
        begin = time.perf_counter()
        try:
            result = self.guard.validate(
                copy.deepcopy(raw_output), query_text, base.packed.demonstrations, reference_date=reference
            )
            guarded = copy.deepcopy(result["accepted"])
            contract_errors = list(experiment_adapter.validate_output(guarded))
            violations = list(self.guard.check_invariant(raw_output, guarded, result["rejected"]))
        except Exception as exc:  # a Guard bug is visible and never repaired
            contract_errors, violations, guarded, result = [f"guard_exception: {type(exc).__name__}: {exc}"], [], None, None
        elapsed = round((time.perf_counter() - begin) * 1000, 3)
        trace["latency_ms"] = {**trace["latency_ms"], "guard": elapsed}
        trace["latency_ms"]["total"] = round(trace["latency_ms"].get("total", 0.0) + elapsed, 3)

        guard_record = None
        if result is not None:
            guard_record = {
                "guard_version": result["guard_version"],
                "field_status": result["field_status"],
                "rejected": result["rejected"],
                "clarify": result["clarify"],
                "unverified": result["unverified"],
                "evidence": result["evidence"],
                "contract_errors": contract_errors,
                "invariant_violations": violations,
            }
        status = trace["status"]
        if contract_errors or violations or result is None:
            guarded, status = None, "guard_contract_error"
        trace["status"] = status
        trace["guard_applied"] = True
        return ConditionDResult(adapter_trace, trace, base.dense_hits, base.packed, True, raw_output, guarded,
                                guard_record, status)


def run_condition_d(
    query_text: str,
    *,
    experiment_id: str,
    query_id: str,
    reference_date: date | str,
    pipeline: ConditionDPipeline | None = None,
    **pipeline_options: Any,
) -> ConditionDResult:
    active = pipeline if pipeline is not None else ConditionDPipeline.from_defaults(**pipeline_options)
    return active.run(query_text, experiment_id=experiment_id, query_id=query_id, reference_date=reference_date)


__all__ = [
    "BASE_CONDITION",
    "CONDITION",
    "ConditionDError",
    "ConditionDPipeline",
    "ConditionDResult",
    "guard_configuration",
    "run_condition_d",
]
