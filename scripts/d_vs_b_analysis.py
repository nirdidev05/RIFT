"""Complementary experiment D versus B: a statistical family SEPARATE from the historical A/B/C family.

Decision (team): the official A/B/C benchmark and its consolidation are kept as they are. D is evaluated once, on the
150 validation queries, against B as baseline (``D = B + Guard``). This module never touches the A/B/C consolidation,
its Holm family or its results; it only READS the scoring helpers of ``protocol_consolidate`` and ``protocol_stats``.

Family ``rift-d-vs-b-v1``: ONE primary test, defined before any result.

* primary endpoint    exact match of the 15-field output, ``guarded_output`` of D versus the output of B;
* primary test        exact two-sided McNemar on the discordant pairs (family of one test: no multiplicity
                      correction, so no Holm adjustment is applicable), alpha = 0.05;
* primary estimate    paired bootstrap of EM(D) - EM(B), 10,000 replications, seed 20261219, 95 % percentile CI;
* secondary (descriptive, NO test, no claim)  field accuracy, per-field changes, wins/losses, Guard decision metrics
                      and Guard-versus-reference metrics, latency, clarification;
* a non-significant result is NOT evidence of equivalence: no equivalence margin is defined.

Input identity is checked before any statistic (``check_input_identity``): same queries and order, same dataset, model
digest, prompt, schema, generation parameters, corpus, retrieval/packing configuration, same demonstrations per query
(``demo_block_sha256``), and the same context window. The raw output of D is compared with the output of B query by
query: it must be identical (temperature 0, seed 0, same prompt). Any difference is reported and a sensitivity analysis
restricted to the identical queries is added, because a difference not caused by the Guard cannot be attributed to it.

Independence: the validation split is only PARTIALLY independent of the Guard rules (see ``INDEPENDENCE_STATEMENT``).
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any, Mapping, Sequence

from scripts import condition_d_metrics as d_metrics
from scripts import protocol_common as common
from scripts import protocol_consolidate as consolidate
from scripts import protocol_context, protocol_stats as stats

FAMILY_ID = "rift-d-vs-b-v1"
ALPHA = 0.05
SEED = stats.BOOTSTRAP_SEED
REPLICATIONS = stats.BOOTSTRAP_REPLICATIONS
D_ONLY_PIPELINE_KEYS = ("condition", "base_condition", "base_retrieval", "spec_source_d", "guard")
INDEPENDENCE_STATEMENT = (
    "Partial independence. The Guard rules were written from the mission, the annotation guide and synthetic cases, "
    "and checked on the training references. Before two of them (reference-date year rule, supplier role) were written, "
    "the author had seen AGGREGATED error statistics of B and C on this same validation split (year errors, "
    "supplier 'distractors'). The validation split is therefore not strictly independent of those two rules. The Guard "
    "was frozen before this evaluation (D_FREEZE.json) and is evaluated ONCE; nothing is adjusted afterwards. The test "
    "split is closed and is not used."
)


class AnalysisError(RuntimeError):
    """The B and D runs are not comparable, or an input is missing."""


def _strip(pipeline: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in pipeline.items() if k not in D_ONLY_PIPELINE_KEYS}


def check_input_identity(b: Mapping[str, Any], d: Mapping[str, Any], ids: Sequence[str]) -> list[dict[str, Any]]:
    """One entry per check: ``{"check", "ok", "detail"}``. Nothing is hard-coded: B is the reference."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: Any = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail if isinstance(detail, str) else json.dumps(detail, sort_keys=True)[:300]})

    mb, md = b["manifest"], d["manifest"]
    pb, pd = mb.get("parameters") or {}, md.get("parameters") or {}
    check("B run is condition B, D run is condition D", (mb.get("condition"), md.get("condition")) == ("B", "D"),
          f"{mb.get('condition')}/{md.get('condition')}")
    check("both runs are on the validation split", mb.get("split") == md.get("split") == "validation", f"{mb.get('split')}/{md.get('split')}")
    check("neither run is retrieval-only", not mb.get("retrieval_only") and not md.get("retrieval_only"), "")
    check("same evaluation view (dataset SHA-256)", mb.get("dataset_sha256") == md.get("dataset_sha256") and bool(mb.get("dataset_sha256")), str(md.get("dataset_sha256")))
    check("same model digest", mb.get("model_digest") == md.get("model_digest") and bool(mb.get("model_digest")), str(md.get("model_digest")))
    for key in ("model_name", "generation", "prompt_version", "system_prompt_sha256", "output_schema_sha256"):
        check(f"same {key}", pb.get(key) == pd.get(key) and pb.get(key) is not None, str(pd.get(key)))
    check("same retrieval and packing configuration (D adds only its own keys)",
          _strip(pb.get("pipeline") or {}) == _strip(pd.get("pipeline") or {}), "pipeline description minus D-only keys")
    check("same corpus SHA-256", (pb.get("pipeline") or {}).get("corpus_sha256") == (pd.get("pipeline") or {}).get("corpus_sha256")
          and bool((pd.get("pipeline") or {}).get("corpus_sha256")), str((pd.get("pipeline") or {}).get("corpus_sha256")))
    check("both runs hold exactly the evaluation queries, once each",
          list(b["rows"]) == list(ids) or set(b["rows"]) == set(ids), f"B {len(b['rows'])} rows, D {len(d['rows'])} rows")
    check("D holds exactly the evaluation queries", set(d["rows"]) == set(ids) and not d.get("duplicated_ids"), f"{len(d['rows'])} rows")
    diffs = [i for i in ids if i in b["rows"] and i in d["rows"] and any(
        b["rows"][i].get(k) != d["rows"][i].get(k) for k in ("accepted_ids", "skipped_ids", "demo_block_sha256", "demo_token_count"))]
    check("same demonstrations for every query (ids, skipped, block SHA-256, tokens)", not diffs, {"queries_with_a_difference": diffs[:10]})
    for label, run in (("B", b), ("D", d)):
        log = Path(run["dir"]) / "context_checks.jsonl"
        if log.is_file():
            summary = protocol_context.summarize_log(log)
            check(f"{label}: context window respected (num_ctx {protocol_context.NUM_CTX}, nothing cut, no API error)",
                  summary["violations"] == 0 and summary["api_errors"] == 0 and summary["rejected_requests"] == 0
                  and (summary["max_required_tokens"] or 0) <= protocol_context.NUM_CTX
                  and set(summary["done_reasons"]) <= {"stop"} and summary["responses_logged"] >= len(ids),
                  {k: summary[k] for k in ("checked_requests", "responses_logged", "violations", "done_reasons", "max_required_tokens")})
        else:
            check(f"{label}: context log present", False, str(log))
    return checks


