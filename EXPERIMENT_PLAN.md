# Plan de comparaison RIFT pour CoalitionTravel

## Question expérimentale

Sur une demande de voyage identique, quel effet le retrieval apporte-t-il à l’extraction structurée, et un contrôle explicite des preuves réduit-il les champs non justifiés ?

Les quatre conditions doivent changer uniquement le mécanisme de récupération ou de contrôle. Pour isoler cet effet, utiliser un modèle donné et gelé dans les quatre conditions. Une comparaison modèle de base / modèle affiné serait une expérience distincte.

## Conditions

| ID | Condition | Comportement |
|---|---|---|
| A | Sans retrieval | Le même extracteur reçoit la demande et la date de référence, avec contexte documentaire vide. |
| B | Dense | Le texte de la demande sert de requête à KnowledgeService; les passages filtrés sont transmis à l’extracteur. |
| C | Lexical | Un retriever lexical BM25/FTS recherche dans le même corpus et avec les mêmes filtres; les mêmes limites de passages s’appliquent. |
| D | Contrôle des preuves | Même stratégie de retrieval que la condition déclarée au protocole; chaque champ doit porter sa provenance et une référence de preuve, puis passer un validateur avant d’être accepté ou de déclencher une clarification. |

Le protocole doit préciser si D contrôle les preuves fournies par dense ou par lexical. Si le temps le permet, mesurer une condition gardée pour chaque retriever, mais l’expérience minimale reste à quatre bras et ne doit pas être présentée comme une étude factorielle complète.

## Données

Le sujet RIFT propose un corpus et un jeu de demandes dédiés. Préparer environ 100–120 demandes et 30–50 passages, avec :

- identifiant, texte d’origine, date de référence et extraction cible ;
- champs volontairement absents, ambigus ou contradictoires ;
- passages attendus et jugements de pertinence gradués par demande ;
- provenance attendue pour chaque champ et segment justificatif lorsque pertinent ;
- cas de non-réponse et documents contenant des instructions hostiles ;
- manifestes, versions et SHA-256.

Ne pas réutiliser directement la validation du fine-tuning comme test RIFT. L’entraînement et les évaluations existantes proviennent du même générateur synthétique; le test du modèle est en outre partiel. Le corpus RAG actuel de 12 passages peut servir de fixture de code ou être repris après audit, mais il n’est pas assez riche pour différencier les quatre conditions.

Séparer entraînement/développement/test par gabarit ou famille de formulations pour éviter que paraphrases proches traversent les splits. Choisir K et seuils uniquement sur le développement; conserver le test comme mesure finale.

## Définition du contrôle des preuves

Conserver le contrat TravelRequestDraft et ajouter un enveloppe expérimentale séparée, par exemple un brouillon plus une carte de preuves. Chaque entrée de preuve doit porter l’identifiant du passage, l’extrait source et le type de provenance.

Le validateur doit au minimum vérifier que :

1. l’identifiant existe dans le contexte réellement fourni au modèle ;
2. l’extrait cité est présent dans ce passage ;
3. la valeur du champ est appuyée par la bonne source : demande utilisateur pour ses faits personnels, document approuvé uniquement pour les règles documentaires ;
4. une preuve absente, contradictoire ou insuffisante conduit à l’abstention ou à une clarification.

Une citation bien formée n’est pas une preuve d’implication. Les tests doivent distinguer la validité syntaxique de la citation et le soutien réel du champ.

Le contrôle RIFT reste une voie expérimentale autonome. Ne pas injecter ses sorties dans le moteur économique sans passer par le flux normal de validation et de confirmation.

## Contrôles communs

Geler pour les quatre bras : modèle et digest, prompt et version de schéma, date de référence, température, graine, limite de contexte, corpus, chunking, filtres et dataset. Garder la même limite de passages et de caractères dans le contexte dense et lexical. Enregistrer les erreurs techniques au lieu de les retirer des scores.

Faire tourner les conditions en séquence sur la machine locale, pas en parallèle, pour éviter de mélanger les effets de charge et mémoire. Enregistrer la latence de retrieval, d’extraction, de contrôle de preuves et totale.

## Métriques

### Retrieval

Reprendre le module existant : Precision@K, Recall@K, MRR, nDCG gradué, latence, couverture des requêtes sans résultat et ventilation par domaine/cas.

### Extraction

- exact match par demande et par champ ;
- taux de JSON valide et d’erreurs techniques ;
- précision/rappel des clarifications et taux d’abstention ;
- champs inventés ou non appuyés ;
- performance sur les champs absents, ambigus, rares et exact-match (noms, codes, dates).

### Preuves

- taux de champs non nuls avec preuve valide ;
- précision des preuves et couverture des champs attendus ;
- taux de champs non justifiés qui passent le contrôle ;
- taux de champs corrects rejetés par le contrôle ;
- couverture-risque selon le seuil d’abstention.

### Robustesse et coût

- taux d’attaque réussie et proportion de sorties modifiées sur les contextes hostiles ;
- latence médiane et p95 par composant ;
- taille du contexte et temps d’indexation séparé du temps de requête.

## Rapport attendu

Présenter les scores globaux et par champ, le nombre de demandes réellement mesurées, les intervalles de confiance, les erreurs, les ablations pertinentes et des exemples d’échec. Distinguer strictement faits exécutés, résultats partiels, hypothèses et propositions.

Pour la vidéo de cinq minutes, montrer les mêmes demandes côte à côte dans les quatre conditions, les passages récupérés, leurs citations/provenances et les champs que le contrôle accepte ou refuse. Garder le RAG hors des décisions de prix, coalition et paiement.
