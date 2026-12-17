# Rapport de la mission finale : démonstrateur complet CoalitionTravel

**Date :** 2026-12-10. **Branche :** `p1-coalition-foundations` (ce rapport est commité avec le code qu'il décrit).

Ce rapport dit **ce qui fonctionne réellement, ce qui est testé, ce qui ne l'est pas, et ce qui reste**. Il ne déclare pas
le projet terminé parce que l'interface s'affiche : chaque affirmation renvoie à un test, à une commande ou à un fichier.

## 1. Verdict

**Le démonstrateur fonctionne de bout en bout avec le vrai modèle affiné, et c'est démontré par des exécutions réelles.
Une chose reste inachevée : l'évaluation du jeu de test, arrêtée à 16 blocs sur 20 parce que le Mac était sur batterie, et
sans mesure du modèle de base.**

| Critère de fin de mission | Statut | Preuve |
|---|---|---|
| Le modèle affiné est réellement le modèle par défaut | **fait, vérifié** | `config.TUNED_MODEL`, `plan_trip`, API, `/models` ; `test_config.py` ; appel réel : modèle servi = modèle demandé, poids en mémoire au digest gelé |
| L'interface soumet une vraie demande | **fait, vérifié** | `tests/test_ui.py` (AppTest) ; exécution réelle par HTTP (§3) |
| L'appel à Ollama est vérifiable | **fait** | `OllamaCall` : modèle demandé/servi, code HTTP, durées d'Ollama, paramètres, empreinte du prompt ; page B |
| La réponse brute est consultable | **fait** | page C (contenu brut + réponse HTTP complète) |
| L'extraction structurée est affichée | **fait** | page D (champ, valeur, type, statut) ; « corrigé / retiré » quand l'ancrage rectifie le modèle |
| Validations et clarifications visibles | **fait** | page F, dialogue de la page Simulation, événements en historique |
| Simulation complète lançable | **fait, vérifié en réel** | 11 étapes mesurées ; validation explicite exigée (422 sinon) |
| Négociations, coalitions, Shapley réellement exécutés | **fait, vérifié en réel** | 62 négociations, 31 coalitions candidates, IDP recoupé par DP et force brute, MILP en contrôle, sommes de Shapley vérifiées |
| Résultats détaillés | **fait** | pages Agents, Coalitions, Shapley, Historique |
| Erreurs affichées | **fait** | scénarios 6, 7 et 10 ; 502 avec remède pour Ollama/modèle ; 500 JSON avec exécution en erreur |
| Tests essentiels verts | **fait** | 1 555 réussis, 20 xfail documentés, 0 échec, deux graines de hachage ; 13 tests réels sur 13 |
| Le README reproduit la démonstration sur une machine vierge | **non vérifié sur machine vierge** | les mêmes commandes ont été exécutées ici ; le GGUF de 4,7 Go n'est pas dans Git (étape manuelle documentée) |
| Évaluation du modèle sur le jeu de test figé | **partielle : 16 blocs sur 20** | §4 ; reprise : `finetuning/results/run_test_split_eval.sh` Mac branché |

## 2. Ce qui a été construit (par phase)

| Phase | Réalisation | Fichiers principaux | Preuve |
|---|---|---|---|
| 1. Audit | état réel, modèle servi par Ollama, artefacts, GGUF invalide | rapport d'audit (hors dépôt) | `model_check --deep` |
| 2. Configuration et modèle affiné par défaut | configuration unique, défaut `qwen2.5-7b-coalition-s0`, appel Ollama tracé, contrôle du modèle servi, vérification d'identité, GGUF invalide mis en quarantaine | `config.py`, `infrastructure/llm/ollama.py`, `model_check.py`, `.env.example`, `artifacts/quarantine/` | `tests/test_config.py`, `test_llm_call_tracing.py`, `test_model_check.py`, `test_real_ollama.py` |
| 3. Extraction, validation, clarification | session de clarification partagée par la commande et l'API ; couche de sûreté du lecteur du nombre de voyageurs (sans le patch complet) ; `--yes` ne confirme jamais un nombre non justifié | `request_session.py`, `head_count.py` | `test_request_session.py`, `test_head_count_safety.py` (109 + 5 limites), CLI inchangée (tests existants) |
| 4. Orchestration et historique | observateur d'étapes sans effet sur les résultats ; rapports (unités, offres, références, négociations, agents, coalitions, solveurs, allocation) ; historique SQLite | `stage_trace.py`, `simulation_report.py`, `infrastructure/history/sqlite_store.py` | `test_simulation_report.py`, `test_history_store.py` |
| 5. API FastAPI | 27 routes minces au-dessus du service (31 avec la documentation automatique `/docs`, `/redoc`, `/openapi.json`) | `api/`, `travel_service.py` | `test_api.py`, `test_travel_service.py` |
| 6. Interface Streamlit | 9 pages, aucune logique métier | `ui/` | `test_ui.py` (AppTest) |
| 7. RAG et observabilité | documents, passages, scores, réponses avec sources, isolé du moteur ; traces structurées par exécution | `rag_service.py`, `api/rag_routes.py`, `infrastructure/llm/chat.py` | `test_rag_service.py` |
| 8. Tests | 10 scénarios de bout en bout (modèle simulé) et leur rejeu avec le vrai modèle (opt-in) | `test_e2e_scenarios.py`, `test_e2e_real_ollama.py` | voir §6 |
| 9. Documentation | README, architecture, sécurité, lecteur, ce rapport, `run_app.sh`, CI | `README.md`, `docs/ARCHITECTURE_APPLICATION.md`, `docs/HEAD_COUNT_SAFETY_LAYER.md` | relecture |

Le cœur métier n'a pas changé de règle : seules des **options facultatives** (`observer`) ont été ajoutées à `plan_lot`,
`run_formation_stages`, `form_coalitions` et `plan_travel_request` ; les empreintes des résultats sont identiques avec ou
sans observateur (`test_an_observed_plan_is_the_same_plan_as_an_unobserved_one`).

## 3. Le modèle affiné est bien le modèle par défaut, et c'est vérifié

Contrôles faits le 2026-12-10 (reproductibles : `coalition-travel-verify-model --deep`) :

| Contrôle | Résultat |
|---|---|
| Digest servi par Ollama pour `qwen2.5-7b-coalition-s0` | `bb3ac2b9…` = gel (`finetuning/model_freeze.json`) |
| Gabarit de prompt servi | identique au gel |
| Fichier GGUF pointé par le Modelfile servi | `sha256-1731fe44…8d0805` = gel |
| SHA-256 du blob du magasin d'Ollama, du GGUF de la racine du dépôt (`model-Q4_K_M 1.gguf`) et du GGUF du bundle d'entraînement | identiques entre eux et au gel (la racine et le bundle sont un même fichier, lié en dur) |
| Adaptateur LoRA, sa configuration, le Modelfile | SHA-256 = gel |
| Prompt système de l'adaptateur contre celui du jeu d'entraînement | identiques (`c0754028…`) : la refonte de l'adaptateur n'a pas changé un octet des requêtes (comparaison HTTP avant/après sur 5 cas) |
| Appel réel | modèle demandé = modèle servi ; poids chargés en mémoire au digest gelé (`/api/ps`) ; un modèle absent donne un 404 classé `model_not_found`, sans repli |
| Variante `qwen2.5-7b-coalition-s0-pinned` (même blob, échantillonnage épinglé), `qwen2.5:7b`, `qwen2.5:3b`, `llama3.2:3b` | présents dans Ollama, **non utilisés** par l'application |

**GGUF invalide.** `model-Q4_K_M.gguf` à la racine faisait 5 946 666 octets, **tous nuls**, sans en-tête GGUF (SHA-256
`83daa624…`), plus ancien que le vrai fichier, lu par aucun code, aucun Modelfile et aucun Ollama. Il a été **déplacé**
(pas supprimé) vers `artifacts/quarantine/` avec le constat ; le vrai modèle n'a pas été touché.

## 4. Évaluation du modèle

### 4.1 Validation (150 exemples, déjà utilisée pendant le développement)

Résultat connu avant cette mission et conservé tel quel ([finetuning/results/RESULTATS_VALIDATION_0.2.1.md](../finetuning/results/RESULTATS_VALIDATION_0.2.1.md)) :
**133 / 150** réponses entièrement justes pour le modèle affiné contre **0 / 150** pour `qwen2.5:7b` ; verdict du protocole
« justifié avec réserve » (critère R5 sur les effectifs faux : 4 contre 3, non satisfait).

### 4.2 Jeu de test figé (300 exemples, jamais utilisé pour régler quoi que ce soit)

Protocole et critères fixés **avant** la première sortie : [EVALUATION_PROTOCOL_TEST.md](../finetuning/results/EVALUATION_PROTOCOL_TEST.md)
(SHA-256 `d9cb95f6…`). Le chiffre décisif porte sur les **280 exemples jamais vus** : 20 exemples avaient servi à diagnostiquer
le jeu et sont rapportés à part. Code évalué : copie figée du chemin d'évaluation ; lecteur déterministe figé et consigné
au journal avant l'ouverture de toute sortie ; une seule exécution.

**État : 16 blocs sur 20 (240 exemples, `test-0001` à `test-0240`).** Le pilote s'est arrêté comme prévu à 22 % de batterie
(« plug in, then run again »). Les 4 blocs restants et le modèle de base ne sont **pas** mesurés : tous les chiffres ci-dessous
sont **partiels**.

| Mesure (modèle ajusté, extraction brute) | Validation (150, développement) | **Test, exemples jamais vus (221 des 240 mesurés)** |
|---|---|---|
| Réponses entièrement justes | 133 (88,7 %) ; Wilson 95 % 82,6 – 92,8 | **181 (81,9 %)** ; Wilson 95 % **76,3 – 86,4** |
| avec l'ancrage déterministe (lecteur figé) | 133 | 181 |
| Nombre de voyageurs juste | 144 / 150 | 215 / 221 (97,3 %) ; 1 omis, 1 inventé, 3 faux, 1 appel en échec |
| Statut juste / fausses clarifications | 144 / 1 | 211 / 3 |
| Profils justes | 147 | 217 |
| Appels en échec | 2 | 1 (`StructuredOutputError`), aucun rejeu nécessaire |
| Latence médiane, p95 (indicative : Mac sur batterie, très chargé) | 15 s, 30 s | 13 s, 25 s |

Champs les plus faibles sur le test : `departure_before` 89,6 %, `departure_after` 91,0 %, `return_before` 96,4 % ; tous les
autres sont à 97 % ou plus. Les 40 réponses non entièrement justes sont dominées par les **fenêtres de dates** (23 erreurs
`departure_before`, 20 `departure_after`) : calcul relatif faux d'un an ou d'un jour (« après-demain », année du retour), et
un seul appel entièrement raté. Les 19 exemples déjà utilisés donnent 14 / 19.

**Critères pré-enregistrés** (sur les exemples jamais vus) :

| | Critère | Valeur | Satisfait |
|---|---|---|---|
| C1 | exact ajusté ≥ 0,80 | 181 / 221 = 0,819 (la borne basse de Wilson, 0,763, est **sous** 0,80) | oui sur l'estimation ponctuelle |
| C2 | McNemar contre la base, IC de la différence > 0 | non évaluable (base non mesurée sur ce jeu) | non évalué |
| C3 | aucun champ ne perd plus de 0,02 contre la base | non évaluable | non évalué |
| C4 | appels en échec ≤ 2 % | 1 | oui |
| C5 | effectifs faux ou inventés ≤ base | non évaluable | non évalué |

**Verdict provisoire : « confirmé avec réserve ».** Lecture honnête : le modèle affiné reste **très au-dessus** du modèle de base
(0 / 150 sur la validation) et franchit le plancher d'utilité de 0,80 sur des phrases qu'il n'a jamais vues, mais avec **moins
de marge que sur la validation** (88,7 % → 81,9 %) et un intervalle qui ne permet pas d'exclure un taux réel sous 0,80. La
baisse est cohérente avec la construction du jeu de test (formulations, dates, lieux et fournisseurs absents de
l'entraînement). **Ce n'est pas encore un verdict du protocole** : il faut les 4 blocs restants et la mesure du modèle de base
pour C2, C3 et C5.

**Pour terminer** (Mac branché) : `finetuning/results/run_test_split_eval.sh` (reprend les 4 blocs, puis mesure le modèle de
base), puis
`python finetuning/test_split_report.py --tuned finetuning/results/blocks_tuned_test_v0.2.1_seed0 --base finetuning/results/blocks_base_test_v0.2.1_seed0 --validation-tuned finetuning/results/blocks_tuned_validation_v0.2.1_seed0 --out finetuning/results/test_report_v0.2.1`.
Rapport partiel actuel : [test_report_PARTIEL.md](../finetuning/results/test_report_PARTIEL.md) (toutes les erreurs listées par
identifiant, avec des exemples représentatifs ; ils servent à **rapporter**, jamais à corriger).

### 4.3 Ce que ces résultats ne démontrent pas

Mêmes limites que le protocole : un seul générateur de cas pour l'entraînement, la validation et le test (un bon score confirme
que les conventions du projet sont apprises, pas que le modèle généralise à de vraies formulations) ; une seule graine
d'entraînement ; extraction **brute** (la chaîne livrée ajoute l'ancrage, des règles et des questions) ; résultat partiel.

