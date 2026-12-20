#!/usr/bin/env python3
"""Orchestrator of the complementary experiment D versus B (single evaluation on the validation split).

Decisions it implements (team): the historical A/B/C benchmark is untouched; D is evaluated ONCE on the 150 validation
queries with B as baseline (``D = B + Guard``); ``d-guard-7`` is frozen BEFORE any evaluation; no adjustment after the
results; the test split stays closed.

Commands (from the repository root)::

    python -m scripts.run_d_experiment freeze [--file-only]   # write D_FREEZE.json, archive the previous one, register it
    python -m scripts.run_d_experiment register          # register a freeze written with --file-only
    python -m scripts.run_d_experiment verify            # check every frozen SHA-256, the B baseline, the registry (no inference)
    python -m scripts.run_d_experiment recover --confirm-recovery --reason "..."   # explicit repair after an interrupted write
    python -m scripts.run_d_experiment run --confirm-single-evaluation --source-root ... --gguf-path ... \
        [--resume | --restart-from-zero]
    python -m scripts.run_d_experiment analyze --source-root ...   # B versus D, separate statistical family

Every command that writes takes the process lock (``runs/d_experiment/lock``). ``run`` is the ONLY command that calls the
model. It needs ``--confirm-single-evaluation``, a valid and registered freeze, a clean Git tree (so the run is
identified by a commit), a passing static preflight and a registry in state ``frozen`` (or ``started``/``interrupted`` for
``--resume``/``--restart-from-zero``): a second evaluation is refused, and after ``run_finished`` everything is refused.
``run_finished`` is written only if the 150 expected, distinct, valid results exist; otherwise ``run_interrupted`` is. It runs the D runner through ``run_protocol.run_child``, i.e. under the same two guards as the
B run it is compared with (test split forbidden, ``num_ctx`` 4096 and ``num_predict`` 1024 enforced and logged).
Nothing here modifies the A/B/C protocol, its registry or its consolidation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Mapping, Sequence

from scripts import d_experiment_state as state
from scripts import d_vs_b_analysis as analysis
from scripts import protocol_common as common
from scripts.d_experiment_state import ExperimentError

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
    "scripts/run_d_experiment.py", "scripts/d_experiment_state.py", "tests/data/protected_abc_sha256.json",
)
FREEZE_VERSION = 3
QUERIES = 150
DEFAULT_ANCHOR_DIR = Path(os.environ.get("RIFT_D_ANCHOR_DIR") or Path.home() / ".rift_d_anchors")
BASELINE_FILES = ("run_manifest.json", "results.jsonl", "context_checks.jsonl")
RULES = (
    "d-guard-7 is frozen: its SHA-256 below is the only Guard that may be evaluated",
    "ONE evaluation of D on the 150 validation queries; a second evaluation is refused by the registry",
    "no rule, threshold, prompt or parameter is adjusted after the results are observed",
    "primary comparison: B versus D, exact match, McNemar exact, family of one test (scripts/d_vs_b_analysis.py)",
    "the A/B/C family, its Holm correction and its consolidation are not modified or recomputed",
    "the test split is closed: no read, no run, no tuning",
    "registry protocol d-registry-3: write-ahead anchors, explicit recovery, process lock; after run_finished no run and no "
    "--resume is ever accepted; run_finished needs exactly the 150 expected, distinct, valid results "
    "(see scripts/d_experiment_state.py)",
)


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


def configuration_sha256(freeze: Mapping[str, Any]) -> str:
    """Identity of the whole experimental configuration (Guard, components, parameters, baseline pins, rules, registry
    protocol). It does not contain the history fields (``supersedes``, ``git_head_at_freeze``)."""
    body = {k: freeze.get(k) for k in ("freeze_version", "family", "experiment_id", "guard", "components_sha256",
                                       "frozen_configuration", "evaluation_rules", "independence")}
    body["baseline_B_files_sha256"] = (freeze.get("baseline_B") or {}).get("files_sha256")
    body["registry_protocol"] = state.PROTOCOL
    return common.sha256_bytes(common.canonical_json(body))


def build_freeze(root: Path = ROOT, b_dir: Path = B_BASELINE_DIR, supersedes: Mapping[str, Any] | None = None) -> dict[str, Any]:
    from rift_d import guard
    from scripts import experiment_adapter, model_setup, protocol_context

    baseline = _baseline_identity(b_dir)
    manifest = json.loads((b_dir / "run_manifest.json").read_text(encoding="utf-8"))
    parameters = manifest["parameters"]
    freeze = {
        "freeze_version": FREEZE_VERSION,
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
        "registry_protocol": state.PROTOCOL,
    }
    if supersedes:
        freeze["supersedes"] = dict(supersedes)
    freeze["configuration_sha256"] = configuration_sha256(freeze)
    return freeze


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
    check("configuration_sha256 is consistent", freeze.get("configuration_sha256") == configuration_sha256(freeze),
          str(freeze.get("configuration_sha256"))[:16])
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


def _anchors(args) -> list[Path]:
    return state.anchor_paths(args.registry, args.anchor_dir, EXPERIMENT_ID)


def _integrity(args, freeze: Mapping[str, Any] | None = None, *, allow_soft: bool = False):
    """Registry + anchors checked (a crash-explainable disagreement is refused until ``recover``); when a freeze is given
    it must be the registered one. ``--expected-registry-head`` may be any hash of the chain; a historical one needs
    ``--allow-historical-head``. Returns (entries, info)."""
    entries, info = state.check_integrity(
        args.registry, _anchors(args), EXPERIMENT_ID, expected_head=getattr(args, "expected_registry_head", None),
        allow_historical_head=bool(getattr(args, "allow_historical_head", False)), allow_soft=allow_soft)
    if freeze is not None and info["state"] != "unfrozen":
        registered = info["freeze"]
        if (registered.get("freeze_sha256") != lf_sha256(args.freeze)
                or registered.get("guard_sha256") != freeze.get("guard", {}).get("guard_sha256")
                or registered.get("configuration_sha256") != freeze.get("configuration_sha256")):
            raise ExperimentError("the freeze file differs from the freeze registered in the registry (configuration or Guard "
                                  "changed; after a deliberate re-freeze with --file-only, run `register`)")
    return entries, info


def _dirty(root: Path = ROOT) -> list[str]:
    """Git changes that make the tree unfit. Offline diagnostics under results/d/ (not code, not read by the run) are
    ignored, exactly like .DS_Store and runs/ outputs are by ``common.dirty_files``."""
    return [line for line in common.dirty_files(root) if not line[3:].strip().strip('"').startswith("results/d/")]


def _attempt_traces(directory: Path | None) -> list[str]:
    """Names found in an output directory: any of them is the trace of an earlier attempt."""
    if directory is None or not Path(directory).is_dir():
        return []
    return sorted(p.name for p in Path(directory).iterdir())


# --------------------------------------------------------------------------- results: strict reading, recovery, validation

REQUIRED_ROW_KEYS = ("id", "reference_date", "error", "adapter_status", "schema_valid", "parsed_output", "guard_applied")


def _parse_row(raw: bytes, path: Path, number: int) -> dict[str, Any]:
    try:
        row = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ExperimentError(f"{path.name}:{number}: not valid JSON ({exc.__class__.__name__})") from exc
    if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"]:
        raise ExperimentError(f"{path.name}:{number}: not a result object with a string id")
    return row


def read_results(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Strict read of ``results.jsonl``. Corruption in the middle raises. An unterminated FINAL line is returned as
    ``torn`` (``partial``: unparsable; ``unterminated_valid``: a whole row missing its newline), never as a result."""
    path = Path(path)
    data = path.read_bytes()
    if not data:
        return [], None
    *complete, tail = data.split(b"\n")
    rows = [_parse_row(raw, path, number) for number, raw in enumerate(complete, start=1)]
    torn = None
    if tail:
        try:
            _parse_row(tail, path, len(rows) + 1)
            torn = {"kind": "unterminated_valid", "bytes": tail}
        except ExperimentError:
            torn = {"kind": "partial", "bytes": tail}
    return rows, torn


