#!/usr/bin/env python3
"""Orchestrator of the RIFT A/B/C protocol. No real experiment runs by default.

Commands (from the repository root, ``var/venv-c/bin/python -m scripts.run_protocol <command>``):

``verify``       compare the frozen values with their real sources (no model call, no test split).
``tests``        run the unit tests under the test-split guard (the one existing test that opens the
                 test split is excluded and reported).
``preflight``    SIMULATED end-to-end rehearsal on 3-5 validation queries: the real runners, the real
                 E5 retriever and the real GGUF tokenizer, but a faked Ollama HTTP layer. Its outputs
                 are flagged ``simulated`` and are not results.
``run``          the OFFICIAL experiment (450 real inferences). Refused unless ``--confirm-official-run``
                 is given. It is never part of preparation, tests or preflight.
``measure-context``  count the tokens of the real prompts of one condition (no model call; one condition per process).
``child``        internal: runs one condition in its own process (used by ``preflight`` and ``run``).
``consolidate``  paired comparison of three finished runs (also ``analyze``), ``--mode diagnostic`` (inspect any run,
                 never presented as a benchmark) or ``--mode official`` (refuses anything incomplete, simulated,
                 unverified or mixed).

The orchestrator calls the existing runners' ``main(argv)``; it does not modify them. Condition order
is a deterministic seeded shuffle recorded, with the real call order, timestamps and return codes, in
``orchestration_manifest.json``. Concurrency is 1. ``--resume`` is accepted only when the stored
orchestration plan (protocol id, seed, order, query ids hash, simulated flag) is identical.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import random
import sys
import unittest
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from scripts import protocol_common as common
from scripts import protocol_context

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SEED = 20261219
CONDITIONS = common.CONDITIONS
# Existing tests that open the test split when RIFT_COALITIONTRAVEL_ROOT is set: the protected C runner
# test loads eval_test.jsonl, the corpus-builder integration test reads test.jsonl to prove it is excluded.
EXCLUDED_TESTS = (
    "test_official_views_load_with_their_pinned_hashes",
    "test_real_v021_source_build_is_complete_train_only_and_frozen",
)
LIVE_MODEL_TESTS = frozenset({"test_ollama_live", "test_experiment_adapter_live"})  # real Ollama generation
ORCHESTRATION_MANIFEST = "orchestration_manifest.json"
REGISTRY = "registry.jsonl"
PLAN_KEYS = ("protocol_id", "seed", "order", "ids_sha256", "query_ids", "simulated", "split", "git_commit", "num_ctx", "num_predict", "purpose")


class ProtocolError(RuntimeError):
    pass


def condition_order(protocol_id: str, seed: int) -> list[str]:
    """Deterministic randomized order of the three conditions (same inputs, same order)."""
    rng = random.Random(f"{protocol_id}:{seed}")
    order = list(CONDITIONS)
    rng.shuffle(order)
    return order


def ids_hash(ids: Sequence[str]) -> str:
    return hashlib.sha256("\n".join(ids).encode("utf-8")).hexdigest()


def run_directory(runs_root: Path, condition: str, protocol_id: str) -> Path:
    return Path(runs_root) / f"condition_{condition.lower()}" / f"{protocol_id}-{condition.lower()}"


def _runner_mains(simulated: bool = False, gguf_path: Path | None = None,
                  tokenizer_binary: Path | None = None) -> dict[str, Callable[[Sequence[str]], int]]:
    """One fresh Python process per condition.

    This is required, not a convenience: the frozen Dense embedder configures PyTorch's deterministic CPU
    runtime and refuses to start if PyTorch has already been used in the process, so conditions B and C
    cannot run one after the other in the same interpreter. A child process also isolates a crash. The
    child re-installs the test-split guard and the context guard itself (see :func:`run_child`).
    """
    import subprocess

    def make(condition: str) -> Callable[[Sequence[str]], int]:
        def run(argv: Sequence[str]) -> int:
            command = [sys.executable, "-m", "scripts.run_protocol", "child", "--condition", condition]
            if simulated:
                command.append("--simulated")
            if gguf_path:
                command += ["--gguf-path", str(gguf_path)]
            if tokenizer_binary:
                command += ["--tokenizer-binary", str(tokenizer_binary)]
            return subprocess.run([*command, "--", *argv], cwd=ROOT, check=False).returncode

        return run

    return {condition: make(condition) for condition in CONDITIONS}


def _runner_main(condition: str) -> Callable[[Sequence[str]], int]:
    from scripts import run_condition_a_validation, run_condition_b_validation, run_condition_c_validation

    return {"A": run_condition_a_validation.main, "B": run_condition_b_validation.main,
            "C": run_condition_c_validation.main}[condition]


@contextlib.contextmanager
def installed_context_guard(counter, log_path: Path | None):
    """Wrap ``model_setup.api`` for the duration of a run: every chat request is checked then sent with num_ctx."""
    from unittest.mock import patch

    from scripts import model_setup

    with patch.object(model_setup, "api", protocol_context.guarded_api(model_setup.api, counter, log_path=log_path)):
        yield


def run_child(condition: str, argv: Sequence[str], *, simulated: bool, gguf_path: Path | None,
              tokenizer_binary: Path | None, main: Callable[[Sequence[str]], int] | None = None,
              counter_factory: Callable[..., Any] | None = None) -> int:
    """Run one condition's runner in THIS process, under both guards.

    * Test split: the whole run, including imports and data loading, is under ``forbid_test_split()``; the
      runner may only be asked for the ``validation`` split and never for the final-test confirmation.
    * Context: the real GGUF token counter is mandatory (no tokenizer, no run); every chat request is
      checked against ``num_ctx`` before it is sent.
    """
    argv = [a for a in argv if a != "--"]
    probe = argparse.ArgumentParser(add_help=False)
    probe.add_argument("--split")
    probe.add_argument("--source-root", type=Path)
    probe.add_argument("--output-dir", type=Path)
    probe.add_argument("--ids", nargs="+")
    known, _ = probe.parse_known_args(argv)
    if known.split != "validation" or "--confirm-final-test" in argv:
        print("ERROR: the A/B/C protocol only runs the validation split; the test split is out of scope", file=sys.stderr)
        return 2
    if known.output_dir is None or known.source_root is None:
        print("ERROR: --output-dir and --source-root are required", file=sys.stderr)
        return 2
    main = main or _runner_main(condition)
    with common.forbid_test_split():
        if counter_factory is None:
            from scripts.gguf_token_counter import GGUFTokenCounter as counter_factory
        try:
            counter = counter_factory(gguf_path, tokenizer_binary)
        except Exception as exc:  # absent or invalid tokenizer/GGUF: stop, never fall back
            print(f"ERROR: the GGUF token counter is required for the context check: {exc}", file=sys.stderr)
            return 2
        log_path = known.output_dir / "context_checks.jsonl"
        if not simulated:
            with installed_context_guard(counter, log_path):
                return main(argv)
        from scripts import run_condition_c_validation as shared

        records, _info = shared.load_eval_records(known.source_root.resolve(), "validation")
        subset = [r for r in records if known.ids is None or r["id"] in known.ids]
        with faked_ollama(subset), installed_context_guard(counter, log_path):
            return main(argv)


def command_child(args) -> int:
    return run_child(args.condition, args.runner_argv, simulated=args.simulated, gguf_path=args.gguf_path,
                     tokenizer_binary=args.tokenizer_binary)


def _write(path: Path, payload: Mapping[str, Any]) -> None:
    common.write_json_atomic(path, payload)


def _file_sha(path: Path) -> str | None:
    return common.sha256_file(path) if Path(path).is_file() else None


def _stored_start_manifest(directory: Path) -> dict[str, Any] | None:
    path = directory / "protocol_manifest.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def orchestrate(
    *,
    protocol_id: str,
    source_root: Path,
    runs_root: Path,
    query_ids: Sequence[str] | None,
    expected_ids: Sequence[str],
    seed: int = DEFAULT_SEED,
    simulated: bool = False,
    purpose: str = common.PURPOSE_TECHNICAL_PREFLIGHT,
    resume: bool = False,
    require_clean: bool = False,
    gguf_path: Path | None = None,
    gguf_sha256: str | None = None,
    tokenizer_binary: Path | None = None,
    validation_file: Path | None = None,
    validation_sha256: str | None = None,
    mains: Mapping[str, Callable[[Sequence[str]], int]] | None = None,
    log=print,
) -> dict[str, Any]:
    """Run the three conditions one after the other, in the recorded random order (blocks of 150 queries).

    Provenance: a hash-chained ``registry.jsonl`` (outside the run directories) records the plan and, after
    each condition, the SHA-256 of its ``run_manifest.json``, ``results.jsonl`` and ``protocol_manifest.json``.
    The start manifest of each run is written BEFORE the run and updated atomically after it.
    """
    if purpose not in common.PURPOSES:
        raise ProtocolError(f"unknown purpose {purpose!r}; expected one of {common.PURPOSES}")
    if purpose == common.PURPOSE_OFFICIAL and (simulated or query_ids):
        raise ProtocolError("an official orchestration is real and covers every validation query "
                            "(no simulation, no query subset); use the technical-preflight purpose for a rehearsal")
    mains = dict(mains) if mains is not None else _runner_mains(simulated, gguf_path, tokenizer_binary)
    ids = list(query_ids) if query_ids else list(expected_ids)
    unknown = sorted(set(ids) - set(expected_ids))
    if unknown:
        raise ProtocolError(f"unknown validation ids: {unknown[:5]}")
    git = common.git_info()
    git["dirty_files"] = common.dirty_files()
    if require_clean and git["dirty_files"]:
        raise ProtocolError("the working tree is not clean; an official run needs a committed state. Offending entries:\n  "
                            + "\n  ".join(git["dirty_files"]))
    order = condition_order(protocol_id, seed)
    plan = {"protocol_id": protocol_id, "seed": seed, "order": order, "ids_sha256": ids_hash(ids),
            "query_ids": ids if query_ids else "all", "simulated": simulated, "purpose": purpose, "split": "validation",
            "git_commit": git["commit"], "num_ctx": protocol_context.NUM_CTX,
            "num_predict": protocol_context.NUM_PREDICT}
    protocol_dir = Path(runs_root) / "protocol" / protocol_id
    manifest_path, registry_path = protocol_dir / ORCHESTRATION_MANIFEST, protocol_dir / REGISTRY
    if manifest_path.exists() or registry_path.exists():
        if not resume:
            raise ProtocolError(f"{protocol_dir} already holds an orchestration: use --resume (same plan) or another --protocol-id")
        try:
            registry = common.registry_read(registry_path)
        except common.RegistryError as exc:
            raise ProtocolError(f"cannot resume: {exc}") from exc
        stored_plan = registry[0]["payload"].get("plan", {}) if registry else {}
        differences = [k for k in PLAN_KEYS if stored_plan.get(k) != plan.get(k)]
        if differences:
            raise ProtocolError(f"cannot resume: the orchestration plan differs on {differences}")
        record = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        if resume:
            raise ProtocolError(f"cannot resume: {manifest_path} is missing")
        record = {"manifest_version": "rift-orchestration-v1", "plan": plan, "concurrency": 1,
                  "protocol_version": common.PROTOCOL_VERSION, "calls": [], "started_utc": common.utc_now()}
        common.registry_append(registry_path, {
            "type": "plan", "plan": plan, "git": git, "gguf_sha256": gguf_sha256,
            "context": protocol_context.context_configuration(), "created_utc": common.utc_now()})
    _write(manifest_path, record)

    completed = {call["condition"] for call in record["calls"] if call.get("returncode") == 0}
    for condition in order:
        if condition in completed:
            log(f"[protocol] condition {condition}: already completed, skipped")
            continue
        directory = run_directory(runs_root, condition, protocol_id)
        experiment_id = f"{protocol_id}-{condition.lower()}"
        started = _stored_start_manifest(directory) if resume else None
        if started is None:
            started = common.build_start_manifest(
                condition=condition, run_id=experiment_id, protocol_id=protocol_id, simulated=simulated,
                expected_queries=len(ids), validation_file=validation_file, validation_sha256=validation_sha256,
                gguf_path=gguf_path, gguf_sha256=gguf_sha256, git=git, purpose=purpose)
        else:
            started["identification"]["status"] = "running"
        _write(directory / "protocol_manifest.json", started)  # BEFORE the run
        argv = ["--split", "validation", "--source-root", str(source_root),
                "--experiment-id", experiment_id, "--output-dir", str(directory)]
        if query_ids:
            argv += ["--ids", *ids]
        if condition in ("B", "C"):
            if gguf_path:
                argv += ["--gguf-path", str(gguf_path)]
            if tokenizer_binary:
                argv += ["--tokenizer-binary", str(tokenizer_binary)]
        if resume and (directory / "run_manifest.json").exists():
            argv.append("--resume")
        call = {"order_index": len(record["calls"]) + 1, "condition": condition, "argv": argv,
                "started_utc": common.utc_now(), "returncode": None, "finished_utc": None}
        record["calls"].append(call)
        _write(manifest_path, record)
        log(f"[protocol] condition {condition} ({call['order_index']}/3)")
        outcome = "failed"
        try:
            call["returncode"] = int(mains[condition](argv))
            rows = len(common.read_jsonl(directory / "results.jsonl")) if (directory / "results.jsonl").is_file() else 0
            outcome = "completed" if call["returncode"] == 0 and rows == len(ids) else "failed"
        except BaseException as exc:  # a crash or Ctrl-C must leave an honest record
            call["returncode"], call["exception"] = -1, f"{type(exc).__name__}: {exc}"
            outcome = "interrupted"
            raise
        finally:
            call["finished_utc"] = common.utc_now()
            _write(manifest_path, record)
            final = common.finalize_protocol_manifest(
                started, directory, status=outcome,
                context_summary=protocol_context.summarize_log(directory / "context_checks.jsonl"))
            _write(directory / "protocol_manifest.json", final)
            common.registry_append(registry_path, {
                "type": "run", "condition": condition, "experiment_id": experiment_id, "status": outcome,
                "returncode": call["returncode"], "run_dir": str(directory.relative_to(Path(runs_root))),
                "run_manifest_sha256": _file_sha(directory / "run_manifest.json"),
                "results_sha256": _file_sha(directory / "results.jsonl"),
                "protocol_manifest_sha256": _file_sha(directory / "protocol_manifest.json"),
                "context_checks_sha256": _file_sha(directory / "context_checks.jsonl"),
                "rows": final["execution"]["queries_recorded"], "finished_utc": common.utc_now()})
        if outcome != "completed":
            raise ProtocolError(f"condition {condition} did not complete (return code {call['returncode']}, "
                                f"{final['execution']['queries_recorded']}/{len(ids)} rows); "
                                "the orchestration stops here (use --resume after fixing the cause)")
    record["finished_utc"] = common.utc_now()
    _write(manifest_path, record)
    record["registry_head"] = common.registry_head(registry_path)
    return record


# --------------------------------------------------------------------------- commands


def command_verify(args) -> int:
    validation = Path(args.source_root) / "data/finetuning/v0.2.1/eval_validation.jsonl" if args.source_root else None
    results = common.verify_frozen_protocol(gguf_path=args.gguf_path, validation_file=validation,
                                            check_gguf_hash=args.check_gguf_hash)
    for entry in results:
        print(f"{'OK ' if entry['ok'] else 'KO '} {entry['check']} | {entry['detail']}")
    failed = [e for e in results if not e["ok"]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


def _flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _flatten(item)
        else:
            yield item


def command_tests(args) -> int:
    if not args.with_scorer:
        os.environ.pop("RIFT_COALITIONTRAVEL_ROOT", None)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    names = sorted(
        ".".join(path.relative_to(ROOT).with_suffix("").parts)
        for path in (ROOT / "tests").rglob("test_*.py")
        if path.stem not in LIVE_MODEL_TESTS
    )
    selected = unittest.TestSuite(
        t for t in _flatten(unittest.defaultTestLoader.loadTestsFromNames(names))
        if not t.id().endswith(EXCLUDED_TESTS)
    )
    print(f"excluded (they open the test split): {', '.join(EXCLUDED_TESTS)}")
    print(f"never loaded (they call the real model): {', '.join(sorted(LIVE_MODEL_TESTS))}")
    with common.forbid_test_split():
        result = unittest.TextTestRunner(verbosity=1).run(selected)
    return 0 if result.wasSuccessful() else 1


def canned_ollama(records: Sequence[Mapping[str, Any]]):
    """Fake Ollama chat: answers with the validation reference (condition A is deliberately wrong on the first id)."""
    from scripts import model_setup

    by_text = {r["text"]: r for r in records}

    def api(path, payload=None, timeout_seconds=None):
        user = payload["messages"][-1]["content"]
        request = user.split("<request>\n", 1)[-1].rsplit("\n</request>", 1)[0]
        record = by_text.get(request)
        answer = dict(record["expected"]) if record else {}
        if record is records[0] and "Selected demonstrations" not in user:  # prompt-only: simulated discordance
            answer["destination"] = "SIMULATED-WRONG"
        return {"model": model_setup.MANIFEST["ollama_name"], "message": {"content": json.dumps(answer, ensure_ascii=False)},
                "done_reason": "stop", "prompt_eval_count": 100, "eval_count": 50}  # SIMULATED counters

    return api


@contextlib.contextmanager
def faked_ollama(records):
    from unittest.mock import patch

    from scripts import model_setup

    with (
        patch.object(model_setup, "configured_model", return_value=model_setup.MANIFEST["ollama_name"]),
        patch.object(model_setup, "check_runtime", return_value="ollama"),
        patch.object(model_setup, "verify_registered_model", return_value={"digest": "SIMULATED-DIGEST"}),
        patch.object(model_setup, "api", side_effect=canned_ollama(records)),
    ):
        yield


def _gguf_sha(path: Path | None) -> str | None:
    return common.sha256_file(Path(path)) if path and Path(path).is_file() else None


def command_preflight(args) -> int:
    from scripts import protocol_consolidate as consolidate
    from scripts import run_condition_c_validation as shared

    source_root = Path(args.source_root).resolve()
    with common.forbid_test_split():
        records, info = shared.load_eval_records(source_root, "validation")
        ids = [r["id"] for r in records]
        chosen = ids[: args.count]
        subset = [r for r in records if r["id"] in chosen]
        runs_root = Path(args.output_dir).resolve()
        protocol_id = args.protocol_id or "preflight-" + common.utc_now().replace(":", "").replace("-", "")[:15]
        common_kwargs = dict(
            protocol_id=protocol_id, source_root=source_root, runs_root=runs_root, query_ids=chosen,
            expected_ids=ids, seed=args.seed, simulated=True, gguf_path=args.gguf_path,
            gguf_sha256=_gguf_sha(args.gguf_path), tokenizer_binary=args.tokenizer_binary,
            validation_file=source_root / info["file"], validation_sha256=info["sha256"],
        )
        record = orchestrate(**common_kwargs)  # each condition runs in a child process (faked Ollama, real guards)
        resumed = orchestrate(**common_kwargs, resume=True)  # nothing left to run: proves the resume path
        ct = shared.load_coalitiontravel(source_root)
        scorer = consolidate.make_official_scorer(ct)
        runs = {c: run_directory(runs_root, c, protocol_id) for c in CONDITIONS}
        output = runs_root / "comparison" / protocol_id
        consolidate.consolidate(runs, subset, scorer, output, mode="diagnostic", dataset_sha256=info["sha256"], simulated=True)
        try:
            consolidate.consolidate(runs, subset, scorer, runs_root / "comparison" / (protocol_id + "-official"),
                                    mode="official", registry_path=runs_root / "protocol" / protocol_id / REGISTRY,
                                    protocol_id=protocol_id, dataset_sha256=info["sha256"],
                                    expected_registry_head=record["registry_head"],
                                    expected_queries=len(chosen))  # sized to the rehearsal: only "simulated" can refuse it
        except consolidate.ConsolidationError as exc:
            official = f"REFUSED as expected: {exc}"
        else:
            print("ERROR: a simulated preflight was accepted by the official consolidation", file=sys.stderr)
            return 1
    print(json.dumps({"simulated": True, "protocol_id": protocol_id, "order": record["plan"]["order"],
                      "queries": chosen, "resume_skipped_all": len(resumed["calls"]) == len(record["calls"]),
                      "official_consolidation": official, "outputs": str(runs_root), "comparison": str(output)}, indent=2))
    print("SIMULATED PREFLIGHT: nothing above is an experimental result.")
    return 0


def command_run(args) -> int:
    if not args.confirm_official_run:
        print("ERROR: the official experiment (150 queries x 3 conditions = 450 real inferences) needs "
              "--confirm-official-run. Nothing was run.", file=sys.stderr)
        return 2
    offending = common.dirty_files()
    if offending:
        print("ERROR: the working tree is not clean; an official run needs a committed state "
              "(nothing was cleaned or reset). Offending entries:", *offending, sep="\n  ", file=sys.stderr)
        return 2
    if not args.gguf_path:
        print("ERROR: --gguf-path (or RIFT_GGUF_PATH) is required: the context check needs the real GGUF tokenizer.",
              file=sys.stderr)
        return 2
    from scripts import run_condition_c_validation as shared

    source_root = Path(args.source_root).resolve()
    with common.forbid_test_split():
        records, info = shared.load_eval_records(source_root, "validation")
        problems = [e for e in common.verify_frozen_protocol(
            gguf_path=args.gguf_path, validation_file=source_root / info["file"], check_gguf_hash=True) if not e["ok"]]
        if problems:
            print("ERROR: frozen protocol verification failed:", *[f"  {p['check']}: {p['detail']}" for p in problems],
                  sep="\n", file=sys.stderr)
            return 1
        runs_root = Path(args.output_dir).resolve()
        record = orchestrate(
            protocol_id=args.protocol_id, source_root=source_root, runs_root=runs_root, query_ids=None,
            expected_ids=[r["id"] for r in records], seed=args.seed, simulated=False, purpose=common.PURPOSE_OFFICIAL,
            resume=args.resume,
            require_clean=True, gguf_path=args.gguf_path, gguf_sha256=_gguf_sha(args.gguf_path),
            tokenizer_binary=args.tokenizer_binary, validation_file=source_root / info["file"],
            validation_sha256=info["sha256"])
    print(f"registry head (record it elsewhere to authenticate the registry): {record['registry_head']}")
    return 0


def command_consolidate(args) -> int:
    from scripts import protocol_consolidate as consolidate
    from scripts import run_condition_c_validation as shared

    source_root = Path(args.source_root).resolve()
    with common.forbid_test_split():
        records, info = shared.load_eval_records(source_root, "validation")
        ct = shared.load_coalitiontravel(source_root)
        runs_root = Path(args.output_dir).resolve()
        corpus = {r["example_id"]: r["gold_output"] for r in common.read_jsonl(ROOT / "corpus/data/annotated_examples_v0.2.1.jsonl")}

        def demo_years(example_id: str) -> list[int]:
            gold = corpus.get(example_id) or {}
            return consolidate._years([gold.get(f) for f in consolidate.DATE_FIELDS])

        output = runs_root / "comparison" / (args.protocol_id + ("" if args.mode == "official" else "-diagnostic"))
        if args.mode == "official" and not args.expected_registry_head:
            print("REFUSED (official consolidation): --expected-registry-head is required (the hash printed at the end of "
                  "the run, recorded outside the registry).", file=sys.stderr)
            return 1
        try:
            consolidate.consolidate(
                {c: run_directory(runs_root, c, args.protocol_id) for c in CONDITIONS}, records,
                consolidate.make_official_scorer(ct), output, dataset_sha256=info["sha256"], demo_years=demo_years,
                simulated=args.simulated, mode=args.mode, protocol_id=args.protocol_id,
                registry_path=runs_root / "protocol" / args.protocol_id / REGISTRY,
                expected_registry_head=args.expected_registry_head)
        except consolidate.ConsolidationError as exc:
            print(f"REFUSED ({args.mode} consolidation): {exc}", file=sys.stderr)
            return 1
    print(f"{args.mode} comparison written to {output}")
    return 0


def command_measure_context(args) -> int:
    """Token counts of the real prompts of one condition on the validation queries. No model call."""
    from types import SimpleNamespace

    from scripts import experiment_adapter
    from scripts import run_condition_c_validation as shared
    from scripts.gguf_token_counter import GGUFTokenCounter

    with common.forbid_test_split():
        records, _info = shared.load_eval_records(Path(args.source_root).resolve(), "validation")
        counter = GGUFTokenCounter(args.gguf_path, args.tokenizer_binary)
        measured: list[dict[str, Any]] = []

        class Measuring:
            def run(self, text, *, experiment_id, condition, query_id, reference_date, demonstrations=None):
                messages = experiment_adapter.build_messages(text, reference_date, list(demonstrations or []))
                measured.append({"id": query_id, "demos": len(demonstrations or []),
                                 **protocol_context.count_prompt_tokens(messages, experiment_adapter.OUTPUT_SCHEMA, counter)})
                return SimpleNamespace(status="skipped", prompt_hash=None, selected_demo_ids=[], parsed_output=None,
                                       schema_valid=False, latency_ms=0.0)

        with tempfile_directory() as traces:
            if args.condition == "A":
                from scripts.condition_a_pipeline import ConditionAPipeline
                pipeline = ConditionAPipeline(adapter=Measuring(), trace_dir=traces)
            elif args.condition == "B":
                from scripts.dense_retrieval import ConditionBPipeline
                pipeline = ConditionBPipeline.from_defaults(gguf_path=args.gguf_path, tokenizer_binary=args.tokenizer_binary,
                                                            adapter=Measuring(), trace_dir=traces)
            else:
                from scripts.condition_c_pipeline import ConditionCPipeline
                pipeline = ConditionCPipeline.from_defaults(gguf_path=args.gguf_path, tokenizer_binary=args.tokenizer_binary,
                                                            adapter=Measuring(), trace_dir=traces)
            for record in records:
                pipeline.run(record["text"], experiment_id=f"measure-context-{args.condition}",
                             query_id=record["id"], reference_date=record["reference_date"])
        worst = max(measured, key=lambda m: m["prompt_tokens"])
        answers = [counter.count_tokens(json.dumps(r["expected"], ensure_ascii=False, separators=(",", ":"))) for r in records]
    required = worst["prompt_tokens"] + protocol_context.RESERVED_GENERATION_TOKENS
    print(json.dumps({"condition": args.condition, "queries": len(measured), "worst": worst,
                      "max_reference_answer_tokens": max(answers), "num_ctx": protocol_context.NUM_CTX,
                      "reserved_generation_tokens": protocol_context.RESERVED_GENERATION_TOKENS,
                      "required_tokens": required, "margin_tokens": protocol_context.NUM_CTX - required,
                      "fits": required <= protocol_context.NUM_CTX}, indent=2))
    return 0 if required <= protocol_context.NUM_CTX else 1


@contextlib.contextmanager
def tempfile_directory():
    import tempfile

    with tempfile.TemporaryDirectory() as directory:
        yield directory


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    def common_args(p, *, protocol_id_required=False):
        p.add_argument("--source-root", type=Path, default=os.environ.get("RIFT_COALITIONTRAVEL_ROOT"))
        p.add_argument("--output-dir", type=Path, default=ROOT / "runs", help="runs root (default: runs/)")
        p.add_argument("--protocol-id", required=protocol_id_required)
        p.add_argument("--seed", type=int, default=DEFAULT_SEED)
        p.add_argument("--gguf-path", type=Path, default=os.environ.get("RIFT_GGUF_PATH"))
        p.add_argument("--tokenizer-binary", type=Path)

    verify = sub.add_parser("verify", help="check the frozen values against their sources")
    verify.add_argument("--source-root", type=Path, default=os.environ.get("RIFT_COALITIONTRAVEL_ROOT"))
    verify.add_argument("--gguf-path", type=Path, default=os.environ.get("RIFT_GGUF_PATH"))
    verify.add_argument("--check-gguf-hash", action="store_true", help="hash the 4.7 GB GGUF file (slow)")
    child = sub.add_parser("child", help=argparse.SUPPRESS)
    child.add_argument("--condition", choices=CONDITIONS, required=True)
    child.add_argument("--simulated", action="store_true")
    child.add_argument("--gguf-path", type=Path)
    child.add_argument("--tokenizer-binary", type=Path)
    child.add_argument("runner_argv", nargs=argparse.REMAINDER)
    tests = sub.add_parser("tests", help="run the unit tests under the test-split guard")
    tests.add_argument("--with-scorer", action="store_true", help="keep RIFT_COALITIONTRAVEL_ROOT for scorer tests")
    measure = sub.add_parser("measure-context", help="count the tokens of the real prompts of one condition (no model call)")
    common_args(measure)
    measure.add_argument("--condition", choices=CONDITIONS, required=True)
    pre = sub.add_parser("preflight", help="SIMULATED rehearsal on a few validation queries")
    common_args(pre)
    pre.set_defaults(output_dir=ROOT / "var" / "preflight")
    pre.add_argument("--count", type=int, default=4, choices=range(3, 6))
    run = sub.add_parser("run", help="OFFICIAL experiment: 450 real inferences (clean git tree required)")
    common_args(run, protocol_id_required=True)
    run.add_argument("--confirm-official-run", action="store_true")
    run.add_argument("--resume", action="store_true")
    for name in ("consolidate", "analyze"):
        con = sub.add_parser(name, help="paired comparison of three finished runs")
        common_args(con, protocol_id_required=True)
        con.add_argument("--mode", choices=("diagnostic", "official"), required=True)
        con.add_argument("--simulated", action="store_true", help="flag a diagnostic as simulated")
        con.add_argument("--expected-registry-head", help="registry head hash printed at the end of the run and recorded elsewhere (REQUIRED for --mode official)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command in ("preflight", "run", "consolidate", "analyze", "measure-context") and args.source_root is None:
            raise ProtocolError("--source-root is required (or set RIFT_COALITIONTRAVEL_ROOT)")
        handler = {"verify": command_verify, "tests": command_tests, "preflight": command_preflight,
                   "run": command_run, "child": command_child, "consolidate": command_consolidate,
                   "analyze": command_consolidate, "measure-context": command_measure_context}[args.command]
        return handler(args)
    except (ProtocolError, common.TestSplitAccessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
