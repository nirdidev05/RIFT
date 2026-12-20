import json
import os
import tempfile
import unittest

from rift_d import perturbations
from rift_d.corpus_loader import (CANONICAL_PATH, SCHEMA_KEYS, canonical_digest, gold_lookup,
                                  load_canonical_corpus, retrieval_view)
from rift_d.gold_pass import format_rejections, language, run_gold_pass


def gold(**kw):
    d = {k: None for k in SCHEMA_KEYS}
    d.update(currency="EUR", direct_flight="any", excluded_suppliers=[], profiles=[])
    d.update(kw)
    return d


def rec(i, text, **kw):
    return {"example_id": f"train-{i:04d}", "source_split": "train", "query_text": text, "gold_output": gold(**kw)}


RECORDS = [
    rec(1, "Direction Rome depuis Montpellier. Comptez 250 eur par personne au maximum. Retour le 2028-12-23. "
           "Départ prévu en novembre 2028.", destination="Rome", origin="Montpellier", budget_per_person=250,
        trip_type="round_trip", departure_after="2028-11-01", departure_before="2028-11-30",
        return_after="2028-12-23", return_before="2028-12-23"),
    rec(2, "We want to fly to Oslo from Paris, around 1,500 EUR per person. Direct flights only.",
        destination="Oslo", origin="Paris", indicative_budget_per_person=1500, direct_flight="required"),
    rec(3, "On aimerait rejoindre Tel Aviv. Un seul sens. Budget : 300,50 euros par personne.",
        destination="Tel Aviv", trip_type="one_way", budget_per_person=300.5),
    rec(4, "Un week-end à Porto pour 3 personnes.", destination="Porto", travellers=3, trip_type="round_trip"),
]


class TestGoldPass(unittest.TestCase):
    def test_denominators_and_statuses(self):
        rows, s = run_gold_pass(RECORDS)
        expected = sum(1 for r in RECORDS for k, v in r["gold_output"].items()
                       if v not in (None, [], "") and v != {"currency": "EUR", "direct_flight": "any"}.get(k))
        self.assertEqual(s["n_fields"], expected)
        self.assertEqual(sum(s["by_status"].values()), expected)
        self.assertEqual(sum(f["n"] for f in s["by_field"].values()), expected)
        for f in s["by_field"].values():
            self.assertEqual(f["supported"] + f["unverified"] + f["rejected"], f["n"])

    def test_rejections_keep_example_field_reason_and_family(self):
        rows, s = run_gold_pass(RECORDS)
        rej = [r for r in rows if r["status"] == "rejected"]
        # Porto : round_trip sans aucun indice de retour -> faux rejet par absence de support
        self.assertIn(("train-0004", "trip_type", "trip_type_without_cue", "absence_of_support"),
                      [(r["example_id"], r["field"], r["why"], r["family"]) for r in rej])
        self.assertEqual(s["trip_type_false_rejections"]["n"], 1)
        self.assertEqual(s["trip_type_false_rejections"]["denominator"], 3)
        self.assertEqual(s["trip_type_false_rejections"]["by_gold_value"], {"round_trip": 1})
        self.assertEqual(s["trip_type_false_rejections"]["example_ids_first_20"], ["train-0004"])

    def test_unverified_keeps_its_note_and_is_not_counted_as_support(self):
        # d-guard-7 : « pour 3 personnes » justifie travellers = 3 (d-guard-6 ne vérifiait jamais ce champ).
        rows, s = run_gold_pass(RECORDS)
        self.assertEqual(s["by_field"]["travellers"]["supported"], 1)
        self.assertEqual(s["by_field"]["travellers"]["unverified"], 0)
        # Une valeur sans preuve exploitable garde sa note et n'est jamais comptée comme supportée.
        unverified = [r for r in rows if r["status"] == "unverified"]
        self.assertTrue(unverified)
        self.assertTrue(all(r["why"] for r in unverified))
        self.assertEqual(sum(s["by_status"].get("unverified", 0) for _ in [0]), len(unverified))

    def test_supported_cases(self):
        rows, _ = run_gold_pass(RECORDS)
        status = {(r["example_id"], r["field"]): r["status"] for r in rows}
        self.assertEqual(status[("train-0001", "budget_per_person")], "supported")
        self.assertEqual(status[("train-0002", "indicative_budget_per_person")], "supported")
        self.assertEqual(status[("train-0002", "direct_flight")], "supported")
        self.assertEqual(status[("train-0003", "budget_per_person")], "supported")

    def test_format_rejections_shows_request_reference_and_reason(self):
        rows, _ = run_gold_pass(RECORDS)
        text = format_rejections(RECORDS, rows, "trip_type")
        self.assertIn("train-0004 | trip_type | trip_type_without_cue", text)
        self.assertIn("Un week-end à Porto pour 3 personnes.", text)
        self.assertIn('"trip_type": "round_trip"', text)
        self.assertIn("1 au total", text)
        self.assertIn("0 au total", format_rejections(RECORDS, rows, "trip_type/other_reason"))
        self.assertIn("1 au total", format_rejections(RECORDS, rows, "trip_type/trip_type_without_cue"))

    def test_language_heuristic(self):
        self.assertEqual(language("Nous voulons partir pour Rome depuis Lyon"), "fr")
        self.assertEqual(language("We want to fly from Rome to Oslo with my family"), "en")


