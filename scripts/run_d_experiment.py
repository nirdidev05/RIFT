#!/usr/bin/env python3
"""Orchestrator of the complementary experiment D versus B (single evaluation on the validation split).

Decisions it implements (team): the historical A/B/C benchmark is untouched; D is evaluated ONCE on the 150 validation
queries with B as baseline (``D = B + Guard``); ``d-guard-7`` is frozen BEFORE any evaluation; no adjustment after the
results; the test split stays closed.

Commands (from the repository root)::

    python -m scripts.run_d_experiment freeze            # write D_FREEZE.json (only before the evaluation starts)
    python -m scripts.run_d_experiment verify            # check every frozen SHA-256 and the B baseline (no inference)
    python -m scripts.run_d_experiment run --confirm-single-evaluation --source-root ... --gguf-path ...
    python -m scripts.run_d_experiment analyze --source-root ...   # B versus D, separate statistical family

``run`` is the ONLY command that calls the model. It needs ``--confirm-single-evaluation``, a valid freeze, a clean Git
tree (so the run is identified by a commit), a passing static preflight, and an empty evaluation registry: a second
evaluation is refused. It runs the D runner through ``run_protocol.run_child``, i.e. under the same two guards as the
B run it is compared with (test split forbidden, ``num_ctx`` 4096 and ``num_predict`` 1024 enforced and logged).
Nothing here modifies the A/B/C protocol, its registry or its consolidation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

from scripts import d_vs_b_analysis as analysis
from scripts import protocol_common as common

ROOT = Path(__file__).resolve().parents[1]
FREEZE_PATH = ROOT / "D_FREEZE.json"
REGISTRY_PATH = ROOT / "runs" / "d_experiment" / "registry.jsonl"
EXPERIMENT_ID = "rift-d-vs-b-validation-1"
OUTPUT_DIR = ROOT / "runs" / "condition_d" / EXPERIMENT_ID
COMPARISON_DIR = ROOT / "runs" / "comparison_d" / EXPERIMENT_ID
B_BASELINE_DIR = ROOT / "runs" / "condition_b" / "rift-official-20261220-b"
COMPONENTS = (
    "rift_d/__init__.py", "rift_d/guard.py", "rift_d/corpus_loader.py", "rift_d/perturbations.py", "rift_d/gold_pass.py",
    "scripts/condition_d_pipeline.py", "scripts/condition_d_metrics.py", "scripts/run_condition_d_validation.py",
    "scripts/evaluate_guard_validation.py", "scripts/preflight_condition_d.py", "scripts/d_vs_b_analysis.py",
    "scripts/run_d_experiment.py", "tests/data/protected_abc_sha256.json",
)
BASELINE_FILES = ("run_manifest.json", "results.jsonl", "context_checks.jsonl")
RULES = (
    "d-guard-7 is frozen: its SHA-256 below is the only Guard that may be evaluated",
    "ONE evaluation of D on the 150 validation queries; a second evaluation is refused by the registry",
    "no rule, threshold, prompt or parameter is adjusted after the results are observed",
    "primary comparison: B versus D, exact match, McNemar exact, family of one test (scripts/d_vs_b_analysis.py)",
    "the A/B/C family, its Holm correction and its consolidation are not modified or recomputed",
    "the test split is closed: no read, no run, no tuning",
)


class ExperimentError(RuntimeError):
    """A precondition of the D experiment is not met."""


def lf_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _baseline_identity(b_dir: Path) -> dict[str, Any]:
    missing = [n for n in BASELINE_FILES if not (b_dir / n).is_file()]
    if missing:
        raise ExperimentError(f"the B baseline run lacks {missing} in {b_dir}")
    manifest = json.loads((b_dir / "run_manifest.json").read_text(encoding="utf-8"))
    return {"run_dir": str(b_dir.relative_to(ROOT)) if b_dir.is_relative_to(ROOT) else str(b_dir),
            "experiment_id": manifest.get("experiment_id"), "condition": manifest.get("condition"),
            "model_digest": manifest.get("model_digest"), "dataset_sha256": manifest.get("dataset_sha256"),
            "git_commit": manifest.get("git_commit"), "files_sha256": {n: lf_sha256(b_dir / n) for n in BASELINE_FILES}}


def build_freeze(root: Path = ROOT, b_dir: Path = B_BASELINE_DIR) -> dict[str, Any]:
    from rift_d import guard
    from scripts import experiment_adapter, model_setup, protocol_context

    baseline = _baseline_identity(b_dir)
    manifest = json.loads((b_dir / "run_manifest.json").read_text(encoding="utf-8"))
    parameters = manifest["parameters"]
    return {
        "freeze_version": 1,
        "family": analysis.FAMILY_ID,
        "experiment_id": EXPERIMENT_ID,
        "guard": guard.guard_identity(),
        "components_sha256": {p: lf_sha256(root / p) for p in COMPONENTS},
        "frozen_configuration": {
            "base_condition": "B", "retrieval": "shared Dense E5 Top 20, identical to B (subclass, nothing overridden)",
            "model_name": parameters["model_name"], "model_digest": manifest["model_digest"],
            "generation": parameters["generation"], "prompt_version": parameters["prompt_version"],
            "system_prompt_sha256": parameters["system_prompt_sha256"], "output_schema_sha256": parameters["output_schema_sha256"],
            "corpus_sha256": parameters["pipeline"]["corpus_sha256"], "dataset_sha256": manifest["dataset_sha256"],
            "context": protocol_context.context_configuration(), "split": "validation", "queries": 150,
            "bootstrap": {"replications": analysis.REPLICATIONS, "seed": analysis.SEED},
        },
        "code_constants_checked": {"adapter_prompt_sha256": experiment_adapter.SYSTEM_PROMPT_SHA256,
                                   "model_manifest_ollama_name": model_setup.MANIFEST["ollama_name"]},
        "baseline_B": baseline,
        "evaluation_rules": list(RULES),
        "independence": analysis.INDEPENDENCE_STATEMENT,
        "git_head_at_freeze": common.git_info(root).get("commit"),
        "note": "The components are frozen by content (SHA-256). Re-freezing is allowed only while the registry has no "
                "'run_started' entry, and the Guard SHA-256 must stay the frozen one.",
    }


def verify_freeze(freeze: Mapping[str, Any], root: Path = ROOT, b_dir: Path = B_BASELINE_DIR) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    from rift_d import guard

    check("freeze file is for this family", freeze.get("family") == analysis.FAMILY_ID, str(freeze.get("family")))
    identity = guard.guard_identity()
    check("Guard SHA-256 = frozen Guard", identity == freeze.get("guard"), f"{identity['guard_version']} {identity['guard_sha256']}")
    for path, digest in (freeze.get("components_sha256") or {}).items():
        target = root / path
        check(f"component unchanged: {path}", target.is_file() and lf_sha256(target) == digest, digest[:16])
    check("every required component is frozen", set(COMPONENTS) <= set(freeze.get("components_sha256") or {}), "")
    baseline = freeze.get("baseline_B") or {}
    for name, digest in (baseline.get("files_sha256") or {}).items():
        target = b_dir / name
        check(f"B baseline unchanged: {name}", target.is_file() and lf_sha256(target) == digest, digest[:16])
    check("B baseline files are all pinned", set(BASELINE_FILES) <= set(baseline.get("files_sha256") or {}), "")
    return checks


def _load_freeze(path: Path = FREEZE_PATH) -> dict[str, Any]:
    if not path.is_file():
        raise ExperimentError(f"{path.name} is missing: run `freeze` first")
    return json.loads(path.read_text(encoding="utf-8"))


def _registry_started(registry: Path) -> list[dict[str, Any]]:
    if not registry.is_file():
        return []
    return [e for e in common.registry_read(registry) if e["payload"].get("event") == "run_started"]


def command_freeze(args) -> int:
    if _registry_started(args.registry):
        raise ExperimentError("the evaluation has started: the freeze can no longer be rewritten")
    new = build_freeze(ROOT, args.baseline)
    if args.freeze.is_file():
        old = _load_freeze(args.freeze)
        if old.get("guard") != new["guard"]:
            raise ExperimentError("the Guard differs from the frozen one: d-guard-7 may not change")
    common.write_json_atomic(args.freeze, new)
    common.registry_append(args.registry, {"event": "freeze_written", "freeze_sha256": lf_sha256(args.freeze),
                                           "guard_sha256": new["guard"]["guard_sha256"]})
    print(json.dumps({"freeze": str(args.freeze), "freeze_sha256": lf_sha256(args.freeze), "guard": new["guard"]}, indent=2))
    return 0


def command_verify(args) -> int:
    checks = verify_freeze(_load_freeze(args.freeze), ROOT, args.baseline)
    failed = [c for c in checks if not c["ok"]]
    print(json.dumps({"ok": not failed, "checks": len(checks), "failed": failed}, indent=2))
    return 0 if not failed else 1


def command_run(args) -> int:
    if not args.confirm_single_evaluation:
        raise ExperimentError("pass --confirm-single-evaluation: D is evaluated once and never adjusted afterwards")
    freeze = _load_freeze(args.freeze)
    failed = [c for c in verify_freeze(freeze, ROOT, args.baseline) if not c["ok"]]
    if failed:
        raise ExperimentError(f"the freeze does not verify: {[c['check'] for c in failed]}")
    if args.resume:
        started = _registry_started(args.registry)
        if not started or started[-1]["payload"].get("freeze_sha256") != lf_sha256(args.freeze):
            raise ExperimentError("--resume needs the interrupted run of THIS freeze")
    elif _registry_started(args.registry):
        raise ExperimentError("an evaluation of D was already started: a second evaluation is refused")
    dirty = common.dirty_files(ROOT)
    if dirty:
        raise ExperimentError("the Git tree is not clean (commit first so the run is identified by a commit): " + "; ".join(dirty[:5]))
    from scripts import preflight_condition_d

    report = preflight_condition_d.run(gguf_path=args.gguf_path, check_gguf_hash=True)
    if not report["ok"]:
        raise ExperimentError("the static preflight of D fails")
    common.registry_append(args.registry, {"event": "run_started", "freeze_sha256": lf_sha256(args.freeze),
                                           "output_dir": str(args.output_dir), "git": common.git_info(ROOT), "resume": bool(args.resume)})
    from scripts import run_condition_d_validation, run_protocol

    argv = ["--split", "validation", "--source-root", str(args.source_root), "--output-dir", str(args.output_dir),
            "--experiment-id", EXPERIMENT_ID] + (["--resume"] if args.resume else [])
    if args.gguf_path:
        argv += ["--gguf-path", str(args.gguf_path)]
    code = run_protocol.run_child("D", argv, simulated=False, gguf_path=args.gguf_path, tokenizer_binary=args.tokenizer_binary,
                                  main=run_condition_d_validation.main)
    results = args.output_dir / "results.jsonl"
    common.registry_append(args.registry, {"event": "run_finished" if code == 0 else "run_failed", "exit_code": code,
                                           "results_sha256": lf_sha256(results) if results.is_file() else None,
                                           "manifest_sha256": lf_sha256(args.output_dir / "run_manifest.json") if (args.output_dir / "run_manifest.json").is_file() else None})
    return code


def command_analyze(args) -> int:
    from scripts import protocol_consolidate as consolidate
    from scripts import run_condition_c_validation as shared

    freeze = _load_freeze(args.freeze)
    failed = [c for c in verify_freeze(freeze, ROOT, args.baseline) if not c["ok"]]
    if failed:
        raise ExperimentError(f"the freeze does not verify: {[c['check'] for c in failed]}")
    events = [e["payload"] for e in common.registry_read(args.registry)]
    finished = [e for e in events if e.get("event") == "run_finished"]
    if len([e for e in events if e.get("event") == "run_started"]) != 1 or not finished:
        raise ExperimentError("the registry must hold exactly one started and one finished evaluation")
    if finished[-1]["results_sha256"] != lf_sha256(args.output_dir / "results.jsonl"):
        raise ExperimentError("results.jsonl changed after the run was registered")
    with common.forbid_test_split():
        records, _info = shared.load_eval_records(args.source_root.resolve(), "validation")
        ct = shared.load_coalitiontravel(args.source_root.resolve())
        result = analysis.analyze(consolidate.load_run(args.baseline), consolidate.load_run(args.output_dir), records,
                                  consolidate.make_official_scorer(ct))
    result["freeze_sha256"] = lf_sha256(args.freeze)
    result["registry_head"] = common.registry_head(args.registry)
    analysis.write_outputs(result, args.comparison_dir)
    print(json.dumps({"comparison_dir": str(args.comparison_dir), "p_value": result["primary"]["p_value"]}, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name, handler in (("freeze", command_freeze), ("verify", command_verify), ("run", command_run), ("analyze", command_analyze)):
        p = sub.add_parser(name)
        p.set_defaults(handler=handler)
        p.add_argument("--freeze", type=Path, default=FREEZE_PATH)
        p.add_argument("--registry", type=Path, default=REGISTRY_PATH)
        p.add_argument("--baseline", type=Path, default=B_BASELINE_DIR, help="run directory of the historical B baseline")
        if name in ("run", "analyze"):
            p.add_argument("--source-root", type=Path, required=True)
            p.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
        if name == "run":
            p.add_argument("--confirm-single-evaluation", action="store_true")
            p.add_argument("--resume", action="store_true")
            p.add_argument("--gguf-path", type=Path)
            p.add_argument("--tokenizer-binary", type=Path)
        if name == "analyze":
            p.add_argument("--comparison-dir", type=Path, default=COMPARISON_DIR)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except (ExperimentError, analysis.AnalysisError, common.RegistryError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
