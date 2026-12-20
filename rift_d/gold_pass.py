"""Gold-pass du Guard sur les références train, avec rapport traçable.

    python -m rift_d.gold_pass --root . --out-dir results/d/diagnostic/gold_pass [--perturb]

Applique le Guard aux gold_output (sans exemples récupérés) en utilisant query_text comme demande.
Un champ gold non nul et non par défaut est :
  supported   : le texte justifie la valeur et son rôle ;
  unverified  : preuve partielle ou ambiguë (la note dit pourquoi) ; ce n'est pas une preuve ;
  rejected    : faux rejet / sur-abstention, la référence étant supposée correcte.
Les références sont vérifiées par machine et non relues par des humains : un rejet peut aussi révéler
une erreur d'étiquette. Chaque rejet est donc conservé avec son motif, sa famille et l'identifiant
d'exemple, pour examen manuel selon les conventions documentées.
Dénominateur de chaque taux : nombre de valeurs gold NON nulles, NON vides et NON par défaut du champ.
Les vrais rejets se mesurent avec les perturbations (--perturb), pas ici."""
import argparse
import json
import os
import re
from collections import Counter, defaultdict

from . import perturbations
from .corpus_loader import load_canonical_corpus
from .guard import DEFAULTS, GUARD_VERSION, _is_empty, validate

# Triage seulement : absence de support (règle ou indice manquant) contre contradiction explicite.
REASON_FAMILY = {"value_not_in_request": "absence_of_support", "date_not_in_request": "absence_of_support",
                 "direct_flight_without_cue": "absence_of_support", "trip_type_without_cue": "absence_of_support",
                 "number_not_an_amount": "contradiction", "approximate_amount_in_binding_budget": "contradiction",
                 "date_day_mismatch": "contradiction", "date_year_mismatch": "contradiction",
                 "date_not_matching_month_window": "contradiction", "modality_mismatch": "contradiction",
                 "date_invalid": "contradiction", "date_role_mismatch": "contradiction",
                 "role_mismatch_place": "contradiction", "trip_type_contradicted": "contradiction",
                 "binding_amount_in_indicative_budget": "contradiction"}
_FR = {"le", "la", "les", "de", "des", "du", "et", "je", "nous", "pour", "vol", "depuis", "un", "une", "au", "on"}
_EN = {"the", "and", "to", "from", "for", "with", "i", "we", "my", "our", "flight", "want", "a", "of", "on"}


def language(text):
    """Heuristique grossière (mots vides) : le corpus ne porte pas la langue."""
    words = re.findall(r"[a-zà-ÿ']+", text.lower())
    fr, en = sum(w in _FR for w in words), sum(w in _EN for w in words)
    return "en" if en > fr else "fr"


def run_gold_pass(records):
    rows = []
    for r in records:
        gold, req = r["gold_output"], r["query_text"]
        res = validate(gold, req, [])
        lang = language(req)
        for field, value in gold.items():
            if _is_empty(value) or value == DEFAULTS.get(field):
                continue
            if field in res["rejected"]:
                status, why = "rejected", res["rejected"][field]
            else:
                ev = res["evidence"][field]
                status, why = ev["status"], ev.get("note")
            rows.append({"example_id": r["example_id"], "field": field, "status": status, "why": why,
                         "family": REASON_FAMILY.get(why) if status == "rejected" else None,
                         "lang": lang, "value": value})
    return rows, summarize(rows, records)


