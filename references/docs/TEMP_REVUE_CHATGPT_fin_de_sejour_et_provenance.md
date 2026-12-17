# Dossier de relecture pour ChatGPT : fin de séjour (find_trip_type) et provenance (head_count)

Ce document est **autonome** : les deux patchs sont ci-dessous en entier (aucune pièce jointe n'est nécessaire).
Ce qui est rapporté a été exécuté sur le dépôt de l'auteur ; ChatGPT ne peut pas le rejouer. Rien n'est commité.

| Pièce | Fichier d'origine | Contenu |
|---|---|---|
| **B** | `docs/TRIP_TYPE_STAY_END_DIFF_FROM_REVISION.patch` | le **petit patch séparé** demandé : `clarification.py` +27 −11, tests +88. De l'état que ChatGPT a relu à l'état actuel |
| **A** | `docs/HEAD_COUNT_PROVENANCE_FIX_DIFF_FROM_REVIEWED.patch` | le correctif de provenance de `head_count.py` (jamais reçu par ChatGPT) : +13 −4, tests +95 |

Résultats rapportés : 1248 tests réussis, 5 ignorés, 16 `xfail` stricts. Les mêmes 150 sorties donnent les mêmes chiffres qu'avant :
ajusté ancré 133 exacts et `trip_type` 145, base `trip_type` 140, exacts 0. Dataset, prompt, modèle, protocole et logique de
négociation ne sont pas touchés. La négation reste non lue (limite acceptée, `xfail` stricts).

---

## Les six vérifications demandées, avec la sortie réelle du code

### 1. Appariement exact des connecteurs

`_STAY_RANGE` : un mot de séjour (`sejour|vacances|voyage|trip|holiday|vacation|stay`), pas de mot de départ dans l'intervalle, puis
**exactement une** de ces paires : `du…au`, `from…to`, `entre…et`, `between…and`. La capture s'arrête **au connecteur**.

| Texte | État relu (avant) | État actuel (après) | Attendu |
|---|---|---|---|
| `Séjour du 17 au 21 décembre 2027.` | 2027-12-21 | 2027-12-21 | 21/12/2027 (du…au) |
| `Holiday from 17 Dec 2027 to 21 Dec 2027.` | 2027-12-21 | 2027-12-21 | 21/12/2027 (from…to) |
| `Vacances entre le 17 et le 21 décembre 2027.` | 2027-12-21 | 2027-12-21 | 21/12/2027 (entre…et) |
| `Trip between 17 Dec 2027 and 21 Dec 2027.` | 2027-12-21 | 2027-12-21 | 21/12/2027 (between…and) |
| `Séjour du 17 décembre et du 24 décembre 2027.` | 2027-12-24 | ∅ (aucune fin) | aucune fin : « du…et » n'est pas apparié |
| `Holiday from 17 Dec 2027 and 21 Dec 2027.` | 2027-12-21 | ∅ (aucune fin) | aucune fin : « from…and » n'est pas apparié |
| `Séjour entre le 17 au 21 décembre 2027.` | 2027-12-21 | ∅ (aucune fin) | aucune fin : « entre…au » n'est pas apparié |

### 2. Première date après le connecteur

La fin du séjour est la première date dont la position est ≥ à la fin du connecteur, avec au plus 20 lettres ou espaces entre les deux.

| Texte | État relu (avant) | État actuel (après) | Attendu |
|---|---|---|---|
| `Séjour du 17 au 21/12/2027, réunion le 24/12/2027.` | 2027-12-24 | 2027-12-21 | 21/12/2027 (cas de ChatGPT) |
| `Séjour du 17 au 21 décembre 2027 puis réunion le 24 décembre 2027.` | 2026-12-24 | 2027-12-21 | 21/12/2027 |
| `Séjour du 17 au 21 décembre 2027 et réunion le 24 décembre 2027.` | 2027-12-21 | 2027-12-21 | 21/12/2027 |
| `Vacances entre le 17 et le 21 décembre 2027, réunion le 24 décembre 2027.` | 2027-12-21 | 2027-12-21 | 21/12/2027 |
| `Séjour du lundi 20 au vendredi 24 décembre 2027.` | 2027-12-24 | 2027-12-24 | 24/12/2027 (un jour de la semaine est toléré) |
| `Séjour du 17 au dîner de gala, avec fête le 24 décembre 2027.` | 2026-12-24 | ∅ (aucune fin) | aucune fin : la date est trop loin du connecteur |

### 3. Dates illisibles

Quand la deuxième borne n'est pas une date que `find_dates` sait lire, il n'y a **pas de fin** : le `round_trip` du modèle n'est pas soutenu et
la personne est interrogée. L'état relu retombait sur la première borne, c'est-à-dire la **date de départ**.

| Texte | État relu (avant) | État actuel (après) | Attendu |
|---|---|---|---|
| `Vacation from 24 Sep 2027 to 7th of October 2027.` | 2027-09-24 | ∅ (aucune fin) | aucune fin (réel : train-0980, la date de départ était prise pour la fin) |
| `Vacation from 10 Dec 2027 to 18th of December 2027.` | 2027-12-10 | ∅ (aucune fin) | aucune fin (réel : train-0989) |
| `Séjour du 24 septembre 2027 au dimanche suivant.` | 2027-09-24 | ∅ (aucune fin) | aucune fin : la deuxième borne n'est pas une date |

Tests : `test_an_unreadable_second_bound_does_not_fall_back_on_the_start_date` (2 cas, échoue avec l'état relu).

### 4. Ordre des dates dans `_dated`

`_dated` renvoie `sorted(found, key=lambda item: item[0])` : l'ordre est celui des positions dans le texte, comme l'ancien `find_dates`.
Exemple `"Retour le 5 mars 2028, départ le 2028-03-01 et le 3/3/28."` : `(10, 2028-03-05), (33, 2028-03-01), (50, 2028-03-03)`.
Test : `test_find_dates_still_returns_the_dates_in_order_of_appearance`.

### 5. Absence de régression des autres usages de `find_dates`

`find_dates` n'a que deux appelants : `mentions_a_date` et `_read_windows` (donc `read_answer`). Elle est maintenant l'enveloppe
`[value for _, value in _dated(text, reference_date)]`. Comparaison de l'état relu et de l'état actuel sur les **1400** textes de train et validation
(le jeu de test n'est pas lu), avec leur date de référence :

| Fonction | Textes dont le résultat diffère |
|---|---:|
| `find_dates` | 0 |
| `mentions_a_date` | 0 |
| `read_answer` (champs de trajet manquants) | 0 |

La suite complète passe (1248 réussis, 5 ignorés, 16 `xfail`).

### 6. Les nouveaux tests de ce patch (positifs et négatifs)

- `test_a_later_meeting_does_not_become_the_return_date`
- `test_the_end_of_the_stay_is_the_first_date_after_the_connector`
- `test_a_date_after_the_end_of_the_stay_does_not_support_a_round_trip`
- `test_the_true_end_of_the_stay_is_still_supported_when_another_date_follows`
- `test_the_second_bound_of_the_range_is_read_exactly`
- `test_an_unreadable_second_bound_does_not_fall_back_on_the_start_date`
- `test_find_dates_still_returns_the_dates_in_order_of_appearance`

Le test de ChatGPT, `test_a_later_meeting_does_not_become_the_return_date`, y figure. **Huit** de ces tests échouent avec l'état relu (six sur la fin de séjour
et deux sur les dates illisibles), vérifié en remplaçant l'extraction relue dans un processus isolé. Les tests de contradiction de la révision précédente
et les 16 `xfail` stricts sont conservés.

---

## Pièce B : le patch séparé, en entier

```diff
--- a/Multi-Agent/coalition_travel/application/clarification.py
+++ b/Multi-Agent/coalition_travel/application/clarification.py
@@ -81,13 +81,17 @@
     r"|\b(?:don t|do not|dont) need a return\b"
 )
 # "Séjour du 17 au 21 décembre", "Vacances du X au Y": a range introduced by a stay word, and not by a
-# departure word ("voyage : départ du 3 au 5 mars" is a departure window). Its end is the return.
+# departure word ("voyage : départ du 3 au 5 mars" is a departure window). The match stops at the
+# connector (du...au, from...to, entre...et, between...and): the date that follows it is the return.
 _STAY_RANGE = re.compile(
     r"\b(?:sejour|vacances|voyage|trip|holiday|vacation|stay)\b"
     r"(?:(?!\b(?:depart\w*|part(?:ir|ons|ez|ent|s)?|leave|leaving|decoll\w*)\b)[^.;!?\n]){0,25}?"
-    r"\b(?:du|from|entre|between)\b"
-    r"(?P<span>[^.;!?\n]{0,40}?\b(?:au|to|et|and)\b[^.;!?\n]{0,40})"
+    r"(?:\bdu\b[^.;!?\n]{0,40}?\bau\b|\bfrom\b[^.;!?\n]{0,40}?\bto\b"
+    r"|\bentre\b[^.;!?\n]{0,40}?\bet\b|\bbetween\b[^.;!?\n]{0,40}?\band\b)"
 )
+_STAY_FILLER = re.compile(
+    r"[a-z ]{0,20}"
+)  # "le", "vendredi": the words between the connector and the date
 _DEPARTURE_WINDOW = ("departure_after", "departure_before")
 _RETURN_WINDOW = ("return_after", "return_before")
 _DATE_FIELDS = ("departure_after", "departure_before", "return_after", "return_before",
@@ -122,8 +126,8 @@
         return None
 
 
-def find_dates(text: str, reference_date: date) -> list[date]:
-    """Explicit calendar dates of the text, in order of appearance."""
+def _dated(text: str, reference_date: date) -> list[tuple[int, date]]:
+    """Explicit calendar dates of the text, each with the position where it starts, in order."""
     plain = normalise(text)
     found: list[tuple[int, date]] = []
     taken: list[range] = []
@@ -151,7 +155,12 @@
         else:
             year = _year_for(month, day, reference_date)
         add(match, _make(year, month, day))
-    return [value for _, value in sorted(found, key=lambda item: item[0])]
+    return sorted(found, key=lambda item: item[0])
+
+
+def find_dates(text: str, reference_date: date) -> list[date]:
+    """Explicit calendar dates of the text, in order of appearance."""
+    return [value for _, value in _dated(text, reference_date)]
 
 
 def mentions_a_date(text: str, reference_date: date) -> bool:
@@ -171,12 +180,19 @@
 
 
 def _stay_end_dates(text: str, reference_date: date) -> set[date]:
-    """The end date of each stay range of the text ("séjour du 17 au 21 décembre" gives the 21st)."""
+    """The end date of each stay range of the text ("séjour du 17 au 21 décembre" gives the 21st).
+
+    The end is the first date after the connector of the range, with at most a few words between them
+    ("le", "vendredi"). It is never the last date of a window: a later date in the same sentence, a
+    meeting for instance, is not the end of the stay.
+    """
+    plain = normalise(text)
+    dated = _dated(plain, reference_date)
     ends = set()
-    for match in _STAY_RANGE.finditer(normalise(text)):
-        found = find_dates(match.group("span"), reference_date)
-        if found:
-            ends.add(found[-1])
+    for match in _STAY_RANGE.finditer(plain):
+        following = next(((start, day) for start, day in dated if start >= match.end()), None)
+        if following and _STAY_FILLER.fullmatch(plain[match.end() : following[0]]):
+            ends.add(following[1])
     return ends
 
 
--- a/tests/test_trip_type.py
+++ b/tests/test_trip_type.py
@@ -18,6 +18,8 @@
 
 import pytest
 from coalition_travel.application.clarification import (
+    _stay_end_dates,
+    find_dates,
     find_trip_type,
     ground_draft,
     read_answer,
@@ -290,10 +292,96 @@
 def test_the_end_of_a_stay_range_supports_a_round_trip(text, departure, return_date):
     result = grounded(
         text, trip_type="round_trip", departure_after=departure, return_after=return_date
+    )
+    assert result.trip_type == "round_trip"
+
+
+# --- a later date in the same sentence is not the end of the stay (second review of 2026-12-08) -----------
+
+
+def test_a_later_meeting_does_not_become_the_return_date():
+    text = "Séjour du 17 au 21/12/2027, réunion le 24/12/2027."
+    result = grounded(
+        text, trip_type="round_trip", departure_after="2027-12-17", return_after="2027-12-24"
+    )
+    assert result.trip_type is None
+
+
+def test_the_end_of_the_stay_is_the_first_date_after_the_connector():
+    text = "Séjour du 17 au 21/12/2027, réunion le 24/12/2027."
+    assert _stay_end_dates(text, REF) == {date(2027, 12, 21)}
+
+
+LATER_DATE = [
+    "Séjour du 17 au 21/12/2027, réunion le 24/12/2027.",
+    "Séjour du 17 au 21 décembre 2027 puis réunion le 24 décembre 2027.",
+    "Séjour du 17 au 21 décembre 2027 et réunion le 24 décembre 2027.",
+    "Vacances entre le 17 et le 21 décembre 2027, réunion le 24 décembre 2027.",
+]
+
+
+@pytest.mark.parametrize("text", LATER_DATE)
+def test_a_date_after_the_end_of_the_stay_does_not_support_a_round_trip(text):
+    result = grounded(
+        text, trip_type="round_trip", departure_after="2027-12-17", return_after="2027-12-24"
     )
+    assert result.trip_type is None
+
+
+@pytest.mark.parametrize("text", LATER_DATE)
+def test_the_true_end_of_the_stay_is_still_supported_when_another_date_follows(text):
+    result = grounded(
+        text, trip_type="round_trip", departure_after="2027-12-17", return_after="2027-12-21"
+    )
     assert result.trip_type == "round_trip"
+
+
+@pytest.mark.parametrize(
+    ("text", "departure", "return_date", "supported"),
+    [
+        # a weekday between the connector and the date is allowed
+        ("Séjour du lundi 20 au vendredi 24 décembre 2027.", "2027-12-20", "2027-12-24", True),
+        # "et" does not pair with "du": two dates, not a range
+        ("Séjour du 17 décembre et du 24 décembre 2027.", "2027-12-17", "2027-12-24", False),
+        # the date is too far from the connector to be the second bound of the range
+        (
+            "Séjour du 17 au dîner de gala, avec fête le 24 décembre 2027.",
+            "2027-12-17",
+            "2027-12-24",
+            False,
+        ),
+    ],
+)
+def test_the_second_bound_of_the_range_is_read_exactly(text, departure, return_date, supported):
+    result = grounded(
+        text, trip_type="round_trip", departure_after=departure, return_after=return_date
+    )
+    assert (result.trip_type == "round_trip") is supported
 
 
+@pytest.mark.parametrize(
+    "text",
+    [
+        # real shape of train-0980: "7th of October" is not a date that find_dates reads
+        "Cracovie Sétif. Vacation from 24 Sep 2027 to 7th of October 2027.",
+        # the second bound is not a date at all
+        "Cracovie Sétif. Séjour du 24 septembre 2027 au dimanche suivant.",
+    ],
+)
+def test_an_unreadable_second_bound_does_not_fall_back_on_the_start_date(text):
+    """The reviewed extraction took the last date it found, here the START of the stay, as its end."""
+    assert _stay_end_dates(text, REF) == set()
+    result = grounded(
+        text, trip_type="round_trip", departure_after="2027-09-24", return_after="2027-09-24"
+    )
+    assert result.trip_type is None
+
+
+def test_find_dates_still_returns_the_dates_in_order_of_appearance():
+    text = "Retour le 5 mars 2028, départ le 2028-03-01 et le 3/3/28."
+    assert find_dates(text, REF) == [date(2028, 3, 5), date(2028, 3, 1), date(2028, 3, 3)]
+
+
 @pytest.mark.xfail(
     strict=True, reason="known limit: find_dates does not read month-first English dates"
 )
```

---

## Pièce A : le correctif de provenance (head_count), en entier

```diff
--- a/Multi-Agent/coalition_travel/application/head_count.py
+++ b/Multi-Agent/coalition_travel/application/head_count.py
@@ -346,8 +346,17 @@
 
 
 def profile_sizes_written(draft: TravelRequestDraft, text: str) -> bool:
-    """Does the text write the size of every profile (each size as often as it is needed)?"""
-    if not draft.profiles:
+    """Does the text write the size of every profile (each size as often as it is needed)?
+
+    At least two profiles are needed. A single profile is the whole group: its size is the total the
+    model gave, so a number in the text that happens to equal it ("Roughly 8", one side of a
+    contradiction, the size of a subgroup) would let the model vouch for its own total.
+
+    Known limit: this counts the numbers the text writes, not the numbers attached to the groups, so
+    "2 chambres et 3 valises" still counts as the sizes 2 and 3 (pinned by an xfail test). An extra
+    question is preferred to an unjustified confirmation; replacing the count is the next step.
+    """
+    if len(draft.profiles) < 2:
         return False
     written = written_counts(text)
     sizes = Counter(profile.traveller_count for profile in draft.profiles)
@@ -358,8 +367,8 @@
     """Origin of the head count of a draft, given the original text of the request.
 
     ``None`` when the draft holds no total. ``explicit`` / ``derived``: the text says it (a marker, a
-    sum, an idiom, or the sizes of all the profiles that add up to it). ``model_only``: nothing in the
-    text corroborates the number, or the text says another one.
+    sum, an idiom, or the sizes of two or more profiles that add up to it). ``model_only``: nothing
+    in the text corroborates the number, or the text says another one.
     """
     total = draft.travellers
     if total is None:
--- a/tests/test_head_count.py
+++ b/tests/test_head_count.py
@@ -257,8 +257,80 @@
     ]
     request = draft({**BASE, "travellers": 3, "profiles": profiles})
     assert travellers_provenance(request, "un d'entre nous et 2 autres") == "model_only"
+
 
+# --- a profile cannot vouch for the total it belongs to (review of 2026-12-08) -----------------------
 
+
+def one_group(total):
+    """The shape a model gives when it puts the whole group in a single profile."""
+    profile = {"profile_id": "groupe", "traveller_count": total}
+    return draft({**BASE, "travellers": total, "profiles": [profile]})
+
+
+@pytest.mark.parametrize(
+    ("text", "total"),
+    [
+        ("Roughly 8 travellers. Up to 100 euros each.", 8),  # approximate: the reader abstains
+        ("Il y a 2 personnes qui voyagent. Le groupe compte 4 personnes.", 2),  # a contradiction
+        ("8 d'entre nous veulent un vol direct.", 8),  # the size of a subgroup, taken for the group
+        ("Nous serons 8 ou 9 personnes.", 8),  # two possible totals
+    ],
+)
+def test_a_single_profile_cannot_vouch_for_its_own_total(text, total):
+    request = one_group(total)
+    assert read_total(text).value is None  # nothing in the text says the total
+    assert not profile_sizes_written(request, text)
+    assert travellers_provenance(request, text) == "model_only"
+
+
+def test_two_profiles_whose_sizes_the_text_writes_still_corroborate_their_sum():
+    profiles = [
+        {"profile_id": "a", "traveller_count": 5},
+        {"profile_id": "b", "traveller_count": 2},
+    ]
+    request = draft({**BASE, "travellers": 7, "profiles": profiles})
+    text = "5 personnes : sans Orvalis. 2 personnes : sans Northstar."
+    assert read_total(text).value is None  # the reader alone does not say 7
+    assert profile_sizes_written(request, text)
+    assert travellers_provenance(request, text) == "derived"
+
+
+@pytest.mark.parametrize(
+    "text",
+    [
+        "Tokyo, 2 nuits puis 3 jours sur place.",
+        "Tokyo, 2 € puis 3 euros.",
+        "Vol à 2 heures, retour à 3 h.",
+        "Tokyo, départ le 2 mars, retour le 3 avril.",
+    ],
+)
+def test_sizes_written_as_durations_amounts_hours_or_dates_do_not_count(text):
+    profiles = [
+        {"profile_id": "a", "traveller_count": 2},
+        {"profile_id": "b", "traveller_count": 3},
+    ]
+    request = draft({**BASE, "travellers": 5, "profiles": profiles})
+    assert not profile_sizes_written(request, text)
+    assert travellers_provenance(request, text) == "model_only"
+
+
+@pytest.mark.xfail(
+    strict=True,
+    reason="known limit: the count of numbers does not look at what a number counts; the next "
+    "step attaches the sizes to the groups",
+)
+def test_sizes_written_for_other_things_should_not_count():
+    profiles = [
+        {"profile_id": "a", "traveller_count": 2},
+        {"profile_id": "b", "traveller_count": 3},
+    ]
+    request = draft({**BASE, "travellers": 5, "profiles": profiles})
+    assert travellers_provenance(request, "Tokyo, il nous faut 2 chambres et 3 valises.") == (
+        "model_only"
+    )
+
+
 # --- a profile is a subgroup: it is completed, never overwritten ---------------------------------------
 
 PARTIAL = {
@@ -473,6 +545,16 @@
     assert "Je n'ai pas trouvé" not in stderr(command)
 
 
+def test_a_single_group_profile_does_not_hide_a_total_only_the_model_gave():
+    group = [{"profile_id": "groupe", "traveller_count": 8}]
+    model = {**ROUTE, "travellers": 8, "profiles": group}
+    text = "Roughly 8 travellers, from Lyon to Alger, 500 € par personne."
+    result, command = loop(text, [ROUND_1, ROUND_2, "o"], Scripted(model))
+    assert isinstance(result, TravelRequestDraft), stderr(command)
+    assert "(proposition : 8)" in stderr(command)  # asked back: the profile does not corroborate it
+    assert command.summary_notes == {}  # the person said it
+
+
 def test_a_partial_profile_is_completed_in_the_real_loop_and_keeps_its_constraint():
     model = {
         **ROUTE,
@@ -562,3 +644,16 @@
     code, _, err = command_run(monkeypatch, model, "Nous sommes 8 pour Tokyo")
     assert code == 0, err
     assert "- voyageurs : 8\n" in err
+
+
+def test_yes_stops_when_only_a_single_group_profile_corroborates_the_total(monkeypatch):
+    group = [{"profile_id": "groupe", "traveller_count": 8}]
+    model = {**TOKYO, "travellers": 8, "profiles": group}
+    code, out, err = command_run(monkeypatch, model, "Tokyo, roughly 8 travellers")
+    document = json.loads(out)
+    assert code == validate_status_document(document) == 2
+    assert (document["status"], document["missing_fields"]) == (
+        "needs_clarification",
+        ["travellers"],
+    )
+    assert "Demande comprise" not in err
```