def raw_equals_b(b: Mapping[str, Any], d: Mapping[str, Any], ids: Sequence[str]) -> dict[str, Any]:
    """Query by query: is the raw output of D the output B produced? (reproducibility, not a Guard effect)"""
    same, different, missing = [], [], []
    for i in ids:
        rb, rd = b["rows"].get(i), d["rows"].get(i)
        if not rb or not rd or rb.get("parsed_output") is None or rd.get("raw_output") is None:
            missing.append(i)
        elif rb["parsed_output"] == rd["raw_output"]:
            same.append(i)
        else:
            different.append(i)
    return {"identical": len(same), "different": different, "missing_either": missing,
            "note": "temperature 0 and seed 0 with the same prompt: identical outputs expected; a difference is not a Guard effect"}


def _entries(condition, run, records, scorer, *, view: str = "guarded") -> list[dict[str, Any]]:
    if view == "raw":
        rows = {}
        for i, row in run["rows"].items():
            rows[i] = {**row, "parsed_output": row.get("raw_output"), "error": None if row.get("raw_output") is not None else row.get("error")}
        run = {**run, "rows": rows}
    entries = consolidate.score_condition(condition, run, records, scorer)
    for entry in entries:
        if entry["row"] and entry["row"].get("error") == "guard_contract_error":
            entry["status_detail"] = "guard_contract_error"
    return entries


