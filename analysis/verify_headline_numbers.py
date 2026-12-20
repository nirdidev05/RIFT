#!/usr/bin/env python3
"""verify_headline_numbers.py -- recompute the headline numbers of the RIFT paper from the per-query results.

Reads only ``results_comparison.json`` (next to this file): for each of the 150 validation requests it holds the exact-match flag of
each condition (A, B, C, D).  From these flags alone the script recomputes

  * the exact-match counts of A, B, C and D,
  * the paired contrast D versus B (D-only / B-only counts, difference, exact two-sided McNemar p),
  * the sensitivity analysis without the two supplier-rule fixes (val-0059, val-0069),
  * the three A/B/C contrasts (exact McNemar p, Holm adjustment),

and compares them with the values stored in the same file.  Standard library only (Python 3.8+); no model, no data other than that file.
The bootstrap confidence intervals are not recomputed here (they need the repository's seeded implementation, ``scripts/protocol_stats.py``).

    python3 verify_headline_numbers.py            # exit code 0 when every comparison holds
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

DATA = json.loads((Path(__file__).resolve().parent / "results_comparison.json").read_text(encoding="utf-8"))
PQ = DATA["per_query"]
FAILED = []


def mcnemar_exact(first_only: int, second_only: int) -> float:
    """Exact two-sided McNemar p-value (binomial test on the discordant pairs, p = 1/2)."""
    n, k = first_only + second_only, min(first_only, second_only)
    if n == 0:
        return 1.0
    return min(1.0, 2.0 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def check(label: str, got, expected, tol: float = 1e-12) -> None:
    ok = abs(got - expected) <= tol if isinstance(got, float) or isinstance(expected, float) else got == expected
    print(f"{'PASS' if ok else 'FAIL'}  {label}: recomputed {got!r}, stored {expected!r}")
    if not ok:
        FAILED.append(label)


def contrast(first: str, second: str, drop=()):
    rows = [q for q in PQ if q["id"] not in drop]
    f = sum(1 for q in rows if q[first] == 1 and q[second] == 0)
    s = sum(1 for q in rows if q[first] == 0 and q[second] == 1)
    return f, s, len(rows)


def main() -> int:
    print(f"{len(PQ)} validation requests in the file")
    check("number of requests", len(PQ), DATA["evaluation_view"]["queries"])

    em = {c: sum(q[c] for q in PQ) for c in "ABCD"}
    for c in "ABCD":
        check(f"exact match count {c}", em[c], DATA["main_table"][c]["exact_match"]["count"])

    d_only, b_only, n = contrast("D", "B")
    stored = DATA["statistics"]["family_D_vs_B"]["contrast"]
    check("D vs B: D-only correct", d_only, stored["D_only_correct"])
    check("D vs B: B-only correct", b_only, stored["B_only_correct"])
    check("D vs B: difference in points", round(100.0 * (em["D"] - em["B"]) / n, 6), round(stored["difference_pp"], 6))
    check("D vs B: exact McNemar p", mcnemar_exact(d_only, b_only), stored["p_raw_mcnemar_exact"])
    fixed = [q["id"] for q in PQ if q["D"] == 1 and q["B"] == 0]
    check("D vs B: ids of the fixed requests", fixed, stored["D_only_ids"])

    sens_d, sens_b, _ = contrast("D", "B", drop=("val-0059", "val-0069"))
    check("sensitivity (without val-0059, val-0069): D-only", sens_d, 5)
    check("sensitivity: B-only", sens_b, 0)
    check("sensitivity: exact McNemar p", mcnemar_exact(sens_d, sens_b), 0.0625)

    raw = {}
    for pair in ("A-B", "A-C", "B-C"):
        a, b = pair.split("-")
        f, s, _ = contrast(a, b)
        st = DATA["statistics"]["family_ABC"]["contrasts"][pair]
        raw[pair] = mcnemar_exact(f, s)
        check(f"{pair}: first-only / second-only", (f, s), (st[f"{a}_only_correct"], st[f"{b}_only_correct"]))
        check(f"{pair}: raw exact McNemar p", raw[pair], st["p_raw_mcnemar_exact"], tol=1e-15)
    # Holm step-down over the three tests
    order = sorted(raw, key=raw.get)
    running = 0.0
    for rank, pair in enumerate(order):
        running = max(running, min(1.0, (len(order) - rank) * raw[pair]))
        check(f"{pair}: Holm-adjusted p", running, DATA["statistics"]["family_ABC"]["contrasts"][pair]["p_holm"], tol=1e-15)

    print("\nALL HEADLINE NUMBERS REPRODUCED" if not FAILED else f"\n{len(FAILED)} MISMATCH(ES): {FAILED}")
    return 0 if not FAILED else 1


if __name__ == "__main__":
    sys.exit(main())
