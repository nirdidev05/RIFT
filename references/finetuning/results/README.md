# Mesures du modèle de base (non entraîné)

> **Historique pour les trois premiers fichiers.** Ils datent du prompt `travel-request-extraction-v2`. Le contrat
> est passé en v3 le 2026-12-04 (champ `indicative_budget_per_person`). **La référence est maintenant
> `baseline_validation_v0.2.1_qwen2.5-7b_seed0.json`** (prompt v3, jeu figé 0.2.1, dernière section).

`qwen2.5:7b` via Ollama, température 0, graine 0, prompt `travel-request-extraction-v2`, transport
`all-keys-required-v1`, évaluateur existant (`coalition-travel-eval`) : extraction brute, sans la
couche d'ancrage. Mesuré le 2026-12-04 sur un Mac M1.

| Fichier | Contenu |
|---|---|
| `baseline_qwen2.5-7b_regression_real_failures.json` | les 9 phrases réelles de `regression_real_failures.jsonl` |
| `baseline_qwen2.5-7b_test_sample20.json` | 20 exemples du test (4 par catégorie) |
| `baseline_test20_ids.jsonl` | ces 20 exemples (texte, étiquette, statut) : l'ensemble exact mesuré |

Reproduire :

```bash
coalition-travel-eval --dataset data/finetuning/v0.2.0/regression_real_failures.jsonl \
  --model qwen2.5:7b --timeout 300 --seed 0 --output /tmp/regression.json
coalition-travel-eval --dataset finetuning/results/baseline_test20_ids.jsonl \
  --model qwen2.5:7b --timeout 300 --seed 0 --output /tmp/test20.json
```

À savoir :

- **Petits échantillons** (9 et 20) : des ordres de grandeur, pas un classement.
- **Les 20 exemples du test sont « brûlés »** : ils ont servi à diagnostiquer le jeu (un trajet
  ambigu a été corrigé à cette occasion). À exclure du chiffrage final du test.
- **Identifiants renumérotés** après la reconstruction qui applique P-B5 : `test-0006` est devenu
  `test-0173`, `test-0007` est devenu `test-0269` et `test-0016` est devenu `test-0006`. Les
  textes, étiquettes et statuts des 20 exemples sont identiques (vérifié), donc les mesures
  restent valables.

## Référence actuelle : `qwen2.5:7b` sur la validation figée 0.2.1 (prompt v3)

