# Préparation de la condition C — Hybrid BM25 + Dense + RRF

Cette fiche prépare l’implémentation de C. **Aucun retrieval C n’est implémenté ici.** Le protocole existant dans `EXPERIMENT_PLAN.md` reste la référence.

## Entrées et invariants

- Corpus unique : `corpus/data/annotated_examples_v0.2.1.jsonl`, 1 250 exemples train; SHA-256 `a12829c7a2edadc19730e8f0b71c9503c133f6c561b38bed77a9a7603c3ec42b`.
- Indexer/classer uniquement `query_text`. Ne jamais utiliser `gold_output` pour l’indexation, l’embedding, le scoring ou le filtrage.
- Après sélection, transmettre les démonstrations retenues à `ExperimentAdapter.run` comme `{example_id, query_text, gold_output}`, avec `condition="C"`.
- Validation et test sont des requêtes d’évaluation uniquement : aucun de leurs exemples ne rejoint le corpus ou le réglage de retrieval.

## Pipeline convenu

1. Construire deux branches indépendantes sur les mêmes 1 250 candidats : BM25 et recherche dense sur les textes de requête.
2. Appliquer les mêmes règles de filtrage aux deux branches.
3. Fusionner les rangs par RRF, `score(d) = Σ 1 / (60 + rang_branche(d))`; `k=60` est la valeur initiale fixée.
4. Sélectionner le même budget final Top-K en nombre d’exemples et en longueur de contexte que la condition B.
5. Ajouter les gold outputs uniquement pour les exemples retenus, puis appeler l’adaptateur commun. Pas de reranker dans cette première version.

## Décisions à obtenir avant le code

- Confirmer avec B la valeur Top-K et la limite de contexte communes, ainsi que l’interface de sélection attendue.
- Fixer explicitement la configuration d’embedding et sa version, le tokenizer/analyseur BM25, la normalisation des scores de branches et le départage déterministe des égalités.
- Choisir les dépendances disponibles dans l’environnement commun; consigner leurs versions sans changer le modèle ou ses paramètres de génération.

## Contrôles à préparer

- Test unitaire de la formule RRF, de la fusion des candidats présents dans une ou deux branches, et du départage déterministe.
- Test d’intégrité prouvant que les IDs d’index sont exactement ceux du train gelé et qu’aucun ID validation/test n’est présent.
- Test empêchant l’usage de `gold_output` avant la sélection; inspection des traces pour confirmer que seuls les IDs retenus sont passés à l’adaptateur.
- Même requête, même corpus, filtres, Top-K et budget de contexte pour les variantes comparées; aucun réglage basé sur le test.

Cette préparation n’ajoute ni index, ni dépendance, ni code d’exécution, ni résultat de benchmark.
