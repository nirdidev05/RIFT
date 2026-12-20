#!/usr/bin/env python3
"""RIFT demonstration launcher: ONE travel request through the four approaches A, B, C and D.

This file lives OUTSIDE the RIFT repository and only IMPORTS it (read-only): it adds no behaviour to the
experiment. It builds the pipelines exactly as the official runners do (same classes, same shared Dense,
same frozen corpus, same GGUF token counter, same ``num_ctx`` guard), runs them on one request and prints
what each stage did.

    A  prompt only                        (no retrieval, no demonstration)
    B  Dense RAG                          (E5 top-20 -> <= 5 complete demonstrations <= 2000 tokens)
    C  Hybrid RAG                         (Dense + BM25 + RRF k=60 -> same packer)
    D  Guarded Dense RAG                  (B, then a deterministic evidence Guard on the parsed output)

Modes (exactly one)
-------------------
--check            environment checks only (no model call);
--retrieval-only   REAL retrieval and packing for A-D and the real prompt size; NO generation (no model call);
--live             REAL generation through Ollama with the pinned fine-tuned model (the demonstration itself);
--replay           prints the OFFICIAL RECORDED outputs of a validation query, labelled RECORDED (never live);
--self-test        harness test: the model is SIMULATED by replaying recorded official outputs through the real
                   adapter, pipelines and Guard; loudly labelled, never a demonstration;
--export-recorded  copies the official rows of the given validation ids into recorded/ (read-only on the repo).

Privacy (display only): the home directory is printed as "~" (RIFT_DEMO_SHOW_PATHS=1 shows real paths); JSON reports are unchanged.

Honesty rules enforced here: the mode is printed on every block and written in the JSON report; recorded or
simulated outputs can never carry the LIVE label; the test split is made unreadable by the protocol guard;
nothing is written inside the RIFT repository (all traces go to --out).
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True  # never write .pyc files into the RIFT repository
KIT = Path(__file__).resolve().parent
CONDITIONS = ("A", "B", "C", "D")
NAMES = {"A": "Prompt seul", "B": "RAG dense", "C": "RAG hybride (dense + BM25 + RRF)", "D": "RAG dense + Guard"}
FIELDS = ("origin", "destination", "departure_after", "departure_before", "arrival_before", "return_after", "return_before",
          "trip_type", "travellers", "budget_per_person", "indicative_budget_per_person", "currency", "direct_flight",
          "excluded_suppliers", "profiles")
UNKNOWN = (None, [], "", "any", "EUR")  # schema default / unknown values: hidden unless they differ between conditions
RUNS = {"A": "runs/condition_a/rift-official-20261220-a", "B": "runs/condition_b/rift-official-20261220-b",
        "C": "runs/condition_c/rift-official-20261220-c", "D": "runs/condition_d/rift-d-vs-b-validation-1"}
MODE_GROUPS = {"check": {"base", "retrieval", "cli", "live"}, "export-recorded": {"base"}, "replay": {"base"},
               "retrieval-only": {"base", "retrieval"}, "self-test": {"base", "retrieval", "cli"}, "live": {"base", "retrieval", "cli", "live"}}


# ------------------------------------------------------------------------------------------------ repository access


def resolve_repo(explicit: str | None) -> Path:
    candidates = [explicit, os.environ.get("RIFT_REPO"), KIT.parent / "code", KIT.parent.parent / "code"]
    for candidate in candidates:
        if candidate and (Path(candidate) / "scripts" / "experiment_adapter.py").is_file():
            return Path(candidate).resolve()
    raise SystemExit("RIFT repository not found: pass --repo or set RIFT_REPO (the folder that contains scripts/ and rift_d/)")


def prepare_environment(repo: Path) -> None:
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    for extra in ("/opt/homebrew/bin", "/usr/local/bin"):
        if Path(extra).is_dir() and extra not in os.environ.get("PATH", ""):
            os.environ["PATH"] = extra + os.pathsep + os.environ.get("PATH", "")
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))


def find_gguf(explicit: str | None, manifest: dict) -> Path | None:
    sha = manifest["artifact"]["sha256"]
    for candidate in (explicit, os.environ.get("RIFT_GGUF_PATH"), Path.home() / ".ollama" / "models" / "blobs" / f"sha256-{sha}"):
        if candidate and Path(candidate).expanduser().is_file():
            return Path(candidate).expanduser()
    return None


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ------------------------------------------------------------------------------------------------ console helpers


class HideHome:
    """Display only: shows the user's home directory as '~' in everything printed, so that a screen recording never exposes the account name.

    Files written to disk (JSON reports) are NOT changed.  Set RIFT_DEMO_SHOW_PATHS=1 to print the real paths again."""

    def __init__(self, stream, home: str):
        self._stream, self._home = stream, home

    def write(self, text):
        return self._stream.write(text.replace(self._home, "~") if self._home else text)

    def __getattr__(self, name):  # isatty(), flush(), encoding, ... come from the real stream
        return getattr(self._stream, name)


class Console:
    def __init__(self, color: bool):
        self.color = color

    def c(self, text: str, code: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.color else text

    def bold(self, t): return self.c(t, "1")
    def dim(self, t): return self.c(t, "2")
    def green(self, t): return self.c(t, "32")
    def red(self, t): return self.c(t, "31;1")
    def yellow(self, t): return self.c(t, "33")
    def cyan(self, t): return self.c(t, "36")

    def rule(self, title: str = "", char: str = "═", width: int = 100) -> None:
        line = f"{char * 3} {title} " if title else ""
        print(self.bold(line + char * max(0, width - len(line))))


def short(value: Any, width: int = 46) -> str:
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":")) if not isinstance(value, str) else value
    return text if len(text) <= width else text[: width - 1] + "…"


def mode_banner(console: Console, mode: str) -> str:
    return {
        "live": console.green("EN DIRECT : génération réelle par le modèle affiné (Ollama)"),
        "retrieval-only": console.yellow("SANS GÉNÉRATION : récupération et tassement réels, aucun appel au modèle"),
        "replay": console.yellow("REPLAY : sorties OFFICIELLES ENREGISTRÉES, pas une inférence en direct"),
        "self-test": console.red("TEST DU BANC : modèle SIMULÉ (rejeu de sorties enregistrées), NE PAS PRÉSENTER COMME UNE DÉMONSTRATION"),
        "check": console.cyan("VÉRIFICATION DE L'ENVIRONNEMENT : aucun appel au modèle"),
        "export-recorded": console.cyan("EXPORT des lignes officielles enregistrées (lecture seule du dépôt)"),
    }[mode]


# ------------------------------------------------------------------------------------------------ environment checks


def check_environment(repo: Path, args: argparse.Namespace, groups: set[str]) -> list[dict[str, Any]]:
    """Every check returns {group, name, ok, detail}. Nothing here calls the model."""
    import importlib.metadata as md
    import platform
    import shutil
    import subprocess

    checks: list[dict[str, Any]] = []

    def add(group: str, name: str, ok: bool, detail: str) -> None:
        checks.append({"group": group, "name": name, "ok": bool(ok), "detail": detail})

    add("base", "python", sys.version_info >= (3, 10), f"{platform.python_version()} ({sys.executable})")
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True)
    add("base", "repository", (repo / "scripts").is_dir() and (repo / "rift_d").is_dir(), f"{repo} HEAD {head.stdout.strip()[:12] or 'n/a (snapshot without .git)'}")
    from scripts import model_setup

    manifest = model_setup.MANIFEST
    add("base", "model manifest", True, f"{manifest['ollama_name']} ({manifest['quantization']}), prompt {manifest['application_contract']['prompt_version']}")
    if "retrieval" in groups:
        for dist in ("numpy", "torch", "transformers", "pydantic", "rank-bm25"):
            try:
                add("retrieval", f"package {dist}", True, md.version(dist))
            except md.PackageNotFoundError:
                add("retrieval", f"package {dist}", False, "not installed")
        from scripts import dense_retriever as dr

        try:
            from scripts.demo_packer import FrozenCorpusGoldStore

            FrozenCorpusGoldStore(dr.DEFAULT_CORPUS_PATH)  # verifies the frozen corpus SHA-256
            add("retrieval", "frozen corpus", True, f"{dr.FROZEN_CORPUS_RECORDS} train examples, SHA-256 {dr.FROZEN_CORPUS_SHA256[:16]}…")
        except Exception as exc:  # noqa: BLE001
            add("retrieval", "frozen corpus", False, f"{type(exc).__name__}: {exc}")
        hub = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub" / "models--intfloat--multilingual-e5-base" / "snapshots"
        add("retrieval", "E5 snapshot (offline)", (hub / dr.E5_REVISION).is_dir(), f"{dr.E5_MODEL_ID} @ {dr.E5_REVISION[:12]} in {hub}")
        gguf = find_gguf(args.gguf, manifest)
        add("retrieval", "frozen GGUF", gguf is not None, str(gguf) if gguf else "not found (set --gguf or RIFT_GGUF_PATH)")
        tok = Path(os.environ.get("RIFT_LLAMA_TOKENIZE") or repo / "var" / "tools" / "llama-b12177" / "llama-tokenize")
        add("retrieval", "llama-tokenize b12177", tok.is_file(), str(tok))
    if "cli" in groups:
        cli = shutil.which("ollama")
        version = None
        if cli:
            out = subprocess.run([cli, "--version"], capture_output=True, text=True)
            found = re.search(r"(?<![0-9])([0-9]+\.[0-9]+\.[0-9]+)(?![0-9])", out.stdout + out.stderr)
            version = found.group(1) if found else None
        pinned = manifest["ollama"]["version"]
        add("cli", "ollama CLI", cli is not None and version == pinned, f"{cli or 'not on PATH'}; client version {version} (pinned {pinned})")
    if "live" in groups:
        try:
            version = model_setup.api("/api/version", timeout_seconds=3).get("version")
            add("live", "ollama server", version == manifest["ollama"]["version"], f"version {version} (pinned {manifest['ollama']['version']})")
            tags = model_setup.api("/api/tags", timeout_seconds=3).get("models", [])
            found_model = next((m for m in tags if model_setup.same_name(m.get("name", ""), manifest["ollama_name"])), None)
            expected = manifest["ollama"]["model_digest"]
            add("live", "pinned model registered", bool(found_model) and found_model.get("digest") == expected,
                f"found {found_model.get('digest')[:12] + '…' if found_model else 'NOT REGISTERED'}; pinned {expected[:12]}…")
        except Exception as exc:  # noqa: BLE001
            add("live", "ollama server", False, f"unreachable: {type(exc).__name__}: {str(exc)[:90]}")
            add("live", "pinned model registered", False, "cannot be checked (server unreachable)")
    return checks


def print_checks(console: Console, checks: list[dict[str, Any]]) -> bool:
    console.rule("Vérification de l'environnement")
    for check in checks:
        mark = console.green("OK  ") if check["ok"] else console.red("FAIL")
        print(f" {mark} {check['name']:<26} {check['detail']}")
    return all(check["ok"] for check in checks)


# ------------------------------------------------------------------------------------------------ queries and recorded rows


def load_validation(args: argparse.Namespace) -> dict[str, dict[str, Any]] | None:
    """The validation view (never the test split), or None when no CoalitionTravel checkout is available."""
    from scripts import protocol_common as common
    from scripts import run_condition_c_validation as shared

    root = Path(args.source_root or os.environ.get("RIFT_COALITIONTRAVEL_ROOT", "") or ".")
    if not (root / "data" / "finetuning").is_dir():
        return None
    with common.forbid_test_split():
        records, _ = shared.load_eval_records(root, "validation")
    return {r["id"]: r for r in records}


def recorded_from_repo(repo: Path, query: dict[str, Any]) -> dict[str, Any] | None:
    """Official rows for one validation id, read-only, with the provenance of every row."""
    rows, prompt_hash, source, raw_response = {}, {}, {}, {}
    for condition, relative in RUNS.items():
        run_dir = repo / relative
        path = run_dir / "results.jsonl"
        if not path.is_file():
            return None
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if line.strip() and json.loads(line)["id"] == query["id"]:
                rows[condition] = json.loads(line)
                source[condition] = {"results_file": f"{relative}/results.jsonl", "line": number, "file_sha256": sha256_file(path)}
        for trace_file in sorted((run_dir / "adapter_traces").glob("*.jsonl")):
            for line in trace_file.read_text(encoding="utf-8").splitlines():
                if line.strip() and json.loads(line).get("query_id") == query["id"]:
                    trace = json.loads(line)
                    prompt_hash[condition] = trace.get("prompt_hash")
                    raw_response[condition] = trace.get("raw_model_response")  # exact string, original key order
    if set(rows) != set(CONDITIONS):
        return None
    return {"query": {k: query[k] for k in ("id", "text", "reference_date", "case_type") if k in query}, "rows": rows,
            "prompt_hash": prompt_hash, "raw_model_response": raw_response, "source": source,
            "note": "official recorded rows, read-only copies; model outputs only, no reference answer"}


def load_recorded(repo: Path, qid: str, recorded_dir: Path, query: dict[str, Any] | None = None) -> dict[str, Any] | None:
    path = recorded_dir / f"{qid}.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return recorded_from_repo(repo, query) if query else None


def load_queries(args: argparse.Namespace, repo: Path, recorded_dir: Path) -> list[dict[str, Any]]:
    if args.validation_id:
        validation = load_validation(args)
        queries = []
        for qid in args.validation_id:
            record = validation.get(qid) if validation else None
            if validation and record is None:
                raise SystemExit(f"{qid} is not a validation id")
            if record is not None:
                queries.append({"id": record["id"], "text": record["text"], "reference_date": record["reference_date"], "case_type": record["case_type"],
                                "expected": record["expected"], "source": "split de validation (150 requêtes, jamais le split de test)"})
                continue
            recorded = load_recorded(repo, qid, recorded_dir)
            if recorded is None:
                raise SystemExit(f"{qid}: no CoalitionTravel checkout (--source-root / RIFT_COALITIONTRAVEL_ROOT) and no recorded/{qid}.json")
            queries.append({**recorded["query"], "expected": None, "source": "enregistrement officiel livré avec le kit (validation, jamais le test)"})
        return queries
    if not (args.text and args.reference_date):
        raise SystemExit("give --validation-id, or --text and --reference-date (YYYY-MM-DD)")
    return [{"id": "demo-adhoc", "text": args.text, "reference_date": args.reference_date, "case_type": None, "expected": None,
             "source": "requête libre fournie en ligne de commande (synthétique)"}]


# ------------------------------------------------------------------------------------------------ models (real, simulated, none)


class NotGeneratedAdapter:
    """``--retrieval-only``: stands in for the adapter AT ITS BOUNDARY. It builds the exact prompt the model would
    receive and returns a trace whose status says that nothing was generated; no model is ever called."""

    def run(self, query_text, *, experiment_id, condition, query_id, reference_date, demonstrations=None):
        from scripts import experiment_adapter as ea

        ref, demos = ea._validate_call_inputs(experiment_id, condition, query_id, query_text, reference_date, demonstrations)
        messages = ea.build_messages(query_text, ref, demos)
        return ea.ExperimentTrace(experiment_id=experiment_id, condition=condition, query_id=query_id, query_text=query_text, reference_date=ref,
                                  selected_demo_ids=[d["example_id"] for d in demos], prompt_version=ea.PROMPT_VERSION, prompt_hash=ea.prompt_hash(messages),
                                  model_name="(not called)", generation_parameters={}, raw_model_response=None, parsed_output=None, schema_valid=False,
                                  validation_errors=[], latency_ms=0.0, status="not_generated")


class SimulatedModel:
    """SELF-TEST ONLY. Replaces ``model_setup.api`` so that the REAL adapter (prompt, JSON parsing, schema validation) and
    the REAL pipelines run, while the model's answer is the OFFICIAL RECORDED output of the same query and condition."""

    def __init__(self):
        self.answers: list[Any] = []

    def load(self, answers: list[Any]) -> None:
        self.answers = list(answers)

    def __call__(self, path, payload=None, timeout_seconds=None):
        from scripts import model_setup

        pinned = model_setup.MANIFEST
        if path == "/api/version":
            return {"version": pinned["ollama"]["version"]}
        if path == "/api/tags":
            return {"models": [{"name": pinned["ollama_name"] + ":latest", "digest": pinned["ollama"]["model_digest"]}]}
        if path == "/api/chat":
            if not self.answers:
                raise AssertionError("self-test: no recorded answer left for this call")
            time.sleep(0.15)
            answer = self.answers.pop(0)
            content = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
            return {"model": pinned["ollama_name"], "message": {"role": "assistant", "content": content}, "done_reason": "stop"}
        raise AssertionError(f"unexpected simulated endpoint {path}")


