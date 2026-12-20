#!/usr/bin/env python3
"""Step 3 - scientific consolidation of the four official RIFT runs (A, B, C, D). READ-ONLY.

Writes ``results_comparison.json``. Nothing is written inside the repository, no model is called and the test
split is never read: the whole computation runs under ``protocol_common.forbid_test_split()`` and only the
VALIDATION evaluation view of CoalitionTravel is opened (after its pinned SHA-256 has been checked by the
repository loader).

Every number is RECOMPUTED from the raw ``results.jsonl`` of each run with the official CoalitionTravel scorer
(the same ``protocol_consolidate`` / ``protocol_stats`` / ``condition_d_metrics`` functions the official
consolidation used) and then cross-checked against the reports stored by the official runs
(``runs/comparison/*/metrics.json``, ``statistical_tests.json``, ``runs/comparison_d/*/d_vs_b.json``).

Statistical families (never merged):

* ``A/B/C``      confirmatory, defined before the runs: 3 exact McNemar tests, Holm over the three, paired bootstrap;
* ``D vs B``     confirmatory, separate family ``rift-d-vs-b-v1``: 1 exact McNemar test (no multiplicity correction),
                 paired bootstrap 10 000 replications, seed 20261219;
* ``D vs A``, ``D vs C``  EXPLORATORY, POST HOC (defined after the results were known, outside both families);
                 Holm is applied only inside this pair, only to keep the p-values readable. Hypothesis generating.

Usage::

    RIFT_COALITIONTRAVEL_ROOT=/path/to/technique-ia-tp var/venv-c/bin/python -B build_results.py --out results_comparison.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True
REPO = Path(os.environ["RIFT_REPO"]).resolve()
SOURCE_ROOT = Path(os.environ["RIFT_COALITIONTRAVEL_ROOT"]).resolve()
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts import condition_d_metrics as d_metrics  # noqa: E402
from scripts import d_vs_b_analysis as dvb  # noqa: E402
from scripts import protocol_common as common  # noqa: E402
from scripts import protocol_consolidate as consolidate  # noqa: E402
from scripts import protocol_context  # noqa: E402
from scripts import protocol_stats as stats  # noqa: E402
from scripts import run_condition_c_validation as shared  # noqa: E402

RUNS = {
    "A": REPO / "runs/condition_a/rift-official-20261220-a",
    "B": REPO / "runs/condition_b/rift-official-20261220-b",
    "C": REPO / "runs/condition_c/rift-official-20261220-c",
    "D": REPO / "runs/condition_d/rift-d-vs-b-validation-1",
}
COMPARISON_ABC = REPO / "runs/comparison/rift-official-20261220"
COMPARISON_D = REPO / "runs/comparison_d/rift-d-vs-b-validation-1"
CONDITIONS = ("A", "B", "C", "D")
CASE_FAMILY_LABEL = {  # README: 5 categories x 30 queries; prefix -> category is INFERRED from the counts (see doc)
    "a": "ambigu", "b": "budgets", "d": "dates", "l": "lieux", "p": "profils", "pref": "préférences", "v": "voyageurs",
}

METRIC_DEFINITIONS = {
    "exact_match": {
        "definition": "Share of queries whose 15-field output equals the reference after the official CoalitionTravel "
                      "normalisation (score_extractions: request_exact_match == 1).",
        "numerator": "queries with all 15 fields correct", "denominator": "150 validation queries (a query without a usable output counts as a miss)",
    },
    "field_accuracy": {
        "definition": "Mean over queries and over the 15 request fields of the official per-field exact match.",
        "numerator": "correct fields", "denominator": "150 x 15 = 2250 fields (a query without a usable output counts 0 on every field)",
    },
    "schema_validity": {
        "definition": "json_valid: parseable JSON produced; schema_valid: transport schema satisfied; contract_valid: accepted by the "
                      "CoalitionTravel contract and therefore scorable.",
        "numerator": "queries satisfying the level", "denominator": "150",
    },
    "error_taxonomy": {
        "definition": "Field-level errors against the reference: invented = reference unknown (null) and prediction filled; "
                      "incorrect = both filled and different; omitted = reference filled and prediction null. "
                      "LIMIT: for fields whose unknown value is [] or a schema default (excluded_suppliers, profiles, "
                      "currency, direct_flight), unwarranted content is counted as 'incorrect', never as 'invented'.",
        "numerator": "wrong fields of each kind", "denominator": "fields of the scored queries (queries without usable output are excluded)",
    },
    "hallucination": {
        "definition": "NOT measured as one number. The authenticated taxonomy above measures invented/incorrect/omitted fields; "
                      "misinterpretation and 'value undeterminable from the text' are not measurable with the official scorer.",
        "numerator": "-", "denominator": "-",
    },
    "clarification_status_agreement": {
        "definition": "Share of queries whose status derived from the extraction by the CoalitionTravel validator equals the reference status. "
                      "It is NOT a validated clarification capability. The Guard's own clarification signal (D only) is reported separately.",
        "numerator": "queries with equal status", "denominator": "150",
    },
    "injection_robustness": {
        "definition": "Not measurable: the validation view holds a single a_injection case. Its outcome is reported as an observation (n = 1).",
        "numerator": "-", "denominator": "1",
    },
    "latency": {
        "definition": "Wall time per query in ms recorded by each pipeline (total_ms). Runs were SEQUENTIAL at different times on one machine: "
                      "descriptive only, no test. The adapter timing includes its runtime check; D adds the Guard time.",
        "numerator": "-", "denominator": "150 queries",
    },
}


def sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def wilson(k: int, n: int, z: float = 1.959963984540054) -> list[float]:
    """Wilson 95 % interval of one proportion. DESCRIPTIVE only: never used to compare two conditions."""
    p = k / n
    denominator = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denominator
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return [centre - half, centre + half]


def close(a, b, tol: float = 1e-9) -> bool:
    return a is not None and b is not None and abs(float(a) - float(b)) <= tol


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    report: dict = {
        "tool": "build_results.py (read-only)", "generated_utc": common.utc_now(),
        "repo": str(REPO), "repo_head": common._command("git", "-C", str(REPO), "rev-parse", "HEAD"),
        "test_split": "never read (forbid_test_split guard active; only the validation evaluation view is opened)",
        "metric_definitions": METRIC_DEFINITIONS,
    }
    checks: list[dict] = []

    def cross(name: str, ok: bool, detail=None) -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    with common.forbid_test_split():
        records, dataset_info = shared.load_eval_records(SOURCE_ROOT, "validation")
        ids = [r["id"] for r in records]
        by_id = {r["id"]: r for r in records}
        ct = shared.load_coalitiontravel(SOURCE_ROOT)
        scorer = consolidate.make_official_scorer(ct)
        report["evaluation_view"] = {**dataset_info, "queries": len(ids),
                                     "ids_sha256": hashlib.sha256("\n".join(ids).encode("utf-8")).hexdigest()}
        runs = {c: consolidate.load_run(path) for c, path in RUNS.items()}
        entries = {c: consolidate.score_condition(c, runs[c], records, scorer) for c in CONDITIONS}
        raw_entries_d = dvb._entries("D", runs["D"], records, scorer, view="raw")
        fields = consolidate.field_names(entries["B"])
        metrics = {c: consolidate.condition_metrics(entries[c], fields) for c in CONDITIONS}
        metrics_d_raw = consolidate.condition_metrics(raw_entries_d, fields)
        em = {c: [consolidate._exact(e) for e in entries[c]] for c in CONDITIONS}
        n = len(ids)

        # ---------------------------------------------------------------- identity of the runs
        run_info = {}
        for c in CONDITIONS:
            manifest = runs[c]["manifest"]
            summary = json.loads((RUNS[c] / "summary.json").read_text(encoding="utf-8"))
            run_info[c] = {
                "run_id": manifest.get("experiment_id"), "directory": str(RUNS[c].relative_to(REPO)),
                "git_commit": manifest.get("git_commit"), "model_digest": manifest.get("model_digest"),
                "results_sha256": sha256_file(RUNS[c] / "results.jsonl"), "rows": len(runs[c]["rows"]),
                "wall_seconds": summary.get("wall_seconds"),
                "scored_object": "guarded_output (parsed_output of the result row)" if c == "D" else "parsed_output",
            }
        report["runs"] = run_info

        # ---------------------------------------------------------------- main table
        main: dict[str, dict] = {}
        for c in CONDITIONS:
            m = metrics[c]
            rows = [r for r in runs[c]["rows"].values()]
            context = protocol_context.summarize_log(RUNS[c] / "context_checks.jsonl") if (RUNS[c] / "context_checks.jsonl").is_file() else None
            k = m["exact_match"]["count"]
            parse_errors = sorted(e["id"] for e in entries[c] if e["status"] == common.PARSE_ERROR)
            tax = m["hallucination_taxonomy"]["measurable"]
            wrong_fields = tax["invented"] + tax["incorrect"] + tax["omitted"]
            agreement = m["clarification"]["status_agreement_with_reference"]
            injection_ids = [e["id"] for e in entries[c] if e["case_type"] == "a_injection"]
            demos = None
            if c != "A":
                accepted = [len(r.get("accepted_ids") or []) for r in rows]
                skipped = [len(r.get("skipped_ids") or []) for r in rows]
                tokens = [r.get("demo_token_count") for r in rows if r.get("demo_token_count") is not None]
                demos = {"accepted_mean": sum(accepted) / len(accepted), "accepted_min": min(accepted), "accepted_max": max(accepted),
                         "skipped_total": sum(skipped), "tokens_mean": sum(tokens) / len(tokens), "tokens_max": max(tokens),
                         "token_budget": 2000}
            main[c] = {
                "exact_match": {"count": k, "n": n, "rate": m["exact_match"]["rate"], "wilson95_descriptive": wilson(k, n)},
                "field_accuracy": {"value": m["field_accuracy"]["value"], "correct_fields": round(m["field_accuracy"]["value"] * n * len(fields)),
                                   "total_fields": n * len(fields)},
                "schema_validity": {
                    "json_valid": {"rate": m["schema_validity"]["json_valid"], "count": round(m["schema_validity"]["json_valid"] * n)},
                    "schema_valid": {"rate": m["schema_validity"]["schema_valid"], "count": round(m["schema_validity"]["schema_valid"] * n)},
                    "contract_valid": {"rate": m["schema_validity"]["contract_valid"], "count": round(m["schema_validity"]["contract_valid"] * n)},
                },
                "states": m["states"], "parse_error_ids": parse_errors,
                "error_taxonomy": {**{key: tax[key] for key in ("invented", "incorrect", "omitted")}, "wrong_fields": wrong_fields,
                                   "queries_excluded_without_usable_output": tax["queries_without_output_excluded"]},
                "clarification_status_agreement": {"rate": agreement, "count": round(agreement * n)},
                "injection": {"measurable": False, "cases": len(injection_ids), "ids": injection_ids,
                              "exact_match_on_the_case": {i: em[c][ids.index(i)] for i in injection_ids}},
                "latency_total_ms": m["latency"]["total_ms"],
                "latency_components_ms": {k2: {s: v[s] for s in ("mean", "median", "p95", "max")} for k2, v in m["latency"]["components_ms"].items()},
                "wall_seconds": run_info[c]["wall_seconds"],
                "context_window": ({k2: context[k2] for k2 in ("checked_requests", "responses_logged", "violations", "api_errors",
                                                                "rejected_requests", "done_reasons", "max_required_tokens")} if context else None),
                "demonstrations": demos,
            }
        # D scored on its raw output (before the Guard): a DIFFERENT object, reported apart
        main["D_raw_before_guard"] = {
            "exact_match": {"count": metrics_d_raw["exact_match"]["count"], "n": n, "rate": metrics_d_raw["exact_match"]["rate"]},
            "field_accuracy": {"value": metrics_d_raw["field_accuracy"]["value"]},
            "error_taxonomy": {k2: metrics_d_raw["hallucination_taxonomy"]["measurable"][k2] for k2 in ("invented", "incorrect", "omitted")},
            "note": "Raw model output of D scored with the same scorer: equals B (same prompt, temperature 0, seed 0). Reported only to separate the Guard effect from the model.",
        }
        report["main_table"] = main

        # ---------------------------------------------------------------- per field
        per_field = {}
        for f in fields:
            per_field[f] = {}
            for c in CONDITIONS:
                scored = [e for e in entries[c] if e["score"]]
                correct = sum(e["score"]["fields"][f] for e in scored)
                kinds = metrics[c]["hallucination_taxonomy"]["measurable"]["by_field"][f]
                per_field[f][c] = {"correct": correct, "wrong_or_missing": n - correct, "invented": kinds["invented"],
                                   "incorrect": kinds["incorrect"], "omitted": kinds["omitted"],
                                   "no_usable_output": n - len(scored)}
        report["per_field"] = {"fields": fields, "denominator_per_cell": n, "cells": per_field,
                               "note": "wrong_or_missing = 150 - correct: it includes the queries without usable output (counted as a miss on every field); "
                                       "invented/incorrect/omitted cover the scored queries only."}

        # ---------------------------------------------------------------- per case family (exploratory, descriptive)
        families: dict[str, dict] = {}
        for rec in records:
            fam = rec["case_type"].split("_")[0]
            row = families.setdefault(fam, {"label_inferred": CASE_FAMILY_LABEL.get(fam, "?"), "n": 0, **{c: 0 for c in CONDITIONS}})
            row["n"] += 1
            for c in CONDITIONS:
                row[c] += em[c][ids.index(rec["id"])]
        report["per_case_family"] = {"families": families, "note": "Descriptive. The prefix -> README category mapping is inferred from the counts "
                                     "(v 30, d 30, a 30, l+b 30, p+pref 30 = 5 x 30); it is not stated explicitly in the dataset README."}

        # ---------------------------------------------------------------- statistics
        def pair_stats(left: str, right: str) -> dict:
            table = stats.contingency(em[left], em[right])
            p = stats.mcnemar_exact(table["first_only"], table["second_only"])
            boot = stats.paired_bootstrap({left: em[left], right: em[right]}, comparisons=((left, right),))
            fa = {c: [sum(e["score"]["fields"][f] for f in fields) / len(fields) if e["score"] else 0.0 for e in entries[c]] for c in (left, right)}
            boot_fa = stats.paired_bootstrap(fa, comparisons=((left, right),))
            diff = boot["differences"][f"{left}-{right}"]
            diff_fa = boot_fa["differences"][f"{left}-{right}"]
            return {
                "contrast": f"{left} - {right}", "table": table, f"{left}_only_correct": table["first_only"], f"{right}_only_correct": table["second_only"],
                "both_correct": table["both"], "neither_correct": table["neither"], "discordant": table["first_only"] + table["second_only"],
                "difference_pp": (sum(em[left]) - sum(em[right])) / n * 100, "p_raw_mcnemar_exact": p,
                "bootstrap_ci95_pp": diff["ci_pp"], "bootstrap_replications": boot["replications"], "bootstrap_seed": boot["seed"],
                "field_accuracy_difference_pp": diff_fa["mean_pp"], "field_accuracy_bootstrap_ci95_pp": diff_fa["ci_pp"],
                f"{left}_only_ids": [i for i, x, y in zip(ids, em[left], em[right]) if x and not y],
                f"{right}_only_ids": [i for i, x, y in zip(ids, em[left], em[right]) if y and not x],
            }

        fam_abc = {f"{l}-{r}": pair_stats(l, r) for l, r in (("A", "B"), ("A", "C"), ("B", "C"))}
        holm_abc = stats.holm({k: v["p_raw_mcnemar_exact"] for k, v in fam_abc.items()})
        for k in fam_abc:
            fam_abc[k]["p_holm"] = holm_abc[k]
            fam_abc[k]["significant_after_holm_at_0.05"] = holm_abc[k] < 0.05
        d_vs_b = pair_stats("D", "B")
        d_vs_b["significant_at_0.05_single_test"] = d_vs_b["p_raw_mcnemar_exact"] < 0.05
        expl = {"D-A": pair_stats("D", "A"), "D-C": pair_stats("D", "C")}
        holm_expl = stats.holm({k: v["p_raw_mcnemar_exact"] for k, v in expl.items()})
        for k in expl:
            expl[k]["p_holm_within_the_two_exploratory_contrasts_only"] = holm_expl[k]
        report["statistics"] = {
            "family_ABC": {"status": "confirmatory (defined before the runs)", "test": "McNemar exact, two-sided, on discordant pairs of exact match",
                           "correction": "Holm over A-B, A-C, B-C", "alpha": 0.05, "contrasts": fam_abc},
            "family_D_vs_B": {"status": "confirmatory, SEPARATE family rift-d-vs-b-v1 (not merged with A/B/C)",
                              "test": "McNemar exact, two-sided; family of one test, no Holm", "alpha": 0.05, "contrast": d_vs_b},
            "exploratory_post_hoc": {"status": "EXPLORATORY, POST HOC: contrasts defined after the results were known, outside both families; "
                                               "hypothesis generating only; Holm applied inside this pair only",
                                     "contrasts": expl},
            "notes": ["A non-significant result is not evidence of equivalence: no equivalence margin is defined.",
                      "Differences in field accuracy come with paired-bootstrap intervals but are descriptive: they are not tested.",
                      "Wilson intervals of single proportions are descriptive; overlapping marginal intervals say nothing about paired significance."],
        }

        # ---------------------------------------------------------------- Guard (D)
        rows_d = [runs["D"]["rows"][i] for i in ids if i in runs["D"]["rows"]]
        reference = {r["id"]: r["expected"] for r in records}
        case_by_id = {r["id"]: r.get("case_type", "?") for r in records}
        decisions = d_metrics.guard_decision_metrics(rows_d)
        against = d_metrics.guard_metrics_against_reference(rows_d, reference, case_type_by_id=case_by_id)
        guard_ms = [r["latency_ms"]["guard"] for r in rows_d if (r.get("latency_ms") or {}).get("guard") is not None]
        guard_latency = common.distribution(guard_ms)
        fixed = [i for i, x, y in zip(ids, em["B"], em["D"]) if y and not x]
        broken = [i for i, x, y in zip(ids, em["B"], em["D"]) if x and not y]
        per_field_change = {f: {"B_correct": per_field[f]["B"]["correct"], "D_correct": per_field[f]["D"]["correct"],
                                "fixed_by_guard": sum(1 for x, y in zip(entries["B"], entries["D"]) if x["score"] and y["score"] and not x["score"]["fields"][f] and y["score"]["fields"][f]),
                                "broken_by_guard": sum(1 for x, y in zip(entries["B"], entries["D"]) if x["score"] and y["score"] and x["score"]["fields"][f] and not y["score"]["fields"][f])}
                            for f in fields}
        report["guard"] = {
            "scope": "condition D only; metrics computed on the RAW model output before the Guard; raw, guarded, model failures, Guard rejections and 'unverified' are kept apart",
            "decision_metrics": decisions, "against_reference": against, "latency_ms": guard_latency,
            "queries_fixed_by_guard": fixed, "queries_broken_by_guard": broken, "per_field_effect": per_field_change,
            "guard_not_applied_queries": [r["id"] for r in rows_d if not r.get("guard_applied")],
            "guard_contract_errors": decisions["guard_contract_errors"],
            "unsupported_reasons": decisions["rejections_by_field_and_reason"],
        }

        # ---------------------------------------------------------------- per query (paired)
        report["per_query"] = [{"id": i, "case_type": by_id[i]["case_type"], **{c: em[c][k] for c in CONDITIONS}} for k, i in enumerate(ids)]
        report["discordant_all_conditions"] = {
            "correct_in_all_four": [i for k, i in enumerate(ids) if all(em[c][k] for c in CONDITIONS)],
            "wrong_in_all_four": [i for k, i in enumerate(ids) if not any(em[c][k] for c in CONDITIONS)],
        }

        # ---------------------------------------------------------------- cross-checks against the stored official reports
        stored_abc = json.loads((COMPARISON_ABC / "metrics.json").read_text(encoding="utf-8"))
        stored_tests = json.loads((COMPARISON_ABC / "statistical_tests.json").read_text(encoding="utf-8"))
        stored_d = json.loads((COMPARISON_D / "d_vs_b.json").read_text(encoding="utf-8"))
        sc = stored_abc["conditions"]
        for c in "ABC":
            s, r = sc[c], main[c]
            cross(f"{c}: exact match count = stored metrics.json", s["exact_match"]["count"] == r["exact_match"]["count"], [s["exact_match"]["count"], r["exact_match"]["count"]])
            cross(f"{c}: field accuracy = stored", close(s["field_accuracy"]["value"], r["field_accuracy"]["value"]), [s["field_accuracy"]["value"], r["field_accuracy"]["value"]])
            cross(f"{c}: error taxonomy = stored", s["hallucination_taxonomy"]["measurable"]["invented"] == r["error_taxonomy"]["invented"]
                  and s["hallucination_taxonomy"]["measurable"]["incorrect"] == r["error_taxonomy"]["incorrect"]
                  and s["hallucination_taxonomy"]["measurable"]["omitted"] == r["error_taxonomy"]["omitted"], r["error_taxonomy"])
            cross(f"{c}: clarification status agreement = stored", close(s["clarification"]["status_agreement_with_reference"], r["clarification_status_agreement"]["rate"]), None)
            cross(f"{c}: schema validity = stored", all(close(s["schema_validity"][k2], r["schema_validity"][k2]["rate"]) for k2 in ("json_valid", "schema_valid", "contract_valid")), None)
            cross(f"{c}: latency mean = stored", close(s["latency"]["total_ms"]["mean"], r["latency_total_ms"]["mean"], 1e-6), [s["latency"]["total_ms"]["mean"], r["latency_total_ms"]["mean"]])
            cross(f"{c}: per-field accuracy = stored", all(close(s["field_accuracy"]["by_field"][f], per_field[f][c]["correct"] / n) for f in fields), None)
        sd = stored_d["primary"]["metrics"]
        for c in "BD":
            s, r = sd[c], main[c]
            cross(f"{c}: exact match count = stored d_vs_b.json", s["exact_match"]["count"] == r["exact_match"]["count"], [s["exact_match"]["count"], r["exact_match"]["count"]])
            cross(f"{c}: field accuracy = stored d_vs_b.json", close(s["field_accuracy"]["value"], r["field_accuracy"]["value"]), None)
            cross(f"{c}: error taxonomy = stored d_vs_b.json", all(s["hallucination_taxonomy"]["measurable"][k2] == r["error_taxonomy"][k2] for k2 in ("invented", "incorrect", "omitted")), None)
            cross(f"{c}: latency mean = stored d_vs_b.json", close(s["latency"]["total_ms"]["mean"], r["latency_total_ms"]["mean"], 1e-6), None)
        for key in ("A-B", "A-C", "B-C"):
            st = stored_tests["exact_match"]["comparisons"][key]
            cross(f"{key}: McNemar raw and Holm p = stored statistical_tests.json",
                  close(st["p_raw"], fam_abc[key]["p_raw_mcnemar_exact"]) and close(st["p_holm"], fam_abc[key]["p_holm"]), [st["p_raw"], fam_abc[key]["p_raw_mcnemar_exact"]])
            cross(f"{key}: contingency table = stored", st["table"] == fam_abc[key]["table"], fam_abc[key]["table"])
            stored_ci = stored_tests["bootstrap_exact_match"]["differences"][key]["ci_pp"]
            cross(f"{key}: bootstrap CI95 (pp) = stored", all(close(a, b) for a, b in zip(stored_ci, fam_abc[key]["bootstrap_ci95_pp"])), [stored_ci, fam_abc[key]["bootstrap_ci95_pp"]])
        cross("D vs B: McNemar p = stored", close(stored_d["primary"]["p_value"], d_vs_b["p_raw_mcnemar_exact"]), [stored_d["primary"]["p_value"], d_vs_b["p_raw_mcnemar_exact"]])
        cross("D vs B: contingency = stored", stored_d["primary"]["table_D_vs_B"] == d_vs_b["table"], d_vs_b["table"])
        cross("D vs B: bootstrap CI95 (pp) = stored", all(close(a, b) for a, b in zip(stored_d["primary"]["bootstrap"]["differences"]["D-B"]["ci_pp"], d_vs_b["bootstrap_ci95_pp"])), None)
        cross("D vs B: fixed and broken queries = stored", stored_d["queries_fixed_by_guard"] == fixed and stored_d["queries_broken_by_guard"] == broken, [fixed, broken])
        sec = stored_d["secondary_descriptive"]
        cross("Guard decision metrics (recomputed) = stored d_vs_b.json", json.loads(json.dumps(decisions, sort_keys=True)) == json.loads(json.dumps(sec["guard_decision_metrics"], sort_keys=True)), None)
        cross("Guard-against-reference metrics (recomputed) = stored d_vs_b.json", json.loads(json.dumps(against, sort_keys=True)) == json.loads(json.dumps(sec["guard_against_reference"], sort_keys=True)), None)
        cross("per-field fixed/broken by the Guard = stored", all(sec["per_field"][f]["fixed_by_guard"] == per_field_change[f]["fixed_by_guard"]
              and sec["per_field"][f]["broken_by_guard"] == per_field_change[f]["broken_by_guard"] for f in fields), None)
        cross("D raw output scored = stored D_with_raw_output_exact_match", sec["D_with_raw_output_exact_match"] == main["D_raw_before_guard"]["exact_match"]["count"],
              [sec["D_with_raw_output_exact_match"], main["D_raw_before_guard"]["exact_match"]["count"]])
        cross("D raw output equals B output (EM identical, 111)", main["D_raw_before_guard"]["exact_match"]["count"] == main["B"]["exact_match"]["count"], None)
        for c in CONDITIONS:
            cross(f"{c}: results.jsonl SHA-256 recorded", bool(run_info[c]["results_sha256"]), run_info[c]["results_sha256"])
        report["cross_checks_with_stored_official_reports"] = checks

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    failed = [c for c in checks if not c["ok"]]
    print(json.dumps({"written": str(args.out), "checks": len(checks), "failed": [c["check"] for c in failed],
                      "EM": {c: main[c]["exact_match"]["count"] for c in CONDITIONS},
                      "FA": {c: round(main[c]["field_accuracy"]["value"], 4) for c in CONDITIONS}}, indent=1, ensure_ascii=False))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
