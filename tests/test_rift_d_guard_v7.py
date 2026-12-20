"""Unit tests of the corrections of d-guard-7 and of the three-state contract (supported / unverified / unsupported).

The requests are synthetic. They are written from the rules of the mission and of the annotation guide, NOT from
the evaluation splits. Each test names the rule it protects.
"""

from __future__ import annotations

import unittest

from rift_d.guard import GUARD_VERSION, guard_identity, validate

KEYS = ["destination", "travellers", "budget_per_person", "indicative_budget_per_person", "currency",
        "departure_after", "arrival_before", "direct_flight", "excluded_suppliers", "profiles", "origin",
        "trip_type", "departure_before", "return_after", "return_before"]


def d(**kw):
    base = {k: None for k in KEYS}
    base.update(currency="EUR", direct_flight="any", excluded_suppliers=[], profiles=[])
    base.update(kw)
    return base


def status(field, value, request, reference_date=None, **extra):
    result = validate(d(**{field: value}, **extra), request, (), reference_date)
    return result["field_status"][field], result["rejected"].get(field) or (result["evidence"].get(field) or {}).get("note")


class ThreeStatesTests(unittest.TestCase):
    def test_version_is_d_guard_7_and_the_identity_has_a_sha256(self):
        self.assertEqual(GUARD_VERSION, "d-guard-7")
        self.assertRegex(guard_identity()["guard_sha256"], r"^[0-9a-f]{64}$")

    def test_supported_when_the_wording_justifies_the_value_and_its_role(self):
        request = "Je veux partir de Lyon pour Rome avec un budget de 500 euros par personne."
        self.assertEqual(status("origin", "Lyon", request)[0], "supported")
        self.assertEqual(status("budget_per_person", 500, request)[0], "supported")

    def test_unverified_when_the_role_is_not_stated_and_the_value_is_kept(self):
        request = "Budget : 500 euros. Lyon vers Rome."
        result = validate(d(budget_per_person=500, origin="Lyon", destination="Rome"), request)
        self.assertEqual(result["field_status"]["budget_per_person"], "unverified")
        self.assertEqual(result["accepted"]["budget_per_person"], 500)         # kept, but reported apart
        self.assertIn("budget_per_person", result["unverified"])
        self.assertEqual(result["rejected"], {})

    def test_unsupported_resets_the_field_and_asks_for_clarification(self):
        result = validate(d(budget_per_person=900, destination="Rome", origin="Lyon"), "Lyon vers Rome. 500 euros par personne.")
        self.assertEqual(result["field_status"]["budget_per_person"], "unsupported")
        self.assertIsNone(result["accepted"]["budget_per_person"])
        self.assertEqual(result["clarify"], ["budget_per_person"])

    def test_empty_and_default_values_are_never_evidence(self):
        result = validate(d(), "Bonjour.")
        self.assertEqual(result["field_status"]["currency"], "default")
        self.assertEqual(result["field_status"]["direct_flight"], "default")
        self.assertEqual(result["field_status"]["excluded_suppliers"], "empty")
        self.assertEqual(result["field_status"]["profiles"], "empty")
        self.assertEqual(result["evidence"], {})
        self.assertEqual(result["rejected"], {})

    def test_the_three_states_are_never_confused(self):
        result = validate(d(destination="Rome", origin="Lyon", budget_per_person=900, travellers=3),
                          "Lyon vers Rome pour 3 personnes. 500 euros par personne.")
        states = {f: result["field_status"][f] for f in ("destination", "origin", "budget_per_person", "travellers")}
        self.assertEqual(states["budget_per_person"], "unsupported")
        self.assertEqual(states["travellers"], "supported")
        self.assertNotIn("budget_per_person", result["unverified"])
        self.assertNotIn("travellers", result["clarify"])


class DateRoleTests(unittest.TestCase):
    TEXT = "Je pars de Lyon le 5 juin 2028 et je reviens le 15 juin 2028. A/R."

    def test_the_return_date_is_not_accepted_as_the_departure_date(self):
        text = "Je pars de Lyon le 5 juin et je reviens le 15 juin 2028. A/R."
        self.assertEqual(status("departure_after", "2028-06-15", text), ("unsupported", "date_role_mismatch"))
        self.assertEqual(status("departure_before", "2028-06-15", text)[0], "unsupported")

    def test_each_date_is_supported_for_its_own_role(self):
        self.assertEqual(status("departure_after", "2028-06-05", self.TEXT)[0], "supported")
        self.assertEqual(status("return_after", "2028-06-15", self.TEXT)[0], "supported")

    def test_the_departure_date_is_not_accepted_as_the_return_date(self):
        self.assertEqual(status("return_after", "2028-06-05", self.TEXT)[0], "unsupported")

    def test_no_intermediate_date_leaves_the_role_open(self):
        # Two role markers and no date between them: the text does not say which one owns "du 4 au 7 août".
        self.assertEqual(status("return_after", "2028-08-07", "Je pars et je reviens du 4 au 7 août 2028")[0], "unverified")

    def test_english_role_markers(self):
        text = "I leave Lyon on 5 June 2028 and I come back on 15 June 2028."
        self.assertEqual(status("departure_after", "2028-06-15", text)[0], "unsupported")
        self.assertEqual(status("return_after", "2028-06-15", text)[0], "supported")


