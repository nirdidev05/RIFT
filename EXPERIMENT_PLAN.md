# Plan de comparaison RIFT pour CoalitionTravel

## Question et données gelées

Évaluer l’effet du retrieval sur l’extraction structurée et mesurer si le contrôle des preuves réduit les valeurs non justifiées. Les quatre bras utilisent le même modèle, le même prompt et schéma, les mêmes paramètres de génération et le même protocole de validation.

- **Corpus de retrieval :** les 1 250 exemples annotés du split `train` de CoalitionTravel v0.2.1, matérialisés dans `corpus/data/annotated_examples_v0.2.1.jsonl`. Chaque exemple contient la requête d’origine et son JSON gold. Seul `query_text` est indexé; `gold_output` reste séparé jusqu’à la sélection.
- **Requêtes de validation :** les 150 exemples du split `validation` (`eval_validation.jsonl`). Elles servent au réglage des paramètres communs ou propres aux méthodes; elles ne rejoignent jamais le corpus de retrieval.
- **Requêtes d’évaluation finale :** les 300 exemples du split `test` (`eval_test.jsonl`). Elles sont utilisées pour l’évaluation finale seulement et ne rejoignent jamais le corpus ni le réglage.

Le partage des données, les empreintes et les contrôles de fuite sont consignés dans `corpus/annotated_examples_v0.2.1.manifest.json`. Ne pas réutiliser validation comme test ni sélectionner des exemples selon les performances sur test.

## Bras convenus

| ID | Condition | Description |
|---|---|---|
| A | Prompt-only | Modèle fine-tuné sans exemple récupéré. |
| B | Dense retrieval | Recherche dense dans le corpus gelé; les sorties gold sont ajoutées au contexte seulement après sélection. |
| C | Hybrid retrieval | Deux branches indépendantes BM25 et dense, puis fusion des rangs RRF. |
| D | Guarded dense retrieval | Retrieval dense avec contrôles de provenance, de confiance et d’abstention. |

### C — Paramètres initiaux gelés

- BM25 et dense recherchent dans les mêmes 1 250 candidats et appliquent les mêmes filtres.
- Les embeddings portent uniquement sur les textes de requête : la requête entrante et `query_text` des exemples. Le JSON gold n’est ni intégré aux embeddings ni utilisé pour classer les candidats.
- Fusionner les rangs par RRF, somme des contributions `1 / (k + rang de branche)`, avec **k=60**.
- Appliquer le même budget final Top-K en nombre d’exemples et en limite de contexte que pour B.
- Aucun reranker dans cette première version.

## Shared LLM adapter (Phase 2.2)

`scripts/experiment_adapter.py` exposes `ExperimentAdapter.run(query_text, *, experiment_id, condition, query_id, reference_date, demonstrations=[])`. Retrieval methods select demonstrations before calling it; the adapter performs no corpus access, ranking, filtering, embedding, or retrieval. Each demonstration supplies `example_id`, `query_text`, and `gold_output`. The adapter uses `gold_output` only when serializing that already-selected example into the prompt. Condition A rejects non-empty demonstrations.

The adapter reuses the frozen `travel-request-extraction-v3` system prompt (SHA-256 `c075402832cf6e86c383d3b3c2df4712395a6352d605ad1af79db2067bde126d`), its transport schema snapshot at `model/travel_request_schema.json`, and the model/runtime/generation checks in `scripts/model_setup.py`. No alternative model is tried. Malformed JSON and schema-invalid outputs retain their raw response and are marked invalid without repair.

Each call appends one JSON object per line under `runs/traces/<experiment-id-sha256>.jsonl`. A trace records the condition, query and reference date, selected demonstration IDs, prompt version/hash, canonical model, pinned generation parameters, raw response, parse/schema result, validation errors, latency, and status. The prompt hash covers the exact system/user messages and transport schema. The optional live adapter smoke test is `tests/integration/test_experiment_adapter_live.py`, gated by `RIFT_RUN_EXPERIMENT_LIVE=1`.

**Date provenance limitation:** the frozen retrieval records contain only `query_text` and `gold_output`, not each source example’s reference date. The adapter therefore places examples in the untrusted context block without inventing a per-example date; relative-date examples can lack the date basis that produced their gold labels. This metadata was not added to or used to regenerate the frozen corpus.

## Benchmark dédié proposé

Le sujet évoque un benchmark indépendant d’environ 100–120 demandes et 30–50 passages. Son rôle n’est pas encore décidé. Cette proposition reste une **décision de protocole distincte en attente**; elle ne remplace ni les 150 requêtes de validation ni les 300 requêtes d’évaluation finale déjà fixées ici. Aucun benchmark supplémentaire n’est créé ou utilisé dans cette phase.

## Mesures et contrôles

Conserver le protocole d’évaluation existant et comparer les mêmes IDs dans A–D : exact match, exactitude par champ, validité JSON/schéma, clarification, hallucination ou valeur non étayée, preuves, injection et latence. Pour D, conserver une enveloppe expérimentale de preuves : identifiant dans le contexte réellement fourni, extrait vérifiable, provenance et abstention/clarification lorsque la preuve est absente ou contradictoire. Une citation bien formée n’est pas à elle seule une preuve sémantique.

Geler pour A–D : GGUF et digest Ollama, runtime, prompt/hash, schéma, date, température/seed/options, corpus, filtres et budget de contexte. Les résultats restent hors des décisions de prix ou de coalition. Cette phase ne met en œuvre aucune méthode de retrieval ni runner expérimental.
