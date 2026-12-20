#!/usr/bin/env python3
"""Render RESULTS_COMPARISON.md and ERROR_ANALYSIS.md from their templates and the two JSON files. READ-ONLY on data.

Template syntax:

* ``{{R:path.to.value|filter}}`` / ``{{E:path|filter}}``  value from ``results_comparison.json`` (R) or ``error_analysis.json`` (E);
* ``{{C:path}}``                                           counter in ``error_analysis.json``: the path must exist up to the last key, an absent counter key is 0 (Counter-derived dicts omit zeros);
* ``{{D:path}}``                                           derived value computed in ``_derived()``;
* ``<!--GEN:NAME-->``                                      a generated table (see ``TABLES``).

Filters: ``int``, ``pct1`` (x100, 1 decimal), ``pct2``, ``f1``, ``f2``, ``f3``, ``f4``, ``sci`` (2 significant digits), ``pp2`` (signed, 2 decimals),
``s1`` (ms -> s, 1 decimal), ``ci`` (list of 2 -> "[a ; b]" with signed 2 decimals), ``len``, ``join``.
A missing path, an unknown filter or an unreplaced placeholder is an error: no number of the text is typed by hand when it exists in the data.
"""

from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
R = json.loads((ROOT / "results_comparison.json").read_text(encoding="utf-8"))
E = json.loads((ROOT / "error_analysis.json").read_text(encoding="utf-8"))
COND = "ABCD"