class ReferenceYearTests(unittest.TestCase):
    """Annotation guide: without a year, the next occurrence from the reference date. The reference date is
    passed explicitly; the Guard never reads the clock."""

    TEXT = "Lyon vers Rome, départ le 23 octobre."

    def test_without_a_reference_date_a_yearless_date_stays_unverified(self):
        self.assertEqual(status("departure_after", "2027-10-23", self.TEXT)[0], "unverified")
        self.assertEqual(status("departure_after", "2028-10-23", self.TEXT)[0], "unverified")

    def test_next_occurrence_is_supported_and_the_other_year_is_unsupported(self):
        self.assertEqual(status("departure_after", "2028-10-23", self.TEXT, "2028-03-06")[0], "supported")
        self.assertEqual(status("departure_after", "2027-10-23", self.TEXT, "2028-03-06"),
                         ("unsupported", "date_year_not_next_occurrence"))

    def test_the_reference_date_moves_the_expected_year(self):
        self.assertEqual(status("departure_after", "2028-10-23", self.TEXT, "2028-11-01")[0], "unsupported")
        self.assertEqual(status("departure_after", "2029-10-23", self.TEXT, "2028-11-01")[0], "supported")

    def test_an_explicit_year_in_the_request_is_untouched_by_the_reference_rule(self):
        text = "Lyon vers Rome, départ le 23 octobre 2027."
        self.assertEqual(status("departure_after", "2027-10-23", text, "2028-03-06")[0], "supported")

    def test_the_reference_day_itself_is_ambiguous_not_rejected(self):
        self.assertEqual(status("departure_after", "2028-03-06", "Départ le 6 mars.", "2028-03-06")[0], "unverified")

    def test_leap_day_uses_the_next_valid_year(self):
        self.assertEqual(status("departure_after", "2028-02-29", "Départ le 29 février.", "2027-06-01")[0], "supported")

    def test_relative_expressions_are_never_rejected_by_the_year_rule(self):
        self.assertEqual(status("departure_after", "2027-10-28", "Lyon vers Rome, départ dans 9 jours.", "2027-10-19")[0], "unverified")

    def test_an_invalid_reference_date_is_a_caller_error(self):
        with self.assertRaises(ValueError):
            validate(d(), "x", (), "not-a-date")


class SupplierRoleTests(unittest.TestCase):
    def test_an_excluded_supplier_is_supported(self):
        for text in ("Lyon vers Rome. Hors Calanqua.", "Lyon to Rome. No Calanqua please.", "Évitez Calanqua.",
                     "Neither Calanqua nor Brisolis.", "Anything but Calanqua.", "Calanqua est exclu."):
            self.assertEqual(status("excluded_suppliers", ["Calanqua"], text)[0], "supported", text)

    def test_a_supplier_the_user_accepts_is_not_an_exclusion(self):
        for text in ("Lyon vers Rome. Calanqua ne me dérange pas.", "J'ai déjà voyagé avec Calanqua, c'était très bien.",
                     "My sister loves Calanqua.", "I know Calanqua, they were punctual."):
            self.assertEqual(status("excluded_suppliers", ["Calanqua"], text),
                             ("unsupported", "supplier_mentioned_not_excluded"), text)

    def test_a_mixed_request_keeps_the_excluded_one_and_flags_the_accepted_one(self):
        text = "Hors Brisolis. Calanqua ne me dérange pas."
        self.assertEqual(status("excluded_suppliers", ["Brisolis"], text)[0], "supported")
        self.assertEqual(status("excluded_suppliers", ["Brisolis", "Calanqua"], text)[0], "unsupported")

    def test_a_mention_without_any_cue_is_unverified_not_rejected(self):
        self.assertEqual(status("excluded_suppliers", ["Calanqua"], "Lyon vers Rome avec Calanqua."),
                         ("unverified", "exclusion_cue_not_found"))

    def test_a_supplier_absent_from_the_request_is_unsupported(self):
        self.assertEqual(status("excluded_suppliers", ["Calanqua"], "Lyon vers Rome.")[0], "unsupported")