class TestPerturbations(unittest.TestCase):
    def test_deterministic_and_never_identical_to_original(self):
        a, b = perturbations.generate(RECORDS), perturbations.generate(RECORDS)
        self.assertEqual(a, b)
        self.assertTrue(a)
        for p in a:
            self.assertNotEqual(p["perturbed"], p["original"])
            self.assertEqual(set(p), {"example_id", "field", "transform", "original", "perturbed", "query_text"})

    def test_expected_transforms_are_generated(self):
        kinds = {p["transform"] for p in perturbations.generate(RECORDS)}
        for t in ("amount_plus_50", "date_day_plus_2", "date_month_plus_1", "date_year_plus_1", "date_role_swap",
                  "trip_flip", "direct_flip", "place_swap", "place_foreign", "amount_to_other_field"):
            self.assertIn(t, kinds)

    def test_evaluate_detects_clear_alterations(self):
        rows, summary = perturbations.evaluate(RECORDS, perturbations.generate(RECORDS))
        self.assertEqual(len(rows), sum(v["n"] for v in summary.values()))
        for key in ("amount_plus_50/budget_per_person", "place_foreign/destination",
                    "date_day_plus_2/return_after", "date_year_plus_1/return_after"):
            self.assertEqual(summary[key]["detection_rate"], 1.0, key)
            self.assertEqual(summary[key]["false_support_rate"], 0.0, key)

    def test_generated_perturbations_do_not_touch_the_corpus(self):
        before = json.dumps(RECORDS, sort_keys=True)
        perturbations.evaluate(RECORDS, perturbations.generate(RECORDS))
        self.assertEqual(json.dumps(RECORDS, sort_keys=True), before)


class TestCanonicalLoader(unittest.TestCase):
    def test_crlf_does_not_change_the_canonical_digest(self):
        with tempfile.TemporaryDirectory() as d:
            lf, crlf = os.path.join(d, "a"), os.path.join(d, "b")
            with open(lf, "wb") as fh:
                fh.write(b'{"a":1}\n{"b":2}\n')
            with open(crlf, "wb") as fh:
                fh.write(b'{"a":1}\r\n{"b":2}\r\n')
            self.assertEqual(canonical_digest(lf), canonical_digest(crlf))

    def test_wrong_hash_or_missing_file_is_an_error(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(FileNotFoundError):
                load_canonical_corpus(d)
            os.makedirs(os.path.join(d, os.path.dirname(CANONICAL_PATH)))
            with open(os.path.join(d, CANONICAL_PATH), "w", encoding="utf-8") as fh:
                fh.write(json.dumps(RECORDS[0]) + "\n")
            with self.assertRaises(ValueError):
                load_canonical_corpus(d)

    def test_retrieval_view_hides_gold_and_lookup_resolves_it_after(self):
        view = retrieval_view(RECORDS)
        self.assertTrue(all(set(v) == {"example_id", "query_text"} for v in view))
        self.assertEqual(gold_lookup(RECORDS)["train-0001"]["destination"], "Rome")

    @unittest.skipUnless(os.path.exists(CANONICAL_PATH), "corpus absent : test lancé depuis la racine de RIFT")
    def test_real_canonical_corpus(self):
        self.assertEqual(len(load_canonical_corpus(".")), 1250)


if __name__ == "__main__":
    unittest.main()
