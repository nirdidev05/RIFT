# Point de partage pour B et D — diagnostic A en français

Ce diagnostic est conservé séparément des résultats officiels de validation et de test :
results/diagnostic/prompt_only/run-20261218-fr-all/

- Le modèle finement ajusté fonctionne localement avec Ollama 0.40.16, sous l’identifiant épinglé qwen2.5-7b-coalition-s0.
- L’adaptateur partagé a exécuté 12 demandes françaises en condition A, avec demonstrations=[].
- Les 12 réponses sont analysables en JSON et valides selon le schéma. L’évaluation sémantique du diagnostic compte 11 réponses correctes et 1 partiellement correcte.
- Faiblesse observée : « environ 1 500 EUR » a été extrait dans budget_per_person au lieu de indicative_budget_per_person.
- Le modèle, les paramètres de génération, le prompt, le schéma et le corpus gelé sont restés inchangés. Le corpus a toujours 1 250 exemples et son SHA-256 est a12829c7a2edadc19730e8f0b71c9503c133f6c561b38bed77a9a7603c3ec42b.
- Le validateur applicatif est une étape distincte : il a classé 7 demandes ready, 4 needs_clarification et une invalid (dates de retour antérieures au départ).

La trace complète conserve les requêtes, les réponses brutes, les sorties parsées, les paramètres, les hashes et les latences. Son SHA-256 est 92d8a25bc1c31b7ba0ed71afe31e3ea0d6422e0a46add79a6f926b40952adb9e.

Ces chiffres sont uniquement diagnostiques : ils ne sont ni des résultats officiels, ni une comparaison des conditions A/B/C/D. Ils sont fournis pour informer les travaux de B et D et ne doivent pas servir à régler leurs méthodes sur les jeux officiels.
