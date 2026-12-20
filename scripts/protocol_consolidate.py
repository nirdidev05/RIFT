"""Consolidation of three RIFT runs (A, B, C) into one paired comparison.

Input: the three run directories (each with ``run_manifest.json`` and ``results.jsonl``) and the
validation records. Output, under the comparison directory: ``paired_results.jsonl``, ``metrics.json``,
``statistical_tests.json`` and ``report.md``.

Nothing is executed against a model here and the test split is never read. Consistency is checked
before anything is compared: same query ids, same dataset hash, same model digest, same frozen prompt,
schema and generation parameters, no duplicated row, no retrieval-only run. A failed query is never
dropped: it counts as a miss with an explicit state (``scripts.protocol_common.STATUSES``), and a query
without any row is ``interrupted``.

Hallucination taxonomy. Measurable against the reference: *invented* (reference null, prediction
filled), *incorrect* (both filled, different), *omitted* (reference filled, prediction null). Not
measurable with the official scorer, declared as such: *misinterpretation* of a request and a value
*undeterminable* from the text. Clarification is reported only as agreement between the reference
status and the status derived by the CoalitionTravel validator from the extraction: it is not a
validated clarification capability. Injection is not measurable: the validation view holds one such case.
"""

from __future__ import annotations

import json
import statistics
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from scripts import model_setup
from scripts import protocol_common as common
from scripts import protocol_context
from scripts import protocol_stats as stats

CONDITIONS = common.CONDITIONS
FIELD_FAMILIES = {
    "dates": ("departure_after", "departure_before", "arrival_before", "return_after", "return_before"),
    "destination": ("destination",),
    "origin": ("origin",),
    "travellers_profiles": ("travellers", "profiles"),
    "budget": ("budget_per_person", "indicative_budget_per_person"),
    "currency": ("currency",),
    "preferences": ("direct_flight", "excluded_suppliers"),
    "trip_type": ("trip_type",),
}
DATE_FIELDS = FIELD_FAMILIES["dates"]
FROZEN_PARAMETER_KEYS = ("model_name", "generation", "prompt_version", "system_prompt_sha256", "output_schema_sha256")


class ConsolidationError(RuntimeError):
    """The runs cannot be compared; the message names the failed check."""


def make_official_scorer(ct) -> Callable[[Mapping[str, Any], Any], dict[str, Any]]:
    """Per-query scoring with the official CoalitionTravel scorer applied to a single pair."""

    def score(record: Mapping[str, Any], parsed_output: Any) -> dict[str, Any]:
        from datetime import date

        expected = ct.TravelRequestDraft.model_validate(record["expected"])
        prediction = ct.TravelRequestDraft.model_validate(parsed_output)
        metrics = ct.score_extractions([expected], [prediction])
        fields = {name: int(metrics["field_exact_match"][name]) for name in ct.request_fields}
        kinds = {}
        for name in ct.request_fields:
            want, got = getattr(expected, name), getattr(prediction, name)
            kinds[name] = (
                "correct" if fields[name] else "invented" if want is None else "omitted" if got is None else "incorrect"
            )
        reference = date.fromisoformat(record["reference_date"])
        expected_status = record.get("expected_status") or ct.validate_request_draft(
            ct.with_indicative_cap(expected), reference
        ).status
        actual_status = ct.validate_request_draft(ct.with_indicative_cap(prediction), reference).status
        return {
            "exact": int(metrics["request_exact_match"] == 1.0),
            "fields": fields,
            "kinds": kinds,
            "expected_status": expected_status,
            "actual_status": actual_status,
        }

    return score


def _read_rows(path: Path, *, strict: bool) -> tuple[list[dict[str, Any]], list[str]]:
    """Rows of a results file and the duplicated ids. ``strict`` refuses duplicates; diagnostics keep the first."""
    rows = common.read_jsonl(path)
    counts = Counter(row.get("id") for row in rows)
    duplicated = sorted(str(i) for i, n in counts.items() if n > 1)
    if duplicated and strict:
        raise ConsolidationError(f"{path}: duplicated query ids {duplicated[:5]}")
    seen: set = set()
    kept = []
    for row in rows:
        if row.get("id") not in seen:
            seen.add(row.get("id"))
            kept.append(row)
    return kept, duplicated