def analyze(b: Mapping[str, Any], d: Mapping[str, Any], records: Sequence[Mapping[str, Any]], scorer, *,
            replications: int = REPLICATIONS, seed: int = SEED) -> dict[str, Any]:
    ids = [r["id"] for r in records]
    identity = check_input_identity(b, d, ids)
    refusal = [c for c in identity if not c["ok"]]
    if refusal:
        raise AnalysisError("the B and D runs are not comparable: " + "; ".join(f"{c['check']} ({c['detail']})" for c in refusal))
    reproducibility = raw_equals_b(b, d, ids)
    eb, ed = _entries("B", b, records, scorer), _entries("D", d, records, scorer)
    edr = _entries("D", d, records, scorer, view="raw")
    fields = consolidate.field_names(eb) or consolidate.field_names(ed)
    em_b, em_d = [consolidate._exact(e) for e in eb], [consolidate._exact(e) for e in ed]
    table = stats.contingency(em_d, em_b)            # first = D, second = B
    p = stats.mcnemar_exact(table["first_only"], table["second_only"])
    boot_em = stats.paired_bootstrap({"B": em_b, "D": em_d}, comparisons=(("D", "B"),), replications=replications, seed=seed)

    def field_accuracy(entries):
        n = len(entries)
        return [sum(e["score"]["fields"][f] for f in fields) / len(fields) if e["score"] and fields else 0.0 for e in entries]

    boot_fa = stats.paired_bootstrap({"B": field_accuracy(eb), "D": field_accuracy(ed)}, comparisons=(("D", "B"),), replications=replications, seed=seed)
    per_field = {f: {"B": sum(e["score"]["fields"][f] for e in eb if e["score"]),
                     "D": sum(e["score"]["fields"][f] for e in ed if e["score"]),
                     "fixed_by_guard": sum(1 for x, y in zip(eb, ed) if x["score"] and y["score"] and not x["score"]["fields"][f] and y["score"]["fields"][f]),
                     "broken_by_guard": sum(1 for x, y in zip(eb, ed) if x["score"] and y["score"] and x["score"]["fields"][f] and not y["score"]["fields"][f])}
                 for f in fields}
    identical = set(ids) - set(reproducibility["different"]) - set(reproducibility["missing_either"])
    sub = [k for k, i in enumerate(ids) if i in identical]
    sub_table = stats.contingency([em_d[k] for k in sub], [em_b[k] for k in sub])
    rows_d = [d["rows"][i] for i in ids if i in d["rows"]]
    reference = {r["id"]: r["expected"] for r in records}
    return {
        "family": FAMILY_ID,
        "scope": "complementary experiment, independent of the historical A/B/C family; baseline B; the A/B/C results and consolidation are untouched",
        "independence_statement": INDEPENDENCE_STATEMENT,
        "queries": len(ids),
        "input_identity": identity,
        "reproducibility_of_raw_output": reproducibility,
        "primary": {
            "endpoint": "exact match, guarded_output of D versus the output of B",
            "statistical_test": "McNemar exact, two-sided; family of one test, so no Holm adjustment is applicable",
            "alpha": ALPHA,
            "metrics": {"B": consolidate.condition_metrics(eb, fields), "D": consolidate.condition_metrics(ed, fields)},
            "table_D_vs_B": table,
            "D_only_correct": table["first_only"], "B_only_correct": table["second_only"],
            "difference_pp_D_minus_B": (sum(em_d) - sum(em_b)) / len(ids) * 100,
            "p_value": p,
            "significant_at_alpha": p < ALPHA,
            "bootstrap": boot_em,
            "note": "A non-significant result does not show equivalence: no equivalence margin is defined.",
        },
        "sensitivity_identical_raw_outputs_only": {"queries": len(sub), "table_D_vs_B": sub_table,
                                                  "p_value": stats.mcnemar_exact(sub_table["first_only"], sub_table["second_only"])},
        "secondary_descriptive": {
            "field_accuracy_bootstrap_D_minus_B": boot_fa,
            "per_field": per_field,
            "D_with_raw_output_exact_match": sum(consolidate._exact(e) for e in edr),
            "guard_decision_metrics": d_metrics.guard_decision_metrics(rows_d),
            "guard_against_reference": d_metrics.guard_metrics_against_reference(rows_d, reference, case_type_by_id={r["id"]: r.get("case_type", "?") for r in records}),
            "no_test_no_claim": "secondary quantities are descriptive; they are not tested and not corrected for multiplicity",
        },
        "queries_fixed_by_guard": [i for i, x, y in zip(ids, em_b, em_d) if y and not x],
        "queries_broken_by_guard": [i for i, x, y in zip(ids, em_b, em_d) if x and not y],
    }