def summarize(rows, records):
    by_field = defaultdict(Counter)
    for row in rows:
        by_field[row["field"]][row["status"]] += 1
    fields = {}
    for f, c in sorted(by_field.items()):
        n = sum(c.values())
        fields[f] = {"n": n, "supported": c["supported"], "unverified": c["unverified"], "rejected": c["rejected"],
                     "false_rejection_rate": round(c["rejected"] / n, 4),
                     "supported_rate": round(c["supported"] / n, 4)}
    total = Counter(row["status"] for row in rows)
    n = len(rows)
    rej = [row for row in rows if row["status"] == "rejected"]
    by_lang = {}
    for lang in ("fr", "en"):
        sub = [row for row in rows if row["lang"] == lang]
        by_lang[lang] = {"n": len(sub), "rejected": sum(x["status"] == "rejected" for x in sub)}
    gold = {r["example_id"]: r["gold_output"] for r in records}
    trip = [row for row in rej if row["field"] == "trip_type"]
    return {
        "guard_version": GUARD_VERSION, "n_examples": len(records), "n_fields": n,
        "definition": "champs gold non nuls, non vides et non par défaut ; un rejet sur la référence = faux rejet",
        "by_status": dict(total),
        "false_rejection_rate": round(total["rejected"] / n, 4) if n else None,
        "by_field": fields,
        "rejections_by_reason": dict(Counter(row["why"] for row in rej)),
        "rejections_by_family": dict(Counter(row["family"] for row in rej)),
        "rejections_by_field_and_reason": dict(Counter(f"{row['field']}/{row['why']}" for row in rej)),
        "unverified_by_note": dict(Counter(f"{row['field']}/{row['why']}" for row in rows
                                           if row["status"] == "unverified")),
        "by_language_heuristic": by_lang,
        "trip_type_false_rejections": {
            "n": len(trip),
            "denominator": fields.get("trip_type", {}).get("n", 0),
            "by_gold_value": dict(Counter(row["value"] for row in trip)),
            "gold_has_return_dates": sum(bool(gold[row["example_id"]].get("return_after")
                                              or gold[row["example_id"]].get("return_before")) for row in trip),
            "example_ids_first_20": [row["example_id"] for row in trip[:20]],
        },
    }


def format_rejections(records, rows, spec, limit=25):
    """Texte Markdown des faux rejets pour `spec` = « champ » ou « champ/motif », avec la demande
    et la sortie de référence, pour l'examen manuel (justifié, preuve insuffisante ou règle trop stricte)."""
    field, _, reason = spec.partition("/")
    by_id = {r["example_id"]: r for r in records}
    picked = [row for row in rows if row["status"] == "rejected" and row["field"] == field
              and (not reason or row["why"] == reason)]
    lines = [f"# Faux rejets : {spec} ({len(picked)} au total, {min(limit, len(picked))} affichés)", ""]
    for row in picked[:limit]:
        rec = by_id[row["example_id"]]
        lines += [f"## {row['example_id']} | {row['field']} | {row['why']} | référence = {row['value']!r}",
                  f"Demande : {rec['query_text']}",
                  "Référence : " + json.dumps({k: v for k, v in rec["gold_output"].items()
                                               if v not in (None, [], "")}, ensure_ascii=False), ""]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=".")
    ap.add_argument("--out-dir", default="results/d/diagnostic/gold_pass")
    ap.add_argument("--perturb", action="store_true", help="ajoute les perturbations contrôlées")
    ap.add_argument("--show", action="append", default=[], metavar="CHAMP[/MOTIF]",
                    help="exporte les faux rejets de ce champ (ou champ/motif) avec la demande ; répétable")
    ap.add_argument("--limit", type=int, default=25, help="nombre de cas exportés par --show")
    args = ap.parse_args(argv)
    records = load_canonical_corpus(args.root)
    rows, summary = run_gold_pass(records)
    os.makedirs(args.out_dir, exist_ok=True)
    with open(os.path.join(args.out_dir, "gold_pass_rows.jsonl"), "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    if args.perturb:
        perts = perturbations.generate(records)
        prows, psummary = perturbations.evaluate(records, perts)
        summary["perturbations"] = {"note": "synthétiques, hors corpus, non officielles", "n": len(prows),
                                    "by_transform_and_field": psummary}
        with open(os.path.join(args.out_dir, "perturbation_rows.jsonl"), "w", encoding="utf-8") as fh:
            for row in prows:
                fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    with open(os.path.join(args.out_dir, "gold_pass_summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2, sort_keys=True)
    print(f"{summary['n_examples']} exemples, {summary['n_fields']} champs gold évalués")
    print("statuts :", summary["by_status"], "| faux rejets :", summary["false_rejection_rate"])
    for f, s in summary["by_field"].items():
        print(f"  {f}: {s['rejected']}/{s['n']} faux rejets ({s['false_rejection_rate']:.1%}), "
              f"{s['unverified']} non vérifiés, {s['supported']} supportés")
    print("motifs de rejet (champ/motif : n) :")
    for key, n in sorted(summary["rejections_by_field_and_reason"].items(), key=lambda kv: -kv[1]):
        print(f"  {key}: {n}")
    for spec in args.show:
        path = os.path.join(args.out_dir, "rejections_" + spec.replace("/", "__") + ".md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(format_rejections(records, rows, spec, args.limit))
        print("exporté :", path)
    t = summary["trip_type_false_rejections"]
    print(f"trip_type : {t['n']}/{t['denominator']} faux rejets, par valeur gold {t['by_gold_value']}")


if __name__ == "__main__":
    main()