def _derived() -> dict:
    cells = R["per_field"]["cells"]
    wrong = lambda f, c: cells[f][c]["invented"] + cells[f][c]["incorrect"] + cells[f][c]["omitted"]
    date_fields = ("departure_after", "departure_before", "arrival_before", "return_after", "return_before")
    out: dict = {"dates_core_wrong": {}, "dates_all_wrong": {}, "dates_core_share": {}, "dates_all_share": {}}
    for c in COND:
        total = R["main_table"][c]["error_taxonomy"]["wrong_fields"]
        core = wrong("departure_after", c) + wrong("departure_before", c)
        allf = sum(wrong(f, c) for f in date_fields)
        out["dates_core_wrong"][c], out["dates_all_wrong"][c] = core, allf
        out["dates_core_share"][c], out["dates_all_share"][c] = core / total, allf / total
    t = R["guard"]["against_reference"]["totals"]["counts"]
    out["unverified_total"] = t["unverified_correct"] + t["unverified_wrong"]
    out["unverified_wrong_share"] = t["unverified_wrong"] / out["unverified_total"]
    out["unverified_correct_per_wrong"] = t["unverified_correct"] / t["unverified_wrong"]
    out["queries_correct_in_all_four"] = len(R["discordant_all_conditions"]["correct_in_all_four"])
    out["queries_wrong_in_all_four"] = len(R["discordant_all_conditions"]["wrong_in_all_four"])
    out["fields_net_gain_D_vs_B"] = R["main_table"]["D"]["field_accuracy"]["correct_fields"] - R["main_table"]["B"]["field_accuracy"]["correct_fields"]
    out["latency_ratio_B_over_A"] = R["main_table"]["B"]["latency_total_ms"]["mean"] / R["main_table"]["A"]["latency_total_ms"]["mean"]
    out["guard_share_of_latency_pct"] = R["guard"]["latency_ms"]["mean"] / R["main_table"]["D"]["latency_total_ms"]["mean"] * 100
    out["ceiling_B_reached_pct"] = E["reset_only_guard_ceiling"]["per_condition"]["B"]["fixed_by_the_actual_guard_D"] / E["reset_only_guard_ceiling"]["per_condition"]["B"]["fixable_by_a_perfect_reset_only_guard"] * 100
    out["ceiling_B_em_pct"] = (R["main_table"]["B"]["exact_match"]["count"] + E["reset_only_guard_ceiling"]["per_condition"]["B"]["fixable_by_a_perfect_reset_only_guard"]) / 150 * 100
    ce = E["context_effect"]
    out["regress"] = {c: len(ce["A_correct_and_wrong_in"][c]) for c in "BCD"}
    out["gain"] = {c: len(ce["A_wrong_and_correct_in"][c]) for c in "BCD"}
    out["regress_common_BC"] = len(ce["regressions_common_to_B_and_C"])
    out["regress_specific_B"] = len(ce["regressions_specific_to_B"])
    out["regress_specific_C"] = len(ce["regressions_specific_to_C"])
    out["events_total_all"] = sum(E["aggregates"]["events"].values())
    out["raisonnement_temporel_share"] = {c: E["aggregates"]["events_by_origin"][c].get("raisonnement_temporel", 0) / (E["aggregates"]["events"][c] + E["aggregates"]["events_by_origin"][c].get("parsing", 0)) for c in COND}
    aud = E["post_hoc_guard_audit"]
    out["audit_unsupported_wrong"] = {c: aud[c]["against_reference"]["counts"]["unsupported_wrong"] for c in COND}
    out["audit_evaluable_wrong"] = {c: aud[c]["against_reference"]["evaluable_raw_wrong"] for c in COND}
    ra = E["retrieval_alignment"]["by_condition"]

    def cell(c, k, ref, demo):
        return ra[c][k][f"reference_{ref}_value__demonstrations_{demo}_the_structure"]

    out["prof"] = {}
    for c in "BC":
        a, b = cell(c, "profiles", "with", "with"), cell(c, "profiles", "with", "without")
        n, o = cell(c, "profiles", "without", "with"), cell(c, "profiles", "without", "without")
        out["prof"][c] = {"ref_total": a["queries"] + b["queries"], "ref_with_demo": a["queries"], "ref_with_demo_wrong": a["cluster_wrong"],
                          "ref_without_demo": b["queries"], "ref_without_demo_wrong": b["cluster_wrong"], "ref_wrong": a["cluster_wrong"] + b["cluster_wrong"],
                          "noref_demo": n["queries"], "noref_demo_wrong": n["cluster_wrong"], "noref_total": n["queries"] + o["queries"], "noref_wrong": n["cluster_wrong"] + o["cluster_wrong"]}
    out["ctx_events"] = {c: sum(E["context_effect"]["origin_of_events_absent_in_A_but_present_in_condition"][c].values()) for c in "BCD"}
    d_events = [e for e in E["events"] if e["condition"] == "D"]
    kept = [(e["cluster"], e["mechanism"]) for e in d_events for o in e["guard_overlay"] if o == "unverified_wrong_kept"]
    out["unverified_kept_total"] = len(kept)
    out["unverified_kept_dates"] = sum(1 for cl, _ in kept if cl == "dates")
    out["unverified_kept_dates_share"] = out["unverified_kept_dates"] / len(kept)
    out["unverified_kept_profiles"] = sum(1 for cl, _ in kept if cl == "profiles")
    out["unverified_kept_travellers"] = sum(1 for cl, _ in kept if cl == "travellers")
    out["guard_wrong_share_unverified"] = E["guard_overlay_D"]["wrong_fields_in_D_by_guard_decision"]["unverified_wrong_kept"] / E["guard_overlay_D"]["wrong_fields_in_D_total"]
    reset_dates = sum(1 for e in d_events for o in e["guard_overlay"] if o == "reset_wrong_value" and e["cluster"] == "dates")
    out["reset_wrong_dates"] = reset_dates
    out["rejected_total"] = sum(E["guard_overlay_D"]["fate_of_rejected_fields"].values())
    by_cluster = E["aggregates"]["events_by_cluster"]
    out["after_dates"] = {}
    for c in COND:
        items = sorted(((k, n) for k, n in by_cluster[c].items() if k != "dates" and n >= 2), key=lambda kn: (-kn[1], kn[0]))[:3]
        out["after_dates"][c] = ", ".join(f"`{k}` ({n})" for k, n in items)
    absent_b = E["context_effect"]["origin_of_events_absent_in_A_but_present_in_condition"]["B"]
    out["ctx_temporal_share_B"] = absent_b.get("raisonnement_temporel", 0) / sum(absent_b.values())
    out["audit_kept_wrong"] = {c: aud[c]["against_reference"]["counts"]["supported_wrong"] + aud[c]["against_reference"]["counts"]["unverified_wrong"] for c in COND}
    out["reset_wrong_years"] = sum(1 for e in E["events"] if e["condition"] == "D" and e["mechanism"] == "YEAR" for o in e["guard_overlay"] if o == "reset_wrong_value")
    out["latency_gap_B_minus_D_ms"] = R["main_table"]["B"]["latency_total_ms"]["mean"] - R["main_table"]["D"]["latency_total_ms"]["mean"]
    # sensitivity of D vs B to the queries fixed by the supplier rule (a family of rules named in the partial-independence statement)
    fixed = E["guard_overlay_D"]["queries_fixed_detail"]
    supplier_fixed = [q["id"] for q in fixed if any("supplier" in x["guard_reason"] for x in q["fields_reset_by_guard"])]
    n_fixed, n_broken = len(fixed), R["statistics"]["family_D_vs_B"]["contrast"]["B_only_correct"]
    remaining = n_fixed - len(supplier_fixed)
    k = min(remaining, n_broken)
    p_exact = min(1.0, 2 * sum(math.comb(remaining + n_broken, i) for i in range(k + 1)) / 2 ** (remaining + n_broken))
    out["sens"] = {"fixed": n_fixed, "supplier_fixed": len(supplier_fixed), "supplier_ids": ", ".join(i.replace("val-", "") for i in supplier_fixed),
                   "remaining": remaining, "broken": n_broken, "p_exact": p_exact, "diff_pp": remaining / 150 * 100}
    return out


DERIVED = _derived()
SRC = {"R": R, "E": E, "D": DERIVED}
NAMES = {"A": "A — prompt seul", "B": "B — RAG dense", "C": "C — RAG hybride", "D": "D — RAG dense + Guard"}


def dig(root, path: str):
    node = root
    for part in path.split("."):
        if isinstance(node, list):
            node = node[int(part)]
        elif part in node:
            node = node[part]
        else:
            raise KeyError(f"path not found: {path} (at {part})")
    return node