def render_report(result: Mapping[str, Any]) -> str:
    p = result["primary"]
    boot = p["bootstrap"]["differences"]["D-B"]
    lines = [
        f"# Expérience complémentaire D contre B ({result['family']})", "",
        f"_{result['scope']}_", "", f"**Indépendance.** {result['independence_statement']}", "",
        "## Résultat principal (une seule famille, un seul test)", "",
        f"* Exact match B : {p['metrics']['B']['exact_match']['count']}/{result['queries']} ; D : {p['metrics']['D']['exact_match']['count']}/{result['queries']}",
        f"* D − B : {p['difference_pp_D_minus_B']:+.2f} points, IC 95 % bootstrap [{boot['ci_pp'][0]:+.2f} ; {boot['ci_pp'][1]:+.2f}]",
        f"* Paires discordantes : D seul correct {p['D_only_correct']}, B seul correct {p['B_only_correct']} ; McNemar exact p = {p['p_value']:.4g}",
        f"* Significatif à α = {p['alpha']} : {'oui' if p['significant_at_alpha'] else 'non'}. {p['note']}", "",
        "## Contrôles d'identité des entrées", "",
    ]
    lines += [f"* {'OK' if c['ok'] else 'ÉCHEC'} — {c['check']}" for c in result["input_identity"]]
    r = result["reproducibility_of_raw_output"]
    lines += ["", "## Reproductibilité de la sortie brute de D", "", f"* identiques à B : {r['identical']} ; différentes : {len(r['different'])} ; manquantes : {len(r['missing_either'])}"]
    s = result["sensitivity_identical_raw_outputs_only"]
    lines += [f"* sensibilité (sorties brutes identiques seulement, {s['queries']} requêtes) : p = {s['p_value']:.4g}", "",
              "## Secondaire (descriptif, sans test)", "",
              f"* requêtes corrigées par le Guard : {len(result['queries_fixed_by_guard'])} ; cassées par le Guard : {len(result['queries_broken_by_guard'])}"]
    g = result["secondary_descriptive"]["guard_decision_metrics"]
    lines += [f"* supported {g['supported_rate']}, unverified {g['unverified_rate']}, rejetés {g['rejection_rate']}, clarification {g['clarification_rate']}", ""]
    return "\n".join(lines)


def write_outputs(result: Mapping[str, Any], output_dir: Path) -> None:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    common.write_json_atomic(output_dir / "d_vs_b.json", result)
    (output_dir / "report.md").write_text(render_report(result), encoding="utf-8")


__all__ = ["ALPHA", "AnalysisError", "FAMILY_ID", "INDEPENDENCE_STATEMENT", "analyze", "check_input_identity",
           "raw_equals_b", "render_report", "write_outputs"]
