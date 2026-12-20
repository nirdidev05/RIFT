"""Régression sur de VRAIS exemples du corpus train (demandes et références copiées des faux rejets examinés).
Chaque référence est correcte : le Guard ne doit jamais la rejeter. Ces cas ont servi à écrire les règles
(train uniquement). Ils ne mesurent pas la performance de D."""
import unittest

from rift_d.guard import validate


def check(request, field, value):
    d = {k: None for k in ("destination", "travellers", "budget_per_person", "indicative_budget_per_person",
                           "departure_after", "arrival_before", "origin", "trip_type", "departure_before",
                           "return_after", "return_before")}
    d.update(currency="EUR", direct_flight="any", excluded_suppliers=[], profiles=[])
    d[field] = value
    r = validate(d, request, [])
    if field in r["rejected"]:
        return ("rejected", r["rejected"][field])
    ev = r["evidence"][field]
    return (ev["status"], ev.get("note"))


R10 = "Un aller seulement."
R13 = ("Good evening, Flights from Barcelone to Paris. 2 colleagues with 1000€ per person and 3 interns with 150 "
       "euros per person. Outbound the day after tomorrow. A direct flight if possible. Back on July 8, 2027. Best regards.")
R17 = ("Max 715€ pp. For 5 travellers. Leaving next week. Returning on May 20, 2027. We want to go from Bruxelles "
       "to Montpellier. Direct isn't required.")
R35 = ("Good evening, Flights from Bruxelles to Tlemcen. Max 300 euro pp. I'm travelling alone. "
       "Holiday from November 13, 2027 to November 30, 2027.")
R38 = ("Nous décollons d'Osaka. Je ne reviens pas. Il faut qu'on soit arrivés le 12 janvier 2027 au plus tard. "
       "Tout sauf Brisolis et Northstar. Ah et départ mardi prochain. Voyage pour 10 personnes. Budget : 525€ pp. "
       "Pas Constantine, plutôt Dubaï. Cordialement.")
R46 = ("Bonjour, Clermont-Ferrand depuis Lyon, c'est possible ? Mon budget est de 200 euros par personne. "
       "Je pars et je reviens du 04/08/2027 au 07/08/2027. Autre précision : pour 6 voyageurs.")
R53 = ("A/R. Budget : 530€ par personne. Nous rentrons le 14 septembre. L'aller se fait le 21 août 2027. "
       "Trajet Nantes → Marseille. 2 personnes. Ni SkyWays, ni Évasion Air, ni Calanqua. Les escales ne me dérangent pas.")
R60 = ("We're travelling from Nantes to Oslo. Solo traveller. I'd like to leave on 29th of March 2028. Nonstop only, "
       "please. My ceiling is 120€. We want to be back in April 2028. Talk soon.")
R62 = ("Voyage Marseille > Lyon. A/R. Aller le 22 septembre 2027. Et sans correspondance svp. Exclure Northstar, "
       "BlueJet et Cedar Air. Le groupe compte quatre personnes. Séjour : quatorze nuits. Budget de 1 500€ par tête.")
R79 = "Route: Londres / Madrid. Single trip. Leave on or after 20 February 2027. 100.00€ per head maximum. Note: nonstop only, please. It will be three couples."
R18 = ("Départ : Sidi Bel Abbès / Arrivée : Tokyo. Dans le groupe, il y a mes parents, mes deux sœurs et moi. "
       "Départ le 2027-09-05, plus ou moins 5 jours. Avec retour. Nous rentrons le 2 octobre 2027. Budget de 220 EUR par tête.")
R24 = ("Voyage Clermont-Ferrand > Alger. Aller le 04/05/2028. À noter : arrivée maximum le 6 mai 2028. "
       "Budget : 1 200 eur pp. Aller-retour souhaité. Notre association : deux membres. Plutôt un vol direct.")
R49 = ("Nous aimerions planifier un déplacement. Je veux un aller-retour. Pour moi uniquement. Je voudrais partir dans "
       "quinze jours. Comptez 305 € par personne au maximum. À noter : je reviens le 23 mai 2027. Vol Strasbourg–Istanbul.")