def plan_tail_recovery(path: Path) -> dict[str, Any] | None:
    """What a controlled recovery of an incomplete final line would do (no write). ``None`` if the file is clean."""
    path = Path(path)
    if not path.is_file():
        return None
    _rows, torn = read_results(path)
    if torn is None:
        return None
    tail = torn["bytes"]
    digest = hashlib.sha256(tail).hexdigest()
    plan = {"kind": torn["kind"], "tail_bytes": len(tail), "tail_sha256": digest,
            "keep_bytes": path.stat().st_size - len(tail)}
    if torn["kind"] == "partial":
        plan["quarantine_file"] = f"{path.name}.tail-{digest[:12]}"
    return plan


def apply_tail_recovery(path: Path, plan: Mapping[str, Any]) -> None:
    """Quarantine the partial bytes (never lost), then cut the file back to its valid prefix. Idempotent and verified."""
    path = Path(path)
    data = path.read_bytes()
    tail = data[plan["keep_bytes"]:]
    if hashlib.sha256(tail).hexdigest() != plan["tail_sha256"] or len(tail) != plan["tail_bytes"]:
        raise ExperimentError("the end of results.jsonl is not the one that was planned for recovery: refused")
    if plan["kind"] == "unterminated_valid":
        with path.open("ab") as stream:
            stream.write(b"\n")
            stream.flush()
            os.fsync(stream.fileno())
    else:
        quarantine = path.with_name(plan["quarantine_file"])
        if quarantine.exists() and quarantine.read_bytes() != tail:
            raise ExperimentError(f"{quarantine.name} exists with other bytes: the quarantine is never overwritten")
        if not quarantine.exists():
            with quarantine.open("wb") as stream:
                stream.write(tail)
                stream.flush()
                os.fsync(stream.fileno())
        with path.open("r+b") as stream:
            stream.truncate(plan["keep_bytes"])
            stream.flush()
            os.fsync(stream.fileno())
    rows, torn = read_results(path)
    if torn is not None:
        raise ExperimentError("results.jsonl still ends with an incomplete line after the recovery")