def model_output_of(condition: str, row: dict[str, Any]) -> dict[str, Any] | None:
    return row.get("raw_output") if condition == "D" else row.get("parsed_output")


# ------------------------------------------------------------------------------------------------ pipelines


def build_pipelines(out: Path, adapter: Any, counter: Any, wanted: tuple[str, ...]) -> dict[str, Any]:
    from scripts.bm25_retriever import BM25Retriever
    from scripts.condition_a_pipeline import ConditionAPipeline
    from scripts.condition_c_pipeline import ConditionCPipeline
    from scripts.condition_d_pipeline import ConditionDPipeline
    from scripts.demo_packer import FrozenCorpusGoldStore
    from scripts.dense_retrieval import ConditionBPipeline
    from scripts.dense_retriever import DEFAULT_CORPUS_PATH, load_shared_dense_retriever

    pipelines: dict[str, Any] = {}
    if "A" in wanted:
        pipelines["A"] = ConditionAPipeline(adapter=adapter, trace_dir=out / "traces_a")
    if set(wanted) & {"B", "C", "D"}:
        started = time.perf_counter()
        dense = load_shared_dense_retriever(DEFAULT_CORPUS_PATH, local_files_only=True)  # offline: never touches the network
        gold = FrozenCorpusGoldStore(DEFAULT_CORPUS_PATH)
        print(f"  Dense E5 chargé, {len(dense.corpus)} exemples d'entraînement embarqués en {time.perf_counter() - started:.1f} s")
        if "B" in wanted:
            pipelines["B"] = ConditionBPipeline(dense=dense, gold_source=gold, token_counter=counter, adapter=adapter, trace_dir=out / "traces_b")
        if "C" in wanted:
            pipelines["C"] = ConditionCPipeline(dense=dense, bm25=BM25Retriever(dense.corpus), gold_source=gold, token_counter=counter, adapter=adapter,
                                                trace_dir=out / "traces_c")
        if "D" in wanted:
            pipelines["D"] = ConditionDPipeline(dense=dense, gold_source=gold, token_counter=counter, adapter=adapter, trace_dir=out / "traces_d")
    return pipelines