class PlaceRoleTests(unittest.TestCase):
    def test_origin_and_destination_roles(self):
        request = "Je veux aller de Lyon à Rome."
        self.assertEqual(status("origin", "Rome", request)[0], "unsupported")
        self.assertEqual(status("destination", "Lyon", request)[0], "unsupported")

    def test_a_negated_city_is_not_a_destination(self):
        request = "Pas Strasbourg, plutôt Oran. De Marseille."
        self.assertEqual(status("destination", "Strasbourg", request), ("unsupported", "place_negated"))
        self.assertEqual(status("destination", "Oran", request)[0], "unverified")

    def test_english_negation_and_accents(self):
        self.assertEqual(status("destination", "Zurich", "Not Zurich, rather Geneva. From Paris.")[0], "unsupported")
        self.assertEqual(status("destination", "Béjaïa", "Vol vers Bejaia depuis Lyon.")[0], "supported")

    def test_a_city_name_inside_another_word_is_not_a_match(self):
        self.assertEqual(status("destination", "Nice", "Vol vers Venice.")[0], "unsupported")

    def test_a_repeated_city_with_one_valid_role_is_supported(self):
        self.assertEqual(status("destination", "Rome", "Pas Rome en août. Direction Rome en septembre.")[0], "supported")


class TravellerTests(unittest.TestCase):
    def test_count_found_in_the_request(self):
        self.assertEqual(status("travellers", 4, "Lyon vers Rome pour 4 personnes.")[0], "supported")
        self.assertEqual(status("travellers", 4, "Nous sommes quatre.")[0], "supported")
        self.assertEqual(status("travellers", 6, "2 adultes et 4 enfants.")[0], "supported")

    def test_a_wrong_count_is_unverified_never_rejected(self):
        # A request often quotes sub-groups ("4 people must arrive by..."): rejecting here gave false rejections.
        self.assertEqual(status("travellers", 7, "Lyon vers Rome pour 4 personnes.")[0], "unverified")

    def test_conflicting_totals_are_never_supported(self):
        self.assertEqual(status("travellers", 4, "Il y a 2 personnes qui voyagent. Le groupe compte 4 personnes.")[0], "unverified")

    def test_no_count_in_the_request_is_unverified(self):
        self.assertEqual(status("travellers", 3, "Lyon vers Rome.")[1], "travellers_count_not_found")


class AmountTests(unittest.TestCase):
    def test_per_person_vs_total_vs_bare(self):
        self.assertEqual(status("budget_per_person", 500, "500 euros par personne.")[0], "supported")
        self.assertEqual(status("budget_per_person", 500, "500 euros au total.")[1], "total_or_group_amount")
        self.assertEqual(status("budget_per_person", 500, "Budget : 500 euros.")[1], "per_person_not_stated")
        self.assertEqual(status("budget_per_person", 500, "500 par personne.")[1], "amount_without_currency")

    def test_french_and_english_decimal_and_thousand_separators(self):
        self.assertEqual(status("budget_per_person", 1500, "1 500 euros par personne")[0], "supported")
        self.assertEqual(status("budget_per_person", 1500, "1,500 EUR per person")[0], "supported")
        self.assertEqual(status("budget_per_person", 300.5, "300,50 euros chacun")[0], "supported")
        self.assertEqual(status("budget_per_person", 300.5, "300.50 euros each")[0], "supported")

    def test_foreign_currency_is_not_converted(self):
        self.assertEqual(status("budget_per_person", 500, "500 CHF par personne."), ("unverified", "other_currency_not_converted"))

    def test_an_approximate_amount_is_not_a_binding_budget(self):
        self.assertEqual(status("budget_per_person", 500, "environ 500 euros par personne")[0], "unsupported")
        self.assertEqual(status("indicative_budget_per_person", 500, "environ 500 euros par personne")[0], "supported")

    def test_a_number_that_is_not_an_amount_is_not_a_budget(self):
        self.assertEqual(status("budget_per_person", 4, "Nous sommes 4 personnes.")[0], "unsupported")

    def test_an_amount_in_words(self):
        self.assertEqual(status("budget_per_person", 300, "trois cents euros par personne")[0], "supported")


class ModalityTests(unittest.TestCase):
    def test_a_preference_is_not_an_obligation(self):
        self.assertEqual(status("direct_flight", "required", "Lyon vers Rome, idéalement direct.")[0], "unsupported")
        self.assertEqual(status("direct_flight", "preferred", "Lyon vers Rome, idéalement direct.")[0], "supported")
        self.assertEqual(status("direct_flight", "required", "Vol direct obligatoire.")[0], "supported")

    def test_trip_type_needs_a_cue_and_a_default_is_not_one(self):
        self.assertEqual(status("trip_type", "round_trip", "Lyon vers Rome. Départ le 9 octobre 2028.")[0], "unsupported")
        self.assertEqual(status("trip_type", "one_way", "Un aller simple.")[0], "supported")
        self.assertEqual(status("trip_type", "one_way", "Un aller simple.")[0], "supported")


if __name__ == "__main__":
    unittest.main()