def _row_problem(row: Mapping[str, Any]) -> str | None:
    missing = [k for k in REQUIRED_ROW_KEYS if k not in row]
    if missing:
        return f"{row.get('id')}: missing fields {missing}"
    if row["error"] is not None and not isinstance(row["error"], str):
        return f"{row['id']}: error is neither null nor text"
    if not isinstance(row["guard_applied"], bool):
        return f"{row['id']}: guard_applied is not a boolean"
    if row["parsed_output"] is not None and not isinstance(row["parsed_output"], dict):
        return f"{row['id']}: parsed_output is neither an object nor null"
    if row["error"] is None and row["guard_applied"] and not isinstance(row["parsed_output"], dict):
        return f"{row['id']}: the Guard was applied but there is no output"
    return None


def results_problems(output_dir: Path, expected_ids: Sequence[str], *, final: bool) -> list[str]:
    """Every reason why the results cannot be (``final``) or cannot yet be built upon (resume) as an evaluation."""
    path = Path(output_dir) / "results.jsonl"
    if not path.is_file():
        return ["results.jsonl is missing"]
    try:
        rows, torn = read_results(path)
    except ExperimentError as exc:
        return [str(exc)]
    problems: list[str] = []
    if torn is not None:
        problems.append("results.jsonl ends with an incomplete line")
    ids = [r["id"] for r in rows]
    counts = Counter(ids)
    duplicated = sorted(i for i, n in counts.items() if n > 1)
    if duplicated:
        problems.append(f"{len(duplicated)} duplicated ids, e.g. {duplicated[:3]}")
    expected = set(expected_ids)
    unknown = sorted(set(ids) - expected)
    if unknown:
        problems.append(f"{len(unknown)} ids outside the validation set, e.g. {unknown[:3]}")
    invalid = [m for m in (_row_problem(r) for r in rows) if m]
    if invalid:
        problems.append(f"{len(invalid)} invalid results, e.g. {invalid[:3]}")
    if final:
        if len(expected) != QUERIES or len(set(expected_ids)) != len(expected_ids):
            problems.append(f"the expected id set is not {QUERIES} distinct ids")
        missing = sorted(expected - set(ids))
        if missing:
            problems.append(f"{len(missing)} missing ids, e.g. {missing[:3]}")
        if len(rows) != QUERIES or len(counts) != QUERIES:
            problems.append(f"{len(rows)} results and {len(counts)} distinct ids instead of {QUERIES}")
    return problems