def prompt_measure(query: dict[str, Any], demonstrations: list[dict[str, Any]], counter: Any, condition: str) -> dict[str, Any]:
    """Size of the exact prompt the adapter builds for this query (same function, same validation)."""
    from scripts import experiment_adapter as ea
    from scripts import protocol_context as pc

    ref, demos = ea._validate_call_inputs("demo", condition, query["id"], query["text"], query["reference_date"], demonstrations)
    messages = ea.build_messages(query["text"], ref, demos)
    counts = pc.count_prompt_tokens(messages, ea.OUTPUT_SCHEMA, counter)
    required = counts["prompt_tokens"] + pc.RESERVED_GENERATION_TOKENS
    return {**counts, "required_tokens": required, "num_ctx": pc.NUM_CTX, "fits": required <= pc.NUM_CTX, "prompt_hash": ea.prompt_hash(messages)}


def summarize(condition: str, result: Any, wall_s: float, query: dict[str, Any], counter: Any) -> dict[str, Any]:
    """One uniform record per condition, built only from what the pipeline returned."""
    adapter_trace = result.adapter_trace
    if condition == "A":
        trace, packed = result.pipeline_trace, None
        view: dict[str, Any] = {"retrieval": None, "demos": None}
    else:
        trace = getattr(result, "retrieval_trace", None) or result.trace
        packed = result.packed
        view = {"retrieval": {"dense_top": [(h.example_id, h.rank, round(h.score, 4)) for h in result.dense_hits[:5]]},
                "demos": {"accepted_ids": list(packed.accepted_ids), "skipped_ids": list(packed.skipped_ids), "tokens": packed.token_count,
                          "max_tokens": packed.max_tokens, "max_demos": packed.max_demos}}
        if condition == "C":
            view["retrieval"]["bm25_top"] = [(h.example_id, h.rank, round(h.score, 3)) for h in result.bm25_hits[:5]]
            view["retrieval"]["rrf_top"] = [(f.example_id, f.rank, round(f.rrf_score, 5), f.dense_rank, f.bm25_rank) for f in result.fused[:5]]
    prompt = prompt_measure(query, list(packed.demonstrations) if packed else [], counter, condition)
    output = adapter_trace.parsed_output if adapter_trace.schema_valid else None
    view.update({"condition": condition, "name": NAMES[condition], "wall_s": round(wall_s, 2), "status": trace["status"], "adapter_status": adapter_trace.status,
                 "schema_valid": adapter_trace.schema_valid, "validation_errors": list(adapter_trace.validation_errors),
                 "adapter_latency_ms": adapter_trace.latency_ms, "pipeline_latency_ms": trace.get("latency_ms"), "prompt_hash": adapter_trace.prompt_hash,
                 "prompt": prompt, "prompt_consistent": prompt["prompt_hash"] == adapter_trace.prompt_hash, "output": output, "raw_output": None, "guard": None})
    if condition != "A":
        view["trace_demo_block_sha256"] = trace.get("demo_block_sha256")
    if condition == "D":
        view["raw_output"], view["output"], view["guard"] = result.raw_output, result.guarded_output, result.guard
        view["guard_applied"] = result.guard_applied
    return view


