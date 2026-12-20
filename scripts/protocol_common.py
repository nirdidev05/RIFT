"""Shared building blocks of the RIFT A/B/C experimental protocol (standard library only).

* per-query states (``success``, ``input_error``, ``generation_error``, ``parse_error``,
  ``scoring_error``, ``interrupted``) and the classification of a result row;
* a guard that makes any ``open()`` of a test-split file raise, whatever code asks for it;
* the verification of the frozen protocol against its real sources (model manifest, corpus manifest,
  code constants, files on disk). No frozen value is duplicated here: every check compares two
  existing sources of truth with each other;
* the rich per-run ``protocol_manifest.json`` (git, model, environment, data, prompt, generation,
  retrieval, packer, execution), written beside the existing ``run_manifest.json`` and linked to it by
  its SHA-256. The ``run_manifest.json`` itself (identity checked on ``--resume``) is not changed.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.metadata
import json
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_VERSION = "rift-protocol-v1"
CONDITIONS = ("A", "B", "C")

# --------------------------------------------------------------------------- per-query states

SUCCESS = "success"
INPUT_ERROR = "input_error"
GENERATION_ERROR = "generation_error"
PARSE_ERROR = "parse_error"
SCORING_ERROR = "scoring_error"
INTERRUPTED = "interrupted"
STATUSES = (SUCCESS, INPUT_ERROR, GENERATION_ERROR, PARSE_ERROR, SCORING_ERROR, INTERRUPTED)

_PARSE_STATUSES = {"invalid_json": "invalid_json", "schema_invalid": "schema_invalid"}
_GENERATION_STATUSES = {"provider_error", "model_unavailable", "model_mismatch", "bad_response"}
_PIPELINE_STAGE_ERROR = re.compile(r"^condition_[abc]_(?P<stage>[a-z0-9]+)_error$")


def classify_row_status(row: Mapping[str, Any]) -> tuple[str, str | None]:
    """State of one result row and a precise detail (never an empty answer standing for a failure).

    ``success``: the adapter returned JSON that satisfies the schema. ``parse_error``: the model answered
    but the JSON is invalid (``invalid_json``) or breaks the schema (``schema_invalid``); the two are
    kept apart in the detail. ``generation_error``: no usable model answer (provider, model identity,
    bad response, or a retrieval/packing/adapter stage that failed before an answer existed; the real
    stage is kept in the detail). ``input_error`` is reserved for rejected inputs.
    ``scoring_error`` is assigned later, at scoring time, and ``interrupted`` to a query without a row.
    A wrong answer is never an error: it is a ``success`` with a wrong value.
    """
    error = row.get("error")
    adapter_status = row.get("adapter_status")
    if isinstance(error, str) and error.startswith("input_error"):
        return INPUT_ERROR, error
    if adapter_status == "ok" and error is None and row.get("schema_valid") is True:
        return SUCCESS, None
    if adapter_status in _PARSE_STATUSES:
        return PARSE_ERROR, _PARSE_STATUSES[adapter_status]
    if adapter_status in _GENERATION_STATUSES:
        return GENERATION_ERROR, adapter_status
    if isinstance(error, str):
        match = _PIPELINE_STAGE_ERROR.match(error)
        if match:
            return GENERATION_ERROR, f"pipeline_stage:{match.group('stage')}"
    return GENERATION_ERROR, f"unclassified:{adapter_status or error or 'no_status'}"


# --------------------------------------------------------------------------- test split guard

TEST_SPLIT_FILENAMES = frozenset({"eval_test.jsonl", "test.jsonl", "eval_test_no_policy.jsonl"})
_guard_depth = 0
_hook_installed = False


class TestSplitAccessError(RuntimeError):
    """Code tried to open a file of the final test split."""

    __test__ = False  # not a test case, despite the name


def _audit_open(event: str, args: tuple) -> None:
    if _guard_depth and event == "open" and args:
        target = args[0]
        if isinstance(target, (str, bytes, os.PathLike)):
            if os.path.basename(os.fsdecode(target)) in TEST_SPLIT_FILENAMES:
                raise TestSplitAccessError(f"the test split must not be opened during the protocol: {target!r}")


@contextlib.contextmanager
def forbid_test_split() -> Iterator[None]:
    """While active, opening any test-split file raises :class:`TestSplitAccessError`.

    The audit hook is process-wide and cannot be removed; it is inert outside this context.
    """
    global _guard_depth, _hook_installed
    if not _hook_installed:
        sys.addaudithook(_audit_open)
        _hook_installed = True
    _guard_depth += 1
    try:
        yield
    finally:
        _guard_depth -= 1


# --------------------------------------------------------------------------- small utilities


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{number}: invalid JSON: {exc}") from exc
    return rows


def percentile(values: Sequence[float], fraction: float) -> float | None:
    """Nearest-rank percentile (same convention as the runners' p95)."""
    ordered = sorted(values)
    if not ordered:
        return None
    import math

    return ordered[max(0, math.ceil(fraction * len(ordered)) - 1)]


def distribution(values: Iterable[float]) -> dict[str, float | int | None]:
    data = [float(v) for v in values]
    if not data:
        return {"n": 0, "mean": None, "median": None, "min": None, "max": None, "p90": None, "p95": None, "p99": None}
    return {
        "n": len(data),
        "mean": statistics.fmean(data),
        "median": statistics.median(data),
        "min": min(data),
        "max": max(data),
        "p90": percentile(data, 0.90),
        "p95": percentile(data, 0.95),
        "p99": percentile(data, 0.99),
    }


# --------------------------------------------------------------------------- environment, git


def _version(distribution_name: str) -> str | None:
    try:
        return importlib.metadata.version(distribution_name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _command(*args: str) -> str | None:
    try:
        completed = subprocess.run(args, capture_output=True, text=True, timeout=20, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return (completed.stdout + completed.stderr).strip() or None


def ollama_cli_version() -> str | None:
    """Client version of the installed Ollama CLI (no server and no model needed)."""
    candidates = [shutil.which("ollama"), "/opt/homebrew/bin/ollama", "/usr/local/bin/ollama"]
    for cli in candidates:
        if cli and Path(cli).exists():
            text = _command(cli, "--version") or ""
            match = re.search(r"client version is ([0-9]+\.[0-9]+\.[0-9]+)", text) or re.search(
                r"(?<![0-9])([0-9]+\.[0-9]+\.[0-9]+)(?![0-9])", text
            )
            return match.group(1) if match else None
    return None


def environment_info() -> dict[str, Any]:
    memory = None
    if sys.platform == "darwin":
        raw = _command("sysctl", "-n", "hw.memsize")
        memory = int(raw) if raw and raw.isdigit() else None
    elif hasattr(os, "sysconf") and "SC_PHYS_PAGES" in os.sysconf_names:
        memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    cpu_brand = _command("sysctl", "-n", "machdep.cpu.brand_string") if sys.platform == "darwin" else None
    apple_silicon = sys.platform == "darwin" and platform.machine() == "arm64"
    return {
        "python": sys.version.split()[0],
        "os": platform.platform(),
        "architecture": platform.machine(),
        "cpu": cpu_brand or platform.processor() or None,
        "cpu_count": os.cpu_count(),
        "ram_bytes": memory,
        "gpu": (
            {"kind": "apple-silicon-integrated", "note": "Ollama inference may use Metal; not queried"}
            if apple_silicon
            else {"kind": "unknown", "note": "not queried"}
        ),
        "ollama_cli": ollama_cli_version(),
        "dependencies": {
            name: _version(name)
            for name in ("numpy", "torch", "transformers", "rank-bm25", "pydantic", "scipy")
        },
    }


def git_info(root: Path = ROOT) -> dict[str, Any]:
    def run(*args: str) -> str | None:
        return _command("git", "-C", str(root), *args)

    status = run("status", "--porcelain")
    changes = [line for line in (status or "").splitlines() if line.strip()]
    return {
        "commit": run("rev-parse", "HEAD"),
        "branch": run("rev-parse", "--abbrev-ref", "HEAD"),
        "working_tree": "dirty" if changes else "clean",
        "local_modifications": changes[:100],
    }


# --------------------------------------------------------------------------- frozen protocol checks


def verify_frozen_protocol(
    *,
    gguf_path: Path | None = None,
    validation_file: Path | None = None,
    check_gguf_hash: bool = True,
) -> list[dict[str, Any]]:
    """Compare the frozen values with each other and with the files on disk.

    Returns one entry per check: ``{"check", "ok", "detail"}``. Nothing is hard-coded here: the
    reference of each check is the model manifest, the corpus manifest or a code constant that already
    exists in the repository. The test split is never opened (only its pinned metadata is read).
    """
    from scripts import dense_retriever, experiment_adapter, model_setup

    results: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        results.append({"check": name, "ok": bool(ok), "detail": detail})

    manifest = model_setup.MANIFEST
    contract = manifest["application_contract"]
    generation = manifest["ollama"]["generation"]
    corpus_manifest = json.loads((ROOT / "corpus" / "annotated_examples_v0.2.1.manifest.json").read_text("utf-8"))

    check("prompt version = model manifest", experiment_adapter.PROMPT_VERSION == contract["prompt_version"],
          f"{experiment_adapter.PROMPT_VERSION}")
    check("system prompt SHA-256 = model manifest",
          experiment_adapter.SYSTEM_PROMPT_SHA256 == contract["system_prompt_sha256"],
          experiment_adapter.SYSTEM_PROMPT_SHA256)
    schema_text = (ROOT / "model" / "travel_request_schema.json").read_text(encoding="utf-8")
    check("transport schema version recorded", bool(contract["transport_schema_version"]),
          contract["transport_schema_version"])
    check("schema file is the schema of the adapter",
          json.loads(schema_text) == experiment_adapter.OUTPUT_SCHEMA, "model/travel_request_schema.json")
    expected_generation = {k: generation[k] for k in ("temperature", "seed", "repeat_penalty", "top_k", "top_p")}
    check("generation options of the runtime = model manifest",
          model_setup.generation_options() == expected_generation, json.dumps(expected_generation))
    check("stream = false in the manifest", generation["stream"] is False, str(generation["stream"]))

    corpus_path = dense_retriever.DEFAULT_CORPUS_PATH
    corpus_sha = sha256_file(corpus_path)
    lines = sum(1 for line in corpus_path.read_bytes().splitlines() if line.strip())
    check("corpus SHA-256 = code constant", corpus_sha == dense_retriever.FROZEN_CORPUS_SHA256, corpus_sha)
    check("corpus records = code constant", lines == dense_retriever.FROZEN_CORPUS_RECORDS, str(lines))
    artifact = corpus_manifest["artifact"]
    check("corpus SHA-256 = corpus manifest", corpus_sha == artifact["sha256"], corpus_sha)
    check("corpus bytes and records = corpus manifest",
          (corpus_path.stat().st_size, lines) == (artifact["bytes"], artifact["records"]),
          f"{corpus_path.stat().st_size} bytes, {lines} records")

    if gguf_path is not None:
        path = Path(gguf_path)
        exists = path.is_file()
        check("GGUF present", exists, str(path))
        if exists:
            check("GGUF size = model manifest", path.stat().st_size == manifest["artifact"]["bytes"],
                  str(path.stat().st_size))
            if check_gguf_hash:
                digest = sha256_file(path)
                check("GGUF SHA-256 = model manifest", digest == manifest["artifact"]["sha256"], digest)
    if validation_file is not None:
        pinned = corpus_manifest["source_splits"]["validation"]["evaluation_view_sha256"]
        digest = sha256_file(Path(validation_file))
        check("validation file SHA-256 = corpus manifest", digest == pinned, digest)

    cli = ollama_cli_version()
    check("Ollama CLI version = model manifest", cli == str(manifest["ollama"]["version"]), str(cli))
    splits = corpus_manifest["source_splits"]
    check("split sizes in the corpus manifest (metadata only; the test split is never opened)",
          (splits["train"]["records"], splits["validation"]["records"], splits["test"]["records"]) == (1250, 150, 300)
          and not splits["test"]["included_in_retrieval_corpus"]
          and not splits["validation"]["included_in_retrieval_corpus"],
          "train/validation/test records from the manifest; validation and test are not retrieval candidates")
    return results


# --------------------------------------------------------------------------- integrity primitives


def canonical_json(payload: Any) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def write_json_atomic(path: Path, payload: Mapping[str, Any]) -> None:
    """Write-then-rename so a crash never leaves a half-written manifest."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8") as stream:
        stream.write(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


class RegistryError(RuntimeError):
    """The orchestration registry is missing, malformed or its hash chain is broken."""


def registry_append(path: Path, payload: Mapping[str, Any]) -> dict[str, Any]:
    """Append-only, hash-chained registry (JSON Lines).

    Every entry carries ``prev_sha256`` (the previous entry's hash) and ``entry_sha256`` over
    ``{index, prev_sha256, payload}``. Editing, removing or reordering an earlier entry breaks every
    later hash. The registry lives outside the run directories it vouches for, and stores their hashes:
    a run manifest cannot vouch for itself. The head hash printed at the end of a run can be recorded
    elsewhere (``--expected-registry-head``) to detect a registry rewritten as a whole.
    """
    path = Path(path)
    entries = registry_read(path) if path.exists() else []
    previous = entries[-1]["entry_sha256"] if entries else "0" * 64
    body = {"index": len(entries), "prev_sha256": previous, "payload": dict(payload)}
    entry = {**body, "entry_sha256": sha256_bytes(canonical_json(body))}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    return entry


def registry_read(path: Path) -> list[dict[str, Any]]:
    """Read the registry and verify the whole chain; raise :class:`RegistryError` on any break."""
    path = Path(path)
    if not path.is_file():
        raise RegistryError(f"orchestration registry missing: {path}")
    entries = []
    previous = "0" * 64
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
        try:
            entry = json.loads(line)
            body = {"index": entry["index"], "prev_sha256": entry["prev_sha256"], "payload": entry["payload"]}
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise RegistryError(f"{path}: line {number + 1} is not a registry entry: {exc}") from exc
        if entry["index"] != number or entry["prev_sha256"] != previous:
            raise RegistryError(f"{path}: chain broken at entry {number} (index or previous hash)")
        if sha256_bytes(canonical_json(body)) != entry.get("entry_sha256"):
            raise RegistryError(f"{path}: entry {number} was modified (hash mismatch)")
        previous = entry["entry_sha256"]
        entries.append(entry)
    return entries


def registry_head(path: Path) -> str | None:
    entries = registry_read(path)
    return entries[-1]["entry_sha256"] if entries else None


def dirty_files(root: Path = ROOT) -> list[str]:
    """Git status lines that make the working tree unfit for an official run.

    Ignored: ``.DS_Store`` files (macOS noise, never code) and untracked outputs under ``runs/`` (the
    results an interrupted official run has itself written, which a ``--resume`` must not trip over).
    Everything else, including untracked source files, counts. Nothing is cleaned or reset.
    """
    status = _command("git", "-C", str(root), "status", "--porcelain", "--untracked-files=all")
    if status is None:
        return ["<git status unavailable>"]
    offending = []
    for line in status.splitlines():
        if not line.strip():
            continue
        code, name = line[:2], line[3:].strip().strip('"')
        if Path(name).name == ".DS_Store":
            continue
        if code == "??" and name.startswith("runs/"):
            continue
        offending.append(line)
    return offending


# --------------------------------------------------------------------------- protocol manifest


def model_identity(*, gguf_path: Path | None, gguf_sha256: str | None, model_digest: str | None) -> dict[str, Any]:
    """The model identity recorded identically for A, B and C (one function, one source of truth)."""
    from scripts import model_setup, protocol_context

    manifest = model_setup.MANIFEST
    gguf = Path(gguf_path) if gguf_path else None
    return {
        "ollama_name": manifest["ollama_name"],
        "ollama_digest": model_digest,
        "frozen_ollama_digest": manifest["ollama"]["model_digest"],
        "ollama_version_expected": manifest["ollama"]["version"],
        "ollama_cli_version": ollama_cli_version(),
        "gguf_path": str(gguf) if gguf else None,
        "gguf_bytes": gguf.stat().st_size if gguf and gguf.is_file() else None,
        "gguf_sha256": gguf_sha256,
        "frozen_gguf_bytes": manifest["artifact"]["bytes"],
        "frozen_gguf_sha256": manifest["artifact"]["sha256"],
        "generation": manifest["ollama"]["generation"],
        "context": protocol_context.context_configuration(),
    }


PURPOSE_OFFICIAL = "official"
PURPOSE_TECHNICAL_PREFLIGHT = "technical_preflight"
PURPOSES = (PURPOSE_OFFICIAL, PURPOSE_TECHNICAL_PREFLIGHT)


def build_start_manifest(
    *,
    condition: str,
    run_id: str,
    protocol_id: str,
    simulated: bool,
    expected_queries: int,
    validation_file: Path | None,
    validation_sha256: str | None,
    gguf_path: Path | None,
    gguf_sha256: str | None,
    git: Mapping[str, Any] | None = None,
    environment: Mapping[str, Any] | None = None,
    purpose: str = PURPOSE_TECHNICAL_PREFLIGHT,
) -> dict[str, Any]:
    """The manifest written BEFORE the run starts (status ``running``); everything known up front.

    ``purpose`` is fail-closed: unless the caller explicitly says ``official`` the run is a technical
    preflight and is never ``official_eligible``.
    """
    from scripts import dense_retriever, experiment_adapter, model_setup

    if purpose not in PURPOSES:
        raise ValueError(f"unknown purpose {purpose!r}; expected one of {PURPOSES}")

    git_state = dict(git) if git is not None else git_info()
    git_state["dirty_files"] = dirty_files()
    manifest = model_setup.MANIFEST
    return {
        "identification": {
            "run_id": run_id,
            "protocol_id": protocol_id,
            "experiment_id": run_id,
            "condition": condition,
            "created_utc": utc_now(),
            "finished_utc": None,
            "status": "running",
            "protocol_version": PROTOCOL_VERSION,
            "simulated": simulated,
            "purpose": purpose,
            "simulated_note": (
                "SIMULATED RUN: the model answers were canned test doubles; nothing here is an experimental result"
                if simulated else None
            ),
            "official_eligible": (not simulated) and purpose == PURPOSE_OFFICIAL and not git_state["dirty_files"],
        },
        "run_manifest": {"file": "run_manifest.json", "sha256": None},
        "git": git_state,
        "model": model_identity(gguf_path=gguf_path, gguf_sha256=gguf_sha256, model_digest=None),
        "environment": dict(environment) if environment is not None else environment_info(),
        "data": {
            "corpus_version": "0.2.1",
            "corpus_sha256": dense_retriever.FROZEN_CORPUS_SHA256,
            "corpus_records": dense_retriever.FROZEN_CORPUS_RECORDS,
            "validation_file": str(validation_file) if validation_file else None,
            "validation_sha256": validation_sha256,
            "expected_queries": expected_queries,
        },
        "prompt": {
            "version": experiment_adapter.PROMPT_VERSION,
            "system_prompt_sha256": experiment_adapter.SYSTEM_PROMPT_SHA256,
            "schema_version": manifest["application_contract"]["transport_schema_version"],
        },
        "generation": manifest["ollama"]["generation"],
        "retrieval": {"strategy": "none", "demonstrations": 0} if condition == "A" else "see run_manifest.json parameters.pipeline",
        "packer": {"strategy": "none", "demonstrations": 0} if condition == "A" else "see run_manifest.json parameters.pipeline",
        "execution": {"queries_recorded": 0, "successes": 0, "errors": 0, "interrupted": 0},
    }


def finalize_protocol_manifest(
    manifest: Mapping[str, Any], run_dir: Path, *, status: str, context_summary: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Update a start manifest with the run's outcome. Initial information is never dropped."""
    final = json.loads(json.dumps(manifest))
    run_dir = Path(run_dir)
    run_manifest_path, results_path = run_dir / "run_manifest.json", run_dir / "results.jsonl"
    rows = read_jsonl(results_path) if results_path.is_file() else []
    statuses = [classify_row_status(row)[0] for row in rows]
    expected = final["data"]["expected_queries"]
    totals = [row["latency_ms"]["total"] for row in rows
              if isinstance(row.get("latency_ms"), dict) and "total" in row["latency_ms"]]
    final["identification"]["finished_utc"] = utc_now()
    final["identification"]["status"] = status
    if run_manifest_path.is_file():
        run_manifest = json.loads(run_manifest_path.read_text(encoding="utf-8"))
        parameters = run_manifest.get("parameters") or {}
        pipeline = parameters.get("pipeline") or {}
        final["run_manifest"] = {"file": "run_manifest.json", "sha256": sha256_file(run_manifest_path)}
        final["model"]["ollama_digest"] = run_manifest.get("model_digest")
        final["data"]["validation_sha256"] = run_manifest.get("dataset_sha256")
        final["prompt"]["schema_sha256"] = parameters.get("output_schema_sha256")
        final["generation"] = parameters.get("generation")
        if final["identification"]["condition"] != "A":
            final["data"]["corpus_sha256"] = pipeline.get("corpus_sha256")
            final["data"]["corpus_records"] = pipeline.get("corpus_records")
            final["retrieval"] = {key: pipeline.get(key) for key in ("dense", "bm25", "rrf") if key in pipeline}
            final["packer"] = pipeline.get("packing")
    final["execution"] = {
        "queries_recorded": len(rows),
        "expected_queries": expected,
        "successes": statuses.count(SUCCESS),
        "errors": len(rows) - statuses.count(SUCCESS),
        "interrupted": max(0, expected - len(rows)),
        "states": {state: statuses.count(state) for state in STATUSES},
        "total_time_ms": sum(totals) if totals else None,
        "latency_ms": distribution(totals),
        "results_sha256": sha256_file(results_path) if results_path.is_file() else None,
        "context_checks": dict(context_summary) if context_summary is not None else None,
    }
    return final


__all__ = [
    "RegistryError",
    "build_start_manifest",
    "canonical_json",
    "dirty_files",
    "finalize_protocol_manifest",
    "model_identity",
    "registry_append",
    "registry_head",
    "registry_read",
    "write_json_atomic",
    "CONDITIONS",
    "GENERATION_ERROR",
    "INPUT_ERROR",
    "INTERRUPTED",
    "PARSE_ERROR",
    "PROTOCOL_VERSION",
    "SCORING_ERROR",
    "STATUSES",
    "SUCCESS",
    "TEST_SPLIT_FILENAMES",
    "TestSplitAccessError",
    "classify_row_status",
    "distribution",
    "environment_info",
    "forbid_test_split",
    "git_info",
    "percentile",
    "read_jsonl",
    "sha256_file",
    "utc_now",
    "verify_frozen_protocol",
]
