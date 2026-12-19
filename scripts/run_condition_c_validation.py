#!/usr/bin/env python3
"""Reproducible runner of RIFT condition C on the official evaluation queries.

Official command (150 validation queries), from the repository root, with Ollama serving the pinned
model and the frozen GGUF available::

    RIFT_GGUF_PATH="/path/to/model-Q4_K_M.gguf" \\
    var/venv-c/bin/python -m scripts.run_condition_c_validation \\
        --split validation --source-root /path/to/technique-ia-tp

* The queries are the CoalitionTravel v0.2.1 evaluation views (``eval_validation.jsonl``,
  ``eval_test.jsonl``). Their SHA-256 must equal the value pinned in the RIFT corpus manifest.
* The frozen BM25/RRF/Dense/packing parameters are not options of this script and cannot be tuned
  here. ``--split test`` additionally requires ``--confirm-final-test``: the test split is read once,
  only after the pipeline is stable, and never used to choose anything.
* Scoring reuses the official CoalitionTravel scorer (``score_extractions``, status validation) so the
  same references and the same comparison rules apply to every condition. The extraction is raw
  (no deterministic grounding), like the other arms.
* Technical failures (provider, schema, tokenizer, retrieval...) are recorded per query and counted;
  they are never removed from the scores.
* Retrieval-only metrics such as Precision@K, Recall@K or nDCG are NOT computed: the corpus holds
  training examples, not independent relevance judgements for these queries.
* Queries run strictly sequentially (no parallelism) so latencies are not mixed with load effects.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import statistics
import subprocess
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
CORPUS_MANIFEST_PATH = ROOT / "corpus" / "annotated_examples_v0.2.1.manifest.json"
DATASET_RELATIVE_DIRECTORY = "data/finetuning/v0.2.1"
EVAL_FILES = {"validation": "eval_validation.jsonl", "test": "eval_test.jsonl"}
EXPECTED_RECORDS = {"validation": 150, "test": 300}
ENV_SOURCE_ROOT = "RIFT_COALITIONTRAVEL_ROOT"
COMPONENTS = ("dense", "bm25", "fusion", "packing", "adapter", "total")
# Adapter statuses that imply a model answer that parsed as JSON (``schema_invalid`` is parsed JSON that
# breaks the schema). Anything else, including unknown statuses and None, did not produce valid JSON.
JSON_PRODUCING_STATUSES = frozenset({"ok", "schema_invalid"})
RUN_MANIFEST_NAME = "run_manifest.json"
RUN_MANIFEST_VERSION = 1


class RunnerError(RuntimeError):
    """The run cannot start or cannot be scored; the message says why."""


# ----------------------------------------------------------------------------- inputs


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_eval_records(source_root: Path, split: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Load the official evaluation view of ``split`` after checking its pinned SHA-256."""
    if split not in EVAL_FILES:
        raise RunnerError(f"split must be one of {sorted(EVAL_FILES)}")
    manifest = json.loads(CORPUS_MANIFEST_PATH.read_text(encoding="utf-8"))
    pinned = manifest["source_splits"][split]
    path = Path(source_root) / DATASET_RELATIVE_DIRECTORY / EVAL_FILES[split]
    if not path.is_file():
        raise RunnerError(f"evaluation file missing: {path}")
    actual = sha256_file(path)
    if actual != pinned["evaluation_view_sha256"]:
        raise RunnerError(
            f"{path.name} SHA-256 mismatch: expected {pinned['evaluation_view_sha256']}, got {actual}"
        )
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise RunnerError(f"{path.name} line {number}: invalid JSON: {exc}") from exc
        for key in ("id", "text", "reference_date", "expected"):
            if key not in record:
                raise RunnerError(f"{path.name} line {number}: missing '{key}'")
        if record["id"] in seen:
            raise RunnerError(f"{path.name}: duplicate id {record['id']}")
        seen.add(record["id"])
        records.append(record)
    if len(records) != pinned["evaluation_view_records"] or len(records) != EXPECTED_RECORDS[split]:
        raise RunnerError(
            f"{path.name}: expected {pinned['evaluation_view_records']} records, got {len(records)}"
        )
    info = {
        "split": split,
        "file": f"{DATASET_RELATIVE_DIRECTORY}/{EVAL_FILES[split]}",
        "sha256": actual,
        "records": len(records),
    }
    return records, info


