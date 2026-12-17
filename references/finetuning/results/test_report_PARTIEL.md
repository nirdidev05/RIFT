# Jeu de test figé : rapport de confirmation

Protocole : `EVALUATION_PROTOCOL_TEST.md` (SHA-256 `d9cb95f67b1073ea…`), fixé avant la première sortie.

Exécution du modèle ajusté : **PARTIEL : 16/20 blocs** ; jeu `a9cea80cc8e8…`. Chiffre décisif : **221 exemples jamais vus** ; les 240 mesurés sont rapportés à côté.

## Verdict : **confirmé avec réserve**

> Ce verdict est **provisoire** : tous les blocs ne sont pas faits. Il n'est pas celui du protocole tant que l'exécution n'est pas terminée.

| Critère | Valeur | Seuil | Satisfait |
|---|---|---|---|
| C1 | 181/221 | ≥ 0,80 | oui |
| C4 | 1 | ≤ 4 | oui |
| C2 | non évalué |  | non évalué |
| C3 | non évalué |  | non évalué |
| C5 | non évalué |  | non évalué |

## Chiffre décisif (exemples jamais vus) : 221 exemples, modèle ajusté

- **Réponse entièrement juste** : 181 / 221 = 81.9 % (Wilson 95 % : 76.3 – 86.4 %)
- avec l'ancrage déterministe (S5, lecteur figé) : 181 / 221
- statut juste : 211 / 221 ; fausses clarifications : 3 ; profils justes : 217 / 221
- appels en échec : 1 {'StructuredOutputError': 1}
- nombre de voyageurs : {'correct': 215, 'omitted': 1, 'invented': 1, 'wrong': 3, 'failed': 1}
- latence (indicative, machine très chargée) : médiane 13.3 s, p95 24.9 s

| Champ | Justes | Exactitude | Wilson 95 % |
|---|---|---|---|
| `destination` | 219 / 221 | 99.1 % | 96.8 – 99.8 % |
| `travellers` | 215 / 221 | 97.3 % | 94.2 – 98.7 % |
| `budget_per_person` | 220 / 221 | 99.5 % | 97.5 – 99.9 % |
| `indicative_budget_per_person` | 219 / 221 | 99.1 % | 96.8 – 99.8 % |
| `currency` | 220 / 221 | 99.5 % | 97.5 – 99.9 % |
| `departure_after` | 201 / 221 | 91.0 % | 86.4 – 94.1 % |
| `arrival_before` | 219 / 221 | 99.1 % | 96.8 – 99.8 % |
| `direct_flight` | 220 / 221 | 99.5 % | 97.5 – 99.9 % |
| `excluded_suppliers` | 219 / 221 | 99.1 % | 96.8 – 99.8 % |
| `profiles` | 217 / 221 | 98.2 % | 95.4 – 99.3 % |
| `origin` | 220 / 221 | 99.5 % | 97.5 – 99.9 % |
| `trip_type` | 218 / 221 | 98.6 % | 96.1 – 99.5 % |
| `departure_before` | 198 / 221 | 89.6 % | 84.9 – 93.0 % |
| `return_after` | 216 / 221 | 97.7 % | 94.8 – 99.0 % |
| `return_before` | 213 / 221 | 96.4 % | 93.0 – 98.2 % |

| Famille de cas (descriptif) | Exacts | Wilson 95 % |
|---|---|---|
| a | 40 / 48 | 70 – 91 % |
| b | 19 / 21 | 71 – 97 % |
| d | 32 / 42 | 61 – 87 % |
| l | 25 / 28 | 73 – 96 % |
| p | 22 / 28 | 60 – 90 % |
| pref | 12 / 14 | 60 – 96 % |
| v | 31 / 40 | 62 – 88 % |

## Tous les exemples mesurés : 240 exemples, modèle ajusté

- **Réponse entièrement juste** : 195 / 240 = 81.2 % (Wilson 95 % : 75.8 – 85.7 %)
- avec l'ancrage déterministe (S5, lecteur figé) : 194 / 240
- statut juste : 228 / 240 ; fausses clarifications : 4 ; profils justes : 236 / 240
- appels en échec : 1 {'StructuredOutputError': 1}
- nombre de voyageurs : {'correct': 233, 'omitted': 1, 'invented': 2, 'wrong': 3, 'failed': 1}
- latence (indicative, machine très chargée) : médiane 13.2 s, p95 24.1 s

## Exemples déjà utilisés (« brûlés ») : 19 exemples, modèle ajusté

- **Réponse entièrement juste** : 14 / 19 = 73.7 % (Wilson 95 % : 51.2 – 88.2 %)
- avec l'ancrage déterministe (S5, lecteur figé) : 13 / 19
- statut juste : 17 / 19 ; fausses clarifications : 1 ; profils justes : 19 / 19
- appels en échec : 0 
- nombre de voyageurs : {'correct': 18, 'omitted': 0, 'invented': 1, 'wrong': 0, 'failed': 0}
- latence (indicative, machine très chargée) : médiane 10.1 s, p95 20.5 s

