"""Perturbations contrôlées des références train, pour mesurer les VRAIS rejets du Guard.

Données synthétiques de diagnostic : elles ne sont jamais mêlées aux 1 250 exemples du corpus
et ne sont pas des données officielles. Chaque entrée garde le champ, la transformation, la
valeur originale et la valeur perturbée. Résultat d'une perturbation :
  rejected   : le Guard détecte la valeur altérée (vrai rejet) ;
  unverified : le Guard ne peut pas conclure (pas une preuve) ;
  supported  : le Guard affirme une preuve pour une valeur altérée (fausse acceptation)."""
import copy
from collections import Counter, defaultdict
from datetime import date

from .guard import (DATE_FIELDS, NUMERIC_FIELDS, _NUM, _classify_amount, _is_empty, _parse_amount, find_span,
                    validate)


def _shift(value, days=0, months=0, years=0):
    y, m, d = int(value[:4]), int(value[5:7]), int(value[8:10])
    y += years
    m += months
    y, m = y + (m - 1) // 12, (m - 1) % 12 + 1
    d += days
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def _other_numbers(request, avoid):
    """Nombres de la demande qui ne sont pas des montants (voyageurs, années, bagages...)."""
    out = []
    for m in _NUM.finditer(request):
        kind, _ = _classify_amount(request, m)
        value = _parse_amount(m.group(0))
        if kind == "nonmoney" and value not in avoid:
            out.append(value)
    return out


def generate(records):
    """Liste déterministe de perturbations (même entrée, même sortie)."""
    out = []
    n = len(records)
    for i, r in enumerate(records):
        gold, req = r["gold_output"], r["query_text"]

        def add(field, transform, perturbed):
            original = gold.get(field)
            if perturbed is not None and perturbed != original:
                out.append({"example_id": r["example_id"], "field": field, "transform": transform,
                            "original": original, "perturbed": perturbed, "query_text": req})

        for f in sorted(NUMERIC_FIELDS):
            v = gold.get(f)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                add(f, "amount_plus_50", v + 50)
                others = _other_numbers(req, {float(v)})
                if others:
                    add(f, "amount_from_other_number", others[0])
        for src, dst in (("budget_per_person", "indicative_budget_per_person"),
                         ("indicative_budget_per_person", "budget_per_person")):
            if not _is_empty(gold.get(src)) and _is_empty(gold.get(dst)):
                add(dst, "amount_to_other_field", gold[src])
        for f in sorted(DATE_FIELDS):
            v = gold.get(f)
            if isinstance(v, str) and len(v) == 10:
                add(f, "date_day_plus_2", _shift(v, days=2))
                add(f, "date_month_plus_1", _shift(v, months=1))
                add(f, "date_year_plus_1", _shift(v, years=1))
        if gold.get("departure_after") and gold.get("return_after"):
            add("departure_after", "date_role_swap", gold["return_after"])
            add("return_after", "date_role_swap", gold["departure_after"])
        if gold.get("direct_flight") in ("required", "preferred"):
            add("direct_flight", "direct_flip", "preferred" if gold["direct_flight"] == "required" else "required")
        if gold.get("trip_type") in ("one_way", "round_trip"):
            add("trip_type", "trip_flip", "one_way" if gold["trip_type"] == "round_trip" else "round_trip")
        if gold.get("destination") and gold.get("origin"):
            add("destination", "place_swap", gold["origin"])
        for j in range(1, n):
            other = records[(i + j) % n]["gold_output"].get("destination")
            if other and not find_span(req, other):
                add("destination", "place_foreign", other)
                break
    return out


def evaluate(records, perturbations):
    """Applique le Guard à chaque perturbation (seul le champ visé change). Retourne (lignes, résumé)."""
    by_id = {r["example_id"]: r for r in records}
    rows, counts = [], defaultdict(Counter)
    for p in perturbations:
        gold = by_id[p["example_id"]]["gold_output"]
        d = copy.deepcopy(gold)
        d[p["field"]] = p["perturbed"]
        res = validate(d, p["query_text"], [])
        if p["field"] in res["rejected"]:
            outcome, why = "rejected", res["rejected"][p["field"]]
        else:
            ev = res["evidence"].get(p["field"], {"status": "unverified", "note": "default_value"})
            outcome, why = ev["status"], ev.get("note")
        counts[(p["transform"], p["field"])][outcome] += 1
        rows.append({**{k: p[k] for k in ("example_id", "field", "transform", "original", "perturbed")},
                     "outcome": outcome, "why": why})
    summary = {}
    for (transform, field), c in sorted(counts.items()):
        n = sum(c.values())
        summary[f"{transform}/{field}"] = {"n": n, "rejected": c["rejected"], "unverified": c["unverified"],
                                           "supported": c["supported"],
                                           "detection_rate": round(c["rejected"] / n, 4),
                                           "false_support_rate": round(c["supported"] / n, 4)}
    return rows, summary
