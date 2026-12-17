# Comparaison appariée : modèle de base contre modèle ajusté

Jeu : `data/finetuning/v0.2.1/eval_validation.jsonl` (SHA-256 `d35f46fcc11b…`), 150 exemples. Base : `qwen2.5:7b`. Ajusté : `qwen2.5-7b-coalition-s0` (digest `bb3ac2b926d0…`, blocs 10/10, 0 exemple(s) rejoué(s)). Protocole `887356f3b57b…`.

Intégrité : les agrégats écrits par l'évaluateur sont retrouvés à l'identique à partir des exemples dans tous les fichiers (base 1, ajusté 10).

## 1. Mesure principale : réponse entièrement juste (15 champs)

| | Exacts | Taux | Wilson 95 % |
|---|---:|---:|---|
| Base | 0 / 150 | 0,00 | 0,00 à 0,02 |
| Ajusté | 133 / 150 | 0,89 | 0,83 à 0,93 |

Paires discordantes : base seule juste **0**, ajusté seul juste **133**. McNemar exact bilatéral : p = < 0,0001. Différence (ajusté − base) = 0,89, IC à 95 % par rééchantillonnage apparié : 0,83 à 0,93.

## 2. Règle de décision du protocole

| | Critère | Valeur | Satisfait |
|---|---|---|---|
| R1 | exact ajusté ≥ 0,80, p < 0,05, borne basse de l'IC > 0 | 133 / 150 ; p = < 0,0001 ; borne basse 0,83 | **OUI** |
| R2 | aucun champ ne perd plus de 3 exemples | pire : `currency` (+1 exemples) | **OUI** |
| R3 | appels en échec ajusté ≤ base | 2 contre 3 | **OUI** |
| R4 | aucun des 9 cas réels ne régresse | régressions : aucune ; entièrement justes : base 0, ajusté 8 | **OUI** |
| R5 | effectifs faux ou inventés, ajusté ≤ base | 4 contre 3 | **NON** |

Le protocole précise que R1 seul ne suffit pas : si un des autres critères échoue, le résultat est « justifié avec réserve » et se discute cas par cas.

## 3. Champ par champ (extraction brute)

| Champ | Base | Ajusté | Base seule juste | Ajusté seul juste | p McNemar | p Holm |
|---|---:|---:|---:|---:|---:|---:|
| `destination` | 0,94 | 0,99 | 2 | 9 | 0,0654 | 0,2617 |
| `travellers` | 0,23 | 0,96 | 0 | 109 | < 0,0001 | < 0,0001 |
| `budget_per_person` | 0,95 | 0,99 | 2 | 7 | 0,1797 | 0,3594 |
| `indicative_budget_per_person` | 0,89 | 0,99 | 1 | 15 | 0,0005 | 0,0031 |
| `currency` | 0,98 | 0,99 | 2 | 3 | 1,0000 | 1,0000 |
| `departure_after` | 0,65 | 0,94 | 1 | 44 | < 0,0001 | < 0,0001 |
| `arrival_before` | 0,54 | 0,99 | 1 | 68 | < 0,0001 | < 0,0001 |
| `direct_flight` | 0,33 | 0,99 | 0 | 99 | < 0,0001 | < 0,0001 |
| `excluded_suppliers` | 0,92 | 0,97 | 2 | 9 | 0,0654 | 0,2617 |
| `profiles` | 0,08 | 0,98 | 0 | 135 | < 0,0001 | < 0,0001 |
| `origin` | 0,89 | 0,98 | 2 | 15 | 0,0023 | 0,0117 |
| `trip_type` | 0,74 | 0,98 | 2 | 38 | < 0,0001 | < 0,0001 |
| `departure_before` | 0,36 | 0,93 | 4 | 90 | < 0,0001 | < 0,0001 |
| `return_after` | 0,70 | 0,97 | 1 | 42 | < 0,0001 | < 0,0001 |
| `return_before` | 0,61 | 0,97 | 1 | 55 | < 0,0001 | < 0,0001 |

Profils exacts : base 12, ajusté 147 (sur 150). Statut exact : base 84 / 150, ajusté 144 / 150. Fausses clarifications (attendu `ready`, prédit `needs_clarification`) : base 58, ajusté 1 sur 61.

## 4. Effectif de voyageurs

| | Juste | Omis | Inventé | Faux | Échec d'appel |
|---|---:|---:|---:|---:|---:|
| base | 35 | 109 | 3 | 0 | 3 |
| tuned | 144 | 0 | 2 | 2 | 2 |

Appels en échec : base {'StructuredOutputError': 3}, ajusté {'StructuredOutputError': 2}.