def _expected_ids(args) -> list[str]:
    """Ids of the 150 validation queries (test split forbidden while reading)."""
    from scripts import run_condition_c_validation as shared

    with common.forbid_test_split():
        records, _info = shared.load_eval_records(Path(args.source_root).resolve(), "validation")
    ids = [r["id"] for r in records]
    if len(ids) != QUERIES or len(set(ids)) != QUERIES:
        raise ExperimentError(f"the validation set does not hold {QUERIES} distinct queries")
    return ids


def _require_real_interruption(args, freeze: Mapping[str, Any]) -> None:
    manifest_path = args.output_dir / "run_manifest.json"
    if not manifest_path.is_file():
        raise ExperimentError("--resume refused: no run_manifest.json from the interrupted run "
                              "(an interrupted run that produced nothing restarts with --restart-from-zero)")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("guard_sha256") != freeze["guard"]["guard_sha256"] or manifest.get("experiment_id") != EXPERIMENT_ID:
        raise ExperimentError("--resume refused: the interrupted run was made with another Guard or experiment")


def _clean_for_new_freeze(args, info: Mapping[str, Any]) -> None:
    if info["state"] not in ("unfrozen", "frozen"):
        raise ExperimentError("the evaluation has started: the freeze can no longer be rewritten")
    traces = _attempt_traces(getattr(args, "output_dir", None))
    if traces:
        raise ExperimentError(f"{args.output_dir} already holds traces of an earlier attempt {traces[:5]} while the registry "
                              "says no evaluation started: inconsistent state, explicit intervention required (nothing is reset)")


def command_freeze(args) -> int:
    with state.experiment_lock(args.registry):
        _, info = _integrity(args)
        _clean_for_new_freeze(args, info)
        old = _load_freeze(args.freeze) if args.freeze.is_file() else None
        supersedes = None
        if old is not None:
            supersedes = {"freeze_version": old.get("freeze_version"), "freeze_sha256": lf_sha256(args.freeze),
                          "guard_sha256": (old.get("guard") or {}).get("guard_sha256"),
                          "configuration_sha256": old.get("configuration_sha256"),
                          "git_head_at_freeze": old.get("git_head_at_freeze"),
                          "archived_as": f"{args.freeze.stem}.v{old.get('freeze_version')}.json",
                          "earlier": old.get("supersedes")}
        new = build_freeze(ROOT, args.baseline, supersedes)
        if old is not None:
            if old.get("guard") != new["guard"]:
                raise ExperimentError("the Guard differs from the frozen one: d-guard-7 may not change")
            archive = args.freeze.with_name(supersedes["archived_as"])
            if archive.exists() and lf_sha256(archive) != supersedes["freeze_sha256"]:
                raise ExperimentError(f"{archive.name} already exists with another content: the history is never overwritten")
            if not archive.exists():
                shutil.copyfile(args.freeze, archive)
        common.write_json_atomic(args.freeze, new)
        out = {"freeze": str(args.freeze), "freeze_sha256": lf_sha256(args.freeze),
               "configuration_sha256": new["configuration_sha256"], "guard": new["guard"]}
        if getattr(args, "file_only", False):
            out["registered"] = False
        else:
            entry = _register(args, new)
            out.update(registered=True, registry_head=entry["entry_sha256"])
        print(json.dumps(out, indent=2))
    return 0


