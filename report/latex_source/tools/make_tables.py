#!/usr/bin/env python3
"""make_tables.py -- generate the LaTeX tables and number macros of the RIFT ECAI paper.

Read-only on the consolidated analysis (../../03_scientific_analysis/results_comparison.json).
Nothing is estimated: every number printed in the paper is either copied from that JSON or
re-derived here from the per-query exact-match flags, and the script stops if the two disagree.

Writes, in ../generated/ :
    numbers.tex        \\newcommand macros used in the running text of main.tex
    table_main.tex     Table 1 (per-condition results)
    table_contrasts.tex  Table 2 (paired contrasts)
    numbers.json       the same numbers, machine readable (audit trail)

Usage:  python3 make_tables.py [--source PATH] [--out DIR]
Standard library only.
"""
import argparse
import hashlib
import json
import pathlib
import sys
from math import comb

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
DEFAULT_SOURCE = ROOT.parent / "03_scientific_analysis" / "results_comparison.json"
DEFAULT_ERRORS = ROOT.parent / "03_scientific_analysis" / "error_analysis.json"
DEFAULT_OUT = ROOT / "generated"
CONDS = "ABCD"
MINUS = "\\ensuremath{-}"


def exact_mcnemar_p(a, b):
    """Two-sided exact McNemar p-value from the two discordant counts."""
    n = a + b
    if n == 0:
        return 1.0
    k = min(a, b)
    return min(1.0, 2.0 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n)


def thousands(n):
    """1192 -> 1{,}192 (LaTeX-safe thin grouping)."""
    s = f"{int(n):,}"
    return s.replace(",", "{,}")


def signed(x, nd=1):
    s = f"{abs(x):.{nd}f}"
    return ("+" + s) if x > 0 else (MINUS + s if x < 0 else s)


def fmt_p(p):
    if p < 0.001:
        mant, exp = f"{p:.1e}".split("e")
        return f"\\ensuremath{{{float(mant):.1f}{{\\times}}10^{{{int(exp)}}}}}"
    return f"{p:.3f}"


