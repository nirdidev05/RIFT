#!/usr/bin/env python3
"""Reproducible runner of RIFT condition D (shared Dense retrieval + deterministic evidence Guard).

Official command (150 validation queries), from the repository root, with Ollama serving the pinned model
and the frozen GGUF available::

    RIFT_GGUF_PATH="/path/to/model-Q4_K_M.gguf" \\
    var/venv-c/bin/python -m scripts.run_condition_d_validation \\
        --split validation --source-root /path/to/technique-ia-tp

Same contract as ``scripts/run_condition_b_validation.py`` (evaluation views with their pinned SHA-256, the
official CoalitionTravel scorer, the frozen generation, prompt and schema, the common adapter, the run manifest
and the ``--resume`` guard that refuses to mix two configurations). Retrieval and packing are B's, because
``ConditionDPipeline`` subclasses ``ConditionBPipeline``. The only addition is the Guard, applied after the model.

Output of each query (one line of ``results.jsonl``):

* ``parsed_output``  the GUARDED output: it is what the common scorer evaluates for D;
* ``raw_output``     the output before the Guard (what B would have produced for the same query);
* ``guard``          the Guard decisions (field status, rejected fields and reasons, evidence, clarifications);
* ``guard_applied``  false when the model produced no schema-valid output (a model failure, not a rejection).

The Guard identity (version and SHA-256 of its code) is part of ``parameters``: a different Guard is a
different run and ``--resume`` refuses it. The test split needs ``--confirm-final-test`` exactly like B and C.
No reference answer is read by the pipeline; the scorer reads it afterwards. Results go to
``runs/condition_d/<experiment_id>/``.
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

from scripts import run_condition_c_validation as shared
from scripts import run_condition_b_validation as b_runner
from scripts.run_condition_c_validation import (
    ENV_SOURCE_ROOT,
    EVAL_FILES,
    RunnerError,
    git_state,
    load_coalitiontravel,
    load_eval_records,
    prepare_run_manifest,
    read_rows,
    score_rows,
    select_records,
    verified_model_digest,
)

ROOT = Path(__file__).resolve().parents[1]
CONDITION = "D"
COMPONENTS = ("dense", "packing", "adapter", "guard", "total")


def build_run_manifest_d(*, runtime: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
    """The shared manifest, identified as condition D, with the Guard identity repeated for the reader.

    The Guard identity is also inside ``parameters`` (hence in ``parameters_sha256``, which is compared on
    ``--resume``); the extra top-level copies are informational.
    """
    manifest = shared.build_run_manifest(**kwargs)
    manifest["condition"] = CONDITION
    parameters = kwargs["parameters"]
    pipeline = parameters.get("pipeline") or {}
    guard = pipeline.get("guard") or {}
    manifest["created_utc"] = datetime.now(timezone.utc).isoformat()
    manifest["runtime"] = runtime
    manifest["system_prompt_sha256"] = parameters.get("system_prompt_sha256")
    manifest["output_schema_sha256"] = parameters.get("output_schema_sha256")
    manifest["corpus_sha256"] = pipeline.get("corpus_sha256")
    manifest["base_condition"] = pipeline.get("base_condition")
    manifest["guard_version"] = guard.get("guard_version")
    manifest["guard_sha256"] = guard.get("guard_sha256")
    return manifest


def outcome_row(record: dict[str, Any], result: Any = None, error: Exception | None = None) -> dict[str, Any]:
    """One result line per query. It holds no reference answer and no serialized demonstration text."""
    row: dict[str, Any] = {"id": record["id"], "reference_date": record["reference_date"]}
    if error is not None:
        row.update(
            {
                "error": f"condition_d_{getattr(error, 'stage', 'unknown')}_error",
                "error_detail": str(error),
                "adapter_status": None,
                "schema_valid": False,
                "parsed_output": None,
                "guard_applied": False,
            }
        )
        return row
    adapter_trace, trace = result.adapter_trace, result.trace
    adapter_status = getattr(adapter_trace, "status", None)
    ok_adapter = adapter_status == "ok" and getattr(adapter_trace, "schema_valid", False)
    if result.status == "guard_contract_error":
        error_label = "guard_contract_error"
    elif ok_adapter or adapter_status == "skipped":
        error_label = None
    else:
        error_label = f"adapter_{adapter_status}"
    row.update(
        {
            "error": error_label,
            "status": result.status,
            "adapter_status": adapter_status,
            "schema_valid": bool(getattr(adapter_trace, "schema_valid", False)),
            "validation_errors": list(getattr(adapter_trace, "validation_errors", []) or []),
            "guard_applied": result.guard_applied,
            "raw_output": result.raw_output,
            "parsed_output": result.guarded_output if error_label is None else None,
            "guard": result.guard,
            "accepted_ids": trace["accepted_ids"],
            "skipped_ids": trace["skipped_ids"],
            "demo_token_count": trace["demo_token_count"],
            "demo_block_sha256": trace["demo_block_sha256"],
            "dense_hits": len(result.dense_hits),
            "latency_ms": dict(trace["latency_ms"]),
            "adapter_latency_ms": getattr(adapter_trace, "latency_ms", None),
        }
    )
    return row


def run_queries(pipeline, records, *, experiment_id: str, results_path: Path, resume: bool, log=print):
    from scripts.dense_retrieval import ConditionBError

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
        except ConditionBError as exc:
            row = outcome_row(record, error=exc)
        with results_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        done[record["id"]] = row
        log(f"[{index}/{len(records)}] {record['id']} {row['error'] or 'ok'}")
    return done


def aggregate_rows(records, rows) -> dict[str, Any]:
    """Latency, retrieval/packing statistics and Guard decision metrics (no reference answer involved)."""
    from scripts import condition_d_metrics

    selected = [rows[r["id"]] for r in records]
    aggregate = b_runner.aggregate_rows(records, rows)
    measured = [row for row in selected if row.get("latency_ms")]
    aggregate["latency"]["guard"] = shared.latency_summary(
        [row["latency_ms"]["guard"] for row in measured if "guard" in row["latency_ms"]]
    )
    aggregate["guard"] = condition_d_metrics.guard_decision_metrics(selected)
    return aggregate


def build_parser() -> argparse.ArgumentParser:
    parser = b_runner.build_parser()
    parser.description = __doc__
    parser.formatter_class = argparse.RawDescriptionHelpFormatter
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.source_root is None:
            raise RunnerError(f"--source-root is required (or set {ENV_SOURCE_ROOT})")
        if args.split == "test" and not args.confirm_final_test:
            raise RunnerError("the test split is the final measurement: pass --confirm-final-test deliberately")
        source_root = Path(args.source_root).resolve()
        records, dataset_info = load_eval_records(source_root, args.split)
        selected = select_records(records, limit=args.limit, ids=args.ids)
        partial = len(selected) != len(records)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        experiment_id = args.experiment_id or f"condition-d-{args.split}-{stamp}"
        output_dir = (args.output_dir or ROOT / "runs" / "condition_d" / experiment_id).resolve()
        ct = None if args.retrieval_only else load_coalitiontravel(source_root)

        from scripts.condition_d_pipeline import ConditionDPipeline
        from scripts.experiment_adapter import ExperimentAdapter

        adapter = (
            shared.RetrievalOnlyAdapter() if args.retrieval_only else ExperimentAdapter(output_dir / "adapter_traces")
        )
        pipeline = ConditionDPipeline.from_defaults(
            gguf_path=args.gguf_path,
            tokenizer_binary=args.tokenizer_binary,
            adapter=adapter,
            trace_dir=output_dir / "retrieval_traces",
        )
        git = git_state(ROOT)
        manifest = build_run_manifest_d(
            experiment_id=experiment_id, split=args.split, dataset_sha256=dataset_info["sha256"],
            git_commit=git["commit"],
            model_digest=None if args.retrieval_only else verified_model_digest(),
            parameters=shared.experimental_parameters(pipeline), retrieval_only=args.retrieval_only,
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
            "retrieval_only": args.retrieval_only,
            "git": git,
            "pipeline": pipeline.static_description(),
            "finished_utc": datetime.now(timezone.utc).isoformat(),
            "wall_seconds": round(time.perf_counter() - started, 3),
            "aggregates": aggregate_rows(selected, rows),
        }
        if ct is not None:
            summary["metrics"] = score_rows(selected, rows, ct)
        (output_dir / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    except RunnerError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"experiment_id": experiment_id, "output_dir": str(output_dir),
                      "queries_run": len(selected), "complete": not partial,
                      "failed_calls": summary.get("metrics", {}).get("failed_calls")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