def _register(args, freeze: Mapping[str, Any]) -> dict[str, Any]:
    return state.append_event(args.registry, _anchors(args), EXPERIMENT_ID,
                              {"event": "freeze_written", "freeze_sha256": lf_sha256(args.freeze),
                               "guard_sha256": freeze["guard"]["guard_sha256"],
                               "configuration_sha256": freeze["configuration_sha256"],
                               "freeze_version": freeze["freeze_version"]})


def command_register(args) -> int:
    """Append ``freeze_written`` for the freeze file now on disk (after ``freeze --file-only``)."""
    with state.experiment_lock(args.registry):
        freeze = _load_freeze(args.freeze)
        failed = [c for c in verify_freeze(freeze, ROOT, args.baseline) if not c["ok"]]
        if failed:
            raise ExperimentError(f"the freeze does not verify: {[c['check'] for c in failed]}")
        _, info = _integrity(args)
        _clean_for_new_freeze(args, info)
        if info["state"] == "frozen" and info["freeze"].get("freeze_sha256") == lf_sha256(args.freeze):
            print(json.dumps({"registered": False, "detail": "this freeze is already the registered one"}, indent=2))
            return 0
        entry = _register(args, freeze)
        print(json.dumps({"registered": True, "registry_head": entry["entry_sha256"]}, indent=2))
    return 0


def command_recover(args) -> int:
    """Explicit repair of a crash-explainable disagreement between the registry and the anchors (see d_experiment_state)."""
    with state.experiment_lock(args.registry):
        result = state.recover(args.registry, _anchors(args), EXPERIMENT_ID, confirm=args.confirm_recovery,
                               output_dir=getattr(args, "output_dir", None), reason=args.reason or "")
        print(json.dumps(result, indent=2))
    return 0


def command_verify(args) -> int:
    freeze = _load_freeze(args.freeze)
    checks = verify_freeze(freeze, ROOT, args.baseline)
    try:
        _, info = _integrity(args, freeze)
        checks.append({"check": "registry, anchors and registered freeze are consistent", "ok": True,
                       "detail": f"state={info['state']} head_position={info['head_position']}"})
    except ExperimentError as exc:
        checks.append({"check": "registry, anchors and registered freeze are consistent", "ok": False, "detail": str(exc)})
    failed = [c for c in checks if not c["ok"]]
    print(json.dumps({"ok": not failed, "checks": len(checks), "failed": failed}, indent=2))
    return 0 if not failed else 1


def command_run(args) -> int:
    if not args.confirm_single_evaluation:
        raise ExperimentError("pass --confirm-single-evaluation: D is evaluated once and never adjusted afterwards")
    with state.experiment_lock(args.registry):
        return _run_locked(args)


