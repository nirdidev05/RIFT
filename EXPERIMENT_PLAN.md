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

## Benchmark dédié proposé

Le sujet évoque un benchmark indépendant d’environ 100–120 demandes et 30–50 passages. Son rôle n’est pas encore décidé. Cette proposition reste une **décision de protocole distincte en attente**; elle ne remplace ni les 150 requêtes de validation ni les 300 requêtes d’évaluation finale déjà fixées ici. Aucun benchmark supplémentaire n’est créé ou utilisé dans cette phase.

## Mesures et contrôles

Conserver le protocole d’évaluation existant et comparer les mêmes IDs dans A–D : exact match, exactitude par champ, validité JSON/schéma, clarification, hallucination ou valeur non étayée, preuves, injection et latence. Pour D, conserver une enveloppe expérimentale de preuves : identifiant dans le contexte réellement fourni, extrait vérifiable, provenance et abstention/clarification lorsque la preuve est absente ou contradictoire. Une citation bien formée n’est pas à elle seule une preuve sémantique.

Geler pour A–D : GGUF et digest Ollama, runtime, prompt/hash, schéma, date, température/seed/options, corpus, filtres et budget de contexte. Les résultats restent hors des décisions de prix ou de coalition. Cette phase ne met en œuvre aucune méthode de retrieval ni runner expérimental.