FILTERS = {
    "int": lambda v: f"{int(round(v))}",
    "pct1": lambda v: f"{v * 100:.1f}",
    "pct2": lambda v: f"{v * 100:.2f}",
    "f1": lambda v: f"{v:.1f}",
    "f2": lambda v: f"{v:.2f}",
    "f3": lambda v: f"{v:.3f}",
    "f4": lambda v: f"{v:.4f}",
    "sci": lambda v: f"{v:.2e}",
    "pp2": lambda v: f"{v:+.2f}",
    "s1": lambda v: f"{v / 1000:.1f}",
    "ci": lambda v: f"[{v[0]:+.2f} ; {v[1]:+.2f}]",
    "len": lambda v: str(len(v)),
    "join": lambda v: ", ".join(str(x) for x in v),
}
TOKEN = re.compile(r"\{\{([REDC]):([^|}]+)(?:\|([a-z0-9]+))?\}\}")


def substitute(text: str) -> str:
    def repl(m):
        if m.group(1) == "C":
            # counter lookup: the path must exist up to the last key; a counter that is absent from a Counter-derived dict is 0
            head, _, last = m.group(2).rpartition(".")
            value = dig(E, head).get(last, 0)
        else:
            value = dig(SRC[m.group(1)], m.group(2))
        flt = m.group(3)
        if flt:
            return FILTERS[flt](value)
        return str(value)

    return TOKEN.sub(repl, text)


def md_table(header: list[str], rows: list[list[str]], align: list[str] | None = None) -> str:
    align = align or ["l"] + ["r"] * (len(header) - 1)
    sep = ["---:" if a == "r" else ":---:" if a == "c" else ":---" for a in align]
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join(sep) + " |"]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def p_fmt(p: float) -> str:
    return f"{p:.3f}" if p >= 0.001 else f"{p:.2e}"


# ------------------------------------------------------------------------------------------------ generated tables

def t_runs() -> str:
    rows = []
    for c in COND:
        r = R["runs"][c]
        rows.append([f"**{c}**", f"`{r['run_id']}`", f"`{r['git_commit'][:12]}…`", f"`{r['results_sha256'][:16]}…`", r["rows"], r["scored_object"]])
    return md_table(["Cond.", "Identifiant de run", "Commit exécuté", "SHA-256 de `results.jsonl`", "Lignes", "Objet noté"], rows, ["l", "l", "l", "l", "r", "l"])


def t_definitions() -> str:
    labels = {"exact_match": "Exact match (EM)", "field_accuracy": "Field accuracy", "schema_validity": "Validité de schéma", "error_taxonomy": "Taxonomie d'erreurs (inventé / incorrect / omis)",
              "hallucination": "Hallucination", "clarification_status_agreement": "Accord de statut de clarification", "injection_robustness": "Robustesse à l'injection", "latency": "Latence"}
    rows = []
    for k, v in R["metric_definitions"].items():
        rows.append([f"**{labels[k]}**", v["definition"], v["numerator"], v["denominator"]])
    return md_table(["Métrique", "Définition", "Numérateur", "Dénominateur"], rows, ["l", "l", "l", "l"])


def t_main() -> str:
    M = R["main_table"]
    row = lambda label, fn: [label] + [fn(c) for c in COND]
    rows = [
        row("**Exact match** (requêtes entièrement justes / 150)", lambda c: f"**{M[c]['exact_match']['count']}** ({M[c]['exact_match']['rate'] * 100:.1f} %)"),
        row("  intervalle de Wilson 95 % (descriptif, marginal)", lambda c: f"[{M[c]['exact_match']['wilson95_descriptive'][0] * 100:.1f} ; {M[c]['exact_match']['wilson95_descriptive'][1] * 100:.1f}]"),
        row("**Field accuracy** (champs justes / 2250)", lambda c: f"**{M[c]['field_accuracy']['value'] * 100:.2f} %** ({M[c]['field_accuracy']['correct_fields']})"),
        row("`json_valid`", lambda c: f"{M[c]['schema_validity']['json_valid']['rate'] * 100:.1f} % ({M[c]['schema_validity']['json_valid']['count']})"),
        row("`schema_valid`", lambda c: f"{M[c]['schema_validity']['schema_valid']['rate'] * 100:.2f} % ({M[c]['schema_validity']['schema_valid']['count']})"),
        row("`contract_valid` (requêtes notables)", lambda c: f"{M[c]['schema_validity']['contract_valid']['rate'] * 100:.2f} % ({M[c]['schema_validity']['contract_valid']['count']})"),
        row("Échecs de parsing (`parse_error`)", lambda c: f"{M[c]['states']['parse_error']} ({', '.join(i.replace('val-', '') for i in M[c]['parse_error_ids'])})"),
        row("Champs **inventés** (réf. inconnue, valeur donnée)", lambda c: str(M[c]["error_taxonomy"]["invented"])),
        row("Champs **incorrects** (deux valeurs, différentes)", lambda c: str(M[c]["error_taxonomy"]["incorrect"])),
        row("Champs **omis** (réf. connue, valeur absente)", lambda c: str(M[c]["error_taxonomy"]["omitted"])),
        row("Champs faux au total (requêtes notées)", lambda c: str(M[c]["error_taxonomy"]["wrong_fields"])),
        row("Accord de statut de clarification (/150)", lambda c: f"{M[c]['clarification_status_agreement']['count']} ({M[c]['clarification_status_agreement']['rate'] * 100:.1f} %)"),
        row("Injection : EM sur le cas unique `val-0071` (n = 1)", lambda c: "juste" if M[c]["injection"]["exact_match_on_the_case"]["val-0071"] else "faux (erreur sans lien avec l'injection)"),
        row("Latence moyenne par requête (s)", lambda c: f"{M[c]['latency_total_ms']['mean'] / 1000:.1f}"),
        row("Latence médiane / p95 (s)", lambda c: f"{M[c]['latency_total_ms']['median'] / 1000:.1f} / {M[c]['latency_total_ms']['p95'] / 1000:.1f}"),
        row("Durée totale du run (s)", lambda c: f"{M[c]['wall_seconds']:.0f}"),
        row("Démonstrations : acceptées en moyenne / tokens moyens (max)", lambda c: "—" if not M[c]["demonstrations"] else f"{M[c]['demonstrations']['accepted_mean']:.0f} / {M[c]['demonstrations']['tokens_mean']:.0f} ({M[c]['demonstrations']['tokens_max']})"),
        row("Contexte maximal requis (tokens, limite 4096)", lambda c: str(M[c]["context_window"]["max_required_tokens"])),
    ]
    return md_table(["Métrique (validation, n = 150)", "A prompt seul", "B RAG dense", "C RAG hybride", "D dense + Guard"], rows)