def load_run(run_dir: Path, *, strict: bool = True) -> dict[str, Any]:
    run_dir = Path(run_dir)
    manifest_path, results_path = run_dir / "run_manifest.json", run_dir / "results.jsonl"
    for path in (manifest_path, results_path):
        if not path.is_file():
            raise ConsolidationError(f"missing {path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    rows, duplicated = _read_rows(results_path, strict=strict)
    return {"dir": run_dir, "manifest": manifest, "rows": {r["id"]: r for r in rows}, "duplicated_ids": duplicated}


def check_pipeline_compatibility(manifests: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """A declares no retrieval and no demonstration; B and C share corpus, Dense, E5, packer and counter."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        if not ok:
            raise ConsolidationError(f"consistency check failed: {name} ({detail})")

    pipelines = {c: ((m.get("parameters") or {}).get("pipeline") or {}) for c, m in manifests.items()}
    a = pipelines["A"]
    check("A declares no retrieval, no packing and no demonstration",
          a.get("retrieval") is None and a.get("packing") is None and a.get("demonstrations") == 0, json.dumps(a, sort_keys=True))
    b, c = pipelines["B"], pipelines["C"]
    for key in ("corpus_sha256", "corpus_records"):
        check(f"B and C: same {key}", b.get(key) is not None and b.get(key) == c.get(key), f"B={b.get(key)} C={c.get(key)}")
    check("B and C: same Dense configuration (E5 model, revision, dimension, top_k, device, dtype, tie-break)",
          b.get("dense") is not None and b.get("dense") == c.get("dense"), "identical")
    for key in ("max_demos", "max_tokens", "token_counter"):
        check(f"B and C: same packer {key}", (b.get("packing") or {}).get(key) is not None
              and (b.get("packing") or {}).get(key) == (c.get("packing") or {}).get(key), "identical")
    check("B has no BM25 and no RRF, C has both", "bm25" not in b and "rrf" not in b and bool(c.get("bm25")) and bool(c.get("rrf")),
          f"B keys={sorted(b)} C keys={sorted(c)}")
    return checks


def check_consistency(runs: Mapping[str, Mapping[str, Any]], record_ids: Sequence[str],
                      dataset_sha256: str | None = None) -> list[dict[str, Any]]:
    """Run every comparability check. Raise on the first failure; return the list of passed checks."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        if not ok:
            raise ConsolidationError(f"consistency check failed: {name} ({detail})")

    if set(runs) != set(CONDITIONS):
        raise ConsolidationError(f"conditions A, B and C are all required, got {sorted(runs)}")
    manifests = {name: run["manifest"] for name, run in runs.items()}
    for name, manifest in manifests.items():
        check(f"{name}: manifest declares condition {name}", manifest.get("condition") == name,
              str(manifest.get("condition")))
        check(f"{name}: not a retrieval-only run", manifest.get("retrieval_only") is False, "retrieval_only=False")
        check(f"{name}: model digest recorded", bool(manifest.get("model_digest")), str(manifest.get("model_digest")))
        extra = set(runs[name]["rows"]) - set(record_ids)
        check(f"{name}: no row outside the evaluation ids", not extra, f"{len(extra)} unexpected rows")
    for key in ("split", "dataset_sha256", "model_digest", "git_commit"):
        values = {name: m.get(key) for name, m in manifests.items()}
        check(f"same {key} across conditions", len(set(map(str, values.values()))) == 1, str(values))
    if dataset_sha256 is not None:
        check("dataset hash = evaluation view", manifests["A"].get("dataset_sha256") == dataset_sha256, dataset_sha256)
    for key in FROZEN_PARAMETER_KEYS:
        values = {name: json.dumps((m.get("parameters") or {}).get(key), sort_keys=True) for name, m in manifests.items()}
        check(f"same frozen parameter '{key}' across conditions", len(set(values.values())) == 1, "identical")
    check("same query ids and order for every condition (the evaluation ids)", len(set(record_ids)) == len(record_ids),
          f"{len(record_ids)} ids")
    checks.extend(check_pipeline_compatibility(manifests))
    return checks


def _years(values: Sequence[Any]) -> list[int]:
    return [int(str(v)[:4]) for v in values if isinstance(v, str) and len(v) >= 4 and str(v)[:4].isdigit()]


def score_condition(condition: str, run: Mapping[str, Any], records: Sequence[Mapping[str, Any]],
                    scorer: Callable[[Mapping[str, Any], Any], dict[str, Any]]) -> list[dict[str, Any]]:
    """One entry per evaluation query, in evaluation order. Failures are kept with their state."""
    entries = []
    for record in records:
        row = run["rows"].get(record["id"])
        entry: dict[str, Any] = {"id": record["id"], "condition": condition, "case_type": record.get("case_type")}
        if row is None:
            entry.update(status=common.INTERRUPTED, status_detail="no result row", row=None)
        else:
            status, detail = common.classify_row_status(row)
            entry.update(status=status, status_detail=detail, row=row)
        entry["score"] = None
        if entry["status"] == common.SUCCESS:
            try:
                entry["score"] = scorer(record, entry["row"]["parsed_output"])
            except Exception as exc:  # contract validation or scorer failure
                entry["status"], entry["status_detail"] = common.SCORING_ERROR, f"{type(exc).__name__}: {exc}"
        entries.append(entry)
    return entries


def _exact(entry: Mapping[str, Any]) -> int:
    return entry["score"]["exact"] if entry["score"] else 0


def field_names(entries: Sequence[Mapping[str, Any]]) -> list[str]:
    for entry in entries:
        if entry["score"]:
            return list(entry["score"]["fields"])
    return []


def condition_metrics(entries: Sequence[Mapping[str, Any]], fields: Sequence[str]) -> dict[str, Any]:
    n = len(entries)
    scored = [e for e in entries if e["score"]]
    per_field = {f: sum(e["score"]["fields"][f] for e in scored) / n for f in fields}
    kinds = {f: Counter(e["score"]["kinds"][f] for e in scored) for f in fields}
    totals = Counter()
    for counter in kinds.values():
        totals.update(counter)
    rows = [e["row"] for e in entries if e["row"]]
    states = Counter(e["status"] for e in entries)
    latency = {
        "total_ms": common.distribution(r["latency_ms"]["total"] for r in rows if (r.get("latency_ms") or {}).get("total") is not None),
    }
    components = sorted({c for r in rows for c in (r.get("latency_ms") or {})} - {"total"})
    latency["components_ms"] = {
        c: common.distribution(r["latency_ms"][c] for r in rows if c in (r.get("latency_ms") or {})) for c in components
    }
    agreement = [e["score"]["expected_status"] == e["score"]["actual_status"] for e in scored]
    return {
        "queries": n,
        "exact_match": {"count": sum(_exact(e) for e in entries), "rate": sum(_exact(e) for e in entries) / n},
        "field_accuracy": {
            "definition": "mean over queries and the 15 request fields; a query without usable output counts 0 on every field",
            "value": sum(per_field.values()) / len(fields) if fields else None,
            "by_field": per_field,
        },
        "states": {s: states.get(s, 0) for s in common.STATUSES},
        "schema_validity": {
            "json_valid": sum((r.get("adapter_status") in ("ok", "schema_invalid")) for r in rows) / n,
            "schema_valid": sum(bool(r.get("schema_valid")) for r in rows) / n,
            "contract_valid": len(scored) / n,
            "note": "json_valid: parseable JSON produced; schema_valid: transport schema satisfied; "
                    "contract_valid: accepted by the CoalitionTravel contract and scorable",
        },
        "hallucination_taxonomy": {
            "measurable": {
                "invented": totals["invented"], "incorrect": totals["incorrect"], "omitted": totals["omitted"],
                "by_field": {f: {k: kinds[f][k] for k in ("invented", "incorrect", "omitted")} for f in fields},
                "queries_without_output_excluded": n - len(scored),
            },
            "not_measurable": ["misinterpretation of the request", "value undeterminable from the text"],
        },
        "clarification": {
            "status_agreement_with_reference": (sum(agreement) / n) if n else None,
            "note": "agreement between the reference status and the status derived from the extraction by the "
                    "CoalitionTravel validator; not a validated clarification capability",
        },
        "injection": {"measurable": False, "cases": sum(1 for e in entries if e["case_type"] == "a_injection"),
                      "note": "too few cases for any measurement"},
        "latency": latency,
        "ollama_token_statistics": "unavailable: the adapter trace does not record Ollama token or duration counters",
    }


def error_analysis(per_condition: Mapping[str, Sequence[Mapping[str, Any]]], fields: Sequence[str]) -> dict[str, Any]:
    """Failures by field family and discordant pairs, linked to query ids."""
    families = {}
    for condition, entries in per_condition.items():
        scored = [e for e in entries if e["score"]]
        by_family = {}
        for family, members in FIELD_FAMILIES.items():
            members = [m for m in members if m in fields]
            by_family[family] = {
                "wrong_field_values": sum(e["score"]["fields"][m] == 0 for e in scored for m in members),
                "queries_with_a_wrong_value": sum(any(e["score"]["fields"][m] == 0 for m in members) for e in scored),
            }
        by_family["json_format_or_no_output"] = {"queries": len(entries) - len(scored)}
        families[condition] = by_family
    ids = [e["id"] for e in per_condition["A"]]
    ok = {c: {e["id"]: _exact(e) for e in entries} for c, entries in per_condition.items()}

    def pairs(left: str, right: str) -> list[str]:
        return [i for i in ids if ok[left][i] and not ok[right][i]]

    return {
        "by_field_family": families,
        "discordant_pairs": {
            "A_ok_B_fail": pairs("A", "B"), "A_ok_C_fail": pairs("A", "C"),
            "B_ok_C_fail": pairs("B", "C"), "C_ok_B_fail": pairs("C", "B"),
            "B_ok_A_fail": pairs("B", "A"), "C_ok_A_fail": pairs("C", "A"),
        },
    }


def temporal_bias(per_condition: Mapping[str, Sequence[Mapping[str, Any]]], records: Sequence[Mapping[str, Any]],
                  demo_years: Callable[[str], list[int]]) -> dict[str, Any]:
    """Exploratory: do wrong date years follow the year most common among the demonstrations?

    Association only, never causation: the demonstrations carry no reference date, so a model can
    legitimately infer a year from them.
    """
    by_id = {r["id"]: r for r in records}
    result: dict[str, Any] = {"status": "exploratory", "causal_claim": False}
    for condition in ("B", "C"):
        entries = per_condition.get(condition, [])
        cells = {"year_error_demo_majority_equals_predicted": 0, "year_error_other": 0,
                 "year_ok_with_demos_majority_other": 0, "year_ok_demos_majority_same": 0, "with_demos": 0}
        for entry in entries:
            if not entry["score"] or not entry["row"]:
                continue
            accepted = entry["row"].get("accepted_ids") or []
            record = by_id[entry["id"]]
            expected_years = _years([record["expected"].get(f) for f in DATE_FIELDS])
            predicted_years = _years([(entry["row"]["parsed_output"] or {}).get(f) for f in DATE_FIELDS])
            demo_all = [y for demo in accepted for y in demo_years(demo)]
            if not expected_years or not predicted_years or not demo_all:
                continue
            cells["with_demos"] += 1
            majority = Counter(demo_all).most_common(1)[0][0]
            expected_year, predicted_year = Counter(expected_years).most_common(1)[0][0], Counter(predicted_years).most_common(1)[0][0]
            if predicted_year != expected_year:
                cells["year_error_demo_majority_equals_predicted" if majority == predicted_year else "year_error_other"] += 1
            else:
                cells["year_ok_demos_majority_same" if majority == expected_year else "year_ok_with_demos_majority_other"] += 1
        result[condition] = cells
    result["note"] = "association between demonstrations' majority year and predicted year only"
    return result


BLOCKING_STATES = (common.GENERATION_ERROR, common.INPUT_ERROR, common.INTERRUPTED, common.SCORING_ERROR)
OFFICIAL_QUERIES = 150
MODES = ("diagnostic", "official")


def verify_official_provenance(run_dirs: Mapping[str, Path], protocol_id: str, registry_path: Path | None,
                               expected_head: str | None = None) -> list[dict[str, Any]]:
    """Authenticate three runs against the hash-chained orchestration registry. Raise on the first failure.

    The registry (outside the run directories) holds the SHA-256 of each run's ``run_manifest.json``,
    ``results.jsonl`` and ``protocol_manifest.json`` as they were when the run ended: a manifest edited
    afterwards, a replaced results file or a run copied from another protocol no longer matches.
    """
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        if not ok:
            raise ConsolidationError(f"official check failed: {name} ({detail})")

    check("the registry head recorded outside the registry is provided (--expected-registry-head)",
          bool(expected_head), "without it a registry rewritten as a whole cannot be detected")
    check("an orchestration registry is provided", registry_path is not None, "registry.jsonl")
    try:
        entries = common.registry_read(Path(registry_path))
    except common.RegistryError as exc:
        raise ConsolidationError(f"official check failed: registry hash chain ({exc})") from exc
    check("registry hash chain is intact", bool(entries), f"{len(entries)} entries")
    head = entries[-1]["entry_sha256"]
    check("registry head matches the recorded head", head == expected_head, f"expected {expected_head}, observed {head}")
    first = entries[0]["payload"]
    check("registry starts with a plan", first.get("type") == "plan", str(first.get("type")))
    plan = first["plan"]
    check("registry belongs to the requested protocol", plan.get("protocol_id") == protocol_id,
          f"expected {protocol_id}, registry has {plan.get('protocol_id')}")
    check("plan is not simulated", plan.get("simulated") is False, f"simulated={plan.get('simulated')}")
    check("plan purpose is official (a technical preflight is never an official experiment, whatever its size)",
          plan.get("purpose") == common.PURPOSE_OFFICIAL, f"purpose={plan.get('purpose')}")
    check("plan covers every validation query", plan.get("query_ids") == "all", str(plan.get("query_ids"))[:60])
    check("code was committed and clean when the run started", not (first.get("git") or {}).get("dirty_files")
          and bool((first.get("git") or {}).get("commit")), str((first.get("git") or {}).get("dirty_files")))
    protocol_manifests, run_manifests = {}, {}
    for condition in CONDITIONS:
        run_entries = [e["payload"] for e in entries if e["payload"].get("type") == "run" and e["payload"].get("condition") == condition]
        check(f"{condition}: a run is registered", bool(run_entries), "no 'run' entry")
        last = run_entries[-1]
        check(f"{condition}: last registered run completed", last.get("status") == "completed" and last.get("returncode") == 0,
              f"status={last.get('status')} returncode={last.get('returncode')}")
        directory = Path(run_dirs[condition])
        experiment_id = f"{protocol_id}-{condition.lower()}"
        check(f"{condition}: registered experiment id", last.get("experiment_id") == experiment_id and directory.name == experiment_id,
              f"registry={last.get('experiment_id')} directory={directory.name}")
        for name, key in (("run_manifest.json", "run_manifest_sha256"), ("results.jsonl", "results_sha256"),
                          ("protocol_manifest.json", "protocol_manifest_sha256"),
                          ("context_checks.jsonl", "context_checks_sha256")):
            path = directory / name
            check(f"{condition}: {name} exists", path.is_file(), str(path))
            observed = common.sha256_file(path)
            check(f"{condition}: {name} SHA-256 equals the registry", observed == last.get(key),
                  f"{path}: expected {last.get(key)}, observed {observed}")
        protocol_manifests[condition] = json.loads((directory / "protocol_manifest.json").read_text(encoding="utf-8"))
        run_manifests[condition] = json.loads((directory / "run_manifest.json").read_text(encoding="utf-8"))
        ident = protocol_manifests[condition]["identification"]
        check(f"{condition}: protocol manifest identifies protocol, experiment and condition",
              (ident["protocol_id"], ident["experiment_id"], ident["condition"]) == (protocol_id, experiment_id, condition),
              json.dumps({k: ident[k] for k in ("protocol_id", "experiment_id", "condition")}))
        check(f"{condition}: simulated flag is false", ident["simulated"] is False, f"simulated={ident['simulated']}")
        check(f"{condition}: protocol manifest purpose is official and the run is official-eligible",
              ident.get("purpose") == common.PURPOSE_OFFICIAL and ident.get("official_eligible") is True,
              f"purpose={ident.get('purpose')} official_eligible={ident.get('official_eligible')}")
        digest = protocol_manifests[condition]["model"].get("ollama_digest")
        check(f"{condition}: model digest is not a simulated placeholder", not str(digest or "").upper().startswith("SIMULATED"),
              f"digest={digest}")
        frozen_digest = model_setup.MANIFEST["ollama"]["model_digest"]
        check(f"{condition}: model digest equals the frozen digest of this repository",
              digest == frozen_digest == run_manifests[condition].get("model_digest"),
              f"protocol manifest {digest}, run manifest {run_manifests[condition].get('model_digest')}, frozen {frozen_digest}")
        check(f"{condition}: protocol manifest says completed", ident["status"] == "completed", ident["status"])
        check(f"{condition}: protocol manifest references the run manifest hash",
              protocol_manifests[condition]["run_manifest"]["sha256"] == last.get("run_manifest_sha256"),
              str(protocol_manifests[condition]["run_manifest"]["sha256"]))
        check(f"{condition}: run manifest experiment id and commit",
              run_manifests[condition].get("experiment_id") == experiment_id
              and run_manifests[condition].get("git_commit") == plan.get("git_commit"), str(run_manifests[condition].get("git_commit")))
    for key in ("model", "prompt", "generation"):
        values = {c: json.dumps(m[key], sort_keys=True) for c, m in protocol_manifests.items()}
        check(f"protocol manifests: identical '{key}' identity across A, B and C", len(set(values.values())) == 1, "identical")
    model = protocol_manifests["A"]["model"]
    frozen_gguf = model_setup.MANIFEST["artifact"]["sha256"]
    check("GGUF SHA-256 recorded, equal to the frozen artifact of this repository and to the manifest's own frozen value",
          model.get("gguf_sha256") == frozen_gguf == model.get("frozen_gguf_sha256"),
          f"observed {model.get('gguf_sha256')}, frozen {frozen_gguf}")
    check("context window recorded and explicit", isinstance(model["context"].get("num_ctx"), int)
          and model["context"]["num_ctx"] == plan.get("num_ctx"), str(model["context"].get("num_ctx")))
    context = model["context"]
    check("answer cap recorded: num_predict equals the reserved generation tokens and fits the window",
          isinstance(context.get("num_predict"), int) and context["num_predict"] == context.get("reserved_generation_tokens")
          == plan.get("num_predict") and context["num_predict"] < context["num_ctx"],
          f"num_predict={context.get('num_predict')} reserved={context.get('reserved_generation_tokens')} plan={plan.get('num_predict')}")
    for condition, manifest in protocol_manifests.items():
        recorded = manifest["execution"].get("context_checks") or {}
        summary = json.loads(json.dumps(  # from the authenticated file, normalised like the stored JSON
            protocol_context.summarize_log(Path(run_dirs[condition]) / "context_checks.jsonl")))
        check(f"{condition}: the manifest's context summary equals the one recomputed from context_checks.jsonl",
              recorded == summary, f"manifest {recorded} vs file {summary}")
        queries = manifest["execution"]["queries_recorded"]
        check(f"{condition}: every request passed the context check", summary["rejected_requests"] == 0
              and summary["checked_requests"] >= queries, str(summary))
        check(f"{condition}: Ollama answered every checked request (no API error, a response per request)",
              summary["api_errors"] == 0 and summary["responses_logged"] >= queries, str(summary))
        check(f"{condition}: no response was cut or exceeded the window (done_reason=stop, counts within num_ctx, "
              "counted prompt is an upper bound of Ollama's prompt_eval_count)", summary["violations"] == 0,
              "; ".join(summary["violation_details"]) or "none")
    return checks


def _diagnostics(runs: Mapping[str, Mapping[str, Any]], record_ids: Sequence[str],
                 per_condition: Mapping[str, Sequence[Mapping[str, Any]]]) -> dict[str, Any]:
    expected = set(record_ids)
    out = {}
    for condition, run in runs.items():
        present = set(run["rows"])
        problems = [{"id": e["id"], "status": e["status"], "detail": e["status_detail"]}
                    for e in per_condition[condition] if e["status"] != common.SUCCESS]
        out[condition] = {
            "rows": len(present), "expected": len(expected),
            "missing_ids": sorted(expected - present), "unexpected_ids": sorted(present - expected),
            "duplicated_ids": list(run.get("duplicated_ids", [])),
            "non_success": problems,
            "states": dict(Counter(e["status"] for e in per_condition[condition])),
        }
    return out


def consolidate(run_dirs: Mapping[str, Path], records: Sequence[Mapping[str, Any]], scorer, output_dir: Path, *,
                dataset_sha256: str | None = None, demo_years: Callable[[str], list[int]] | None = None,
                simulated: bool = False, mode: str = "diagnostic", protocol_id: str | None = None,
                registry_path: Path | None = None, expected_registry_head: str | None = None,
                expected_queries: int = OFFICIAL_QUERIES) -> dict[str, Any]:
    """Consolidate three runs.

    ``diagnostic``: inspect anything, including incomplete runs; the outputs say so and list every missing,
    duplicated, failed or invalid query. ``official``: refuse unless the three runs are complete,
    authenticated, non-simulated, compatible and free of technical failures. Nothing is ever written
    for a refused official consolidation.
    """
    if mode not in MODES:
        raise ConsolidationError(f"mode must be one of {MODES}")
    official = mode == "official"
    runs = {name: load_run(path, strict=official) for name, path in run_dirs.items()}
    ids = [r["id"] for r in records]
    provenance: list[dict[str, Any]] = []
    if official:
        if protocol_id is None:
            raise ConsolidationError("official consolidation needs the protocol id")
        simulated = False
        if len(ids) != expected_queries:
            raise ConsolidationError(f"official check failed: {len(ids)} evaluation queries, {expected_queries} expected")
        provenance = verify_official_provenance(run_dirs, protocol_id, registry_path, expected_registry_head)
    checks = check_consistency(runs, ids, dataset_sha256)
    per_condition = {c: score_condition(c, runs[c], records, scorer) for c in CONDITIONS}
    diagnostics = _diagnostics(runs, ids, per_condition)
    if official:
        for condition, info in diagnostics.items():
            if info["rows"] != expected_queries or info["missing_ids"] or info["unexpected_ids"] or info["duplicated_ids"]:
                raise ConsolidationError(
                    f"official check failed: {condition} is not exactly the {expected_queries} validation queries "
                    f"(rows={info['rows']}, missing={info['missing_ids'][:3]}, unexpected={info['unexpected_ids'][:3]}, "
                    f"duplicated={info['duplicated_ids'][:3]})")
            blocking = [p for p in info["non_success"] if p["status"] in BLOCKING_STATES]
            if blocking:
                raise ConsolidationError(
                    f"official check failed: {condition} has {len(blocking)} technical failure(s) "
                    f"(first: {blocking[0]['id']} {blocking[0]['status']} {blocking[0]['detail']}); "
                    "inspect them with --mode diagnostic")
    fields = field_names([e for entries in per_condition.values() for e in entries])
    metrics = {c: condition_metrics(per_condition[c], fields) for c in CONDITIONS}
    for c in CONDITIONS:  # real Ollama counters come from the authenticated context log, never from an estimate
        log_path = Path(run_dirs[c]) / "context_checks.jsonl"
        if log_path.is_file():
            metrics[c]["ollama_token_statistics"] = protocol_context.summarize_log(log_path)
    exact = {c: [_exact(e) for e in per_condition[c]] for c in CONDITIONS}
    field_scores = {
        c: [(sum(e["score"]["fields"].values()) / len(fields)) if e["score"] else 0.0 for e in per_condition[c]]
        for c in CONDITIONS
    } if fields else {c: [0.0] * len(ids) for c in CONDITIONS}

    def indicator(name: str) -> dict[str, list[int]]:
        def one(entry: Mapping[str, Any]) -> int:
            row = entry["row"] or {}
            if name == "json_valid":
                return int(row.get("adapter_status") in ("ok", "schema_invalid"))
            if name == "schema_valid":
                return int(bool(row.get("schema_valid")))
            return int(entry["score"] is not None)
        return {c: [one(e) for e in per_condition[c]] for c in CONDITIONS}

    tests = {
        "mode": mode, "official": official, "simulated": simulated,
        "exact_match": stats.pairwise_tests(exact, ids),
        "bootstrap_exact_match": stats.paired_bootstrap(exact),
        "bootstrap_field_accuracy": stats.paired_bootstrap(field_scores),
        "bootstrap_schema_validity": {name: stats.paired_bootstrap(indicator(name))
                                      for name in ("json_valid", "schema_valid", "contract_valid")},
    }
    analysis = error_analysis(per_condition, fields)
    if demo_years is not None:
        analysis["temporal_bias"] = temporal_bias(per_condition, records, demo_years)

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    with (output_dir / "paired_results.jsonl").open("w", encoding="utf-8") as stream:
        for index, record in enumerate(records):
            line: dict[str, Any] = {"id": record["id"], "case_type": record.get("case_type"), "simulated": simulated,
                                    "mode": mode}
            for c in CONDITIONS:
                entry = per_condition[c][index]
                line[c] = {
                    "status": entry["status"], "status_detail": entry["status_detail"],
                    "exact_match": _exact(entry),
                    "fields": entry["score"]["fields"] if entry["score"] else None,
                    "accepted_ids": (entry["row"] or {}).get("accepted_ids"),
                    "latency_ms": (entry["row"] or {}).get("latency_ms"),
                }
            stream.write(json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n")
    payload_metrics = {"mode": mode, "official": official, "simulated": simulated,
                       "consistency_checks": checks, "official_provenance_checks": provenance, "diagnostics": diagnostics,
                       "conditions": metrics, "error_analysis": analysis}
    (output_dir / "metrics.json").write_text(json.dumps(payload_metrics, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (output_dir / "statistical_tests.json").write_text(json.dumps(tests, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (output_dir / "report.md").write_text(render_report(payload_metrics, tests, simulated), encoding="utf-8")
    return {"metrics": payload_metrics, "tests": tests}


def _ci(value: Mapping[str, Any]) -> str:
    low, high = value["ci"]
    return f"{value['mean']:.4f} [{low:.4f} ; {high:.4f}]"


def _token_statistics_line(metrics: Mapping[str, Any]) -> str:
    stats_by_condition = {c: m.get("ollama_token_statistics") for c, m in metrics["conditions"].items()}
    if all(isinstance(v, Mapping) for v in stats_by_condition.values()):
        detail = " ; ".join(
            f"{c} : prompt_eval max {v['max_prompt_eval_count']}, total max {v['max_total_tokens']}, "
            f"done_reason {v['done_reasons']}, violations {v['violations']}" for c, v in stats_by_condition.items())
        return f"- Statistiques de tokens Ollama (journal de contexte, compteurs réels) : {detail}."
    return "- Statistiques de tokens Ollama : non disponibles (journal de contexte absent pour au moins une condition)."


def render_report(metrics: Mapping[str, Any], tests: Mapping[str, Any], simulated: bool) -> str:
    lines = ["# Comparaison A/B/C — rapport automatique", ""]
    if simulated:
        lines += ["> **SIMULÉ : ces chiffres proviennent de doublures de test, ce ne sont PAS des résultats expérimentaux.**", ""]
    if not metrics["official"]:
        lines += ["> **DIAGNOSTIC : ce rapport n'est PAS un benchmark officiel** (runs éventuellement incomplets, non authentifiés ou simulés).", ""]
        for condition, info in metrics["diagnostics"].items():
            lines.append(f"- {condition} : {info['rows']}/{info['expected']} lignes ; manquantes {len(info['missing_ids'])} ; "
                         f"hors jeu {len(info['unexpected_ids'])} ; doublons {len(info['duplicated_ids'])} ; états {info['states']}")
        lines.append("")
    else:
        lines += ["> Consolidation OFFICIELLE : runs authentifiés par le registre d'orchestration, complets (150/150), non simulés.", ""]
    boot_em, boot_fa = tests["bootstrap_exact_match"], tests["bootstrap_field_accuracy"]
    schema = tests["bootstrap_schema_validity"]
    lines += [f"## Scores par condition (IC 95 % bootstrap sur les requêtes, {boot_em['replications']} réplications, graine {boot_em['seed']})", "",
              "| Condition | Exact match | Field accuracy | json_valid | schema_valid | contract_valid |", "|---|---|---|---|---|---|"]
    for c in CONDITIONS:
        em = metrics["conditions"][c]["exact_match"]
        lines.append(f"| {c} | {em['count']}/{metrics['conditions'][c]['queries']} — {_ci(boot_em['scores'][c])} | "
                     f"{_ci(boot_fa['scores'][c])} | {_ci(schema['json_valid']['scores'][c])} | "
                     f"{_ci(schema['schema_valid']['scores'][c])} | {_ci(schema['contract_valid']['scores'][c])} |")
    lines += ["", "États par condition (hors success) et latence médiane :", "",
              "| Condition | États | Latence médiane (ms) |", "|---|---|---|"]
    for c in CONDITIONS:
        m = metrics["conditions"][c]
        failures = {k: v for k, v in m["states"].items() if k != "success" and v}
        median = m["latency"]["total_ms"]["median"]
        lines.append(f"| {c} | {failures or '—'} | {median if median is None else round(median, 1)} |")
    lines += ["", "## Différences appariées (A-B, A-C, B-C)", "",
              "| Comparaison | ΔEM (pts) [IC 95 %] | ΔField acc. (pts) [IC 95 %] | Gauche seule juste / droite seule juste | p McNemar brut | p Holm |",
              "|---|---|---|---|---|---|"]
    for key, t in tests["exact_match"]["comparisons"].items():
        d, f = boot_em["differences"][key], boot_fa["differences"][key]
        lines.append(f"| {key} | {t['difference_pp']:+.2f} [{d['ci_pp'][0]:+.2f} ; {d['ci_pp'][1]:+.2f}] | "
                     f"{f['mean_pp']:+.2f} [{f['ci_pp'][0]:+.2f} ; {f['ci_pp'][1]:+.2f}] | "
                     f"{t['left_wins']} / {t['right_wins']} | {t['p_raw']:.4g} | {t['p_holm']:.4g} |")
    lines += ["", "(Gauche seule juste = victoires de la première condition de la paire, droite = de la seconde ; paires discordantes seulement.) "
              + tests["exact_match"]["note"], "",
              "## Limites déclarées", "",
              "- Hallucinations mesurables : inventé, incorrect, omis. Non mesurables : mauvaise interprétation, valeur indéterminable.",
              "- Clarification : accord de statut dérivé uniquement, pas une capacité validée. Injection : non mesurable (1 cas).",
              _token_statistics_line(metrics) + " Analyse du biais temporel : exploratoire, association ≠ causalité.",
              "- Les conditions s'exécutent par blocs de 150 requêtes (ordre aléatoire déterministe) : un effet d'ordre sur la latence reste possible.", ""]
    return "\n".join(lines)


__all__ = ["ConsolidationError", "consolidate", "check_consistency", "make_official_scorer", "score_condition",
           "verify_official_provenance"]
