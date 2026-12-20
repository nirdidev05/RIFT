#!/usr/bin/env python3
"""Offline evaluation of the Guard on the VALIDATION split (no model call, no inference).

It applies the Guard to the model outputs of an EXISTING run (a B or D ``results.jsonl``: ``raw_output`` when the
row has one, else ``parsed_output``) and scores the decisions against the reference answers of the validation
view. The reference answers are read only AFTER the Guard decisions are final, for scoring.

    var/venv-c/bin/python -m scripts.evaluate_guard_validation \\
        --source-root /path/to/technique-ia-tp --results runs/condition_b/<id>/results.jsonl --out-dir <dir>

Rules this script enforces:

* ``--split`` only accepts ``validation``. The test split cannot be requested here.
* The Guard never sees a reference answer; scoring happens in a second step, with the final decisions.
* The validation split never becomes a retrieval corpus: nothing here retrieves anything.
* Independence ledger. Every evaluation appends ``{guard_sha256, results_sha256, ...}`` to an append-only ledger.
  If the same results were already evaluated by a DIFFERENT Guard, the report says so
  (``independent_of_guard_changes = false``): a Guard modified after seeing these results must not reuse them
  as an independent validation. Freeze the Guard first, then evaluate once.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from scripts import condition_d_metrics as metrics
from scripts.run_condition_c_validation import (
    ENV_SOURCE_ROOT,
    RunnerError,
    load_coalitiontravel,
    load_eval_records,
    read_rows,
    score_rows,
    write_json_atomic,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LEDGER = ROOT / "results" / "d" / "diagnostic" / "guard_validation_ledger.jsonl"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def apply_guard(
    records: Iterable[Mapping[str, Any]], model_rows: Mapping[str, Mapping[str, Any]], guard_module: Any
) -> dict[str, dict[str, Any]]:
    """Step 1, no reference answer in scope: run the Guard on the stored model outputs.

    Only ``record["text"]`` and ``record["reference_date"]`` are read from an evaluation record.
    """
    rows: dict[str, dict[str, Any]] = {}
    for record in records:
        source = model_rows.get(record["id"], {})
        raw = source.get("raw_output") if isinstance(source.get("raw_output"), dict) else source.get("parsed_output")
        row: dict[str, Any] = {"id": record["id"], "reference_date": record["reference_date"]}
        if not isinstance(raw, dict):
            row.update(guard_applied=False, status="no_model_output", guard=None, raw_output=None, parsed_output=None,
                       error=source.get("error") or "no_model_output", adapter_status=source.get("adapter_status"),
                       schema_valid=False)
            rows[record["id"]] = row
            continue
        result = guard_module.validate(dict(raw), record["text"], (), reference_date=record["reference_date"])
        violations = guard_module.check_invariant(raw, result["accepted"], result["rejected"])
        row.update(
            guard_applied=True, status="guard_contract_error" if violations else "ok", raw_output=raw,
            parsed_output=None if violations else result["accepted"], error="guard_contract_error" if violations else None,
            adapter_status=source.get("adapter_status", "ok"), schema_valid=bool(source.get("schema_valid", True)),
            guard={"guard_version": result["guard_version"], "field_status": result["field_status"],
                   "rejected": result["rejected"], "clarify": result["clarify"], "unverified": result["unverified"],
                   "evidence": result["evidence"], "invariant_violations": violations},
        )
        rows[record["id"]] = row
    return rows


def read_ledger(path: Path) -> list[dict[str, Any]]:
    if not Path(path).is_file():
        return []
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def independence(ledger: Sequence[Mapping[str, Any]], *, results_sha256: str, guard_sha256: str) -> dict[str, Any]:
    earlier = [e for e in ledger if e.get("results_sha256") == results_sha256 and e.get("split") == "validation"]
    other = sorted({e["guard_sha256"] for e in earlier if e.get("guard_sha256") != guard_sha256})
    return {
        "previous_evaluations_of_these_results": len(earlier),
        "evaluated_before_by_other_guards": other,
        "independent_of_guard_changes": not other,
        "note": ("these results were already evaluated by a different Guard: a Guard changed after seeing them is "
                 "not independently validated by them" if other else
                 "no earlier evaluation by a different Guard is recorded for these results"),
    }


def evaluate(
    records: Sequence[Mapping[str, Any]],
    model_rows: Mapping[str, Mapping[str, Any]],
    guard_module: Any,
) -> dict[str, Any]:
    """Step 2 starts here only after step 1 is complete: the reference answers enter the scoring only now."""
    guarded_rows = apply_guard(records, model_rows, guard_module)
    ordered = [guarded_rows[r["id"]] for r in records]
    reference = {r["id"]: r["expected"] for r in records}
    case_types = {r["id"]: r.get("case_type", "?") for r in records}
    return {
        "guard": guard_module.guard_identity(),
        "queries": len(records),
        "decision_metrics": metrics.guard_decision_metrics(ordered),
        "reference_metrics": metrics.guard_metrics_against_reference(ordered, reference, case_type_by_id=case_types),
        "_rows": guarded_rows,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--split", choices=["validation"], default="validation",
                        help="only the validation split can be evaluated here; the test split is never read")
    parser.add_argument("--source-root", type=Path, default=None, help=f"CoalitionTravel checkout (or {ENV_SOURCE_ROOT})")
    parser.add_argument("--results", type=Path, required=True, help="results.jsonl of a B or D run (stored outputs)")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    parser.add_argument("--official-scorer", action="store_true",
                        help="also run the common CoalitionTravel scorer on the raw and the guarded outputs")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    import os

    args = build_parser().parse_args(argv)
    try:
        root = args.source_root or os.environ.get(ENV_SOURCE_ROOT)
        if root is None:
            raise RunnerError(f"--source-root is required (or set {ENV_SOURCE_ROOT})")
        from rift_d import guard as guard_module

        records, dataset_info = load_eval_records(Path(root).resolve(), "validation")
        model_rows = read_rows(args.results)
        report = evaluate(records, model_rows, guard_module)
        rows = report.pop("_rows")
        identity = report["guard"]
        results_sha = sha256_file(args.results)
        report["independence"] = independence(read_ledger(args.ledger), results_sha256=results_sha,
                                              guard_sha256=identity["guard_sha256"])
        report.update(split="validation", dataset=dataset_info, results_path=str(args.results), results_sha256=results_sha,
                      evaluated_utc=datetime.now(timezone.utc).isoformat())
        if args.official_scorer:
            ct = load_coalitiontravel(Path(root).resolve())
            raw_view = {i: {**r, "parsed_output": r["raw_output"], "error": None if r["raw_output"] else r["error"]}
                        for i, r in rows.items()}
            report["official_metrics"] = {"raw": score_rows(records, raw_view, ct), "guarded": score_rows(records, rows, ct)}
        args.out_dir.mkdir(parents=True, exist_ok=True)
        write_json_atomic(args.out_dir / "guard_evaluation.json", report)
        with (args.out_dir / "guard_rows.jsonl").open("w", encoding="utf-8") as stream:
            for record in records:
                stream.write(json.dumps(rows[record["id"]], ensure_ascii=False, sort_keys=True) + "\n")
        args.ledger.parent.mkdir(parents=True, exist_ok=True)
        with args.ledger.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"split": "validation", "guard_sha256": identity["guard_sha256"],
                                     "guard_version": identity["guard_version"], "results_sha256": results_sha,
                                     "evaluated_utc": report["evaluated_utc"]}, sort_keys=True) + "\n")
    except RunnerError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"out_dir": str(args.out_dir), "independent": report["independence"]["independent_of_guard_changes"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
