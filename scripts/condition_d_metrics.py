"""Guard metrics of condition D, defined in one place with explicit denominators.

These are COMPLEMENTARY metrics: the common metrics (exact match, field accuracy, schema validity...) keep
their definitions and are computed by the common scorer on ``guarded_output`` (the official output of D) and,
for comparison with B, on ``raw_output``. Nothing here replaces them.

Two functions, with a hard separation:

``guard_decision_metrics(rows)``            uses the Guard decisions only. No reference answer is involved.
``guard_metrics_against_reference(...)``    compares raw values with the reference answers. It is called AFTER a
                                            run is final, for scoring only. Nothing that runs during generation
                                            or during the Guard imports this module (checked by a test).

Vocabulary (the unit is a FIELD of one query, taken from ``raw_output`` BEFORE the Guard):

* empty        the raw value is unknown (null, [] or ""): there is nothing to check;
* default      the raw value is the schema default (currency EUR, direct_flight any): never a proof;
* evaluable    non-empty and non-default: the only fields the Guard rules on. Denominator of the decision rates.
* supported    the request justifies the value and its role;
* unverified   the evidence is partial or ambiguous. The value is kept but is NOT counted as support;
* unsupported  the value is absent from or contradicted by the request: reset to unknown + clarification.
                (called "rejected" in the rows).

A model/parse failure (the Guard was not applied) is counted apart (``guard_not_applied``) and never as a
Guard rejection.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from typing import Any, Iterable, Mapping

DEFINITIONS = {
    "unit": "one field of one query, from raw_output (before the Guard)",
    "evaluable": "non-empty and non-default raw value; the only fields the Guard rules on",
    "supported_rate": "supported / evaluable",
    "unverified_rate": "unverified / evaluable (kept values, reported apart, not support)",
    "rejection_rate": "unsupported / evaluable (field reset to unknown)",
    "evidence_coverage": "supported / evaluable (identical to supported_rate; unverified is never support)",
    "clarification_rate": "queries with at least one clarification / queries where the Guard was applied",
    "guard_not_applied": "queries with no schema-valid model output: counted apart, never a Guard rejection",
    "false_rejection_rate": "rejected fields whose raw value equals the reference / evaluable fields whose raw value equals the reference",
    "detection_rate": "rejected fields whose raw value differs from the reference / evaluable fields whose raw value differs from the reference",
    "false_support_rate": "supported fields whose raw value differs from the reference / evaluable fields whose raw value differs from the reference",
    "unverified_wrong_rate": "unverified fields whose raw value differs from the reference / evaluable fields whose raw value differs from the reference",
    "false_acceptance_rate": "(supported + unverified) with a wrong raw value / evaluable fields whose raw value differs from the reference",
    "clarification_precision": "queries clarified that had at least one wrong evaluable raw field / queries clarified",
    "clarification_recall": "queries with at least one wrong evaluable raw field that were clarified / queries with at least one wrong evaluable raw field",
    "equality": "strict canonical JSON comparison (250 differs from 250.0, null from [])",
}


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 6) if denominator else None


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _applied(rows: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [r for r in rows if r.get("guard_applied") and isinstance(r.get("guard"), dict)]


def guard_decision_metrics(rows: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Decision metrics from the Guard's own records. No reference answer is read."""
    rows = list(rows)
    applied = _applied(rows)
    contract_errors = [r["id"] for r in rows if r.get("status") == "guard_contract_error"]
    counts: Counter = Counter()
    by_field: dict[str, Counter] = defaultdict(Counter)
    reasons: Counter = Counter()
    notes: Counter = Counter()
    clarified = 0
    for row in applied:
        guard = row["guard"]
        statuses = guard["field_status"]
        for field, status in statuses.items():
            counts[status] += 1
            by_field[field][status] += 1
            if status == "unsupported":
                reasons[f"{field}/{guard['rejected'].get(field)}"] += 1
            elif status == "unverified":
                notes[f"{field}/{(guard['evidence'].get(field) or {}).get('note')}"] += 1
        clarified += bool(guard["clarify"])
    evaluable = counts["supported"] + counts["unverified"] + counts["unsupported"]
    return {
        "definitions": {k: DEFINITIONS[k] for k in (
            "unit", "evaluable", "supported_rate", "unverified_rate", "rejection_rate", "evidence_coverage",
            "clarification_rate", "guard_not_applied")},
        "queries": len(rows),
        "guard_applied": len(applied),
        "guard_not_applied": len(rows) - len(applied) - len(contract_errors),
        "guard_contract_errors": contract_errors,
        "fields": {"empty": counts["empty"], "default": counts["default"], "evaluable": evaluable,
                   "supported": counts["supported"], "unverified": counts["unverified"],
                   "unsupported": counts["unsupported"]},
        "supported_rate": _ratio(counts["supported"], evaluable),
        "unverified_rate": _ratio(counts["unverified"], evaluable),
        "rejection_rate": _ratio(counts["unsupported"], evaluable),
        "evidence_coverage": _ratio(counts["supported"], evaluable),
        "clarification_rate": _ratio(clarified, len(applied)),
        "queries_clarified": clarified,
        "by_field": {f: dict(c) for f, c in sorted(by_field.items())},
        "rejections_by_field_and_reason": dict(sorted(reasons.items())),
        "unverified_by_field_and_note": dict(sorted(notes.items())),
    }