def run_pipelines(pipelines: dict[str, Any], query: dict[str, Any], run_id: str, counter: Any, console: Console, pause: bool, mode: str,
                  before_each=None) -> list[dict[str, Any]]:
    views = []
    for condition in CONDITIONS:
        if condition not in pipelines:
            continue
        console.rule(f"Condition {condition} — {NAMES[condition]}")
        print(" " + mode_banner(console, mode))
        if before_each:
            before_each(condition)
        print(console.dim("  … en cours (récupération, pas de génération)" if mode == "retrieval-only" else "  … en cours (récupération puis génération)"), flush=True)
        started = time.perf_counter()
        try:
            result = pipelines[condition].run(query["text"], experiment_id=f"{run_id}-{query['id']}-{condition}", query_id=query["id"],
                                              reference_date=query["reference_date"])
            view = summarize(condition, result, time.perf_counter() - started, query, counter)
        except Exception as exc:  # noqa: BLE001  a failure is shown, never hidden, never replaced by an empty answer
            view = {"condition": condition, "name": NAMES[condition], "status": "pipeline_error", "wall_s": round(time.perf_counter() - started, 2),
                    "error": f"{type(exc).__name__}: {exc}", "output": None, "raw_output": None, "guard": None, "schema_valid": False,
                    "validation_errors": [str(exc)], "retrieval": None, "demos": None}
        render_condition(console, view, mode)
        views.append(view)
        if pause and sys.stdin.isatty() and condition != "D":
            input(console.dim("  [Entrée pour la condition suivante] "))
    return views