## 5. Par famille de cas (descriptif)

| Famille | Exemples | Base exacts | Ajusté exacts | Wilson 95 % de l'ajusté |
|---|---:|---:|---:|---|
| `a` | 30 | 0 | 27 | 0,74 à 0,97 |
| `b` | 14 | 0 | 14 | 0,78 à 1,00 |
| `d` | 30 | 0 | 28 | 0,79 à 0,98 |
| `l` | 16 | 0 | 13 | 0,57 à 0,93 |
| `p` | 19 | 0 | 14 | 0,51 à 0,88 |
| `pref` | 11 | 0 | 11 | 0,74 à 1,00 |
| `v` | 30 | 0 | 26 | 0,70 à 0,95 |

## 6. Avec la couche d'ancrage de production (S5, calculé hors ligne)

`ground_draft` appliqué aux sorties brutes. Base : 0 / 150 exacts (brut 0). Ajusté : 126 / 150 (brut 133). Paires discordantes 0 / 126, McNemar p = < 0,0001, différence 0,84 (IC 95 % 0,78 à 0,89). Statut exact : base 89, ajusté 137. Code utilisé : `clarification.py` ebeec7e770cc…, `head_count.py` eb6d74ceea22….

| Champ | Base ancrée | Ajusté ancré | p Holm |
|---|---:|---:|---:|
| `destination` | 0,94 | 0,99 | 0,3271 |
| `travellers` | 0,75 | 0,96 | < 0,0001 |
| `budget_per_person` | 0,95 | 0,99 | 0,5391 |
| `indicative_budget_per_person` | 0,91 | 0,99 | 0,0205 |
| `currency` | 0,98 | 0,99 | 1,0000 |
| `departure_after` | 0,69 | 0,95 | < 0,0001 |
| `arrival_before` | 0,54 | 0,99 | < 0,0001 |
| `direct_flight` | 0,33 | 0,99 | < 0,0001 |
| `excluded_suppliers` | 0,92 | 0,97 | 0,3271 |
| `profiles` | 0,08 | 0,98 | < 0,0001 |
| `origin` | 0,89 | 0,98 | 0,0164 |
| `trip_type` | 0,89 | 0,91 | 0,9062 |
| `departure_before` | 0,37 | 0,94 | < 0,0001 |
| `return_after` | 0,70 | 0,97 | < 0,0001 |
| `return_before` | 0,61 | 0,97 | < 0,0001 |

## 7. Contrôles de validité

- X2, reproductibilité du modèle de base (bloc 1) : 15 exemples, brouillons différents : aucun. Règle respectée : **OUI**.
- X1, échantillonnage fixé (bloc 1) : 15 exemples, brouillons différents : aucun. Règle respectée : **OUI**.

## 8. Cas réels (R4)

| Cas | Champs justes base | Champs justes ajusté |
|---|---:|---:|
| `real-01-terminal-user-sentence` | 10 / 15 | 15 / 15 |
| `real-02-review-example` | 8 / 15 | 15 / 15 |
| `real-03-reference-sentence` | 8 / 15 | 15 / 15 |
| `real-04-audit-case-a` | 8 / 15 | 15 / 15 |
| `real-05-audit-answer-a` | 9 / 15 | 15 / 15 |
| `real-06-audit-case-b` | 0 / 15 | 0 / 15 |
| `real-07-audit-answer-b` | 0 / 15 | 15 / 15 |
| `real-08-demo-clarification-first-turn` | 12 / 15 | 15 / 15 |
| `real-09-demo-clarification-answer` | 0 / 15 | 15 / 15 |

## 9. Exemples non exacts du modèle ajusté (17)