def select_records(
    records: Sequence[dict[str, Any]], *, limit: int | None, ids: Sequence[str] | None
) -> list[dict[str, Any]]:
    chosen = list(records)
    if ids:
        wanted = set(ids)
        unknown = wanted - {record["id"] for record in chosen}
        if unknown:
            raise RunnerError(f"unknown query ids: {sorted(unknown)}")
        chosen = [record for record in chosen if record["id"] in wanted]
    if limit is not None:
        if limit < 1:
            raise RunnerError("--limit must be positive")
        chosen = chosen[:limit]
    return chosen


# ----------------------------------------------------------------------------- execution


class RetrievalOnlyAdapter:
    """Explicit stand-in used by ``--retrieval-only``: no model is called, nothing is scored."""

    def run(self, query_text, *, experiment_id, condition, query_id, reference_date, demonstrations=None):
        return SimpleNamespace(
            status="skipped",
            prompt_hash=None,
            selected_demo_ids=[demo["example_id"] for demo in demonstrations or []],
            parsed_output=None,
            schema_valid=False,
            latency_ms=0.0,
        )


def outcome_row(record: dict[str, Any], result: Any = None, error: Exception | None = None) -> dict[str, Any]:
    """One result line per query. It holds no corpus gold and no serialized demonstration text."""
    row: dict[str, Any] = {"id": record["id"], "reference_date": record["reference_date"]}
    if error is not None:
        stage = getattr(error, "stage", "unknown")
        row.update(
            {
                "error": f"condition_c_{stage}_error",
                "error_detail": str(error),
                "adapter_status": None,
                "schema_valid": False,
                "parsed_output": None,
            }
        )
        return row
    adapter_trace, trace = result.adapter_trace, result.retrieval_trace
    ok = getattr(adapter_trace, "status", None) == "ok" and getattr(adapter_trace, "schema_valid", False)
    row.update(
        {
            "error": None
            if ok or getattr(adapter_trace, "status", None) == "skipped"
            else f"adapter_{getattr(adapter_trace, 'status', None)}",
            "adapter_status": getattr(adapter_trace, "status", None),
            "schema_valid": bool(getattr(adapter_trace, "schema_valid", False)),
            "validation_errors": list(getattr(adapter_trace, "validation_errors", []) or []),
            "parsed_output": getattr(adapter_trace, "parsed_output", None) if ok else None,
            "accepted_ids": trace["accepted_ids"],
            "skipped_ids": trace["skipped_ids"],
            "demo_token_count": trace["demo_token_count"],
            "demo_block_sha256": trace["demo_block_sha256"],
            "dense_hits": len(result.dense_hits),
            "bm25_hits": len(result.bm25_hits),
            "fused_candidates": len(result.fused),
            "latency_ms": dict(trace["latency_ms"]),
            "adapter_latency_ms": getattr(adapter_trace, "latency_ms", None),
        }
    )
    return row