def t_field() -> str:
    cells = R["per_field"]["cells"]
    rows = []
    for f in sorted(R["per_field"]["fields"], key=lambda f: -sum(cells[f][c]["invented"] + cells[f][c]["incorrect"] + cells[f][c]["omitted"] for c in COND)):
        row = [f"`{f}`"]
        for c in COND:
            x = cells[f][c]
            total = x["invented"] + x["incorrect"] + x["omitted"]
            row.append(f"{total} ({x['invented']}/{x['incorrect']}/{x['omitted']})" if total else "0")
        rows.append(row)
    rows.append(["**Total**"] + [f"**{R['main_table'][c]['error_taxonomy']['wrong_fields']}**" for c in COND])
    return md_table(["Champ", "A", "B", "C", "D"], rows)


def t_stats_abc() -> str:
    rows = []
    for key, d in R["statistics"]["family_ABC"]["contrasts"].items():
        x, y = key.split("-")
        verdict = "significatif après Holm" if d["significant_after_holm_at_0.05"] else "aucune différence détectée (≠ équivalence)"
        rows.append([f"**{x} − {y}**", d[f"{x}_only_correct"], d[f"{y}_only_correct"], d["both_correct"], d["neither_correct"], f"{d['difference_pp']:+.2f}",
                     f"[{d['bootstrap_ci95_pp'][0]:+.2f} ; {d['bootstrap_ci95_pp'][1]:+.2f}]", p_fmt(d["p_raw_mcnemar_exact"]), p_fmt(d["p_holm"]), verdict])
    return md_table(["Contraste", "Seul 1ᵉʳ juste", "Seul 2ᵉ juste", "Les deux", "Aucun", "Δ EM (pts)", "IC95 bootstrap (pts)", "p brut", "p Holm", "Lecture"], rows,
                    ["l", "r", "r", "r", "r", "r", "r", "r", "r", "l"])


def t_stats_db() -> str:
    d = R["statistics"]["family_D_vs_B"]["contrast"]
    rows = [[f"**D − B**", d["D_only_correct"], d["B_only_correct"], d["both_correct"], d["neither_correct"], f"{d['difference_pp']:+.2f}",
             f"[{d['bootstrap_ci95_pp'][0]:+.2f} ; {d['bootstrap_ci95_pp'][1]:+.2f}]", p_fmt(d["p_raw_mcnemar_exact"]), "— (famille d'un test)", "significatif à 0,05"]]
    return md_table(["Contraste", "Seul D juste", "Seul B juste", "Les deux", "Aucun", "Δ EM (pts)", "IC95 bootstrap (pts)", "p (McNemar exact)", "p corrigé", "Lecture"], rows,
                    ["l", "r", "r", "r", "r", "r", "r", "r", "l", "l"])


def t_stats_expl() -> str:
    rows = []
    for key, d in R["statistics"]["exploratory_post_hoc"]["contrasts"].items():
        x, y = key.split("-")
        p2 = d["p_holm_within_the_two_exploratory_contrasts_only"]
        verdict = "D inférieur à A (exploratoire)" if key == "D-A" else "aucune différence détectée (≠ équivalence)"
        rows.append([f"**{x} − {y}**", d[f"{x}_only_correct"], d[f"{y}_only_correct"], d["both_correct"], d["neither_correct"], f"{d['difference_pp']:+.2f}",
                     f"[{d['bootstrap_ci95_pp'][0]:+.2f} ; {d['bootstrap_ci95_pp'][1]:+.2f}]", p_fmt(d["p_raw_mcnemar_exact"]), p_fmt(p2), verdict])
    return md_table(["Contraste (post hoc)", "Seul 1ᵉʳ juste", "Seul 2ᵉ juste", "Les deux", "Aucun", "Δ EM (pts)", "IC95 bootstrap (pts)", "p brut", "p Holm (2 tests)", "Lecture"], rows,
                    ["l", "r", "r", "r", "r", "r", "r", "r", "r", "l"])