# ------------------------------------------------------------------------------------------------ rendering


def render_condition(console: Console, view: dict[str, Any], mode: str = "live") -> None:
    c = view["condition"]
    if view.get("retrieval"):
        r = view["retrieval"]
        print(f"  1. Dense (E5) : top-1 {r['dense_top'][0][0]} (cos {r['dense_top'][0][2]})   " + ", ".join(i for i, *_ in r["dense_top"]))
        if "bm25_top" in r:
            print("     BM25 : " + ", ".join(i for i, *_ in r["bm25_top"]) + "   |   fusion RRF k=60 : " + ", ".join(i for i, *_ in r["rrf_top"]))
    if view.get("demos"):
        d = view["demos"]
        print(f"  2. Tassement : {len(d['accepted_ids'])} démonstrations complètes retenues ({d['tokens']} / {d['max_tokens']} tokens), {len(d['skipped_ids'])} écartée(s)")
    elif c == "A":
        print("  1. Aucune récupération, aucune démonstration (prompt gelé + requête)")
    if view.get("prompt"):
        p = view["prompt"]
        print(f"  3. Prompt : {p['prompt_tokens']} tokens + 1024 réservés = {p['required_tokens']} / {p['num_ctx']} "
              f"{'(rentre)' if p['fits'] else console.red('(NE RENTRE PAS)')}"
              + ("" if view.get("prompt_consistent", True) else console.red("  ⚠ empreinte du prompt différente de celle de l'adaptateur")))
    if view["status"] == "adapter_not_generated":
        print("  4. Génération : " + console.yellow("non exécutée dans ce mode"))
        print()
        return
    if view["status"] == "pipeline_error" or not view.get("schema_valid"):
        label = view.get("error") or "; ".join(view["validation_errors"]) or view["status"]
        print("  4. Génération : " + console.red(f"ÉCHEC ({view['status']}) : {label}"))
        print()
        return
    latency = view.get("adapter_latency_ms")
    if mode == "self-test":
        print(f"  4. Génération " + console.red("SIMULÉE") + f" (rejeu de la sortie officielle enregistrée, {latency / 1000:.1f} s sans valeur de mesure)   →   JSON valide, contrat respecté " + console.green("✔"))
    else:
        print(f"  4. Génération (Qwen2.5-7B affiné, température 0, graine 0) : {latency / 1000:.1f} s   →   JSON valide, contrat CoalitionTravel respecté " + console.green("✔"))
    if c == "D" and view.get("guard"):
        g = view["guard"]
        counts = {s: sum(1 for v in g["field_status"].values() if v == s) for s in ("supported", "unverified", "unsupported", "empty", "default")}
        print(f"  5. Guard (déterministe, {view['pipeline_latency_ms'].get('guard', 0):.1f} ms, aucun appel au modèle) : " + ", ".join(f"{k} {v}" for k, v in counts.items() if v))
        for field, reason in g["rejected"].items():
            print("     " + console.red(f"REJETÉ {field}") + f" : {reason}  (valeur brute du modèle : {short(view['raw_output'].get(field))})")
        if g["clarify"]:
            print("     " + console.yellow(f"à clarifier auprès de l'utilisateur : {', '.join(g['clarify'])}"))
        if g["unverified"]:
            print("     " + console.dim(f"non vérifiés (conservés, signalés) : {', '.join(g['unverified'])}"))
    shown = {k: v for k, v in (view["output"] or {}).items() if v not in UNKNOWN}
    print("  → " + short(shown, 200))
    print()