## 5. Lecteur déterministe du nombre de voyageurs

Voir [HEAD_COUNT_SAFETY_LAYER.md](HEAD_COUNT_SAFETY_LAYER.md). En résumé : le patch complet proposé plus tôt n'a **pas** été
appliqué. Une couche de sûreté qui ne fait que s'abstenir a été ajoutée : sur 368 phrases écrites pour faire échouer le
lecteur, les lectures fausses passent de **84 à 9** (0 régression) ; sur les 1 400 textes du jeu de données, le lecteur est
**identique** à l'ancien. Ces chiffres sont des chiffres de développement (mêmes mains) et non une mesure indépendante ;
les limites connues sont des tests `xfail` stricts.

## 6. Tests

Suite complète : **1 555 réussis, 18 ignorés, 20 xfail, 0 échec**, sous `PYTHONHASHSEED=0` et `2` (la base de départ était
1 248 / 5 / 16). Les 18 ignorés sont les 5 d'origine et les **13 tests réels** (Ollama exigé), qui sont rapportés « non
exécuté » sans `COALITION_REAL_OLLAMA=1` et passent **13 sur 13** avec lui (environ 2 minutes ; un test, le scénario 4, avait d'abord échoué parce que le modèle affiné laisse vide un nombre de voyageurs non écrit au lieu d'en proposer un : le test et la lecture d'une réponse « non, 4 » ont été corrigés, pas le modèle). Les 20 xfail sont les 16 d'origine moins 1
levée (« 2 chambres et 3 valises ») plus 5 limites du lecteur, documentées. `ruff check` et `ruff format --check` propres sur le
périmètre de l'intégration continue.

| Catégorie | Fichiers | Tests |
|---|---|---|
| Unitaires et contrats nouveaux | `test_config`, `test_head_count_safety`, `test_request_session`, `test_history_store`, `test_simulation_report` | 30 + 114 + 13 + 10 + 16 |
| Intégration (adaptateur, identité du modèle, service) | `test_llm_call_tracing`, `test_model_check`, `test_travel_service`, `test_rag_service` | 16 + 19 + 25 + 11 |
| API | `test_api` | 18 |
| Interface (Streamlit AppTest, à travers l'API) | `test_ui` | 21 |
| De bout en bout, **modèle simulé** (10 scénarios) | `test_e2e_scenarios` | 10 |
| **Réels** (Ollama et modèle affiné), opt-in | `test_real_ollama` (identité, modèle servi, poids en mémoire, 404, RAG réel), `test_e2e_real_ollama` (scénarios 1, 2, 3 et 5, 4, 6, 7, 9) | 6 + 7 |

Distinctions à ne pas confondre : les 10 scénarios de `test_e2e_scenarios.py` utilisent une **fausse réponse HTTP d'Ollama** ;
ils prouvent le câblage, la clarification, la planification et les erreurs, pas le modèle. Le scénario 8 (plusieurs demandes
forment une coalition) et le 10 (erreur pendant une négociation) ne dépendent pas de l'extraction du modèle ; le 10 n'existe
donc qu'en version simulée. Les tests réels ne vérifient que des invariants (modèle servi, question plutôt que devinette,
sommes), jamais une extraction particulière.

**Exécution réelle de démonstration** (backend `uvicorn` réel, modèle affiné réel, 2026-12-10) :
la phrase de la mission est extraite en 10 s (3 voyageurs, Lyon → Alger, 20 janvier, retour 27, 350 €) et acceptée ;
la demande couverte donne une coalition de 3 demandes, **coût seul 870 € → part 792 €, économie 78 €** (économie totale du
lot 173 €), 62 négociations, étapes de 0,5 ms à 10 s, sommes de Shapley vérifiées, santé « ok » sur les six composants.

**Versions de Python.** La suite complète passe sous Python 3.11, 3.12 et 3.13 dans des environnements neufs avec les dernières
dépendances (comme la CI), et sous 3.14 dans l'environnement de développement. Elle n'avait d'abord été essayée que sous 3.14, ce
qui a laissé passer un défaut de portabilité : le libellé du type des champs (page « Test du modèle ») était construit avec
`str(annotation)`, que Python écrit autrement selon la version (`Optional[Literal[...]]` avant 3.14, `Literal[...] | None`
ensuite) ; la CI a échoué sur 3.11 et 3.12. `_type_label` lit maintenant la structure du type et un test pose les deux écritures.
Sous 3.10, la suite échouait sur 4 tests : 3 du golden master d'`Entry.py` (l'ordre d'affichage des ensembles change avec le
hachage `siphash24`, sans aucune différence de calcul) et 1 test MILP. Les trois premiers sont corrigés par une seconde référence
propre à 3.10, dont un test vérifie qu'elle ne diffère de la référence historique que par cet ordre (`docs/FINAL_PROJECT_AUDIT.md`,
§5, « Suite »). Sous 3.10 (macOS), **1 553 réussis, 1 échec** : le test MILP, défaut de la roue SciPy 1.14.1 sous macOS 27 (sans
lien avec le code ; il passe sous Linux). Le job « 3.10 » de la CI (Linux) n'a pas pu être reproduit en local : son résultat sur
GitHub fait foi, et il reste non bloquant jusqu'à ce qu'on l'ait vu vert.