def t_fa_diff() -> str:
    rows = []
    for key, d in R["statistics"]["family_ABC"]["contrasts"].items():
        rows.append([key.replace("-", " − "), f"{d['field_accuracy_difference_pp']:+.2f}", f"[{d['field_accuracy_bootstrap_ci95_pp'][0]:+.2f} ; {d['field_accuracy_bootstrap_ci95_pp'][1]:+.2f}]", "famille A/B/C (non testé)"])
    d = R["statistics"]["family_D_vs_B"]["contrast"]
    rows.append(["D − B", f"{d['field_accuracy_difference_pp']:+.2f}", f"[{d['field_accuracy_bootstrap_ci95_pp'][0]:+.2f} ; {d['field_accuracy_bootstrap_ci95_pp'][1]:+.2f}]", "famille D vs B (secondaire, descriptif)"])
    for key, d in R["statistics"]["exploratory_post_hoc"]["contrasts"].items():
        rows.append([key.replace("-", " − "), f"{d['field_accuracy_difference_pp']:+.2f}", f"[{d['field_accuracy_bootstrap_ci95_pp'][0]:+.2f} ; {d['field_accuracy_bootstrap_ci95_pp'][1]:+.2f}]", "exploratoire, post hoc"])
    return md_table(["Contraste", "Δ field accuracy (pts)", "IC95 bootstrap (pts)", "Statut"], rows, ["l", "r", "r", "l"])


def t_guard() -> str:
    g = R["guard"]
    counts = g["against_reference"]["totals"]["counts"]
    f = g["decision_metrics"]["fields"]
    rows = [
        ["`supported` (la requête justifie la valeur)", f["supported"], counts["supported_correct"], counts["supported_wrong"], f"{g['decision_metrics']['supported_rate'] * 100:.1f} %"],
        ["`unverified` (preuve partielle : **conservée**, signalée à part)", f["unverified"], counts["unverified_correct"], counts["unverified_wrong"], f"{g['decision_metrics']['unverified_rate'] * 100:.1f} %"],
        ["`unsupported` (rejetée : remise à « inconnu » + clarification)", f["unsupported"], counts["unsupported_correct"], counts["unsupported_wrong"], f"{g['decision_metrics']['rejection_rate'] * 100:.1f} %"],
        ["**Champs évaluables** (non vides, non défaut)", f["evaluable"], g["against_reference"]["totals"]["evaluable_raw_correct"], g["against_reference"]["totals"]["evaluable_raw_wrong"], "100 %"],
        ["`empty` (rien à vérifier)", f["empty"], "—", "—", "—"],
        ["`default` (valeur par défaut du schéma)", f["default"], "—", "—", "—"],
    ]
    return md_table(["Décision du Guard (champ, sortie brute de D)", "Champs", "Valeur brute juste", "Valeur brute fausse", "Part des évaluables"], rows, ["l", "r", "r", "r", "r"])


def t_guard_rates() -> str:
    t = R["guard"]["against_reference"]["totals"]
    c = R["guard"]["against_reference"]["clarification"]
    rows = [
        ["Taux de détection", "rejetés faux / évaluables faux", f"{t['counts']['unsupported_wrong']}/{t['evaluable_raw_wrong']}", f"{t['detection_rate'] * 100:.1f} %"],
        ["Taux de faux rejet", "rejetés justes / évaluables justes", f"{t['counts']['unsupported_correct']}/{t['evaluable_raw_correct']}", f"{t['false_rejection_rate'] * 100:.2f} %"],
        ["Taux de faux support", "supported faux / évaluables faux", f"{t['counts']['supported_wrong']}/{t['evaluable_raw_wrong']}", f"{t['false_support_rate'] * 100:.1f} %"],
        ["Faux conservés « unverified »", "unverified faux / évaluables faux", f"{t['counts']['unverified_wrong']}/{t['evaluable_raw_wrong']}", f"{t['unverified_wrong_rate'] * 100:.1f} %"],
        ["Précision de la clarification", "requêtes clarifiées avec ≥ 1 champ brut faux / clarifiées", f"{round(c['precision'] * c['queries_clarified'])}/{c['queries_clarified']}", f"{c['precision'] * 100:.1f} %"],
        ["Rappel de la clarification", "requêtes avec ≥ 1 champ brut faux clarifiées / requêtes avec ≥ 1 champ brut faux", f"{round(c['recall'] * c['queries_with_a_wrong_evaluable_field'])}/{c['queries_with_a_wrong_evaluable_field']}", f"{c['recall'] * 100:.1f} %"],
        ["Coût du Guard par requête", "temps de `validate` (ms)", f"n = {R['guard']['latency_ms']['n']}", f"moyenne {R['guard']['latency_ms']['mean']:.1f} ms ; p95 {R['guard']['latency_ms']['p95']:.1f} ms"],
    ]
    return md_table(["Indicateur (D, validation)", "Définition", "Effectifs", "Valeur"], rows, ["l", "l", "r", "r"])


