# CoalitionTravel — analyse de référence pour RIFT

## Architecture actuelle

CoalitionTravel est une application expérimentale locale. Le flux principal relie une demande en texte libre à une extraction structurée par Ollama, à une validation et une clarification déterministes, puis à une simulation métier. La personne confirme sa demande avant le lancement de la simulation.

La chaîne applicative est répartie entre Streamlit, FastAPI, les services d’application, le domaine métier et l’infrastructure. Le moteur de négociation et de coalition est hérité du TP puis isolé par phases. Les agents sont locaux et synchrones dans un processus Python. Les prix, fournisseurs et capacités sont fictifs : le résultat est une simulation.

Le moteur aval comprend la création de profils et d’unités, l’admissibilité, les coûts de référence, les négociations simulées, la formation exacte des coalitions par DP/IDP et les contrôles croisés, puis une allocation exacte de Shapley. Le MILP est un contrôle, pas le solveur de décision. Les composantes dépassant la limite sont explicitement signalées sans approximation.

## Séparation des chemins

### Extraction et planification

L’adaptateur Ollama produit un TravelRequestDraft conforme au schéma. L’application ancre certaines valeurs dans la demande, vérifie les contraintes, clarifie les champs manquants et conserve les événements. La simulation requiert une confirmation explicite.

### Assistant documentaire RAG

Le service RAG charge les documents texte et Markdown, les découpe, crée des embeddings avec Ollama et stocke vecteurs et métadonnées dans SQLite. La recherche est dense par similarité cosinus avec filtres, Top-K et seuil. Les résultats transportent l’identifiant du document, la source, le texte et le score.

Le RAG est appelé par les routes et la page documentaire. Le parcours normal d’extraction et de planification ne reçoit pas le service RAG. Le code de compréhension permet toutefois une injection optionnelle, et l’adaptateur sait faire une extraction avec contexte. Cet écart rend possible une expérience isolée sans rebrancher la simulation de production.

## Ce qui existe déjà et doit être réutilisé

- Extraction Ollama sans contexte et avec contexte.
- Schéma structuré versionné, contrôle d’identité du modèle servi et traces des appels.
- Service de retrieval dense, index SQLite, filtres de domaine et sources.
- Évaluateur de retrieval avec Precision@K, Recall@K, MRR, nDCG et latence.
- Évaluateur d’injection comparant extraction propre et extraction avec contexte hostile.
- Provenance des expériences : version, empreintes des données et corpus, configuration, commit et état du dépôt.
- Validation déterministe, clarification, ancrage partiel dans le texte et confirmation humaine avant simulation.

## Manques réels pour les quatre variantes

1. Aucun retriever lexical n’est présent dans l’application. BM25/FTS est recommandé dans le dossier de conception général, sans implémentation.
2. Aucun jeu RIFT n’associe les demandes à des passages de preuve et à des jugements de pertinence au niveau nécessaire pour comparer l’extraction.
3. Aucun évaluateur ne compare actuellement les quatre variantes sur les mêmes demandes et les mêmes modèles.
4. Le booléen grounded du service de réponse documentaire vérifie la présence d’au moins une citation numériquement valide. Il ne valide pas l’implication sémantique entre citation et affirmation.
5. ground_draft contrôle certaines valeurs contre le texte initial, mais ne vérifie pas chaque champ contre une preuve documentaire.
6. L’évaluation hostile mesure des changements et des attaques réussies sur un petit jeu; elle n’est pas une estimation du risque dans un corpus réel.

## Résultats existants à rapporter avec leurs limites

Le fine-tuning utilise 1 250 exemples et une validation de 150 exemples. Le rapport final indique 133/150 sur validation contre 0/150 pour le modèle de base dans cette expérience. Le test figé a été interrompu après 16 blocs sur 20; 221 exemples jamais vus ont été mesurés et le modèle de base n’a pas été évalué sur le même test. Il faut donc décrire ce résultat comme partiel, sans substituer la validation au test.

Le retrieval existant repose sur 12 passages fictifs et 12 questions fictives. Les modèles testés atteignent un plafond sur le premier résultat dans ce corpus facile. Les seuils de similarité varient selon le modèle d’embedding. Ce jeu valide les scripts et le stockage, mais ne suffit pas à démontrer une qualité de retrieval généralisable.

Les tests d’injection montrent qu’un contexte hostile peut modifier des sorties même lorsque la chaîne de délimitation est neutralisée. Le garde-fou opérationnel central reste la séparation du RAG et de la décision, avec la validation et la confirmation de la personne.

## Références de vérité

Pour l’état courant, privilégier les rapports finaux et l’architecture d’application de décembre 2026. Les rapports P0 à I4, le rapport historique du TP et le dossier de conception contiennent des états antérieurs ou des propositions de cible. Le dossier de conception mentionne SPADE/XMPP, Qdrant et BM25 comme orientations; ces composants ne décrivent pas l’implémentation courante.
