# Plan de comparaison RIFT pour CoalitionTravel

## Question

Évaluer l’effet du retrieval sur l’extraction structurée, et déterminer si le contrôle des preuves réduit les valeurs non justifiées. Les quatre bras utilisent le même modèle, prompt, schéma, paramètres de génération, split d’évaluation et validateur.

## Bras convenus

| ID | Condition | Description |
|---|---|---|
| A | Prompt-only baseline | Modèle fine-tuné, sans contexte récupéré. |
| B | Dense retrieval | Recherche dense et contexte Top-K dans le corpus gelé. |
| C | Hybrid retrieval | Deux branches indépendantes BM25 et dense, puis fusion RRF et contexte Top-K. |
| D | Guarded retrieval | Retrieval dense avec contrôles de provenance, confiance et abstention. |

### C — Paramètres initiaux

- BM25 et dense opèrent séparément sur le même corpus candidat et appliquent exactement les mêmes filtres d’inclusion/exclusion.
- Fusion des rangs par RRF : somme des contributions 1/(k + rang de la branche), avec **k=60** fixé initialement.
- Après fusion, appliquer le même budget final Top-K que B, en nombre d’exemples et limite de contexte.
- Aucun reranker dans cette première version.
- Si le corpus retenu est composé d’exemples annotés, les embeddings portent uniquement sur les textes de requête (requête entrante et champ requête des exemples). Le JSON attendu est joint après sélection, jamais encodé dans le vecteur.
- Régler les paramètres sur validation, jamais sur test.

## Décision de corpus — EN ATTENTE

Le choix n’est pas formellement gelé entre les exemples annotés CoalitionTravel et des passages documentaires/règles de voyage. Ne pas choisir silencieusement l’un des deux ni coder un corpus par défaut. La revue scientifique doit arrêter le corpus, sa version, ses filtres et son manifeste avant implémentation.

Si les exemples annotés sont retenus, indexer exclusivement les IDs de train. Validation et test ne doivent jamais être candidates; le JSON cible d’un exemple ne peut être rendu qu’après sélection. B et C partagent les mêmes candidats. Décrire le partage train/dev/test et publier empreintes et liste d’IDs.

## Données, garde et mesures

CoalitionTravel v0.2.1 distingue train, validation et test. Ne pas réutiliser validation comme test RIFT. Le sujet propose aussi un benchmark dédié (~100–120 demandes et ~30–50 passages) : son rôle et le corpus de retrieval doivent être décidés ensemble avant l’expérience.

D conserve une enveloppe expérimentale de preuves : identifiant dans le contexte réellement fourni, extrait vérifiable, provenance, abstention/clarification si preuve absente ou contradictoire. Une citation bien formée n’est pas une preuve sémantique. Les résultats RIFT restent hors des décisions de prix/coalition.

Geler pour A–D : GGUF et digest Ollama, runtime, prompt/hash, schéma, date, température/seed/options, dataset, corpus, filtres et budget de contexte. Rapporter exact match par requête/champ, validité JSON, clarification, hallucination/non-support, preuves, injection, latence et exemples d’échec. Comparer les mêmes IDs et conserver les erreurs techniques dans le journal.