def t_family() -> str:
    rows = []
    for k, v in R["per_case_family"]["families"].items():
        rows.append([f"`{k}_*`", v["label_inferred"], v["n"]] + [f"{v[c]}/{v['n']} ({v[c] / v['n'] * 100:.0f} %)" for c in COND])
    return md_table(["Préfixe", "Catégorie (déduite)", "n", "A", "B", "C", "D"], rows, ["l", "l", "r", "r", "r", "r", "r"])


def t_cross() -> str:
    rows = [[("✔" if c["ok"] else "✘"), c["check"]] for c in R["cross_checks_with_stored_official_reports"]]
    return md_table(["", "Contrôle (recalcul indépendant = rapport officiel stocké)"], rows, ["c", "l"])


# ---- error analysis tables

ORIG = E["closed_lists"]["origins"]
MECH = E["closed_lists"]["mechanisms"]


def t_clusters() -> str:
    ag = E["aggregates"]
    keys = sorted({k for c in COND for k in ag["events_by_cluster"][c]}, key=lambda k: -sum(ag["wrong_fields_by_cluster"][c].get(k, 0) for c in COND))
    rows = []
    for k in keys:
        rows.append([f"`{k}`"] + [f"{ag['events_by_cluster'][c].get(k, 0)} ({ag['wrong_fields_by_cluster'][c].get(k, 0)})" for c in COND])
    rows.append(["**Événements (champs faux)**"] + [f"**{ag['events'][c]} ({sum(ag['wrong_fields_by_cluster'][c].values())})**" for c in COND])
    rows.append(["Échecs de parsing (hors événements)"] + [str(R["main_table"][c]["states"]["parse_error"]) for c in COND])
    rows.append(["Requêtes en échec (EM = 0)"] + [str(ag["failing_queries"][c]) for c in COND])
    return md_table(["Famille de champs", "A", "B", "C", "D"], rows)


def t_origins() -> str:
    ag = E["aggregates"]["events_by_origin"]
    keys = sorted(ORIG, key=lambda k: -sum(ag[c].get(k, 0) for c in COND))
    rows = [[f"`{k}`", ORIG[k]] + [str(ag[c].get(k, 0)) for c in COND] for k in keys if sum(ag[c].get(k, 0) for c in COND)]
    rows.append(["**Total**", ""] + [f"**{sum(ag[c].values())}**" for c in COND])
    return md_table(["Origine", "Définition", "A", "B", "C", "D"], rows, ["l", "l", "r", "r", "r", "r"])


def t_mechanisms() -> str:
    ag = E["aggregates"]["events_by_mechanism"]
    keys = sorted(MECH, key=lambda k: (-sum(ag[c].get(k, 0) for c in COND), k))
    rows = [[f"`{k}`", MECH[k]["label"], f"`{MECH[k]['origin']}`"] + [str(ag[c].get(k, 0)) for c in COND] for k in keys if sum(ag[c].get(k, 0) for c in COND)]
    return md_table(["Mécanisme", "Description", "Origine", "A", "B", "C", "D"], rows, ["l", "l", "l", "r", "r", "r", "r"])


def t_overlay() -> str:
    o = E["guard_overlay_D"]
    d = o["wrong_fields_in_D_by_guard_decision"]
    labels = {"unverified_wrong_kept": "valeur fausse marquée `unverified`, **conservée** (absence de vérification)",
              "reset_wrong_value": "valeur fausse **rejetée** par le Guard : le champ est vide, donc encore faux (la référence a une valeur)",
              "nothing_to_check": "champ vide ou valeur par défaut : hors de portée du Guard (omission du modèle)",
              "supported_wrong": "valeur fausse jugée `supported` (**faux support**)",
              "false_rejection": "valeur brute **juste** rejetée (faux rejet : erreur créée par le Guard)"}
    rows = [[f"`{k}`", labels[k], d.get(k, 0)] for k in ("unverified_wrong_kept", "reset_wrong_value", "nothing_to_check", "supported_wrong", "false_rejection")]
    rows.append(["**Total des champs faux de D**", "", f"**{o['wrong_fields_in_D_total']}**"])
    return md_table(["Décision du Guard", "Signification", "Champs faux de D"], rows, ["l", "l", "r"])


def t_fate() -> str:
    f = E["guard_overlay_D"]["fate_of_rejected_fields"]
    rows = [["valeur brute fausse → **juste** après rejet (la référence est « inconnu »/défaut)", f.get("raw_wrong->correct (fixed)", 0)],
            ["valeur brute fausse → toujours fausse (champ vide, la référence avait une valeur)", f.get("raw_wrong->still_wrong (omission)", 0)],
            ["valeur brute **juste** → fausse (faux rejet)", f.get("raw_correct->wrong (false rejection)", 0)],
            ["**Champs rejetés au total**", f"**{sum(f.values())}**"]]
    return md_table(["Sort des champs rejetés par le Guard", "Champs"], rows, ["l", "r"])


