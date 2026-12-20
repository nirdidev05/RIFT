# Condition B — Dense Retrieval (intégrée à l'architecture commune B/C)

Statut au 20 décembre 2026 : **intégration technique terminée sur la branche `integration/condition-b-dense`, aucune inférence
LLM officielle exécutée.** B n'est pas validée scientifiquement : cela exige les 150 requêtes de validation dans l'environnement
figé (voir § 6).

Le travail de départ est celui de la branche `feat/dense-retrieval-b` (commits `8981531`, `140b1da`, `08ed20a`, auteur Aro),
conservé dans l'historique. Cette intégration l'aligne sur les composants communs de `main` ; elle ne modifie aucun composant de C.

## 1. Architecture

```text
frozen corpus (annotated_examples_v0.2.1.jsonl, SHA a12829c7…)
        |
 scripts/dense_retriever.py   DenseRetriever (E5, cosine exact, Top 20)       <- partagé B/C
        |
 [B]  ordre Dense figé        [C]  + BM25 + RRF (k=60) -> ordre fusionné figé
        |
 scripts/demo_packer.py       packer commun, FrozenCorpusGoldStore (gold lu à la demande) <- partagé B/C
        |
 scripts/gguf_token_counter.py  compteur GGUF vocab-only, sans repli          <- partagé B/C
        |
 scripts/experiment_adapter.py  condition="B" ou "C", mêmes paramètres gelés  <- partagé B/C
        |
 modèle Qwen figé -> scorer officiel CoalitionTravel
```

La seule différence algorithmique entre B et C reste le classement : Dense seul pour B, Dense + BM25 + RRF pour C.

## 2. Fichiers de B

| Fichier | Rôle |
|---|---|
| `scripts/dense_retrieval.py` | `ConditionBPipeline`, `run_condition_b`, `ConditionBError`. Compose les composants communs ; n'implémente ni encodeur, ni packer, ni sérialisation, ni comptage de tokens. La ligne de commande affiche seulement le Top 20 Dense (aucun appel LLM). |
| `scripts/run_condition_b_validation.py` | Runner officiel de B : mêmes vues d'évaluation, même scorer, même adaptateur, même manifeste et même garde `--resume` que C. Les helpers communs (chargement des requêtes, scorer, manifeste, garde de reprise, digest du modèle) sont importés de `run_condition_c_validation.py` ; en revanche le flux d'exécution (`outcome_row`, `run_queries`, `aggregate_rows`, `build_parser`, `main`, environ 175 lignes) est une **copie adaptée** de celui de C, car il code « C » en dur et le runner de C est protégé : un correctif de ce flux dans un runner doit être reporté à la main dans l'autre. Sortie dans `runs/condition_b/<experiment_id>/`. |
| `tests/test_dense_retrieval.py` | pipeline B, séparation du gold, erreurs visibles, adaptateur réel avec seul Ollama simulé. |
| `tests/test_run_condition_b_validation.py` | runner, manifeste, reprise, `json_valid_rate`. |
| `tests/test_condition_b_c_parity.py` | parité B/C et non-régression des correctifs de C (`3485657`). |
| `.gitattributes` | fin de ligne LF pour `*.jsonl` etc. : un `core.autocrlf=true` (Windows) modifierait sinon le SHA-256 du corpus gelé. Conservé de la branche de B. |

## 3. Ce qui a été conservé, remplacé, corrigé

| Élément de la branche de B | Décision | Raison |
|---|---|---|
| Usage de `scripts/dense_retriever.py` (aucun encodeur propre) | conservé | exigence : un seul Dense pour B et C |
| `.gitattributes` | conservé | protège le SHA-256 du corpus sous Windows |
| `GoldStore.load()` (lit **tout** le gold de tous les exemples avant tout usage, sans vérifier le SHA-256 du fichier) | remplacé par `FrozenCorpusGoldStore` | le gold n'est décodé qu'à la demande, après le classement, et le fichier est vérifié contre le SHA-256 gelé |
| `serialize_demo`, `pack_demonstrations` propres à B | supprimés, remplacés par `scripts/demo_packer.py` | un seul packer, sérialisation identique à l'adaptateur et vérifiée à l'exécution (`assert_matches_adapter_prompt`) |
| `TokenCounter` abstrait, tests avec compteur de caractères | remplacé par `GGUFTokenCounter` ; le compteur de caractères ne sert plus qu'aux tests unitaires de logique | le budget de 2 000 tokens doit être compté avec le vocabulaire du GGUF figé, sans repli |
| `run_condition_b` (retrieval, packing, adaptateur sans traces ni erreurs typées) | remplacé par `ConditionBPipeline` | traces de retrieval sans gold, erreurs d'étape visibles (`ConditionBError`), contrôle de longueur de requête dès l'entrée, vérification que le gold couvre exactement les candidats |
| Pas de runner, pas de manifeste | ajoutés | comparabilité avec C |
| Test « parité » qui ne comparait que la taille du corpus | remplacé par des tests de parité B/C réels | la parité était affirmée sans être démontrée |

Un test (`ModuleSurfaceTests`) vérifie que `scripts/dense_retrieval.py` ne redéfinit plus de packer ni de gold store et ne contient
aucune logique d'encodeur.

## 4. Séparation du gold

1. Les candidats exposés au retrieval ne portent que `example_id` et `query_text`.
2. Dense classe, l'ordre est figé (tuple d'identifiants).
3. Le packer demande le gold d'un candidat seulement quand il le visite, après le classement ; les candidats non visités ne sont jamais lus.
4. Le pipeline refuse une source de gold qui ne couvre pas exactement les candidats de Dense (contrôle par appartenance, sans lire de gold) ;
   `FrozenCorpusGoldStore` refuse tout fichier dont le SHA-256 diffère du corpus gelé, et la fabrique par défaut lit le même chemin pour Dense et pour le gold.
5. La trace de retrieval ne contient ni `gold_output` ni le texte des blocs (seulement leur SHA-256).

## 5. Vérifications effectuées (sans appel LLM)

- Suite complète : `python -m unittest discover -s tests` (voir le rapport d'intégration pour les effectifs).
- Parité Dense réelle (E5 réel, CPU FP32) : sur 8 requêtes de validation, le `dense_top20` de B (ids, rangs et scores exacts) est identique à celui de C
  (`runs/condition_c/condition-c-validation-20261219T173524Z`). Mesure de fumée en `--retrieval-only` ; elle n'engage ni le modèle ni le test.
- Parité de requête : avec le même ordre, B et C envoient à Ollama une requête identique octet pour octet (modèle, options d'échantillonnage gelées, schéma, messages).

## 6. Reste à faire (exécutions réelles, non réalisées ici)

- Les 150 requêtes de validation de B dans l'environnement figé : Ollama **0.40.16**, digest du modèle `bb3ac2b9…`, GGUF `1731fe44…`, compteur `llama-tokenize` b12177.
  La machine de l'auteur initial de B exécutait Ollama 0.40.24 (digest `41df9729…`) : l'adaptateur refuse cette combinaison, à juste titre.
- Un vrai bras A dans le même harnais, pour une comparaison appariée A/B/C.
- Limite connue, commune à B, C et D : les exemples récupérés ne portent pas leur date de référence (voir `EXPERIMENT_PLAN.md`). Sur la validation, l'analyse
  de C montre des erreurs d'année cohérentes avec cette limite ; décision de protocole en attente.