def guard_metrics_against_reference(
    rows: Iterable[Mapping[str, Any]],
    reference_by_id: Mapping[str, Mapping[str, Any]],
    *,
    case_type_by_id: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Compare raw values with the reference answers. Scoring only, after the run is final."""
    applied = _applied(rows)
    cells: Counter = Counter()
    by_field: dict[str, Counter] = defaultdict(Counter)
    by_family: dict[str, Counter] = defaultdict(Counter)
    clarified = wrong_queries = clarified_and_wrong = clarified_total = 0
    for row in applied:
        reference = reference_by_id[row["id"]]
        statuses = row["guard"]["field_status"]
        raw = row["raw_output"]
        family = (case_type_by_id or {}).get(row["id"], "?").split("_")[0]
        any_wrong = False
        for field, status in statuses.items():
            if status not in ("supported", "unverified", "unsupported"):
                continue
            correct = _canon(raw.get(field)) == _canon(reference.get(field))
            any_wrong |= not correct
            cell = f"{status}_{'correct' if correct else 'wrong'}"
            for table in (cells, by_field[field], by_family[family]):
                table[cell] += 1
        has_clarify = bool(row["guard"]["clarify"])
        clarified_total += has_clarify
        wrong_queries += any_wrong
        clarified_and_wrong += has_clarify and any_wrong
        clarified += has_clarify and any_wrong
    return {
        "definitions": {k: DEFINITIONS[k] for k in (
            "false_rejection_rate", "detection_rate", "false_support_rate", "unverified_wrong_rate",
            "false_acceptance_rate", "clarification_precision", "clarification_recall", "equality")},
        "totals": _rates(cells),
        "by_field": {f: _rates(c) for f, c in sorted(by_field.items())},
        "by_case_family": {f: _rates(c) for f, c in sorted(by_family.items())},
        "clarification": {
            "precision": _ratio(clarified_and_wrong, clarified_total),
            "recall": _ratio(clarified, wrong_queries),
            "queries_clarified": clarified_total,
            "queries_with_a_wrong_evaluable_field": wrong_queries,
        },
    }


def _rates(c: Counter) -> dict[str, Any]:
    correct = c["supported_correct"] + c["unverified_correct"] + c["unsupported_correct"]
    wrong = c["supported_wrong"] + c["unverified_wrong"] + c["unsupported_wrong"]
    return {
        "counts": {k: c[k] for k in ("supported_correct", "supported_wrong", "unverified_correct",
                                     "unverified_wrong", "unsupported_correct", "unsupported_wrong")},
        "evaluable_raw_correct": correct,
        "evaluable_raw_wrong": wrong,
        "false_rejection_rate": _ratio(c["unsupported_correct"], correct),
        "detection_rate": _ratio(c["unsupported_wrong"], wrong),
        "false_support_rate": _ratio(c["supported_wrong"], wrong),
        "unverified_wrong_rate": _ratio(c["unverified_wrong"], wrong),
        "false_acceptance_rate": _ratio(c["supported_wrong"] + c["unverified_wrong"], wrong),
    }


__all__ = ["DEFINITIONS", "guard_decision_metrics", "guard_metrics_against_reference"]