- `val-0023` (l_alias_code) : departure_after : attendu "2027-07-05", obtenu "2027-06-30"; departure_before : attendu "2027-07-05", obtenu "2027-06-30"
- `val-0031` (v_idiom) : travellers : attendu 4, obtenu 5
- `val-0035` (v_digit) : origin : attendu "Nice", obtenu null
- `val-0041` (v_oor) : travellers : attendu null, obtenu 2
- `val-0045` (a_contradiction) : travellers : attendu null, obtenu 4
- `val-0046` (a_either_or) : departure_before : attendu "2027-09-26", obtenu "2027-09-19"
- `val-0047` (p_remainder) : departure_after : attendu "2028-03-27", obtenu "2028-04-06"; departure_before : attendu "2028-03-27", obtenu "2028-04-06"
- `val-0055` (l_negated) : excluded_suppliers : attendu [], obtenu ["Strasbourg"]
- `val-0076` (p_supplier_split) : travellers : attendu 7, obtenu 5; departure_after : attendu "2027-11-02", obtenu "2027-10-31"; excluded_suppliers : attendu [], obtenu ["Orvalis"]; profiles : attendu [{"profile_id": "groupe-1", "traveller_count": 5, "budget_per_person": null, "departure_after": null, "arrival_before": null, "direct_flight": null, "excluded_suppliers": ["Orvalis"], "departure_before": null, "return_after": null, "return_before": null}, {"profile_id": "groupe-2", "traveller_count": 2, "budget_per_person": null, "departure_after": null, "arrival_before": null, "direct_flight": null, "excluded_suppliers": ["Northstar"], "departure_before": null, "return_after": null, "return_before": null}], obtenu [{"profile_id": "groupe-1", "traveller_count": 2, "budget_per_person": null, "departure_after": null, "arrival_before": null, "direct_flight": null, "excluded_suppliers": ["Northstar"], "departure_before": null, "return_after": null, "return_before": null}, {"profile_id": "groupe-2", "traveller_count": 3, "budget_per_person": null, "departure_after": null, "arrival_before": null, "direct_flight": null, "excluded_suppliers": null, "departure_before": null, "return_after": null, "return_before": null}]; departure_before : attendu "2027-11-02", obtenu "2027-10-31"
- `val-0095` (d_impossible) : departure_after : attendu null, obtenu "2027-04-30"; departure_before : attendu null, obtenu "2027-04-30"
- `val-0099` (p_families_same) [échec : StructuredOutputError] : destination : attendu "Strasbourg", obtenu null; travellers : attendu 14, obtenu null; budget_per_person : attendu 1245, obtenu null; indicative_budget_per_person : attendu null, obtenu null; currency : attendu "EUR", obtenu null; departure_after : attendu "2028-09-05", obtenu null; arrival_before : attendu "2028-09-07", obtenu null; direct_flight : attendu "any", obtenu null; excluded_suppliers : attendu [], obtenu null; profiles : attendu [], obtenu null; origin : attendu "Marseille", obtenu null; trip_type : attendu "round_trip", obtenu null; departure_before : attendu "2028-09-05", obtenu null; return_after : attendu "2028-09-07", obtenu null; return_before : attendu "2028-09-07", obtenu null
- `val-0110` (v_dont) : departure_after : attendu "2028-03-20", obtenu "2028-03-21"; departure_before : attendu "2028-03-20", obtenu "2028-03-21"
- `val-0115` (l_correction) : departure_after : attendu null, obtenu "2028-02-28"; departure_before : attendu null, obtenu "2028-02-29"; return_after : attendu "2027-12-22", obtenu "2028-12-22"; return_before : attendu "2027-12-22", obtenu "2028-12-22"
- `val-0117` (p_budget_split) [échec : StructuredOutputError] : destination : attendu "Vienne", obtenu null; travellers : attendu 4, obtenu null; budget_per_person : attendu null, obtenu null; indicative_budget_per_person : attendu null, obtenu null; currency : attendu "EUR", obtenu null; departure_after : attendu "2028-06-01", obtenu null; arrival_before : attendu null, obtenu null; direct_flight : attendu "required", obtenu null; excluded_suppliers : attendu [], obtenu null; profiles : attendu [{"profile_id": "collegues", "traveller_count": 2, "budget_per_person": 400, "departure_after": null, "arrival_before": null, "direct_flight": null, "excluded_suppliers": null, "departure_before": null, "return_after": null, "return_before": null}, {"profile_id": "stagiaires", "traveller_count": 2, "budget_per_person": 120, "departure_after": null, "arrival_before": null, "direct_flight": null, "excluded_suppliers": null, "departure_before": null, "return_after": null, "return_before": null}], obtenu null; origin : attendu "Lyon", obtenu null; trip_type : attendu "round_trip", obtenu null; departure_before : attendu "2028-06-30", obtenu null; return_after : attendu "2028-07-03", obtenu null; return_before : attendu "2028-07-05", obtenu null
- `val-0121` (a_contradiction) : trip_type : attendu null, obtenu "round_trip"
- `val-0127` (p_supplier_split) : excluded_suppliers : attendu [], obtenu ["Mistral Jet"]
- `val-0149` (d_duration) : departure_after : attendu "2028-06-15", obtenu "2027-06-15"; departure_before : attendu "2028-06-15", obtenu "2027-06-15"; return_after : attendu "2028-06-18", obtenu "2027-06-18"; return_before : attendu "2028-06-18", obtenu "2027-06-18"