`baseline_validation_v0.2.1_qwen2.5-7b_seed0.json` : 150 exemples de `data/finetuning/v0.2.1/eval_validation.jsonl`
(SHA-256 `d35f46fc…c7804`, celui de `finetuning/dataset_freeze.json`), `qwen2.5:7b` (digest `845dbda0ea48`),
température 0, graine 0, délai 300 s, prompt `travel-request-extraction-v3`, extraction brute (sans la couche
d'ancrage). Mesuré du 2026-12-07 17 h 18 au 2026-12-08 13 h 31 sur le Mac.

| Mesure | Valeur |
|---|---|
| Réponse entièrement juste | **0 / 150** |
| Profils exacts (`profile_exact_match`) | 0,08 |
| Champs les plus faibles | `profiles` 0,08 ; `travellers` 0,23 ; `direct_flight` 0,33 ; `departure_before` 0,36 ; `arrival_before` 0,54 ; `return_before` 0,61 ; `departure_after` 0,65 |
| Champs corrects | `budget_per_person` 0,95 ; `destination` 0,94 ; `currency` 0,98 ; `excluded_suppliers` 0,92 ; `origin` 0,89 ; `indicative_budget_per_person` 0,89 |
| Statut (`ready` / `needs_clarification` / …) exact | 0,56 : sur 61 demandes qui devraient être prêtes, 58 déclenchent une clarification |
| Appels en échec | 3 (`StructuredOutputError` : val-0018, val-0082, val-0119) ; le code de sortie de l'évaluateur est 1 dès qu'un appel échoue |
| Latence par appel | médiane 31 s, p95 129 s, maximum 155 s ; **1 h 54 de calcul** au total |

À savoir :

- **Durée réelle : 20 h pour 1 h 54 de calcul** (somme des latences). Le reste est très probablement la
  veille du Mac (non vérifié) : lance les prochaines mesures avec `caffeinate -i`. Mon estimation de
  55 min était fausse d'un facteur 2 : prévois ≈ 2 h par modèle pour les 150 exemples.
- `model_digest` n'est pas enregistré par l'évaluateur (`null`) : le digest ci-dessus vient de `ollama list`.
- Mesure du modèle **brut** : la couche d'ancrage (`ground_draft`) n'est pas appliquée (voir `finetuning/README.md` §7).
- Pour la comparaison, le modèle ajusté se mesure avec exactement les mêmes options (`README_KAGGLE.md` §7).

Reproduire :

```bash
caffeinate -i coalition-travel-eval --dataset data/finetuning/v0.2.1/eval_validation.jsonl \
  --model qwen2.5:7b --timeout 300 --seed 0 --output /tmp/baseline_validation.json
```

## Modèle ajusté `qwen2.5-7b-coalition-s0` sur la validation figée 0.2.1 (2026-12-08)

Modèle figé (`finetuning/model_freeze.json`), protocole écrit avant la mesure, mesure par blocs de 15 exemples
(reprenable : l'évaluateur n'écrit son fichier qu'à la fin). **133 / 150 réponses entièrement justes contre 0 / 150**
pour le modèle de base ; verdict du protocole : **justifié avec réserve** (R1 à R4 satisfaits, R5 non : 4 effectifs
faux ou inventés contre 3). Lecture complète, limites comprises : `RESULTATS_VALIDATION_0.2.1.md`.

| Fichier ou dossier | Contenu |
|---|---|
| `EVALUATION_PROTOCOL.md` | protocole et règles de décision, enregistrés avant la mesure (SHA-256 `887356f3…`) ; ne change plus |
| `EVALUATION_JOURNAL.md` | journal d'exécution et des écarts (on y ajoute, on n'efface rien) |
| `RESULTATS_VALIDATION_0.2.1.md` | **lecture des résultats** : verdict, réserve R5 cas par cas, ancrage, erreurs restantes, limites |
| `comparison_validation_v0.2.1.md`, `.json` | rapport mécanique et tous les chiffres (`finetuning/compare_runs.py`) |
| `comparison_validation_v0.2.1_after_trip_type.md`, `.json` | le même rapport avec la version de `find_trip_type` relue par ChatGPT ; l'original est conservé |
| `comparison_validation_v0.2.1_after_trip_type_corrected.md`, `.json` | le même rapport avec la version corrigée (indice contradictoire et date de retour) |
| `comparison_validation_v0.2.1_after_trip_type_corrected2.md`, `.json` | le même rapport après la troisième relecture (fin de séjour = première date après le connecteur) ; mêmes chiffres |
| `blocks_tuned_validation_v0.2.1_seed0/` | les 10 blocs de l'ajusté, leur manifeste et le journal d'avancement |
| `blocks_base_control_validation/`, `blocks_tuned_pinned_validation/` | contrôles X2 (base rejouée) et X1 (échantillonnage fixé), bloc 1 |
| `blocks_base_real9_v3/`, `blocks_tuned_real9_v3/` | les 9 cas réels avec les deux modèles, prompt v3 (remplacent la mesure v2 de la base) |
| `posthoc/` | scripts des analyses a posteriori et des vérifications préalables, tels qu'exécutés |

Outils : `finetuning/freeze_model.py` (gel et vérification du modèle), `finetuning/eval_blocks.py` (mesure par blocs),
`finetuning/compare_runs.py` (comparaison appariée). Les commandes sont à la fin de `RESULTATS_VALIDATION_0.2.1.md`.

## Jeu de test figé (2026-12-10)

Évaluation unique du jeu de test (300 exemples, dont 20 « brûlés » exclus du chiffre décisif) : protocole
[`EVALUATION_PROTOCOL_TEST.md`](EVALUATION_PROTOCOL_TEST.md) (écrit et hashé avant la première sortie), code évalué figé dans
`test_split_code_snapshot/`, exécution par blocs dans `blocks_tuned_test_v0.2.1_seed0/` (puis `blocks_base_test_v0.2.1_seed0/`),
rapport par `finetuning/test_split_report.py` (`test_report_*.md` et `.json`).
**Statut : modèle ajusté 16 blocs sur 20, modèle de base non mesuré** (le pilote s'est arrêté à 22 % de batterie) ; le rapport
`test_report_PARTIEL.md` est partiel et le dit. Reprise : `run_test_split_eval.sh`, Mac branché. Synthèse :
[`docs/FINAL_MISSION_REPORT.md`](../../docs/FINAL_MISSION_REPORT.md), §4.