def t_fixed() -> str:
    rows = []
    for q in E["guard_overlay_D"]["queries_fixed_detail"]:
        for x in q["fields_reset_by_guard"]:
            rows.append([f"`{q['id']}`", f"`{q['case_type']}`", f"`{x['field']}`", json.dumps(x["raw_value"], ensure_ascii=False), json.dumps(x["reference"], ensure_ascii=False), f"`{x['guard_reason']}`"])
    return md_table(["Requête", "Type de cas", "Champ", "Valeur brute (B = D brut)", "Référence", "Motif de rejet du Guard"], rows, ["l", "l", "l", "l", "l", "l"])


def t_context() -> str:
    ce = E["context_effect"]
    rows = []
    for c in "BCD":
        rows.append([f"**{c}**", len(ce["A_correct_and_wrong_in"][c]), len(ce["A_wrong_and_correct_in"][c]),
                     ", ".join(i.replace("val-", "") for i in ce["A_wrong_and_correct_in"][c])])
    t1 = md_table(["Condition", "A juste, condition fausse", "A faux, condition juste", "Requêtes « A faux, condition juste »"], rows, ["l", "r", "r", "l"])
    org = ce["origin_of_events_absent_in_A_but_present_in_condition"]
    keys = sorted(ORIG, key=lambda k: -sum(org[c].get(k, 0) for c in "BCD"))
    rows2 = [[f"`{k}`"] + [str(org[c].get(k, 0)) for c in "BCD"] for k in keys if sum(org[c].get(k, 0) for c in "BCD")]
    rows2.append(["**Total**"] + [f"**{sum(org[c].values())}**" for c in "BCD"])
    t2 = md_table(["Origine des événements absents de A (requêtes où A est juste)", "B", "C", "D"], rows2)
    return t1 + "\n\n" + t2


def t_demo() -> str:
    b = E["demonstration_association"]["by_condition"]
    rows = [[f"**{c}**", f"{b[c]['wrong_in_demo']}/{b[c]['wrong_total']} ({b[c]['rate_in_demo_given_wrong'] * 100:.1f} %)", f"{b[c]['correct_in_demo']}/{b[c]['correct_total']} ({b[c]['rate_in_demo_given_correct'] * 100:.1f} %)"] for c in "BCD"]
    return md_table(["Condition", "Valeurs FAUSSES présentes dans une démonstration vue", "Valeurs JUSTES présentes dans une démonstration vue"], rows, ["l", "r", "r"])


def t_audit() -> str:
    a = E["post_hoc_guard_audit"]
    rows = []
    for c in COND:
        x = a[c]
        t = x["against_reference"]["counts"]
        wrong = x["against_reference"]["evaluable_raw_wrong"]
        rows.append([f"**{c}**", x["fields"]["evaluable"], f"{t['supported_correct']} / {t['supported_wrong']}", f"{t['unverified_correct']} / {t['unverified_wrong']}",
                     f"{t['unsupported_correct']} / {t['unsupported_wrong']}", wrong, f"{x['against_reference']['detection_rate'] * 100:.1f} %"])
    return md_table(["Sortie auditée", "Champs évaluables", "supported : juste / faux", "unverified : juste / faux", "unsupported : juste / faux", "Évaluables faux (total)", "Détection"], rows,
                    ["l", "r", "r", "r", "r", "r", "r"])


def t_all_fail() -> str:
    wrong4 = R["discordant_all_conditions"]["wrong_in_all_four"]
    rows = []
    for q in wrong4:
        for a in E["annotations"]:
            if a["id"] == q:
                rows.append([f"`{q}`", f"`{a['case_type']}`", f"`{a['cluster']}`", f"`{a['mechanism']}`", f"`{a['origin']}`", a["note"]])
        for pf in E["parse_failures"]:
            if pf["id"] == q and pf["condition"] == "A":
                rows.append([f"`{q}`", f"`{pf['case_type']}`", "(sortie entière)", "`PARSING`", "`parsing`", pf["note"] + " : " + (pf["validation_errors"] or [""])[0]])
    return md_table(["Requête", "Type de cas", "Famille", "Mécanisme", "Origine", "Note"], rows, ["l", "l", "l", "l", "l", "l"])


def t_parse() -> str:
    rows = [[f"`{p['id']}`", p["condition"], f"`{p['case_type']}`", (p["validation_errors"] or [""])[0]] for p in sorted(E["parse_failures"], key=lambda p: (p["id"], p["condition"]))]
    return md_table(["Requête", "Condition", "Type de cas", "Erreur de validation (contrat CoalitionTravel)"], rows, ["l", "l", "l", "l"])


def t_catalogue() -> str:
    rows = []
    for a in E["annotations"]:
        override = "; ".join(f"{c}: `{o['mechanism']}` — {o['note']}" for c, o in a["overrides"].items())
        rows.append([f"`{a['id']}`", f"`{a['case_type']}`", f"`{a['cluster']}`", "".join(a["conditions"]), f"`{a['mechanism']}`", f"`{a['origin']}`", a["note"] + (f" **Exception** {override}" if override else "")])
    return md_table(["Requête", "Type de cas", "Famille", "Cond.", "Mécanisme", "Origine", "Lecture"], rows, ["l", "l", "l", "l", "l", "l", "l"])