## Modèle de base

**Non mesuré sur ce jeu** : les critères C2, C3 et C5 ne sont pas évalués ; la référence de la validation (0 / 150) ne s'y substitue pas.

## Validation (déjà vue pendant le développement) et test, côte à côte

| | Validation | Test (exemples jamais vus) |
|---|---|---|
| exemples | 150 | 221 |
| réponse entièrement juste | 133 (88.7 %) | 181 (81.9 %) |
| avec ancrage (S5) | 133 | 181 |
| nombre de voyageurs juste | 144 / 150 | 215 / 221 |

La validation a servi à choisir, régler et auditer ; le test, non. Les écarts de taille (150 contre 280) et de population interdisent de lire cette comparaison comme un classement.

## Exemples représentatifs (pour rapporter, jamais pour corriger)

### `test-0007` (b_vague) : juste

> Bonjour, j'ai besoin d'aide pour un voyage. En partance de Kuala Lumpur vers Porto. Pas de retour après le 27/03/2028. Aller et retour inclus. Départ prévu le jeudi 17 février. Nous cherchons les meilleurs tarifs. On part à six. Je ne tiens pas particulièrement au vol direct.


### `test-0016` (b_foreign) : juste

> En partance de Marrakech vers Alger. Départ souhaité : 31 juillet 2028. 200 $ par personne. On sera 7. Pas besoin que ce soit direct. Aller et retour inclus.


### `test-0019` (b_pp) : juste

> J'ai une demande de voyage. Pas besoin que ce soit direct. Nous partons après-demain. Retour souhaité : 3 mars. Gdansk-Marseille. On voudrait un aller et retour. Budget maximum : 520 eur par voyageur. Surtout pas Polaris. Douze cousins. Dites-moi ce que vous trouvez.


### `test-0020` (l_route_formats) : faux

> J'ai une demande de voyage. On sera 2. En partance de Gdansk vers Reykjavik. On ne prendra pas de vol avec correspondance. Budget maximum : 150,00 euros par voyageur. On ne peut pas partir après le 25 avril.

- `departure_before` : attendu `2029-04-25`, obtenu `2028-04-25`

### `test-0027` (p_budget_split) : faux

> J'ai une demande de voyage. Besoin de voyager de Tamanrasset à Bologne. On voudrait un aller et retour. 4 collègues à 400 euros max chacun, 2 stagiaires à 180 eur max chacun. On ne peut pas rentrer après le 5 déc. 2028. Direct de préférence, sans que ce soit obligatoire. Surtout pas Atlas Jet ni Sky-Lark. Plutôt un départ en octobre 2028.

- `return_before` : attendu `2028-12-05`, obtenu `2028-12-04`

### `test-0031` (d_relative) : faux

> Besoin de voyager de Porto à Nairobi. Aller et retour inclus. Pas plus de 500 euros par personne. Départ pour après-demain. Une famille de cinq, on part ensemble. Pour trois nuits sur place. Pas besoin que ce soit direct. Dites-moi ce que vous trouvez.

- `return_after` : attendu `2027-01-02`, obtenu `2027-01-03`
- `return_before` : attendu `2027-01-02`, obtenu `2027-01-03`

### `test-0037` (d_impossible) : faux

> J'ai une demande de voyage. En partance d'Amman vers Alger. On part à 2. Surtout pas Atlas Jet. Aller et retour inclus. Direct de préférence, sans que ce soit obligatoire. Retour prévu le 30 octobre. Pas plus de 500 EUR par personne. Départ souhaité : 30/02/2027. Dites-moi ce que vous trouvez.

- `destination` : attendu `Alger`, obtenu `None`
- `travellers` : attendu `2`, obtenu `None`
- `budget_per_person` : attendu `500`, obtenu `None`
- `indicative_budget_per_person` : attendu `None`, obtenu `None`
- `currency` : attendu `EUR`, obtenu `None`
- `departure_after` : attendu `None`, obtenu `None`
- `arrival_before` : attendu `None`, obtenu `None`
- `direct_flight` : attendu `preferred`, obtenu `None`
- `excluded_suppliers` : attendu `['Atlas Jet']`, obtenu `None`
- `profiles` : attendu `[]`, obtenu `None`
- `origin` : attendu `Amman`, obtenu `None`
- `trip_type` : attendu `round_trip`, obtenu `None`
- `departure_before` : attendu `None`, obtenu `None`
- `return_after` : attendu `2028-10-30`, obtenu `None`
- `return_before` : attendu `2028-10-30`, obtenu `None`
- appel en échec : `StructuredOutputError`