def fail(msg):
    print("ERROR:", msg, file=sys.stderr)
    sys.exit(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=str(DEFAULT_SOURCE))
    ap.add_argument("--errors", default=str(DEFAULT_ERRORS))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    args = ap.parse_args()
    src = pathlib.Path(args.source)
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    d = json.loads(src.read_text(encoding="utf-8"))
    err = json.loads(pathlib.Path(args.errors).read_text(encoding="utf-8"))

    mt = d["main_table"]
    pq = d["per_query"]
    n = len(pq)
    if n != 150:
        fail(f"expected 150 validation queries, found {n}")

    # ------------------------------------------------------------------ independent re-derivation
    em_flags = {c: [int(q[c]) for q in pq] for c in CONDS}
    for c in CONDS:
        if sum(em_flags[c]) != mt[c]["exact_match"]["count"]:
            fail(f"EM count mismatch for {c}")

    def discordant(x, y):
        a = sum(1 for i in range(n) if em_flags[x][i] and not em_flags[y][i])
        b = sum(1 for i in range(n) if em_flags[y][i] and not em_flags[x][i])
        return a, b

    stats = d["statistics"]
    contrasts = {}
    fam = stats["family_ABC"]["contrasts"]
    for key, (x, y) in {"A-B": "AB", "A-C": "AC", "B-C": "BC"}.items():
        c = fam[key]
        contrasts[x + y] = dict(c, family="ABC", p_shown=c["p_holm"], p_kind="holm")
    c = stats["family_D_vs_B"]["contrast"]
    contrasts["DB"] = dict(c, family="DB", p_shown=c["p_raw_mcnemar_exact"], p_kind="single")
    ex = stats["exploratory_post_hoc"]["contrasts"]
    for key, name in {"D-A": "DA", "D-C": "DC"}.items():
        c = ex[key]
        contrasts[name] = dict(c, family="post hoc", p_shown=c["p_raw_mcnemar_exact"], p_kind="raw")

    derived = {}
    for name, c in contrasts.items():
        x, y = name[0], name[1]
        a, b = discordant(x, y)
        t = c["table"]
        if (a, b) != (t["first_only"], t["second_only"]):
            fail(f"discordant counts mismatch for {name}: derived {(a, b)} vs stored {(t['first_only'], t['second_only'])}")
        p = exact_mcnemar_p(a, b)
        if abs(p - c["p_raw_mcnemar_exact"]) > 1e-12:
            fail(f"exact McNemar p mismatch for {name}: {p} vs {c['p_raw_mcnemar_exact']}")
        diff = 100.0 * (sum(em_flags[x]) - sum(em_flags[y])) / n
        if abs(diff - c["difference_pp"]) > 1e-9:
            fail(f"difference mismatch for {name}")
        derived[name] = dict(first_only=a, second_only=b, p_exact=p, diff_pp=diff)

    # Holm adjustment of the A/B/C family, recomputed (3 tests, step-down)
    raw = sorted((contrasts[k]["p_raw_mcnemar_exact"], k) for k in ("AB", "AC", "BC"))
    holm, running = {}, 0.0
    for i, (p, k) in enumerate(raw):
        running = max(running, min(1.0, (3 - i) * p))
        holm[k] = running
    for k in ("AB", "AC", "BC"):
        if abs(holm[k] - contrasts[k]["p_holm"]) > 1e-12:
            fail(f"Holm p mismatch for {k}")

    # Sensitivity analysis: remove the two queries fixed by the supplier rule
    dfix = set(stats["family_D_vs_B"]["contrast"]["D_only_ids"])
    supplier_ids = {"val-0059", "val-0069"}
    if not supplier_ids <= dfix:
        fail("supplier queries are not among the D-only correct queries")
    sens_d = len(dfix - supplier_ids)
    sens_p = exact_mcnemar_p(sens_d, 0)

    # Guard section
    g = d["guard"]
    dm = g["decision_metrics"]
    fields = dm["fields"]
    tot = g["against_reference"]["totals"]
    counts = tot["counts"]
    fixed_fields = sum(v["fixed_by_guard"] for v in g["per_field_effect"].values())
    broken_fields = sum(v["broken_by_guard"] for v in g["per_field_effect"].values())
    if fields["evaluable"] != fields["supported"] + fields["unverified"] + fields["unsupported"]:
        fail("Guard field counts are not additive")
    if counts["unsupported_correct"] + counts["unsupported_wrong"] != fields["unsupported"]:
        fail("Guard rejections do not add up")
    if g["queries_broken_by_guard"] != []:
        fail("a query is broken by the Guard; the paper text must change")

    # ------------------------------------------------------------------ number macros
    M = {}
    M["nQueries"] = str(n)
    for c in CONDS:
        m = mt[c]
        M[f"em{c}"] = str(m["exact_match"]["count"])
        M[f"emPct{c}"] = f"{100 * m['exact_match']['rate']:.1f}"
        M[f"fa{c}"] = f"{100 * m['field_accuracy']['value']:.2f}"
        M[f"wf{c}"] = str(m["error_taxonomy"]["wrong_fields"])
        M[f"lat{c}"] = f"{m['latency_total_ms']['mean'] / 1000:.1f}"
        M[f"maxTok{c}"] = thousands(m["context_window"]["max_required_tokens"])
    M["emDraw"] = str(mt["D_raw_before_guard"]["exact_match"]["count"])
    M["emPctDraw"] = f"{100 * mt['D_raw_before_guard']['exact_match']['rate']:.1f}"
    M["demoTokMean"] = f"{mt['D']['demonstrations']['tokens_mean']:.0f}"
    M["demoTokMax"] = str(mt["D"]["demonstrations"]["tokens_max"])
    M["parseErrors"] = str(mt["A"]["states"]["parse_error"])
    for name, c in contrasts.items():
        M[f"diff{name}"] = signed(c["difference_pp"])
        M[f"abs{name}"] = f"{abs(c['difference_pp']):.1f}"
        lo, hi = c["bootstrap_ci95_pp"]
        M[f"ci{name}"] = f"[{signed(lo)}, {signed(hi)}]"
        M[f"disc{name}"] = f"{c['table']['first_only']} vs {c['table']['second_only']}"
        M[f"first{name}"] = str(c["table"]["first_only"])
        M[f"second{name}"] = str(c["table"]["second_only"])
        M[f"p{name}"] = fmt_p(c["p_shown"])
        M[f"praw{name}"] = fmt_p(c["p_raw_mcnemar_exact"])
    dvb = contrasts["DB"]
    M["diffDBtwo"] = signed(dvb["difference_pp"], 2)
    M["ciDBtwo"] = "[" + signed(dvb["bootstrap_ci95_pp"][0], 2) + ", " + signed(dvb["bootstrap_ci95_pp"][1], 2) + "]"
    M["pDBfour"] = f"{dvb['p_raw_mcnemar_exact']:.4f}"
    ids = dvb["D_only_ids"]
    M["fixedIds"] = ", ".join([ids[0]] + [i.split("-")[1] for i in ids[1:-1]]) + " and " + ids[-1].split("-")[1]
    M["sensDonly"] = str(sens_d)
    M["sensP"] = f"{sens_p:.4f}".rstrip("0")
    M["guardMeanMs"] = f"{g['latency_ms']['mean']:.1f}"
    M["guardMaxMs"] = f"{g['latency_ms']['max']:.1f}"
    M["guardApplied"] = str(dm["guard_applied"])
    M["guardEvaluable"] = thousands(fields["evaluable"])
    M["guardSupported"] = str(fields["supported"])
    M["guardSupportedPct"] = f"{100 * dm['supported_rate']:.1f}"
    M["guardUnverified"] = str(fields["unverified"])
    M["guardUnverifiedPct"] = f"{100 * dm['unverified_rate']:.1f}"
    M["guardRejected"] = str(fields["unsupported"])
    M["guardRejectedWrong"] = str(counts["unsupported_wrong"])
    M["guardRejectedCorrect"] = str(counts["unsupported_correct"])
    M["guardWrongRaw"] = str(tot["evaluable_raw_wrong"])
    M["guardDetectPct"] = f"{100 * tot['detection_rate']:.1f}"
    M["guardSupportedWrong"] = str(counts["supported_wrong"])
    M["guardUnverifiedWrong"] = str(counts["unverified_wrong"])
    M["guardFixedFields"] = str(fixed_fields)
    M["guardBrokenFields"] = str(broken_fields)
    M["guardFixedQueries"] = str(len(g["queries_fixed_by_guard"]))
    M["guardBrokenQueries"] = str(len(g["queries_broken_by_guard"]))
    M["guardClarified"] = str(dm["queries_clarified"])
    M["allFourCorrect"] = str(len(d["discordant_all_conditions"]["correct_in_all_four"]))
    M["allFourWrong"] = str(len(d["discordant_all_conditions"]["wrong_in_all_four"]))

    # error-analysis figures (annotated events; one annotator, see error_analysis.json "method")
    ag = err["aggregates"]
    for c in CONDS:
        M[f"temporal{c}"] = str(ag["events_by_origin"][c]["raisonnement_temporel"])
        M[f"yearErr{c}"] = str(ag["events_by_mechanism"][c].get("YEAR", 0))
        M[f"relDate{c}"] = str(ag["events_by_mechanism"][c].get("REL_DATE", 0))
    fate = err["guard_overlay_D"]["fate_of_rejected_fields"]
    M["fateFixed"] = str(fate["raw_wrong->correct (fixed)"])
    M["fateStill"] = str(fate["raw_wrong->still_wrong (omission)"])
    M["fateFalse"] = str(fate["raw_correct->wrong (false rejection)"])
    if int(M["fateFixed"]) != fixed_fields:
        fail("fixed fields differ between results_comparison.json and error_analysis.json")
    ceil = err["reset_only_guard_ceiling"]["per_condition"]["B"]
    M["failB"] = str(ceil["failing_scored_queries"])
    M["ceilB"] = str(ceil["fixable_by_a_perfect_reset_only_guard"])
    M["nAnnotations"] = str(len(err["annotations"]))
    M["eventsTotal"] = str(ag["events_total"])

    lines = ["% Generated by tools/make_tables.py from 03_scientific_analysis/results_comparison.json.",
             "% Do not edit by hand: re-run the script."]
    for k, v in M.items():
        lines.append(f"\\newcommand{{\\{k}}}{{{v}}}")
    (out / "numbers.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # ------------------------------------------------------------------ Table 1
    labels = {"A": "A\\ prompt-only", "B": "B\\ dense RAG", "C": "C\\ hybrid RAG", "D": "D\\ dense RAG + Guard"}
    t1 = [
        "% Generated by tools/make_tables.py. Do not edit by hand.",
        "\\begin{tabular}{@{}l@{\\hspace{7pt}}rrrr@{}}",
        "\\toprule",
        "Condition & EM (\\%) & Fields (\\%) & Wrong & Time (s) \\\\",
        "\\midrule",
    ]
    for c in CONDS:
        em_pct = "\\emPct" + c
        em_n = "\\em" + c
        t1.append(labels[c] + " & \\textbf{" + em_pct + "} (" + em_n + ") & \\fa" + c +
                  " & \\wf" + c + " & \\lat" + c + " \\\\")
    t1 += ["\\bottomrule", "\\end{tabular}"]
    (out / "table_main.tex").write_text("\n".join(t1) + "\n", encoding="utf-8")

    # ------------------------------------------------------------------ Table 2
    rows = [("AB", "A\\,vs\\,B", "a"), ("AC", "A\\,vs\\,C", "a"), ("BC", "B\\,vs\\,C", "a"),
            ("DB", "D\\,vs\\,B", "b"), ("DA", "D\\,vs\\,A", "c"), ("DC", "D\\,vs\\,C", "c")]
    t2 = [
        "% Generated by tools/make_tables.py. Do not edit by hand.",
        "\\begin{tabular}{@{}lrcr@{\\hspace{8pt}}r@{}}",
        "\\toprule",
        "Contrast & $\\Delta$ (pp) & 95\\% CI & Disc. & $p$ \\\\",
        "\\midrule",
    ]
    for name, lab, mark in rows:
        t2.append(f"{lab}$^{{{mark}}}$ & \\diff{name} & \\ci{name} & \\disc{name} & \\p{name} \\\\")
        if name == "BC":
            t2.append("\\midrule")
        if name == "DB":
            t2.append("\\midrule")
    t2 += ["\\bottomrule", "\\end{tabular}"]
    (out / "table_contrasts.tex").write_text("\n".join(t2) + "\n", encoding="utf-8")

    # ------------------------------------------------------------------ audit trail
    try:  # a workspace-relative label: no personal absolute path in the audit trail
        source_label = src.resolve().relative_to(ROOT.parent).as_posix()
    except ValueError:
        source_label = src.name
    audit = {
        "source": source_label,
        "source_sha256": hashlib.sha256(src.read_bytes()).hexdigest(),
        "source_repo_head": d.get("repo_head"),
        "macros": M,
        "derived_from_per_query": derived,
        "holm_recomputed": holm,
        "sensitivity": {"removed": sorted(supplier_ids), "D_only_remaining": sens_d, "B_only": 0, "exact_p": sens_p},
        "guard_fields": fields,
        "guard_against_reference_counts": counts,
        "test_split": "never read: only the validation evaluation view summarised in results_comparison.json is used",
    }
    (out / "numbers.json").write_text(json.dumps(audit, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"OK: {len(M)} macros, 2 tables written to {out}")
    print(f"  independent re-derivation agrees with the stored analysis for {len(contrasts)} contrasts (counts, exact p, Holm).")
    print(f"  sensitivity: D-only {sens_d} vs B-only 0 -> exact p = {sens_p:.4f}")
    print(f"  guard: fixed fields {fixed_fields}, broken fields {broken_fields}")


if __name__ == "__main__":
    main()