def _run_locked(args) -> int:
    restart = bool(getattr(args, "restart_from_zero", False))
    if args.resume and restart:
        raise ExperimentError("--resume and --restart-from-zero are exclusive")
    freeze = _load_freeze(args.freeze)
    failed = [c for c in verify_freeze(freeze, ROOT, args.baseline) if not c["ok"]]
    if failed:
        raise ExperimentError(f"the freeze does not verify: {[c['check'] for c in failed]}")
    _, info = _integrity(args, freeze)
    current = info["state"]
    if current == "finished":
        raise ExperimentError("the evaluation of D is finished: a second evaluation and --resume are refused for good")
    expected_ids = None
    tail_plan = None
    if args.resume:
        expected_ids = _expected_ids(args)
        if current not in ("started", "interrupted"):
            raise ExperimentError(f"--resume refused: nothing to resume (state: {current})")
        _require_real_interruption(args, freeze)
        tail_plan = plan_tail_recovery(args.output_dir / "results.jsonl")
        existing = results_problems(args.output_dir, expected_ids, final=False) if (args.output_dir / "results.jsonl").is_file() else []
        existing = [p for p in existing if "incomplete line" not in p]
        if existing:
            raise ExperimentError("--resume refused: the stored results are not sound: " + "; ".join(existing))
    elif restart:
        if current not in ("started", "interrupted"):
            raise ExperimentError(f"--restart-from-zero refused: nothing was started (state: {current})")
        produced = [n for n in ("run_manifest.json", "results.jsonl") if (args.output_dir / n).exists()]
        if produced:
            raise ExperimentError(f"--restart-from-zero refused: the interrupted run produced {produced}; use --resume")
    else:
        if current in ("started", "interrupted"):
            raise ExperimentError("an evaluation of D was already started: a second evaluation is refused "
                                  "(continue it with --resume, or --restart-from-zero if it produced nothing)")
        if current != "frozen":
            raise ExperimentError("no registered freeze: run `freeze` first")
        traces = _attempt_traces(args.output_dir)
        if traces:
            raise ExperimentError(f"{args.output_dir} already holds {traces[:5]} while the registry has no started run: refused")
    dirty = _dirty(ROOT)
    if dirty:
        raise ExperimentError("the Git tree is not clean (commit first so the run is identified by a commit): " + "; ".join(dirty[:5]))
    from scripts import preflight_condition_d

    report = preflight_condition_d.run(gguf_path=args.gguf_path, check_gguf_hash=True)
    if not report["ok"]:
        raise ExperimentError("the static preflight of D fails")
    if expected_ids is None:
        expected_ids = _expected_ids(args)
    registered = info["freeze"]
    payload = {"event": "run_started", "freeze_sha256": registered["freeze_sha256"], "guard_sha256": registered["guard_sha256"],
               "configuration_sha256": registered["configuration_sha256"], "output_dir": str(args.output_dir),
               "git": common.git_info(ROOT), "resume": bool(args.resume), "restart_from_zero": restart}
    if tail_plan:
        payload["tail_recovery"] = tail_plan
    start = state.append_event(args.registry, _anchors(args), EXPERIMENT_ID, payload)
    print(f"registry head after run_started: {start['entry_sha256']} (record it in the report)")
    try:
        if tail_plan:
            apply_tail_recovery(args.output_dir / "results.jsonl", tail_plan)
        from scripts import run_condition_d_validation, run_protocol

        argv = ["--split", "validation", "--source-root", str(args.source_root), "--output-dir", str(args.output_dir),
                "--experiment-id", EXPERIMENT_ID] + (["--resume"] if args.resume else [])
        if args.gguf_path:
            argv += ["--gguf-path", str(args.gguf_path)]
        code = run_protocol.run_child("D", argv, simulated=False, gguf_path=args.gguf_path, tokenizer_binary=args.tokenizer_binary,
                                      main=run_condition_d_validation.main)
    except BaseException as exc:  # an interruption is recorded, then the exception continues
        state.append_event(args.registry, _anchors(args), EXPERIMENT_ID,
                           {"event": "run_interrupted", "reason": f"{type(exc).__name__}: {exc}"})
        raise
    problems = results_problems(args.output_dir, expected_ids, final=True)
    if code != 0 or problems:
        state.append_event(args.registry, _anchors(args), EXPERIMENT_ID,
                           {"event": "run_interrupted", "exit_code": code, "problem_count": len(problems), "problems": problems[:20]})
        for problem in problems:
            print(f"results not final: {problem}", file=sys.stderr)
        return code or 1
    results = args.output_dir / "results.jsonl"
    done = state.append_event(args.registry, _anchors(args), EXPERIMENT_ID,
                              {"event": "run_finished", "exit_code": code, "freeze_sha256": registered["freeze_sha256"],
                               "result_rows": QUERIES, "distinct_ids": QUERIES, "results_sha256": lf_sha256(results),
                               "manifest_sha256": lf_sha256(args.output_dir / "run_manifest.json")})
    print(f"registry head after run_finished: {done['entry_sha256']} (record it in the report)")
    return code