### `test-0041` (a_missing_one) : faux

> Au départ de Nairobi. On sera 2. Budget maximum : 205,00 euros par voyageur. Autre précision : retour prévu le 2028-09-12. Aller et retour inclus. Départ prévu le 26/08.

- `destination` : attendu `None`, obtenu `Nairobi`

### `test-0043` (a_neg_direct) : faux

> Bonjour, j'ai besoin d'aide pour un voyage. En partance de Batna vers Marrakech. On n'a pas besoin du retour. Pas plus de 400 eur par personne. On part à 4. Je ne veux pas de vol avec escale. Plutôt samedi prochain pour partir.

- `departure_after` : attendu `2028-05-20`, obtenu `2028-05-16`
- `departure_before` : attendu `2028-05-20`, obtenu `2028-05-16`

### `test-0049` (v_arith) : faux

> Séville-Limoges. Aller et retour inclus. Plutôt vendredi prochain pour partir. Pas plus de 120,50 eur par personne. Retour souhaité : 15 mai 2027. Il y a 4 adultes et 2 enfants dans le groupe, les enfants ont 13 et 12 ans. Et je ne veux pas de vol avec escale.

- `departure_after` : attendu `2027-04-30`, obtenu `None`
- `departure_before` : attendu `2027-04-30`, obtenu `None`

### `test-0051` (a_neg_direct) : faux

> Mon père et moi, on part ensemble. Nous partons la semaine prochaine. Budget maximum : 250 € par voyageur. On n'a pas besoin du retour. Besoin de voyager de Limoges à Tamanrasset. Je ne tiens pas particulièrement au vol direct.

- `departure_after` : attendu `2028-01-03`, obtenu `2028-01-04`
- `departure_before` : attendu `2028-01-09`, obtenu `2028-01-10`

## Toutes les erreurs du chiffre décisif (40)

| Identifiant | Cas | Champs faux |
|---|---|---|
| `test-0020` | l_route_formats | departure_before |
| `test-0027` | p_budget_split | return_before |
| `test-0031` | d_relative | return_after, return_before |
| `test-0037` | d_impossible | arrival_before, budget_per_person, currency, departure_after, departure_before, destination, direct_flight, excluded_suppliers, indicative_budget_per_person, origin, profiles, return_after, return_before, travellers, trip_type |
| `test-0041` | a_missing_one | destination |
| `test-0043` | a_neg_direct | departure_after, departure_before |
| `test-0049` | v_arith | departure_after, departure_before |
| `test-0051` | a_neg_direct | departure_after, departure_before |
| `test-0056` | a_missing_one | departure_after, departure_before, return_after, return_before |
| `test-0057` | d_open | departure_before |
| `test-0060` | d_relative | departure_after, departure_before |
| `test-0063` | l_alias_code | departure_after, departure_before |
| `test-0065` | v_singular | departure_after, departure_before |
| `test-0082` | d_impossible | departure_after, departure_before |
| `test-0093` | a_contradiction | trip_type |
| `test-0106` | d_month | departure_after, departure_before, return_after, return_before |
| `test-0107` | v_correction | departure_after, departure_before |
| `test-0109` | p_supplier_split | profiles, travellers |
| `test-0112` | pref_suppliers | departure_after, departure_before |
| `test-0113` | p_same_needs | travellers |
| `test-0114` | v_distractor | return_before, trip_type |
| `test-0115` | d_month | departure_after, departure_before |
| `test-0123` | v_distractor | departure_before |
| `test-0124` | p_three_groups | departure_after, departure_before |
| `test-0126` | p_supplier_split | excluded_suppliers |
| `test-0136` | d_fuzzy | departure_after, departure_before |
| `test-0138` | d_open | departure_before |
| `test-0141` | l_destination_missing | departure_after, departure_before |
| `test-0143` | v_oor | travellers |
| `test-0147` | v_approx | departure_after, departure_before, return_after |
| `test-0150` | a_unsupported | profiles |
| `test-0166` | b_approx | return_before |
| `test-0174` | p_date_override | arrival_before, profiles |
| `test-0182` | d_open | return_before |
| `test-0189` | v_group | travellers |
| `test-0211` | pref_direct | departure_after, departure_before |
| `test-0218` | b_absent | departure_after, departure_before |
| `test-0220` | a_neg_place | departure_after |
| `test-0229` | a_contradiction | indicative_budget_per_person |
| `test-0230` | v_idiom | travellers |

## Limites

Mêmes limites que le protocole : un seul générateur de cas pour l'entraînement, la validation et le test ; une seule graine d'entraînement ; extraction brute (la chaîne livrée ajoute l'ancrage, des règles et des questions) ; latences dépendantes d'une machine très chargée, tournant sur batterie.