def render_comparison(console: Console, views: list[dict[str, Any]], expected: dict[str, Any] | None) -> None:
    done = [v for v in views if v.get("output") is not None]
    if not done:
        return
    console.rule("Comparaison champ par champ (valeurs renseignées ou divergentes)")
    print(console.bold(f" {'champ':<30}" + "".join(f"{v['condition']:<24}" for v in done) + ("référence (validation)" if expected else "")))
    outs = {v["condition"]: v["output"] for v in done}
    for field in FIELDS:
        values = [outs[c].get(field) for c in outs]
        ref = expected.get(field) if expected else None
        if all(x in UNKNOWN for x in values) and (not expected or ref in UNKNOWN):
            continue
        differ = len({json.dumps(x, sort_keys=True, ensure_ascii=False) for x in values}) > 1
        row = f" {field:<30}" + "".join(f"{short(outs[c].get(field), 22):<24}" for c in outs) + (short(ref, 40) if expected else "")
        print(console.yellow(row) if differ else row)
    if expected:
        print(console.dim("  (la référence n'est affichée qu'après les générations ; aucun pipeline ne la reçoit)"))
    print()


def render_summary(console: Console, views: list[dict[str, Any]], scores: dict[str, Any] | None, mode: str = "live") -> None:
    console.rule("Synthèse")
    print(console.bold(f" {'cond.':<6}{'état':<24}{'JSON':<7}{'démos':<7}{'prompt (tok)':<14}{'génération (s)':<16}" + ("exact (scoreur officiel)" if scores else "")))
    for v in views:
        ok = v.get("schema_valid")
        demos = len(v["demos"]["accepted_ids"]) if v.get("demos") else len(v.get("recorded_accepted_ids") or [])
        prompt = v["prompt"]["prompt_tokens"] if v.get("prompt") else "-"
        lat = f"{v['adapter_latency_ms'] / 1000:.1f}" if v.get("adapter_latency_ms") and v["status"] != "adapter_not_generated" else "-"
        lat = "simulée" if mode == "self-test" and lat != "-" else lat
        verdict = ""
        if scores is not None and v["condition"] in scores:
            s = scores[v["condition"]]
            wrong = [name for name, good in s["fields"].items() if not good]
            verdict = console.green("✔ exact") if s["exact"] else console.red(f"✘ {len(wrong)} champ(s) faux : {', '.join(wrong)}")
        cell = "-" if v["status"] == "adapter_not_generated" else ("✔" if ok else "✘")
        print(f" {v['condition']:<6}{v['status']:<24}{cell:<7}{demos:<7}{prompt!s:<14}{lat:<16}{verdict}")
    print()


def render_replay(console: Console, recorded: dict[str, Any], wanted: tuple[str, ...]) -> list[dict[str, Any]]:
    """Print the OFFICIAL recorded outputs of one validation query. Never labelled live."""
    views = []
    for condition in wanted:
        row = recorded["rows"][condition]
        console.rule(f"Condition {condition} — {NAMES[condition]}   [ENREGISTRÉ, pas en direct]")
        views.append({"condition": condition, "name": NAMES[condition], "status": "recorded", "schema_valid": row.get("schema_valid", True), "output": row.get("parsed_output"),
                      "raw_output": row.get("raw_output"), "guard": row.get("guard"), "validation_errors": row.get("validation_errors") or [], "retrieval": None, "demos": None,
                      "adapter_latency_ms": row.get("adapter_latency_ms"), "recorded_accepted_ids": row.get("accepted_ids")})
        print(f"  latence de génération enregistrée : {row['adapter_latency_ms'] / 1000:.1f} s   démonstrations : {len(row.get('accepted_ids') or [])}")
        if condition == "D" and row.get("guard"):
            g = row["guard"]
            for field, reason in g["rejected"].items():
                print("     " + console.red(f"REJETÉ {field}") + f" : {reason}  (valeur brute du modèle : {short((row.get('raw_output') or {}).get(field))})")
            print("     à clarifier : " + (", ".join(g["clarify"]) or "—") + "   |   non vérifiés : " + (", ".join(g["unverified"]) or "—"))
        print("  → " + short({k: v for k, v in (row.get("parsed_output") or {}).items() if v not in UNKNOWN}, 200))
        print()
    return views


# ------------------------------------------------------------------------------------------------ equivalence with the official run, scoring


def equivalence(view: dict[str, Any], recorded: dict[str, Any]) -> dict[str, bool]:
    """Compare one condition's result with the official recorded row of the same query."""
    c = view["condition"]
    row = recorded["rows"][c]
    checks: dict[str, bool] = {}
    if c != "A" and view.get("demos"):
        checks["demonstrations (ids)"] = view["demos"]["accepted_ids"] == row["accepted_ids"]
        checks["demo block SHA-256"] = view.get("trace_demo_block_sha256") == row.get("demo_block_sha256")
    recorded_hash = recorded.get("prompt_hash", {}).get(c)
    if recorded_hash:
        checks["prompt hash"] = view.get("prompt_hash") == recorded_hash
    if view.get("schema_valid"):
        checks["output"] = view["output"] == row["parsed_output"]
        if c == "D" and view.get("guard") and row.get("guard"):
            checks["raw output"] = view["raw_output"] == row["raw_output"]
            for key in ("rejected", "clarify", "unverified", "field_status", "evidence"):
                checks[f"guard.{key}"] = view["guard"][key] == row["guard"][key]
    return checks