**Non testé :** une machine vierge ; Linux/Windows en local (Linux n'est couvert que par la CI) ; le rendu dans un vrai navigateur (AppTest exécute le code
des pages, pas leur mise en forme) ; la charge ou la concurrence (un seul utilisateur) ; l'évaluation du modèle de base sur le
jeu de test.

## 7. Limites et risques

1. **Évaluation du jeu de test inachevée** (16 / 20 blocs, pas de modèle de base) : voir §4.2.
2. **Distribution unique** : le jeu de test vient du même générateur que l'entraînement ; la généralisation à de vraies
   phrases n'est pas démontrée.
3. **Dates relatives** : la faiblesse mesurée du modèle (fenêtres de départ et de retour) ; la chaîne livrée pose des
   questions et valide, mais n'a pas de calculateur de dates indépendant du modèle.
4. **Catalogue étroit** (Lyon/Marseille → Alger, un seul jour de départ) : toute autre demande est comprise puis déclarée
   sans offre. C'est dit dans l'interface.
5. **Lecteur du nombre de voyageurs** : prénoms seuls, énumérations non sommées (5 limites en `xfail` strict) ; chiffres de
   développement de la même main, non indépendants.
6. **Pas d'authentification, un seul utilisateur, sessions en mémoire** : démonstration locale.
7. **Le GGUF (4,7 Go) n'est pas dans Git** : l'installation du modèle affiné sur une autre machine est manuelle (README).
8. **RAG** : modèle de réponse `qwen2.5:7b` (pas le modèle affiné), documents synthétiques ; isolé du moteur par conception.
9. **MILP** : objet de recherche, jamais utilisé pour décider.
10. **Machine** : mesures de latence sur un MacBook sur batterie, très chargé : indicatives.

