#!/usr/bin/env python3
"""Reproducible runner of RIFT condition B (shared Dense retrieval) on the official evaluation queries.

Official command (150 validation queries), from the repository root, with Ollama serving the pinned
model and the frozen GGUF available::

    RIFT_GGUF_PATH="/path/to/model-Q4_K_M.gguf" \\
    var/venv-c/bin/python -m scripts.run_condition_b_validation \\
        --split validation --source-root /path/to/technique-ia-tp

The contract is the one of ``scripts/run_condition_c_validation.py``: same evaluation views and
pinned SHA-256, same official CoalitionTravel scorer, same frozen generation, prompt and schema, same
adapter, same run manifest and ``--resume`` guard, same ``json_valid_rate`` rule (only ``ok`` and
``schema_invalid`` produced JSON). Only the retrieval differs: Dense Top 20, no BM25, no fusion.

Reuse and duplication, stated precisely: the shared helpers are imported from the condition C runner
(loading and selection of the queries, scorer, run manifest, resume guard, model digest check, latency
summary, retrieval-only adapter). The execution flow is NOT shared: ``outcome_row``, ``run_queries``,
``aggregate_rows``, ``build_parser`` and ``main`` are adapted copies of their condition C counterparts,
because those hard-code condition C and the condition C runner is protected. A later fix to the
execution flow of one runner must therefore be applied to the other one by hand.

* The frozen Dense/packing parameters are not options of this script and cannot be tuned here.
  ``--split test`` additionally requires ``--confirm-final-test``: the test split is read once, only
  after the pipeline is stable, and never used to choose anything.
* Technical failures are recorded per query and counted; they are never removed from the scores.
* Queries run strictly sequentially. Results go to ``runs/condition_b/<experiment_id>/``.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from scripts import run_condition_c_validation as shared
from scripts.run_condition_c_validation import (
    ENV_SOURCE_ROOT,
    EVAL_FILES,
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
CONDITION = "B"
COMPONENTS = ("dense", "packing", "adapter", "total")


def build_run_manifest_b(*, runtime: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
    """The shared manifest, identified as condition B (every identity field is the shared contract).

    Besides the compared identity fields it records, for the reader only, the execution date, the
    environment versions and the prompt, schema and corpus hashes that are also part of ``parameters``.
    Those extra fields are never compared on ``--resume`` (the hash of ``parameters`` covers the hashes;
    dates and environment legitimately differ between sessions).
    """
    manifest = shared.build_run_manifest(**kwargs)
    manifest["condition"] = CONDITION
    parameters = kwargs["parameters"]
    manifest["created_utc"] = datetime.now(timezone.utc).isoformat()
    manifest["runtime"] = runtime
    manifest["system_prompt_sha256"] = parameters.get("system_prompt_sha256")
    manifest["output_schema_sha256"] = parameters.get("output_schema_sha256")
    manifest["corpus_sha256"] = (parameters.get("pipeline") or {}).get("corpus_sha256")
    return manifest


def outcome_row(record: dict[str, Any], result: Any = None, error: Exception | None = None) -> dict[str, Any]:
    """One result line per query. It holds no corpus gold and no serialized demonstration text."""
    row: dict[str, Any] = {"id": record["id"], "reference_date": record["reference_date"]}
    if error is not None:
        row.update(
            {
                "error": f"condition_b_{getattr(error, 'stage', 'unknown')}_error",
                "error_detail": str(error),
                "adapter_status": None,
                "schema_valid": False,
                "parsed_output": None,
            }
        )
        return row
    adapter_trace, trace = result.adapter_trace, result.retrieval_trace
    status = getattr(adapter_trace, "status", None)
    ok = status == "ok" and getattr(adapter_trace, "schema_valid", False)
    row.update(
        {
            "error": None if ok or status == "skipped" else f"adapter_{status}",
            "adapter_status": status,
            "schema_valid": bool(getattr(adapter_trace, "schema_valid", False)),
            "validation_errors": list(getattr(adapter_trace, "validation_errors", []) or []),
            "parsed_output": getattr(adapter_trace, "parsed_output", None) if ok else None,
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
    """Latency and retrieval/packing statistics (independent of the scorer)."""
    selected = [rows[r["id"]] for r in records]
    measured = [row for row in selected if row.get("latency_ms")]
    latency = {
        component: latency_summary(
            [row["latency_ms"][component] for row in measured if component in row["latency_ms"]]
        )
        for component in COMPONENTS
    }
    packing = [row for row in selected if "accepted_ids" in row]
    return {
        "latency": latency,
        "queries_with_error": sum(row.get("error") is not None for row in selected),
        "retrieval": {
            "queries_with_empty_dense": sum(row.get("dense_hits") == 0 for row in packing),
            "mean_accepted_demos": statistics.fmean([len(r["accepted_ids"]) for r in packing]) if packing else None,
            "queries_with_skipped_demos": sum(bool(r["skipped_ids"]) for r in packing),
            "mean_demo_tokens": statistics.fmean([r["demo_token_count"] for r in packing]) if packing else None,
            "max_demo_tokens": max((r["demo_token_count"] for r in packing), default=None),
        },
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--split", choices=sorted(EVAL_FILES), required=True)
    parser.add_argument("--source-root", type=Path, default=os.environ.get(ENV_SOURCE_ROOT),
                        help=f"CoalitionTravel checkout (or set {ENV_SOURCE_ROOT})")
    parser.add_argument("--experiment-id")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--resume", action="store_true", help="continue an interrupted run of the same output dir")
    parser.add_argument("--limit", type=int, help="first N queries only (smoke runs; the summary is marked partial)")
    parser.add_argument("--ids", nargs="+", help="only these query ids (smoke runs)")
    parser.add_argument("--retrieval-only", action="store_true",
                        help="run retrieval and packing but do not call the model; no extraction scores")
    parser.add_argument("--confirm-final-test", action="store_true",
                        help="required for --split test: the final test split is read only once, after stabilization")
    parser.add_argument("--gguf-path", type=Path)
    parser.add_argument("--tokenizer-binary", type=Path)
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
        experiment_id = args.experiment_id or f"condition-b-{args.split}-{stamp}"
        output_dir = (args.output_dir or ROOT / "runs" / "condition_b" / experiment_id).resolve()
        ct = None if args.retrieval_only else load_coalitiontravel(source_root)

        from scripts.dense_retrieval import ConditionBPipeline
        from scripts.experiment_adapter import ExperimentAdapter

        adapter = (
            shared.RetrievalOnlyAdapter() if args.retrieval_only else ExperimentAdapter(output_dir / "adapter_traces")
        )
        pipeline = ConditionBPipeline.from_defaults(
            gguf_path=args.gguf_path,
            tokenizer_binary=args.tokenizer_binary,
            adapter=adapter,
            trace_dir=output_dir / "retrieval_traces",
        )
        git = git_state(ROOT)
        manifest = build_run_manifest_b(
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