R78 = ("Demande de voyage : Direction Genève depuis Clermont-Ferrand. Retour le 2028-02-12 au plus tard. Départ le "
       "2 février 2028, flexible de 3 jours avant ou après. Comptez 1 500 euros par personne au maximum.")
R100 = ("Vol Bordeaux–Casablanca. Le retour se fait le 22 juin 2028. Aussi, a/R. Plutôt un vol direct. "
        "Départ le 28 mai 2028 avec une tolérance de 4 jours de chaque côté.")
R104 = ("Départ le mardi 15 février 2028 avec une tolérance de 4 jours de chaque côté. 10 voyageurs. "
        "Je veux absolument un vol direct.")
R108 = ("Départ autour du 2027-10-29, avec 2 jours de flexibilité de part et d'autre. Zephyr est exclu. "
        "On aimerait rejoindre Buenos Aires depuis Abu Dhabi. Date de retour : 22 novembre.")
R117 = ("Je cherche un vol de Bruxelles à Constantine. Aller simple. Départ le 14/11/2027, plus ou moins 5 jours. "
        "Tout sauf Azur Express.")
R128 = "On part le 23 mars 2028, quitte à décaler de 7 jours dans un sens ou dans l'autre. Un aller seulement."
R76 = "Return flight needed. Route: Alger / Toulouse. Return flight on 3 May 2027. Without stopovers."
R110 = "On aimerait autant éviter les escales. Il faut partir après-demain. Nice depuis Clermont-Ferrand, c'est possible ?"
R130 = "Trip: Tunis → Buenos Aires. Return planned, date unknown for now. We'd rather avoid layovers."
R137 = "Bonjour, Vol Marseille–Alger. Je refuse les escales. Je pars le mardi 12 octobre 2027."
R150 = "We want to go from Bordeaux to Casablanca. Ideally without stopovers. Leaving 30th of June 2027, 3 days earlier or later is fine."
R151 = "Looking for something from Sidi Bel Abbès to New York. Layovers are out of the question. Leaving 19 June 2027, 2 days earlier or later is fine."
R41 = "J'aimerais un vol direct mais ce n'est pas obligatoire. Budget : 220 euros par personne."


R63 = "Liaison Constantine / Strasbourg. Je veux un aller-retour. Voyage pour 4 personnes. Je pars le 13 avril. On reste quatre nuits. Budget : 610 euros pp."
R88 = "bonjour à tous, liaison alger / strasbourg. on reste quatre nuits. pour 3 voyageurs. date de départ : 25 mai 2028. budget : 200 euros pp. avec retour"
R196 = "Salut ! Clermont-Ferrand depuis Lisbonne, c'est possible ? Ah et aller-retour. Date de départ : jeudi 17 juin 2027. Séjour : 10 nuits. Quatre voyageurs au total."
R236 = "Looking for something from Oran to Tunis. Budget: 820 euro per person. I'd like to leave on 19 March 2027. For 5 travellers. Coming home on 21 Mar 2027. Return flight needed."
R263 = "i have a travel request. rio de janeiro to lille, please. 6 passengers in total. return after a week. departure: 21st of july 2027. up to 120 euro each."
R456 = "Avoid BlueJet. There are 7 of us. Alger to Sidi Bel Abbès, please. A direct flight is essential. We depart on May 7, 2028. Max 180 € pp. We stay for 3 nights."
R488 = "800,00 EUR max par personne. Départ le 28 mai 2027. Alger depuis Lyon, c'est possible ? On revient après 3 nuits. Je veux un aller-retour."
R494 = "Je veux partir après le 20/03. Aller-retour. 150 euros par personne maximum. Trajet Oslo → Clermont-Ferrand. On rentre après le 2027-04-14. Pas avec AeroSun."
R510 = "Destination Rennes, au départ d'Alger. Comptez 500 euros par personne au maximum. Retour souhaité après le 25 février 2027. Départ à partir du 17 janvier 2027. Ah et aller-retour souhaité."
R535 = "On aimerait rejoindre Alger depuis Oran. A/R. Mon budget est de 800 euros par personne. Retour 2 nuits plus tard. Départ le 15 février 2028."
R1179 = "Voyageurs : 5. On a 6650 euros en tout. L'aller se fait le 16 décembre. Pour trois semaines. Je cherche un vol de Tel Aviv à Lyon."
R266 = "Voyage Alger > Nantes. Voyage pour 8 personnes. Uniquement des vols directs. Mon budget est de 220 euros par personne. Dates du voyage : du 3 au 19 mars."
R702 = "Bonjour, Je pars le 2027-05-18. Escale acceptée. Liaison Clermont-Ferrand / Barcelone. Je ne veux pas d'aller simple. Voyageurs : quatre."
R734 = "Direction Dakar depuis Tel Aviv. Je peux partir dès le 6 nov. 2028. Voyage pour deux personnes. Nous ne voulons pas de trajet sans retour."
R35b = "Good evening, Flights from Bruxelles to Tlemcen. Max 300 euro pp. I'm travelling alone. Holiday from November 13, 2027 to November 30, 2027."
R579 = "I need to get from Lille to Strasbourg. Five passengers in total. Trip from 25th of March 2028 to March 30, 2028, return included."
R932 = "Hi! Nantes to Tel Aviv, please. Oh and a return flight, please. We can leave from November 1, 2027 to 13 November 2027. We fly back in January. 2 people."
R980 = "I need to get from Bordeaux to Londres. No layovers. Vacation from 24 Sep 2027 to 7th of October 2027, round trip. Travellers: 2."
R1163 = "Tel Aviv to Lyon, please. For 2 travellers. Out and back from 11 July 2028 to 2 August 2028. Ideally without stopovers."
R1209 = "Marseille to Alger, please. Return flight needed. Note: round trip from 17 December 2027 to 21 December 2027."