def command_analyze(args) -> int:
    from scripts import protocol_consolidate as consolidate
    from scripts import run_condition_c_validation as shared

    freeze = _load_freeze(args.freeze)
    failed = [c for c in verify_freeze(freeze, ROOT, args.baseline) if not c["ok"]]
    if failed:
        raise ExperimentError(f"the freeze does not verify: {[c['check'] for c in failed]}")
    entries, info = _integrity(args, freeze)
    if info["state"] != "finished" or info["fresh_starts"] != 1:
        raise ExperimentError("the registry must hold exactly one started and one finished evaluation")
    finished = [e["payload"] for e in entries if e["payload"].get("event") == "run_finished"]
    if finished[-1]["results_sha256"] != lf_sha256(args.output_dir / "results.jsonl"):
        raise ExperimentError("results.jsonl changed after the run was registered")
    problems = results_problems(args.output_dir, _expected_ids(args), final=True)
    if problems:
        raise ExperimentError("the registered results are not a valid evaluation: " + "; ".join(problems))
    with common.forbid_test_split():
        records, _info = shared.load_eval_records(args.source_root.resolve(), "validation")
        ct = shared.load_coalitiontravel(args.source_root.resolve())
        result = analysis.analyze(consolidate.load_run(args.baseline), consolidate.load_run(args.output_dir), records,
                                  consolidate.make_official_scorer(ct))
    result["freeze_sha256"] = lf_sha256(args.freeze)
    result["registry_head"] = entries[-1]["entry_sha256"]
    analysis.write_outputs(result, args.comparison_dir)
    print(json.dumps({"comparison_dir": str(args.comparison_dir), "p_value": result["primary"]["p_value"]}, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    handlers = (("freeze", command_freeze), ("register", command_register), ("verify", command_verify), ("run", command_run),
                ("recover", command_recover), ("analyze", command_analyze))
    for name, handler in handlers:
        p = sub.add_parser(name)
        p.set_defaults(handler=handler)
        p.add_argument("--freeze", type=Path, default=FREEZE_PATH)
        p.add_argument("--registry", type=Path, default=REGISTRY_PATH)
        p.add_argument("--anchor-dir", type=Path, default=DEFAULT_ANCHOR_DIR,
                       help="directory of the anchor kept OUTSIDE the repository (see scripts/d_experiment_state.py)")
        p.add_argument("--expected-registry-head",
                       help="any hash of the registry chain recorded elsewhere; unknown hashes are refused")
        p.add_argument("--allow-historical-head", action="store_true",
                       help="accept an expected head that is not the current one (reported as historical)")
        p.add_argument("--baseline", type=Path, default=B_BASELINE_DIR, help="run directory of the historical B baseline")
        if name in ("freeze", "register", "run", "recover", "analyze"):
            p.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
        if name in ("run", "analyze"):
            p.add_argument("--source-root", type=Path, required=True)
        if name == "freeze":
            p.add_argument("--file-only", action="store_true", help="write the freeze file and archive the previous one, "
                           "but do NOT register it (run `register` afterwards)")
        if name == "run":
            p.add_argument("--confirm-single-evaluation", action="store_true")
            p.add_argument("--resume", action="store_true")
            p.add_argument("--restart-from-zero", action="store_true",
                           help="only for an interrupted run that produced no manifest and no result")
            p.add_argument("--gguf-path", type=Path)
            p.add_argument("--tokenizer-binary", type=Path)
        if name == "recover":
            p.add_argument("--confirm-recovery", action="store_true")
            p.add_argument("--reason", default="")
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