def t_ceiling() -> str:
    c = E["reset_only_guard_ceiling"]["per_condition"]
    rows = [[f"**{k}**", c[k]["failing_scored_queries"], c[k]["fixable_by_a_perfect_reset_only_guard"], c[k]["not_fixable"]] for k in "ABC"]
    return md_table(["Sortie", "Requêtes en échec (notées)", "Corrigeables par un garde « reset-only » parfait", "Non corrigeables (il faudrait réparer la valeur)"], rows, ["l", "r", "r", "r"])


def t_retrieval() -> str:
    ra = E["retrieval_alignment"]["by_condition"]
    names = {"profiles": "`profiles` (liste non vide)", "excluded_suppliers": "`excluded_suppliers` (liste non vide)", "direct_flight": "`direct_flight` (≠ any)"}
    rows = []
    for k in ("profiles", "excluded_suppliers", "direct_flight"):
        for ref in ("with", "without"):
            for demo in ("with", "without"):
                key = f"reference_{ref}_value__demonstrations_{demo}_the_structure"
                b, c = ra["B"][k][key], ra["C"][k][key]
                rows.append([names[k], "oui" if ref == "with" else "non", "oui" if demo == "with" else "non", f"{b['queries']} ({b['cluster_wrong']})", f"{c['queries']} ({c['cluster_wrong']})"])
    return md_table(["Famille de champs", "La référence a une valeur", "≥ 1 démonstration (sur 5) avec cette structure", "B : requêtes (famille fausse)", "C : requêtes (famille fausse)"], rows, ["l", "c", "c", "r", "r"])


def t_profiles_detail() -> str:
    rows = []
    for x in E["retrieval_alignment"]["profiles_detail"]:
        cells = []
        for c in "BC":
            v = x[c]
            cells += ["échec de parsing", "—"] if "status" in v else [f"{v['demonstrations_with_profiles_of_5']}/5", "**faux**" if v["profiles_cluster_wrong"] else "juste"]
        rows.append([f"`{x['id']}`", f"`{x['case_type']}`"] + cells)
    return md_table(["Requête (référence avec profils)", "Type de cas", "B : démos avec profils", "B : profils", "C : démos avec profils", "C : profils"], rows, ["l", "l", "r", "l", "r", "l"])


def t_overlay_origin() -> str:
    cols = ["unverified_wrong_kept", "reset_wrong_value", "nothing_to_check", "supported_wrong", "false_rejection"]
    table: dict = {}
    for e in E["events"]:
        if e["condition"] != "D":
            continue
        for o in e["guard_overlay"]:
            table.setdefault(e["origin"], {k: 0 for k in cols})[o] += 1
    keys = sorted(table, key=lambda k: -sum(table[k].values()))
    rows = [[f"`{k}`"] + [str(table[k][c]) for c in cols] + [f"**{sum(table[k].values())}**"] for k in keys]
    rows.append(["**Total**"] + [f"**{sum(table[k][c] for k in keys)}**" for c in cols] + [f"**{sum(sum(v.values()) for v in table.values())}**"])
    return md_table(["Origine (champs faux de D)", "`unverified` conservé", "rejeté (reste faux)", "rien à vérifier", "faux support", "faux rejet", "Total"], rows, ["l", "r", "r", "r", "r", "r", "r"])


TABLES = {"RETRIEVAL": t_retrieval, "PROFILES_DETAIL": t_profiles_detail, "OVERLAY_ORIGIN": t_overlay_origin, "RUNS": t_runs, "DEFINITIONS": t_definitions, "MAIN": t_main, "FIELD": t_field, "STATS_ABC": t_stats_abc, "STATS_DB": t_stats_db, "STATS_EXPL": t_stats_expl,
          "FA_DIFF": t_fa_diff, "GUARD": t_guard, "GUARD_RATES": t_guard_rates, "FAMILY": t_family, "CROSS": t_cross, "CLUSTERS": t_clusters, "ORIGINS": t_origins,
          "MECHANISMS": t_mechanisms, "OVERLAY": t_overlay, "FATE": t_fate, "FIXED": t_fixed, "CONTEXT": t_context, "DEMO": t_demo, "AUDIT": t_audit,
          "ALL_FAIL": t_all_fail, "PARSE": t_parse, "CATALOGUE": t_catalogue, "CEILING": t_ceiling}


def render(template: Path, out: Path) -> None:
    text = template.read_text(encoding="utf-8")
    for name, fn in TABLES.items():
        text = text.replace(f"<!--GEN:{name}-->", fn())
    text = substitute(text)
    left = re.findall(r"<!--GEN:[A-Z_]+-->|\{\{[^}]*\}\}", text)
    if left:
        raise SystemExit(f"unreplaced placeholders in {template.name}: {left[:5]}")
    out.write_text(text, encoding="utf-8")
    print(f"written {out} ({len(text.splitlines())} lines)")


if __name__ == "__main__":
    render(HERE / "RESULTS_COMPARISON.template.md", ROOT / "RESULTS_COMPARISON.md")
    render(HERE / "ERROR_ANALYSIS.template.md", ROOT / "ERROR_ANALYSIS.md")
