# Protocole expérimental RIFT — comparaison A / B / C

Statut au 20 décembre 2026 : **infrastructure sécurisée après audit (contexte et plafond de réponse, intégrité des manifestes, complétude, arbre propre), préflight simulé revalidé, aucune expérience officielle exécutée.**
Aucune inférence réelle n'a été lancée pour produire ce document ni le code associé. Les sorties des préflights sont
marquées `simulated` et ne sont pas des résultats.

Quatre choses distinctes, à ne jamais confondre :

| Niveau | Contenu | Appelle le vrai modèle ? | Produit des résultats ? |
|---|---|---|---|
| Préparation | code du bras A, orchestrateur, consolidation, statistiques, documents | non | non |
| Tests simulés | `unittest`, Ollama remplacé par des doublures | non | non |
| Préflight simulé | `run_protocol preflight` : vrais runners, vrai E5, vrai tokenizer GGUF, **Ollama simulé**, 3–5 requêtes | non | non (marqué `simulated`) |
| Expérience officielle | `run_protocol run --confirm-official-run` : 150 requêtes × 3 conditions = 450 inférences | **oui** | **oui** |

## 1. Objectif

Mesurer, sur les 150 requêtes de validation et avec le même modèle figé, l'effet du contexte fourni par récupération :

* **A** — prompt seul : prompt système figé + requête, aucune démonstration ;
* **B** — Dense seul (E5, Top 20) puis empaquetage ;
* **C** — BM25 + Dense fusionnés par RRF puis empaquetage.

La condition D (garde) est hors périmètre. Une seule variable change : les démonstrations injectées dans le contexte.

## 2. Architecture

```text
scripts/condition_a_pipeline.py     ConditionAPipeline : valide l'entrée, appelle l'adaptateur avec condition="A", demonstrations=[]
scripts/run_condition_a_validation.py   runner A (calqué sur B/C, seulement --split validation)
scripts/run_condition_b_validation.py   runner B (inchangé)         scripts/run_condition_c_validation.py   runner C (protégé)
scripts/protocol_common.py          six états, garde du split test, vérification des valeurs figées, manifestes, registre chaîné, arbre propre
scripts/protocol_context.py         num_ctx explicite + contrôle bloquant du contexte (tokenizer GGUF réel), commun à A, B, C
scripts/run_protocol.py             CLI : verify | tests | preflight | run | consolidate (alias analyze)
scripts/protocol_consolidate.py     cohérence, scoring par requête, métriques, analyse d'erreurs, rapport
scripts/protocol_stats.py           McNemar exact, Holm, bootstrap apparié (numpy, sans scipy)
```

A importe uniquement `scripts.experiment_adapter` : ni Dense, ni BM25, ni RRF, ni packer, ni compteur GGUF, ni magasin de gold
(vérifié par un test qui inspecte `sys.modules` dans un sous-processus). Les composants partagés (adaptateur, modèle, schéma,
scorer officiel, vérification du digest, garde `--resume`) sont réutilisés, pas copiés.

L'orchestrateur appelle les `main(argv)` existants **sans les modifier**. Chaque condition tourne dans **son propre processus** :
l'embedder Dense figé configure le runtime PyTorch déterministe et refuse de démarrer si PyTorch a déjà servi dans le processus,
donc B puis C ne peuvent pas partager un interpréteur (constaté lors du premier préflight). Concurrence : 1.

## 3. Paramètres figés

Aucune valeur n'est dupliquée dans le protocole : `python -m scripts.run_protocol verify` compare entre elles les sources
existantes (manifeste du modèle, manifeste du corpus, constantes du code, fichiers sur disque) et échoue à la moindre divergence.
Modèle `qwen2.5-7b-coalition-s0`, Ollama 0.40.16, digest `bb3ac2b9…a3119`, GGUF Q4_K_M (4 683 073 632 octets), prompt
`travel-request-extraction-v3`, schéma de transport `all-keys-required-v1`, génération `temperature 0, seed 0, stream false,
repeat_penalty 1.05, top_k 20, top_p 0.8`. B/C : E5 `multilingual-e5-base` (révision épinglée, CPU FP32), Top 20, BM25Okapi
(k1 1,5 ; b 0,75 ; ε 0,25), RRF k=60, ≤ 5 démonstrations et ≤ 2000 tokens comptés par le tokenizer du GGUF (pas de repli).
Les runs sont comparés avant toute analyse : même digest, même commit, même hash de jeu de données, mêmes hash de prompt/schéma et
mêmes paramètres de génération, sinon la consolidation s'arrête.

## 4. Données et prévention des fuites

