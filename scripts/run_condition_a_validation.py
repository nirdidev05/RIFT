#!/usr/bin/env python3
"""Reproducible runner of RIFT condition A (prompt-only) on the official validation queries.

Official command (150 validation queries), from the repository root, with Ollama serving the pinned
model::

    var/venv-c/bin/python -m scripts.run_condition_a_validation \\
        --split validation --source-root /path/to/technique-ia-tp

The contract is the one of the runners of conditions B and C: same evaluation view and pinned SHA-256,
same official CoalitionTravel scorer, same frozen generation, prompt and schema, same adapter, same run
manifest and ``--resume`` guard. Only the context differs: condition A gives the model no
demonstration, so it needs no GGUF tokenizer, no embedding model and no corpus.

Reuse and duplication, stated precisely: the shared helpers are imported from the condition C runner.
The execution flow (``outcome_row``, ``run_queries``, ``aggregate_rows``, ``build_parser``, ``main``) is
an adapted copy, as in the condition B runner, because the condition C runner is protected. Every
row carries an explicit ``status`` (see ``scripts/protocol_common.py``); a failed query is recorded and
counted, never removed.

* Only the ``validation`` split is accepted here: the test split is outside the scope of this protocol.
* Queries run strictly sequentially. Results go to ``runs/condition_a/<experiment_id>/``.
* As in the runners B and C, a caller error (``ExperimentInputError``: query too long) aborts the run
  rather than being recorded; the validation queries are at most 450 characters, so it cannot occur there.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from scripts import protocol_common
from scripts import run_condition_c_validation as shared
from scripts.run_condition_c_validation import (
    ENV_SOURCE_ROOT,
    RunnerError,
    git_state,
    latency_summary,
    load_coalitiontravel,
    load_eval_records,
    prepare_run_manifest,
    read_rows,
    score_rows,
    select_records,
    verified_model_digest,
)

ROOT = Path(__file__).resolve().parents[1]
CONDITION = "A"
COMPONENTS = ("adapter", "total")
SPLITS = ("validation",)


def build_run_manifest_a(*, runtime: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
    """The shared manifest, identified as condition A (same identity fields as B and C)."""
    manifest = shared.build_run_manifest(**kwargs)
    manifest["condition"] = CONDITION
    parameters = kwargs["parameters"]
    manifest["created_utc"] = datetime.now(timezone.utc).isoformat()
    manifest["runtime"] = runtime
    manifest["system_prompt_sha256"] = parameters.get("system_prompt_sha256")
    manifest["output_schema_sha256"] = parameters.get("output_schema_sha256")
    manifest["corpus_sha256"] = None  # condition A reads no corpus
    return manifest


def outcome_row(record: dict[str, Any], result: Any = None, error: Exception | None = None) -> dict[str, Any]:
    """One result line per query, with an explicit status. No gold, no demonstration."""
    row: dict[str, Any] = {"id": record["id"], "reference_date": record["reference_date"]}
    if error is not None:
        row.update(
            {
                "error": f"condition_a_{getattr(error, 'stage', 'unknown')}_error",
                "error_detail": str(error),
                "adapter_status": None,
                "schema_valid": False,
                "parsed_output": None,
            }
        )
    else:
        adapter_trace = result.adapter_trace
        status = getattr(adapter_trace, "status", None)
        ok = status == "ok" and getattr(adapter_trace, "schema_valid", False)
        row.update(
            {
                "error": None if ok else f"adapter_{status}",
                "adapter_status": status,
                "schema_valid": bool(getattr(adapter_trace, "schema_valid", False)),
                "validation_errors": list(getattr(adapter_trace, "validation_errors", []) or []),
                "parsed_output": getattr(adapter_trace, "parsed_output", None) if ok else None,
                "accepted_ids": [],
                "demo_token_count": 0,
                "latency_ms": dict(result.pipeline_trace["latency_ms"]),
                "adapter_latency_ms": getattr(adapter_trace, "latency_ms", None),
            }
        )
    row["status"], row["status_detail"] = protocol_common.classify_row_status(row)
    return row


def run_queries(pipeline, records, *, experiment_id: str, results_path: Path, resume: bool, log=print):
    from scripts.condition_a_pipeline import ConditionAError

    done = read_rows(results_path) if resume else {}
    if results_path.exists() and not resume:
        raise RunnerError(f"{results_path} already exists; use --resume or another --output-dir")
    results_path.parent.mkdir(parents=True, exist_ok=True)
    for index, record in enumerate(records, start=1):
        if record["id"] in done:
            continue
        try:
            result = pipeline.run(
                record["text"],
                experiment_id=experiment_id,
                query_id=record["id"],
                reference_date=record["reference_date"],
            )
            row = outcome_row(record, result=result)
        except ConditionAError as exc:
            row = outcome_row(record, error=exc)
        with results_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        done[record["id"]] = row
        log(f"[{index}/{len(records)}] {record['id']} {row['status']}")
    return done


def aggregate_rows(records, rows) -> dict[str, Any]:
    """Latency and status statistics (independent of the scorer)."""
    selected = [rows[r["id"]] for r in records]
    measured = [row for row in selected if row.get("latency_ms")]
    statuses: dict[str, int] = {}
    for row in selected:
        key = row.get("status") or protocol_common.classify_row_status(row)[0]
        statuses[key] = statuses.get(key, 0) + 1
    return {
        "latency": {
            component: latency_summary(
                [row["latency_ms"][component] for row in measured if component in row["latency_ms"]]
            )
            for component in COMPONENTS
        },
        "queries_with_error": sum(row.get("error") is not None for row in selected),
        "statuses": dict(sorted(statuses.items())),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--split", choices=SPLITS, required=True)
    parser.add_argument("--source-root", type=Path, default=os.environ.get(ENV_SOURCE_ROOT),
                        help=f"CoalitionTravel checkout (or set {ENV_SOURCE_ROOT})")
    parser.add_argument("--experiment-id")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--resume", action="store_true", help="continue an interrupted run of the same output dir")
    parser.add_argument("--limit", type=int, help="first N queries only (smoke runs; the summary is marked partial)")
    parser.add_argument("--ids", nargs="+", help="only these query ids (smoke runs)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.source_root is None:
            raise RunnerError(f"--source-root is required (or set {ENV_SOURCE_ROOT})")
        source_root = Path(args.source_root).resolve()
        records, dataset_info = load_eval_records(source_root, args.split)
        selected = select_records(records, limit=args.limit, ids=args.ids)
        partial = len(selected) != len(records)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        experiment_id = args.experiment_id or f"condition-a-{args.split}-{stamp}"
        output_dir = (args.output_dir or ROOT / "runs" / "condition_a" / experiment_id).resolve()
        ct = load_coalitiontravel(source_root)

        from scripts.condition_a_pipeline import ConditionAPipeline
        from scripts.experiment_adapter import ExperimentAdapter

        pipeline = ConditionAPipeline(
            adapter=ExperimentAdapter(output_dir / "adapter_traces"),
            trace_dir=output_dir / "pipeline_traces",
        )
        git = git_state(ROOT)
        manifest = build_run_manifest_a(
            experiment_id=experiment_id, split=args.split, dataset_sha256=dataset_info["sha256"],
            git_commit=git["commit"], model_digest=verified_model_digest(),
            parameters=shared.experimental_parameters(pipeline), retrieval_only=False,
            runtime=pipeline.runtime,
        )
        prepare_run_manifest(output_dir, manifest, resume=args.resume)
        started = time.perf_counter()
        rows = run_queries(
            pipeline, selected, experiment_id=experiment_id,
            results_path=output_dir / "results.jsonl", resume=args.resume,
        )
        summary: dict[str, Any] = {
            "experiment_id": experiment_id,
            "condition": CONDITION,
            "split": args.split,
            "dataset": dataset_info,
            "queries_run": len(selected),
            "complete": not partial,
            "retrieval_only": False,
            "git": git,
            "pipeline": pipeline.static_description(),
            "finished_utc": datetime.now(timezone.utc).isoformat(),
            "wall_seconds": round(time.perf_counter() - started, 3),
            "aggregates": aggregate_rows(selected, rows),
            "metrics": score_rows(selected, rows, ct),
        }
        (output_dir / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    except RunnerError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"experiment_id": experiment_id, "output_dir": str(output_dir),
                      "queries_run": len(selected), "complete": not partial,
                      "failed_calls": summary["metrics"].get("failed_calls")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