class TestRealCases(unittest.TestCase):
    def assertStatus(self, request, field, value, expected):
        self.assertEqual(check(request, field, value)[0], expected, (field, value, check(request, field, value)))

    def test_trip_type_vocabulary(self):
        for request, value in ((R10, "one_way"), (R38, "one_way"), (R79, "one_way"), (R117, "one_way"),
                               (R128, "one_way"), (R13, "round_trip"), (R17, "round_trip"), (R46, "round_trip"),
                               (R53, "round_trip"), (R60, "round_trip"), (R62, "round_trip"), (R100, "round_trip"),
                               (R49, "round_trip")):
            self.assertStatus(request, "trip_type", value, "supported")

    def test_trip_type_implied_by_a_date_range_is_unverified_not_rejected(self):
        self.assertEqual(check(R35, "trip_type", "round_trip"), ("unverified", "return_implied_by_dates_or_stay"))

    def test_negated_return_contradicts_round_trip(self):
        self.assertEqual(check(R38, "trip_type", "round_trip"), ("rejected", "trip_type_contradicted"))
        self.assertEqual(check(R10, "trip_type", "round_trip"), ("rejected", "trip_type_contradicted"))

    def test_flexibility_windows_on_exact_dates(self):
        cases = [(R18, "departure_after", "2027-08-31"), (R18, "departure_before", "2027-09-10"),
                 (R78, "departure_after", "2028-01-30"), (R78, "departure_before", "2028-02-05"),
                 (R100, "departure_after", "2028-05-24"), (R100, "departure_before", "2028-06-01"),
                 (R104, "departure_after", "2028-02-11"), (R104, "departure_before", "2028-02-19"),
                 (R108, "departure_after", "2027-10-27"), (R108, "departure_before", "2027-10-31"),
                 (R117, "departure_after", "2027-11-09"), (R117, "departure_before", "2027-11-19"),
                 (R128, "departure_before", "2028-03-30"), (R128, "departure_after", "2028-03-16"),
                 (R150, "departure_after", "2027-06-27"), (R150, "departure_before", "2027-07-03"),
                 (R151, "departure_after", "2027-06-17"),
                 (R151, "departure_before", "2027-06-21")]
        for request, field, value in cases:
            self.assertNotEqual(check(request, field, value)[0], "rejected", (field, value))
        self.assertEqual(check(R78, "departure_before", "2028-02-05"), ("supported", "flexibility_window"))

    def test_flexibility_does_not_justify_other_days(self):
        self.assertEqual(check(R78, "departure_before", "2028-02-06")[0], "rejected")
        self.assertEqual(check(R100, "departure_after", "2028-05-23")[0], "rejected")

    def test_relative_expressions_with_number_words(self):
        for request, field, value in ((R49, "departure_after", "2027-05-17"), (R49, "departure_before", "2027-05-17")):
            self.assertEqual(check(request, field, value), ("unverified", "relative_or_ambiguous_date"))

    def test_ambiguous_numeric_dates_are_unverified_not_rejected(self):
        self.assertEqual(check(R24, "departure_after", "2028-05-04"), ("unverified", "numeric_date_order_undocumented"))
        self.assertEqual(check(R24, "departure_before", "2028-05-04"), ("unverified", "numeric_date_order_undocumented"))
        self.assertEqual(check(R24, "arrival_before", "2028-05-06")[0], "supported")
        self.assertEqual(check(R46, "departure_after", "2027-08-04")[0], "unverified")

    def test_direct_flight_avoid_and_refuse(self):
        self.assertEqual(check(R110, "direct_flight", "preferred")[0], "supported")
        self.assertEqual(check(R130, "direct_flight", "preferred")[0], "supported")
        self.assertEqual(check(R150, "direct_flight", "preferred")[0], "supported")
        self.assertEqual(check(R137, "direct_flight", "required")[0], "supported")
        self.assertEqual(check(R151, "direct_flight", "required")[0], "supported")
        self.assertEqual(check(R137, "direct_flight", "preferred"), ("rejected", "modality_mismatch"))
        self.assertEqual(check(R110, "direct_flight", "required"), ("rejected", "modality_mismatch"))

    def test_bare_without_stopovers_is_not_decisive(self):
        self.assertEqual(check(R76, "direct_flight", "required"), ("unverified", "modality_not_explicit"))
        self.assertNotEqual(check(R60, "direct_flight", "required")[0], "rejected")      # « Nonstop only »
        self.assertNotEqual(check(R62, "direct_flight", "required")[0], "rejected")
        self.assertNotEqual(check(R104, "direct_flight", "required")[0], "rejected")     # « absolument »

    def test_wish_that_is_not_mandatory_is_a_preference(self):
        self.assertEqual(check(R41, "direct_flight", "preferred")[0], "supported")
        self.assertEqual(check(R41, "direct_flight", "required"), ("rejected", "modality_mismatch"))
        self.assertEqual(check(R17, "direct_flight", "required"), ("rejected", "modality_mismatch"))   # « Direct isn't required »

    def test_place_roles_from_markers_arrows_and_labels(self):
        cases = [(R13, "origin", "Barcelone"), (R13, "destination", "Paris"), (R62, "origin", "Marseille"),
                 (R62, "destination", "Lyon"), (R53, "origin", "Nantes"), (R53, "destination", "Marseille"),
                 (R49, "origin", "Strasbourg"), (R49, "destination", "Istanbul"), (R79, "origin", "Londres"),
                 (R79, "destination", "Madrid"), (R18, "origin", "Sidi Bel Abbès"), (R18, "destination", "Tokyo"),
                 (R38, "origin", "Osaka"), (R108, "destination", "Buenos Aires"), (R108, "origin", "Abu Dhabi")]
        for request, field, value in cases:
            self.assertEqual(check(request, field, value)[0], "supported", (field, value))
            other = {"origin": "destination", "destination": "origin"}[field]
            self.assertEqual(check(request, other, value), ("rejected", "role_mismatch_place"), (other, value))

    def test_place_without_a_role_marker_is_unverified(self):
        self.assertEqual(check("Un week-end à Porto pour 3 personnes.", "destination", "Porto"),
                         ("unverified", "place_role_not_stated"))
        self.assertEqual(check(R38, "destination", "Dubaï"), ("unverified", "place_role_not_stated"))

    def test_return_date_computed_from_a_stay_duration(self):
        cases = [(R63, "2027-04-17"), (R88, "2028-05-29"), (R196, "2027-06-27"), (R236, None), (R263, "2027-07-28"),
                 (R456, "2028-05-10"), (R488, "2027-05-31"), (R535, "2028-02-17")]
        for request, value in cases:
            if value:
                for field in ("return_after", "return_before"):
                    st = check(request, field, value)
                    self.assertNotEqual(st[0], "rejected", (request[:30], field, value, st))
        self.assertEqual(check(R263, "return_after", "2027-07-28"), ("supported", "stay_duration_arithmetic"))
        self.assertEqual(check(R535, "return_after", "2028-02-17"), ("supported", "stay_duration_arithmetic"))
        self.assertEqual(check(R63, "return_after", "2027-04-17"), ("unverified", "year_not_stated"))
        self.assertEqual(check(R1179, "return_after", "2028-01-06"), ("unverified", "year_not_stated"))

    def test_stay_duration_does_not_justify_another_date(self):
        self.assertEqual(check(R263, "return_after", "2027-07-29")[0], "rejected")
        self.assertEqual(check(R535, "return_after", "2028-02-18")[0], "rejected")

    def test_abbreviated_month_and_coming_home(self):
        self.assertEqual(check(R236, "return_after", "2027-03-21")[0], "supported")
        self.assertNotEqual(check(R734, "departure_after", "2028-11-06")[0], "rejected")

    def test_strictly_after_adds_one_day(self):
        self.assertEqual(check(R494, "return_after", "2027-04-15"), ("supported", "strictly_after_offset"))
        self.assertEqual(check(R494, "departure_after", "2027-03-21"), ("unverified", "year_not_stated"))
        self.assertEqual(check(R510, "return_after", "2027-02-26"), ("supported", "strictly_after_offset"))
        self.assertEqual(check(R510, "departure_after", "2027-01-17")[0], "supported")
        self.assertEqual(check(R510, "return_after", "2027-02-27")[0], "rejected")

    def test_range_end_is_not_a_role_conflict(self):
        for request, field, value in ((R35b, "return_after", "2027-11-30"), (R35b, "return_before", "2027-11-30"),
                                      (R579, "return_after", "2028-03-30"), (R980, "return_after", "2027-10-07"),
                                      (R1163, "return_after", "2028-08-02"), (R1209, "return_after", "2027-12-21"),
                                      (R932, "return_after", "2028-01-01"), (R932, "return_before", "2028-01-31")):
            self.assertNotEqual(check(request, field, value)[0], "rejected", (field, value, check(request, field, value)))
        self.assertEqual(check(R932, "return_after", "2028-01-01"), ("unverified", "year_not_stated"))

    def test_trip_type_from_ranges_stays_and_negated_one_way(self):
        for request in (R266, R35b, R1179):
            self.assertEqual(check(request, "trip_type", "round_trip"), ("unverified", "return_implied_by_dates_or_stay"))
        for request in (R702, R734):
            self.assertEqual(check(request, "trip_type", "round_trip")[0], "supported")
            self.assertEqual(check(request, "trip_type", "one_way"), ("rejected", "trip_type_contradicted"))

    def test_a_week_end_is_not_a_stay_duration(self):
        self.assertEqual(check("Un week-end à Porto pour 3 personnes.", "trip_type", "round_trip"),
                         ("rejected", "trip_type_without_cue"))

    def test_amounts_in_words(self):
        cases = [("Je cherche un vol de New York à Tizi Ouzou. Mon budget est de mille quatre-vingt-dix euros par personne. Départ le 7 mai.", 1090),
                 ("Budget : mille cinq cent cinquante euros pp.", 1550), ("Mille cent euros/personne.", 1100),
                 ("Aller le 28 août 2027. Mille trois cent trente euros par personne maximum.", 1330),
                 ("Budget de mille huit cent quatre-vingt-dix euros par tête.", 1890),
                 ("Six cent vingt euros max par personne.", 620)]
        for request, value in cases:
            self.assertEqual(check(request, "budget_per_person", value)[0], "supported", (request, value))


if __name__ == "__main__":
    unittest.main()
