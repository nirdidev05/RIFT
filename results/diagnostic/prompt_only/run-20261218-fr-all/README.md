# Diagnostic prompt-only — 18 décembre 2026

## Portée

Ce dossier contient uniquement les 12 requêtes diagnostiques en français de condition A. Elles ne font pas partie des jeux officiels de validation ou de test et ne doivent pas être utilisées pour régler les méthodes A–D.

## Résultat technique

- 12 appels réels via `scripts/experiment_adapter.py`, modèle Ollama local `qwen2.5-7b-coalition-s0`.
- Condition A pour chaque appel; `demonstrations=[]`.
- Ollama 0.40.16; digest enregistré `bb3ac2b926d03d3d2774b829e4b0b8594e7b465480791d3f2e726e2a8c2a3119`.
- Paramètres et schéma gelés; le corpus n’a pas été modifié.
- 12 réponses JSON analysables et 12 réponses valides selon le schéma.
- Résultat sémantique du diagnostic : 11 correctes, 1 partiellement correcte, aucune incorrecte.
- Limite observée : pour « environ 1 500 EUR », le modèle a rempli `budget_per_person` au lieu de `indicative_budget_per_person`.
- Latence moyenne 10 743 ms; médiane 9 008 ms.
- Le validateur applicatif a classé 4 demandes `needs_clarification`, 7 `ready` et 1 `invalid` (fenêtre retour antérieure au départ).

Les mesures sont diagnostiques et ne constituent pas des résultats scientifiques ni une comparaison A/B/C/D.

## Trace

`8198779833e127efb861fcc59a06524d92d95905215184516628a5971c75a611.jsonl` contient les requêtes, identifiants, paramètres, raw responses, sorties parsées, erreurs, hashes de prompt et latences.

SHA-256 de la trace : `92d8a25bc1c31b7ba0ed71afe31e3ea0d6422e0a46add79a6f926b40952adb9e`.