def read_rows(path: Path) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                rows[row["id"]] = row
    return rows


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    """Write ``payload`` so that readers see either the old file or the complete new one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as stream:
            stream.write(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def experimental_parameters(pipeline) -> dict[str, Any]:
    """Frozen experimental configuration: generation, prompt, schema and the static pipeline description.

    The machine-dependent ``runtime`` block (interpreter, library versions) is not part of it.
    """
    from scripts import experiment_adapter, model_setup

    description = {key: value for key, value in pipeline.static_description().items() if key != "runtime"}
    schema = json.dumps(experiment_adapter.OUTPUT_SCHEMA, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return {
        "model_name": model_setup.MANIFEST["ollama_name"],
        "generation": model_setup.MANIFEST["ollama"]["generation"],
        "prompt_version": experiment_adapter.PROMPT_VERSION,
        "system_prompt_sha256": experiment_adapter.SYSTEM_PROMPT_SHA256,
        "output_schema_sha256": hashlib.sha256(schema.encode("utf-8")).hexdigest(),
        "pipeline": description,
    }


def parameters_hash(parameters: dict[str, Any]) -> str:
    canonical = json.dumps(parameters, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def verified_model_digest() -> str:
    """Digest of the model as verified by the same runtime checks the adapter performs (never assumed)."""
    from scripts import model_setup

    try:
        model_setup.check_runtime()
        digest = model_setup.verify_registered_model().get("digest")
    except model_setup.SetupError as exc:
        raise RunnerError(f"cannot verify the Ollama runtime and model identity: {exc}") from exc
    if not isinstance(digest, str) or not digest:
        raise RunnerError("Ollama did not report a digest for the registered model")
    return digest


def build_run_manifest(
    *, experiment_id: str, split: str, dataset_sha256: str, git_commit: str | None,
    model_digest: str | None, parameters: dict[str, Any], retrieval_only: bool,
) -> dict[str, Any]:
    if not git_commit:
        raise RunnerError("the Git commit cannot be determined; the run could not be identified")
    return {
        "manifest_version": RUN_MANIFEST_VERSION,
        "experiment_id": experiment_id,
        "condition": "C",
        "split": split,
        "dataset_sha256": dataset_sha256,
        "git_commit": git_commit,
        "model_digest": model_digest,
        "retrieval_only": retrieval_only,
        "parameters_sha256": parameters_hash(parameters),
        "parameters": parameters,
    }


MANIFEST_IDENTITY_FIELDS = (
    "manifest_version", "experiment_id", "condition", "split", "dataset_sha256", "git_commit",
    "model_digest", "retrieval_only", "parameters_sha256",
)


def prepare_run_manifest(output_dir: Path, expected: dict[str, Any], *, resume: bool) -> None:
    """Write the manifest of a new run, or check it before a resume. Never merge two configurations."""
    path = Path(output_dir) / RUN_MANIFEST_NAME
    results = Path(output_dir) / "results.jsonl"
    if not resume:
        if path.exists() or results.exists():
            raise RunnerError(
                f"{output_dir} already holds a run ({path.name} or results.jsonl); "
                "use --resume or another --output-dir"
            )
        write_json_atomic(path, expected)
        return
    if not path.is_file():
        raise RunnerError(f"cannot resume: {path} is missing, the identity of the existing results is unknown")
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RunnerError(f"cannot resume: {path} is unreadable: {exc}") from exc
    if not isinstance(found, dict):
        raise RunnerError(f"cannot resume: {path} is not a JSON object")
    differences = [
        f"{name}: stored {found.get(name)!r}, requested {expected.get(name)!r}"
        for name in MANIFEST_IDENTITY_FIELDS
        if found.get(name) != expected.get(name)
    ]
    if differences:
        raise RunnerError("cannot resume, the run differs from the stored manifest: " + "; ".join(differences))


def run_queries(pipeline, records, *, experiment_id: str, results_path: Path, resume: bool, log=print):
    from scripts.condition_c_pipeline import ConditionCError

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
        except ConditionCError as exc:
            row = outcome_row(record, error=exc)
        with results_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        done[record["id"]] = row
        log(f"[{index}/{len(records)}] {record['id']} {row['error'] or 'ok'}")
    return done


# ----------------------------------------------------------------------------- scoring


def load_coalitiontravel(source_root: Path) -> SimpleNamespace:
    """Import the official scorer and request contract from the CoalitionTravel checkout."""
    package_root = Path(source_root) / "Multi-Agent"
    if not (package_root / "coalition_travel" / "application" / "evaluation.py").is_file():
        raise RunnerError(f"CoalitionTravel evaluation code not found under {package_root}")
    sys.path.insert(0, str(package_root))
    try:
        from coalition_travel.application import evaluation
        from coalition_travel.application.request_contracts import TravelRequestDraft
        from coalition_travel.application.request_understanding import (
            validate_request_draft,
            with_indicative_cap,
        )
    except Exception as exc:  # pragma: no cover - depends on the interpreter's packages
        raise RunnerError(
            f"cannot import the CoalitionTravel evaluator (is pydantic>=2.8 installed?): {exc}"
        ) from exc
    return SimpleNamespace(
        score_extractions=evaluation.score_extractions,
        request_fields=tuple(evaluation.REQUEST_FIELDS),
        TravelRequestDraft=TravelRequestDraft,
        validate_request_draft=validate_request_draft,
        with_indicative_cap=with_indicative_cap,
    )


def _percentile95(values: list[float]) -> float | None:
    ordered = sorted(values)
    return ordered[math.ceil(0.95 * len(ordered)) - 1] if ordered else None


def latency_summary(values: list[float]) -> dict[str, float | None]:
    return {
        "n": len(values),
        "mean_ms": statistics.fmean(values) if values else None,
        "p50_ms": statistics.median(values) if values else None,
        "p95_ms": _percentile95(values),
    }


def score_rows(records, rows: dict[str, dict[str, Any]], ct: SimpleNamespace) -> dict[str, Any]:
    """Official metrics over ``records`` (every query counts; a failed call is a miss)."""
    statuses = ("invalid", "needs_clarification", "ready")
    labels = (*statuses, "extraction_error")
    confusion = {label: {candidate: 0 for candidate in labels} for label in labels}
    expected_drafts, predictions, errors, examples = [], [], [], []
    expected_statuses, actual_statuses = [], []
    invented = {field: 0 for field in ct.request_fields}
    invented_possible = {field: 0 for field in ct.request_fields}

    for record in records:
        row = rows[record["id"]]
        reference_date = date.fromisoformat(record["reference_date"])
        expected = ct.TravelRequestDraft.model_validate(record["expected"])
        expected_status = record.get("expected_status") or ct.validate_request_draft(
            ct.with_indicative_cap(expected), reference_date
        ).status
        prediction = None
        error = row.get("error")
        if error is None:
            try:
                prediction = ct.TravelRequestDraft.model_validate(row["parsed_output"])
            except Exception as exc:  # adapter schema accepted it but the Pydantic contract did not
                error = f"contract_validation_error: {type(exc).__name__}"
        if prediction is None:
            errors.append({"id": record["id"], "error": error})
            actual_status = "extraction_error"
        else:
            actual_status = ct.validate_request_draft(
                ct.with_indicative_cap(prediction), reference_date
            ).status
            for field in ct.request_fields:
                if getattr(expected, field) is None:
                    invented_possible[field] += 1
                    invented[field] += int(getattr(prediction, field) is not None)
        confusion[expected_status][actual_status] += 1
        expected_drafts.append(expected)
        predictions.append(prediction)
        expected_statuses.append(expected_status)
        actual_statuses.append(actual_status)
        examples.append(
            {
                "id": record["id"],
                "expected_status": expected_status,
                "actual_status": actual_status,
                "expected": expected.model_dump(mode="json"),
                "actual": prediction.model_dump(mode="json") if prediction else None,
                "error": error,
            }
        )

    metrics = ct.score_extractions(expected_drafts, predictions)

    def binary(label: str) -> dict[str, float]:
        true_positive = confusion[label][label]
        expected_positive = sum(confusion[label].values())
        predicted_positive = sum(confusion[row][label] for row in labels)
        return {
            "precision": true_positive / predicted_positive if predicted_positive else 0.0,
            "recall": true_positive / expected_positive if expected_positive else 0.0,
        }

    count = len(records)
    successful = sum(prediction is not None for prediction in predictions)
    metrics.update(
        {
            "successful_calls": successful,
            "failed_calls": count - successful,
            "json_valid_rate": sum(
                rows[r["id"]].get("adapter_status") in JSON_PRODUCING_STATUSES for r in records
            )
            / count,
            "schema_valid_rate": sum(bool(rows[r["id"]].get("schema_valid")) for r in records) / count,
            "errors": errors,
            "status_exact_match": sum(e == a for e, a in zip(expected_statuses, actual_statuses)) / count,
            "status_confusion_matrix": confusion,
            "clarification_metrics": binary("needs_clarification"),
            "invalid_request_metrics": binary("invalid"),
            "invented_value_rate": {
                "definition": (
                    "share of fields whose reference is null that the prediction fills in; a proxy "
                    "for unsupported values, not a semantic support check"
                ),
                "overall": (
                    sum(invented.values()) / sum(invented_possible.values())
                    if sum(invented_possible.values())
                    else None
                ),
                "by_field": {
                    field: (invented[field] / invented_possible[field] if invented_possible[field] else None)
                    for field in ct.request_fields
                    if invented_possible[field]
                },
            },
            "examples": examples,
        }
    )
    return metrics


def aggregate_rows(records, rows) -> dict[str, Any]:
    """Latency and retrieval/packing statistics (independent of the scorer)."""
    selected = [rows[r["id"]] for r in records]
    measured = [row for row in selected if row.get("latency_ms")]
    latency = {
        component: latency_summary([row["latency_ms"][component] for row in measured if component in row["latency_ms"]])
        for component in COMPONENTS
    }
    packing = [row for row in selected if "accepted_ids" in row]
    return {
        "latency": latency,
        "queries_with_error": sum(row.get("error") is not None for row in selected),
        "retrieval": {
            "queries_with_empty_bm25": sum(row.get("bm25_hits") == 0 for row in packing),
            "queries_with_empty_dense": sum(row.get("dense_hits") == 0 for row in packing),
            "mean_fused_candidates": statistics.fmean([r["fused_candidates"] for r in packing]) if packing else None,
            "mean_accepted_demos": statistics.fmean([len(r["accepted_ids"]) for r in packing]) if packing else None,
            "queries_with_skipped_demos": sum(bool(r["skipped_ids"]) for r in packing),
            "mean_demo_tokens": statistics.fmean([r["demo_token_count"] for r in packing]) if packing else None,
            "max_demo_tokens": max((r["demo_token_count"] for r in packing), default=None),
        },
    }


# ----------------------------------------------------------------------------- command line


def git_state(root: Path) -> dict[str, Any]:
    def run(*args: str) -> str:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout.strip()

    try:
        return {"commit": run("rev-parse", "HEAD"), "dirty": bool(run("status", "--porcelain"))}
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "dirty": None}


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
                        help="run retrieval, fusion and packing but do not call the model; no extraction scores")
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
        experiment_id = args.experiment_id or f"condition-c-{args.split}-{stamp}"
        output_dir = (args.output_dir or ROOT / "runs" / "condition_c" / experiment_id).resolve()
        ct = None if args.retrieval_only else load_coalitiontravel(source_root)

        from scripts.condition_c_pipeline import ConditionCPipeline
        from scripts.experiment_adapter import ExperimentAdapter

        adapter = RetrievalOnlyAdapter() if args.retrieval_only else ExperimentAdapter(output_dir / "adapter_traces")
        pipeline = ConditionCPipeline.from_defaults(
            gguf_path=args.gguf_path,
            tokenizer_binary=args.tokenizer_binary,
            adapter=adapter,
            trace_dir=output_dir / "retrieval_traces",
        )
        git = git_state(ROOT)
        manifest = build_run_manifest(
            experiment_id=experiment_id, split=args.split, dataset_sha256=dataset_info["sha256"],
            git_commit=git["commit"],
            model_digest=None if args.retrieval_only else verified_model_digest(),
            parameters=experimental_parameters(pipeline), retrieval_only=args.retrieval_only,
        )
        prepare_run_manifest(output_dir, manifest, resume=args.resume)
        started = time.perf_counter()
        rows = run_queries(
            pipeline, selected, experiment_id=experiment_id,
            results_path=output_dir / "results.jsonl", resume=args.resume,
        )
        summary: dict[str, Any] = {
            "experiment_id": experiment_id,
            "condition": "C",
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