* Seul le split `validation` (150 requêtes, vue d'évaluation à SHA épinglé) est accepté par le runner A et par l'orchestrateur.
* **Le split test n'est jamais lu.** `forbid_test_split()` installe un hook d'audit qui fait échouer tout `open()` d'un fichier
  `eval_test.jsonl`, `test.jsonl` ou `eval_test_no_policy.jsonl`. Il est actif pour `tests`, `preflight`, `run`, `consolidate`.
  Les métadonnées épinglées du manifeste du corpus sont les seules informations utilisées sur ce split.
* Le gold du corpus n'entre que dans l'invite de B/C (démonstrations sélectionnées) ; les traces ne contiennent ni le texte des
  requêtes (hash seulement pour A) ni le gold des candidats non retenus. Le gold de validation sert uniquement au scorer.
* **Deux tests existants ouvrent le split test quand `RIFT_COALITIONTRAVEL_ROOT` est défini** :
  `test_official_views_load_with_their_pinned_hashes` (runner C, protégé) et
  `test_real_v021_source_build_is_complete_train_only_and_frozen` (constructeur de corpus). La commande `tests` les exclut et le dit ;
  ils ne sont pas modifiés ici. Les suites exécutées lors de missions antérieures avec cette variable ont donc lu le split test.

## 5. Exécution

```bash
# Préparation / vérification (sans modèle)
var/venv-c/bin/python -m scripts.run_protocol verify --check-gguf-hash
var/venv-c/bin/python -m scripts.run_protocol tests            # ajouter --with-scorer si RIFT_COALITIONTRAVEL_ROOT est défini
var/venv-c/bin/python -m scripts.run_protocol measure-context --condition B   # tokens des vrais prompts, sans modèle (A, B, C)

# Préflight SIMULÉ (3 à 5 requêtes, Ollama simulé) ; sorties dans var/preflight/
RIFT_COALITIONTRAVEL_ROOT=... RIFT_GGUF_PATH=... var/venv-c/bin/python -m scripts.run_protocol preflight --count 4

# EXPÉRIENCE OFFICIELLE (450 inférences réelles) : action explicite, jamais par défaut, arbre git PROPRE exigé
var/venv-c/bin/python -m scripts.run_protocol run --protocol-id rift-val-001 --confirm-official-run
var/venv-c/bin/python -m scripts.run_protocol consolidate --protocol-id rift-val-001 --mode official \
    --expected-registry-head <hash affiché à la fin du run, noté hors du dépôt>   # obligatoire
var/venv-c/bin/python -m scripts.run_protocol consolidate --protocol-id <id> --mode diagnostic   # inspecter tout run, même incomplet
```

L'ordre des conditions est un tirage pseudo-aléatoire déterministe (graine et identifiant du protocole) enregistré dans
`runs/protocol/<id>/orchestration_manifest.json` avec l'ordre d'appel réel, les horodatages et les codes retour. Un échec arrête
l'orchestration ; `--resume` n'est accepté que si le plan stocké (id, graine, ordre, hash des ids, drapeau simulé) est identique.
Les runs sont écrits dans `runs/condition_{a,b,c}/<id>-{a,b,c}/` (`results.jsonl`, `summary.json`, `run_manifest.json`, traces,
`protocol_manifest.json`). La comparaison est écrite dans `runs/comparison/<id>/` : `paired_results.jsonl`, `metrics.json`,
`statistical_tests.json`, `report.md`. Écarts avec l'arborescence indicative : pas de `predictions.jsonl`/`scores.jsonl` séparés
(les scores par requête sont dans `paired_results.jsonl`), et un sous-dossier par protocole pour ne rien écraser.

## 6. Manifestes et intégrité

* `run_manifest.json` (existant, identité vérifiée au `--resume`) n'est pas modifié ; celui de C reste minimal.
* `protocol_manifest.json` est écrit **avant** le run (statut `running` : identifiants, protocole, condition, identité du modèle
  dont SHA-256 du GGUF et `num_ctx`, git et fichiers sales, hash des données, prompt, génération), puis mis à jour **atomiquement** après
  (statut `completed`/`failed`/`interrupted`, comptages, latences, hash des sorties, résumé des contrôles de contexte, paramètres
  de récupération et de packer lus dans `run_manifest.json`). Une interruption ne supprime jamais les informations initiales.
  L'identité du modèle vient d'une seule fonction (`model_identity`) : A, B et C enregistrent exactement le même bloc.
* **`registry.jsonl`** (dans `runs/protocol/<id>/`, hors des dossiers de runs) est un registre append-only **chaîné par hash** :
  entrée « plan » (protocole, graine, ordre, commit, fichiers sales, GGUF, contexte) puis, après chaque condition, les SHA-256 de
  `run_manifest.json`, `results.jsonl` et `protocol_manifest.json`. Un manifeste ne se garantit donc pas lui-même et il n'y a pas de
  référence circulaire (registre → protocol_manifest → hash de run_manifest). La tête de chaîne est affichée à la fin du run ; la noter
  ailleurs et la passer à `--expected-registry-head` détecte un registre réécrit en entier, ou amputé de sa queue : **ce paramètre est
  obligatoire** en mode officiel (la CLI et la fonction refusent sans lui). Le registre authentifie aussi `context_checks.jsonl`.

## 7. Métriques

Exact match de requête et Field Accuracy sur les 15 champs (une requête sans sortie compte 0), validité en trois niveaux (JSON,
schéma de transport, contrat CoalitionTravel), états par requête (`success`, `input_error`, `generation_error`, `parse_error`,
`scoring_error`, `interrupted` ; une requête échouée n'est jamais retirée, une requête sans ligne est `interrupted`), latences
(médiane, p90, p95, p99, par composant).

* Hallucinations : **mesurables** — inventé (référence nulle, valeur prédite), incorrect, omis. **Non mesurables** — mauvaise
  interprétation, valeur indéterminable : déclarés tels quels.
* Clarification : uniquement l'accord entre le statut de référence et le statut dérivé de l'extraction par le validateur
  CoalitionTravel ; ce n'est pas une capacité de clarification validée. Injection : non mesurable (1 cas `a_injection`).
* Statistiques de tokens Ollama : issues du journal `context_checks.jsonl` (`prompt_eval_count`, `eval_count`, `done_reason`), reprises dans `metrics.json` et le rapport ; indiquées « non disponibles » seulement si le journal est absent.

## 8. Statistiques

Unité d'analyse : la requête. McNemar exact bilatéral sur les paires discordantes, tableaux de contingence, victoires/défaites,
écarts en points ; correction de Holm sur A-B, A-C, B-C ; bootstrap apparié de 10 000 réplications (graine 20261219) qui rééchantillonne
les identifiants de requêtes avec remise, le même tirage pour A, B et C, jamais les champs ; IC 95 % des scores et des écarts.
Une différence non significative ne prouve pas l'équivalence : aucune marge d'équivalence n'est définie.

Analyse d'erreurs : par famille de champs (dates, destination, origine, voyageurs/profils, budget, devise, préférences, type de
voyage, format JSON), paires discordantes A↔B, A↔C, B↔C avec identifiants. Analyse exploratoire du biais temporel (année prédite
vs année majoritaire des démonstrations de B/C) : association, pas causalité.

## 8bis. Contexte du modèle (`num_ctx`)

Ollama n'avait pas de `num_ctx` figé : la fenêtre dépendait du serveur et B/C pouvaient être tronquées en silence. Le protocole fixe
`num_ctx = 4096` pour A, B et C (le contexte natif du modèle est 32 768, lu dans l'en-tête du GGUF) et réserve 1 024 tokens de génération.
Mesure sur les 150 requêtes de validation avec le tokenizer GGUF réel et les vrais pipelines : prompt maximal **2 893 tokens** (C,
`val-0101` ; B 2 791 ; A 1 416), schéma de sortie compté en plus (borne conservatrice), réponse de référence maximale 309 tokens.
Besoin maximal 2 893 + 1 024 = 3 917 ≤ 4096. `num_ctx` est envoyé dans `options` par un wrapper de `model_setup.api` installé dans
chaque processus de run (aucun module protégé modifié) ; le wrapper journalise aussi, pour chaque réponse, les compteurs propres d'Ollama
(`prompt_eval_count`, `eval_count`, `done_reason`) ou l'erreur d'API ; chaque requête est comptée avant envoi et **refusée** si
`prompt_tokens + 1024 > num_ctx` (aucune troncature). Les comptes sont journalisés dans `context_checks.jsonl`. `num_predict = 1024` (accord explicite du 20 décembre 2026) plafonne la réponse à
exactement la réserve : `prompt + réponse ≤ num_ctx` est donc imposé par Ollama et non plus seulement budgété ; une réponse qui atteint le plafond se
termine par `done_reason = "length"`, refusé à la consolidation officielle (les réponses de référence font au plus 309 tokens). Attention : `num_ctx` et `num_predict` sont deux réglages de génération de plus par rapport aux runs historiques, qui utilisaient la valeur par défaut
du serveur ; `num_ctx` n'est pas dans le `parameters_sha256` des `run_manifest.json` (qui ne peut pas être modifié) mais dans
`protocol_manifest.json` et comparé à la consolidation.

## 8ter. Consolidation : deux modes

**Finalité d'un run (`purpose`).** Chaque orchestration porte une finalité, enregistrée dans le plan du registre (chaîne de hachage) et dans
`protocol_manifest.json` : `official` ou `technical_preflight`. Elle est **fermée par défaut** : sans demande explicite de `official`, un
run est un préflight technique, `official_eligible: false`. Seule la commande `run --confirm-official-run` demande `official` ; une
orchestration officielle refuse toute simulation et tout sous-ensemble de requêtes. Le mode `official` refuse un préflight technique
**quel que soit le nombre de requêtes** (le plan du registre ne dit pas `official`, ou le manifeste ne dit pas `official` / `official_eligible: true`).
Modifier le seul manifeste est détecté par son SHA-256 dans le registre ; modifier le plan casse la chaîne de hachage.

* `diagnostic` : accepte n'importe quel run, y compris incomplet ou simulé ; liste les ids manquants, en trop, dupliqués, les états en
  erreur ; le rapport porte le bandeau « DIAGNOSTIC, pas un benchmark officiel ».
* `official` (exige `--expected-registry-head`) : refuse sans rien écrire si le registre est absent ou altéré, si le `protocol_id` ou un `experiment_id` diffère, si un
  SHA-256 de manifeste ou de résultats diffère du registre, si le run est simulé, interrompu ou lancé depuis un arbre sale, si une
  condition n'a pas exactement les 150 ids de validation (manquant, doublon, hors jeu), si une génération a échoué (`generation_error`,
  `input_error`, `interrupted`, `scoring_error`), si les identités de modèle, de contexte, de prompt ou de génération diffèrent, si le
  corpus, E5 (modèle, révision, paramètres), le packer (budget) ou l'identité du compteur diffèrent entre B et C, ou si A déclare une
  récupération. Le **digest du modèle** (manifeste de protocole et `run_manifest.json`) et le **SHA-256 du GGUF** doivent égaler les valeurs
  figées du dépôt qui consolide (pas seulement celles que le manifeste cite de lui-même), et un digest `SIMULATED…` est nommé comme tel.
  Le journal de contexte, authentifié par le registre, est **recalculé** et doit égaler le résumé du manifeste ; sont refusés : une réponse
  dont `done_reason` n'est pas `stop` (par ex. `length`), `prompt_eval_count + eval_count > num_ctx`, un `prompt_eval_count` supérieur à notre
  borne de comptage (la borne n'en serait plus une), une erreur d'API ou une requête sans réponse. L'absence des seuls compteurs de tokens
  est signalée sans bloquer (Ollama peut les omettre quand le préfixe vient du cache). Les sorties JSON invalides (`parse_error`) sont une issue mesurée (comptée dans la validité de schéma), pas un échec technique.

## 9. Critères d'acceptation de l'infrastructure

`verify` 12/12 ; suite de tests verte sous garde du split test ; A n'importe aucun composant de récupération ; préflight simulé de bout
en bout (A, B, C, manifestes, consolidation) ; fichiers protégés identiques à `e7a4729` ; `run` refuse sans `--confirm-official-run`.

## 10. Limites et dette connue

* **Duplication des runners** : `outcome_row`, `run_queries`, `aggregate_rows`, `build_parser`, `main` existent maintenant en trois
  exemplaires adaptés (~175 lignes). Ils n'ont pas été factorisés (C est protégé) : une correction du flot d'exécution doit être
  reportée à la main dans A, B et C.
* **`ExperimentInputError`** (requête > 12 000 caractères) interrompt le run au lieu d'être enregistrée, dans les trois runners.
  Inatteignable sur la validation (450 caractères max), à corriger séparément, pas ici.
* **Dates** : les démonstrations n'ont pas de date de référence ; leur année peut influencer la prédiction. Neutralisation des dates =
  expérience séparée, non traitée.
* **Randomisation par blocs** : l'ordre des conditions est tiré au niveau du run (150 requêtes par bloc), pas de la requête. Un effet de
  dérive (chauffe, cache de préfixe, charge machine) est confondu avec la condition, surtout pour les **latences**, qui ne doivent pas être
  présentées comme parfaitement comparables. Option B envisagée, non implémentée sans accord : ordre déterministe par requête, 450 appels
  individuels enregistrés, un processus par condition conservé (E5 ne se recharge pas) mais alternance des conditions via des serveurs de
  fonctions ou un fichier de plan, reprise par plan figé ; coût : refonte des runners (protégés) ou d'un orchestrateur qui les remplace.
* Le préflight simulé ne valide ni la qualité du modèle ni les latences ; il valide le câblage.
* L'expérience officielle exige Ollama 0.40.16 avec le digest épinglé, le GGUF figé et un Python/torch conformes ; l'environnement
  actuel de la machine peut différer (le manifeste riche le consigne).