## 8. Lancer et reproduire

```bash
python -m venv .venv && source .venv/bin/activate
python -m pip install -e '.[dev,app]'
ollama pull nomic-embed-text                       # RAG (facultatif)
ollama create qwen2.5-7b-coalition-s0 -f Modelfile.finetuned   # modèle affiné (GGUF hors Git, voir README)
coalition-travel-verify-model --deep               # identité du modèle : tout doit être « OK »
./run_app.sh                                       # backend :8000 + interface :8501
# ou : uvicorn coalition_travel.api.app:app --port 8000   puis   streamlit run Multi-Agent/coalition_travel/ui/app.py
PYTHONHASHSEED=0 python -m pytest -q                         # tests hors ligne
COALITION_REAL_OLLAMA=1 python -m pytest -q -m real_ollama   # tests réels (Ollama + modèle affiné)
finetuning/results/run_test_split_eval.sh                    # évaluation du jeu de test (Mac branché)
```

## 9. Décisions qui vous reviennent

1. **Brancher le Mac** et lancer `finetuning/results/run_test_split_eval.sh` (≈ 15 min pour les 4 blocs du modèle ajusté, puis la mesure du
   modèle de base), puis régénérer le rapport (commande en §4.2). Sans cela l'évaluation reste partielle.
2. **Fichiers personnels de la racine** (PDF, archives, notebooks, copies des scripts d'entraînement, poids du modèle) : ils ne
   sont pas dans le commit et restent sur la machine ; le `.gitignore` écarte désormais `*.gguf`, `*.safetensors` et `.DS_Store`.
3. **`artifacts/quarantine/`** : le GGUF invalide (5,9 Mo) y est conservé ; à supprimer quand vous le décidez.
4. **Revue de la couche de sûreté du lecteur** : écrite et mesurée de ma main ; une relecture indépendante (ChatGPT) reste souhaitable
   avant de la considérer comme validée.
5. **`finetuning/results/test_split_code_snapshot/`** : copie figée du code évalué ; à conserver jusqu'à la fin de l'évaluation.