def official_scores(args: argparse.Namespace, query: dict[str, Any], views: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Per-condition score of one request with the OFFICIAL CoalitionTravel scorer (validation reference only)."""
    if not query.get("expected"):
        return None
    from scripts import protocol_consolidate as consolidate
    from scripts import run_condition_c_validation as shared

    root = Path(args.source_root or os.environ.get("RIFT_COALITIONTRAVEL_ROOT", ""))
    scorer = consolidate.make_official_scorer(shared.load_coalitiontravel(root))
    record = {"expected": query["expected"], "reference_date": query["reference_date"]}
    return {v["condition"]: scorer(record, v["output"]) for v in views if v.get("output") is not None}


# ------------------------------------------------------------------------------------------------ main


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    for name in ("check", "retrieval-only", "live", "replay", "self-test", "export-recorded"):
        mode.add_argument(f"--{name}", action="store_const", const=name, dest="mode")
    parser.add_argument("--validation-id", nargs="+", metavar="ID", help="VALIDATION query id(s), e.g. val-0007 (the test split is unreachable)")
    parser.add_argument("--text", help="free request text (synthetic)")
    parser.add_argument("--reference-date", help="reference date of the request, YYYY-MM-DD (with --text)")
    parser.add_argument("--conditions", default="ABCD", help="subset to run, e.g. AD (default ABCD)")
    parser.add_argument("--repo", help="path of the RIFT repository (folder containing scripts/ and rift_d/)")
    parser.add_argument("--source-root", help="CoalitionTravel checkout (validation view and official scorer)")
    parser.add_argument("--recorded-dir", help="folder of recorded official rows (default: <kit>/recorded)")
    parser.add_argument("--gguf", help="path of the frozen GGUF (default: Ollama blob)")
    parser.add_argument("--out", help="output folder (default: <kit>/output/<UTC time>), never inside the repository")
    parser.add_argument("--pause", action="store_true", help="wait for Enter between conditions (screen recording)")
    parser.add_argument("--show-reference", action="store_true", help="show the validation reference and the official score AFTER the generations")
    parser.add_argument("--no-warmup", action="store_true", help="live mode: do not pre-load the model before the first condition")
    parser.add_argument("--no-color", action="store_true")
    args = parser.parse_args(argv)
    console = Console(color=sys.stdout.isatty() and not args.no_color and "NO_COLOR" not in os.environ)
    if os.environ.get("RIFT_DEMO_SHOW_PATHS") != "1":
        home = str(Path.home())
        sys.stdout, sys.stderr = HideHome(sys.stdout, home), HideHome(sys.stderr, home)
    repo = resolve_repo(args.repo)
    prepare_environment(repo)
    wanted = tuple(c for c in CONDITIONS if c in args.conditions.upper())
    if not wanted:
        raise SystemExit("--conditions must contain at least one of A, B, C, D")
    recorded_dir = Path(args.recorded_dir) if args.recorded_dir else KIT / "recorded"

    from scripts import protocol_common as common

    started_utc = datetime.now(timezone.utc)
    run_id = started_utc.strftime("rift-demo-%Y%m%dT%H%M%SZ")
    out = Path(args.out) if args.out else KIT / "output" / run_id
    if repo in out.resolve().parents or out.resolve() == repo:
        raise SystemExit("refusing to write inside the RIFT repository: choose another --out")
    out.mkdir(parents=True, exist_ok=True)
    began = time.perf_counter()

    console.rule("RIFT — démonstration : une requête, quatre approches", char="█")
    print(" " + mode_banner(console, args.mode))
    with common.forbid_test_split():
        checks = check_environment(repo, args, MODE_GROUPS[args.mode])
        ok = print_checks(console, checks)
        (out / "environment_checks.json").write_text(json.dumps(checks, indent=1, ensure_ascii=False), encoding="utf-8")
        if args.mode == "check":
            print(f"\n rapport : {out / 'environment_checks.json'}")
            return 0 if ok else 2
        if not ok:
            print(console.red("\n Environnement incomplet pour ce mode : arrêt avant tout calcul (aucun repli, aucune sortie fabriquée)."))
            return 2
        queries = load_queries(args, repo, recorded_dir)

        if args.mode == "export-recorded":
            recorded_dir.mkdir(parents=True, exist_ok=True)
            for query in queries:
                recorded = recorded_from_repo(repo, query)
                if recorded is None:
                    raise SystemExit(f"{query['id']}: official rows not found under {repo / 'runs'}")
                (recorded_dir / f"{query['id']}.json").write_text(json.dumps(recorded, indent=1, ensure_ascii=False, sort_keys=True), encoding="utf-8")
                print(f" exporté : {recorded_dir / (query['id'] + '.json')}")
            return 0

        per_query: list[dict[str, Any]] = []
        exit_code = 0
        context_summary = None
        if args.mode == "replay":
            for query in queries:
                recorded = load_recorded(repo, query["id"], recorded_dir, query)
                if recorded is None:
                    raise SystemExit(f"{query['id']}: no recorded official rows (recorded/{query['id']}.json or the repo runs/)")
                console.rule(f"Requête {query['id']}" + (f" ({query['case_type']})" if query.get("case_type") else ""))
                print(f" source : {query['source']}   |   date de référence : {query['reference_date']}\n « {query['text']} »\n")
                views = render_replay(console, recorded, wanted)
                expected = query.get("expected") if args.show_reference else None
                render_comparison(console, views, expected)
                scores = official_scores(args, query, views) if args.show_reference else None
                render_summary(console, views, scores, args.mode)
                per_query.append({"query": {k: v for k, v in query.items() if k != "expected"}, "conditions": views, "official_score": scores})
        else:
            from scripts import experiment_adapter, model_setup, protocol_context
            from scripts.gguf_token_counter import GGUFTokenCounter

            gguf = find_gguf(args.gguf, model_setup.MANIFEST)
            counter = GGUFTokenCounter(gguf, None)
            simulated = SimulatedModel() if args.mode == "self-test" else None
            adapter = NotGeneratedAdapter() if args.mode == "retrieval-only" else experiment_adapter.ExperimentAdapter(trace_dir=out / "adapter_traces")
            print(" Construction des pipelines (mêmes classes et mêmes paramètres que les runners officiels)…")
            pipelines = build_pipelines(out, adapter, counter, wanted)
            context_log = out / "context_checks.jsonl"
            patches = []
            patch_object = __import__("unittest.mock", fromlist=["patch"]).patch.object
            if args.mode == "live":
                patches.append(patch_object(model_setup, "api", protocol_context.guarded_api(model_setup.api, counter, log_path=context_log)))
            elif args.mode == "self-test":
                patches.append(patch_object(model_setup, "api", protocol_context.guarded_api(simulated, counter, log_path=context_log)))
            with contextlib.ExitStack() as stack:
                for patch in patches:
                    stack.enter_context(patch)
                if args.mode == "live" and not args.no_warmup:
                    print(" Préchauffe : chargement du modèle en mémoire (hors mesure des conditions)…", flush=True)
                    begin = time.perf_counter()
                    try:
                        model_setup.api("/api/generate", {"model": model_setup.MANIFEST["ollama_name"], "prompt": "", "stream": False, "keep_alive": "30m",
                                                          "options": {"num_ctx": protocol_context.NUM_CTX}}, timeout_seconds=600)
                        print(f"  modèle prêt en {time.perf_counter() - begin:.1f} s")
                    except Exception as exc:  # noqa: BLE001
                        print(console.yellow(f"  préchauffe impossible ({type(exc).__name__}: {str(exc)[:100]}); la première condition portera le chargement"))
                for query in queries:
                    console.rule(f"Requête {query['id']}" + (f" ({query['case_type']})" if query.get("case_type") else ""))
                    print(f" source : {query['source']}   |   date de référence : {query['reference_date']}\n « {query['text']} »\n")
                    recorded = load_recorded(repo, query["id"], recorded_dir, query)
                    before_each = None
                    if simulated is not None:
                        if recorded is None:
                            raise SystemExit(f"{query['id']}: --self-test needs the recorded official rows of this query")
                        answers = {c: (recorded.get("raw_model_response") or {}).get(c) or model_output_of(c, recorded["rows"][c]) for c in wanted}
                        missing = [c for c, a in answers.items() if a is None]
                        if missing:
                            raise SystemExit(f"{query['id']}: no recorded model output for {missing}; choose another validation id for the self-test")
                        before_each = lambda condition, answers=answers: simulated.load([answers[condition]])  # noqa: E731
                    views = run_pipelines(pipelines, query, run_id, counter, console, args.pause, args.mode, before_each)
                    expected = query.get("expected") if args.show_reference else None
                    render_comparison(console, views, expected)
                    scores = official_scores(args, query, views) if args.show_reference else None
                    render_summary(console, views, scores, args.mode)
                    eq = {v["condition"]: equivalence(v, recorded) for v in views if v["status"] in ("ok", "adapter_not_generated")} if recorded else {}
                    if eq:
                        console.rule("Écart avec l'enregistrement officiel de la même requête")
                        for c, checks_c in eq.items():
                            bad = [k for k, v in checks_c.items() if not v]
                            print(f" {c} : " + (console.green("identique sur tous les points comparés") if not bad else console.red("DIFFÉRENCES : " + ", ".join(bad)))
                                  + console.dim(f"   ({len(checks_c)} points : {', '.join(checks_c)})"))
                        print()
                        if args.mode in ("self-test", "retrieval-only") and any(not ok_ for c in eq.values() for ok_ in c.values()):
                            exit_code = 4
                    if args.mode in ("self-test", "retrieval-only") and any(not v.get("prompt_consistent", True) for v in views):
                        exit_code = 4
                    if any(v["status"] not in ("ok", "adapter_not_generated") for v in views):
                        exit_code = exit_code or 3
                    per_query.append({"query": {k: v for k, v in query.items() if k != "expected"}, "conditions": views, "official_score": scores,
                                      "equivalence_with_official": eq})
            if args.mode == "live" and context_log.is_file():
                context_summary = protocol_context.summarize_log(context_log)
                print(" Journal de contexte (aucune coupure attendue) : " + json.dumps(context_summary, ensure_ascii=False))
            if args.mode in ("self-test", "retrieval-only") and any(q.get("equivalence_with_official") for q in per_query):
                print(" AUTO-VÉRIFICATION : " + (console.green("RÉUSSIE") if exit_code == 0 else console.red("ÉCHEC")))
        report = {"run_id": run_id, "mode": args.mode, "live": args.mode == "live", "simulated": args.mode == "self-test", "recorded": args.mode == "replay",
                  "started_utc": started_utc.isoformat(), "elapsed_s": round(time.perf_counter() - began, 1), "queries": per_query, "context_summary": context_summary,
                  "environment": {c["name"]: c["detail"] for c in checks}, "test_split": "never opened (protocol guard active)", "out": str(out)}
        (out / "demo_report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
        print(f" rapport JSON : {out / 'demo_report.json'}   (durée totale {report['elapsed_s']} s)")
        return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
