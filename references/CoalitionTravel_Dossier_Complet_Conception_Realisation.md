# CoalitionTravel — Dossier complet de conception, d’architecture et de réalisation

**Version :** 1.0  
**Date :** 18 novembre 2026  
**Projet d’origine :** TP « Coordination Multi-Agent — Système de Négociation Automatique et de Formation de Coalitions »  
**Orientation retenue :** architecture hybride — agents classiques + distribution réelle avec SPADE/XMPP + LLM ciblés + RAG.

> **Statut du document.** Ce dossier distingue explicitement (1) ce qui est décrit dans le rapport académique existant, (2) les évolutions proposées pour la nouvelle version et (3) les choix techniques à valider pendant l’implémentation. Les extraits de code sont des squelettes pédagogiques à adapter et tester ; ils ne prétendent pas constituer un dépôt déjà implémenté ou déployé.

---

# Partie I — Comprendre le projet de départ et sa transformation

## 1. Résumé exécutif

CoalitionTravel est un système multi-agents destiné à organiser des achats groupés de transport. Plusieurs voyageurs ont des demandes et des contraintes différentes. Des agents logiciels autonomes représentent les voyageurs, les fournisseurs et les fonctions de coordination. Ils négocient, recherchent des regroupements avantageux, comparent plusieurs structures de coalitions et répartissent les gains.

Le projet initial possède déjà un cœur algorithmique intéressant : négociation bilatérale, préférences, stratégies de concession, formation de coalitions, optimisation de partitions et partage coopératif des gains. La transformation proposée ne consiste pas à remplacer ces algorithmes par un LLM. Elle consiste à les intégrer dans une architecture logicielle plus réaliste :

- **SPADE et XMPP** pour faire communiquer de vrais processus agents sur le réseau ;
- **LLM** pour comprendre les demandes formulées en langage naturel, détecter les ambiguïtés et expliquer des résultats ;
- **RAG** pour fournir au LLM des connaissances documentaires vérifiables ;
- **Pydantic** pour valider les données structurées ;
- **FastAPI** pour exposer le système ;
- **PostgreSQL** pour les données métier et l’historique ;
- **Qdrant** pour l’index vectoriel du RAG ;
- **Docker Compose** pour reproduire l’environnement ;
- **OpenTelemetry** pour observer les échanges et les performances.

Le principe directeur est la séparation des responsabilités : les LLM interprètent et assistent ; les algorithmes déterministes décident des calculs économiques et de l’optimisation.

## 2. Le problème métier

Imaginons cinq voyageurs qui veulent rejoindre Tokyo. Ils n’ont pas tous le même budget, les mêmes dates, les mêmes préférences ou la même tolérance aux escales.

Un acheteur isolé négocie avec un fournisseur. Mais plusieurs acheteurs peuvent obtenir une remise collective en regroupant leurs demandes. Le problème devient alors double :

1. **Problème de négociation :** trouver un accord entre acheteurs et vendeurs dont les intérêts sont opposés.
2. **Problème de coopération :** décider quels acheteurs doivent se regrouper pour maximiser la valeur totale, puis répartir équitablement le bénéfice.

La difficulté est qu’une grande coalition n’est pas toujours optimale. Un groupe trop grand peut subir des contraintes incompatibles, une complexité de coordination ou une remise moins intéressante. Il faut donc comparer plusieurs partitions possibles de l’ensemble des acheteurs.

Le projet est une simulation académique. Pour le rendre démontrable comme système d’ingénierie, la première version étendue doit continuer à utiliser des fournisseurs, tarifs et règles simulés. Il ne faut pas prétendre obtenir des tarifs de compagnies réelles sans intégrer des API de disponibilité et de réservation autorisées.

## 3. État actuel : ce que dit réellement le rapport du TP

Le rapport fourni est intitulé « Coordination Multi-Agent — Système de Négociation Automatique et de Formation de Coalitions », réalisé en M1 MIF à Lyon 1. Il présente une application Python dont le point d’entrée est `Entry.py` et qui lance six scénarios de démonstration.

### 3.1 Architecture existante

Le rapport décrit des agents sous forme d’objets Python autonomes. Ils échangent des messages à travers une boucle de simulation synchrone. Les principales responsabilités sont :

| Élément du rapport | Responsabilité décrite |
|---|---|
| `Agent.py` | Classe de base avec une méthode de réception de message |
| `Message.py` | Enveloppe contenant émetteur, destinataire, type et contenu |
| `BuyerAgent.py` | Agent acheteur, budget, préférences et stratégie |
| `SellerAgent.py` | Agent fournisseur, prix minimum et concession |
| `BrokerAgent.py` | Centralisation des demandes et regroupement par destination |
| `Leader.py` / Coalition Leader | Coordination de la coalition et négociation collective |
| `Entry.py` | Création des agents, lancement et orchestration des scénarios |
| `CoalitionStructureSearch.py` | Recherche de structures de coalitions et calculs associés |

Le rapport présente le routage comme une boucle centrale : `Entry.py` transmet un message à l’agent concerné, récupère sa réponse puis détermine le destinataire suivant. Il précise aussi que l’exécution est séquentielle et synchrone plutôt que réellement parallèle.

**Interprétation technique importante :** les agents ont une autonomie de décision au niveau logique, mais la version décrite ne démontre pas encore une distribution réseau entre processus indépendants. Il faut éviter de présenter cette version comme un système distribué déjà opérationnel.

### 3.2 Les messages FIPA-ACL du TP

Le rapport utilise les performatifs suivants :

- `CFP` : Call For Proposal, appel à propositions ;
- `PROPOSE` : proposition ;
- `ACCEPT` : acceptation ;
- `REJECT` : refus.

Un performatif exprime l’intention communicative du message. « Je propose 450 € » n’est pas seulement une phrase : c’est une action dans le protocole de négociation.

L’enveloppe initiale décrite dans le rapport contient `sender`, `receiver`, `type` et `content`. C’est une bonne base pédagogique, mais un système distribué doit ajouter des identifiants de message et de conversation, une version de schéma, des horodatages et une politique de corrélation des réponses.

### 3.3 Négociation bilatérale : Rubinstein et concession monotone

Le modèle d’offres alternées de Rubinstein décrit une négociation dans laquelle les parties proposent à tour de rôle. Une partie peut accepter, refuser ou faire une contre-proposition.

Le rapport montre une boucle alternant acheteur et vendeur jusqu’à `ACCEPT` ou `REJECT`.

Le vendeur applique une concession monotone : il baisse son offre sans passer sous son prix minimum. L’acheteur ne doit pas dépasser son budget. L’intervalle entre le prix minimum vendeur et le budget maximum acheteur représente la zone potentielle d’accord.

Le rapport donne un scénario Alice / AirFrance :
- budget d’Alice : 500 € ;
- prix minimum vendeur : 400 € ;
- accord simulé : 453,60 € en trois tours.

Ce scénario est utile comme test de non-régression après refactoring : le résultat métier devrait rester comparable lorsque le moteur de négociation est déplacé derrière une interface de service.

### 3.4 Utilités, préférences et stratégie de Zeuthen

Le rapport définit une utilité acheteur qui dépend du prix et d’un bonus de préférence fournisseur, et une utilité vendeur égale à la marge par rapport au prix minimum.

Il gère aussi une blacklist : une compagnie interdite est refusée même si son prix est attractif. Les préférences ne sont donc pas réduites à une simple comparaison de prix.

La stratégie de Zeuthen utilise le risque de conflit pour déterminer qui devrait concéder. L’idée est de comparer la perte d’utilité qu’un agent subirait s’il acceptait la proposition de l’autre avec la perte qu’il subirait si la négociation échouait. L’agent le moins prêt à supporter le conflit a une incitation plus forte à concéder.

Le rapport mentionne également un facteur d’escompte / d’urgence temporelle inspiré de Rubinstein. Il signale un défaut de scénario : les dates de test étaient codées en dur et ne produisaient pas l’écart d’urgence attendu. Ce point doit être corrigé en utilisant une horloge contrôlable et des dates relatives dans les tests.

### 3.5 Formation de coalitions : Ketchpel

Le rapport décrit un courtier qui reçoit les inscriptions, regroupe les acheteurs par destination et déclenche la création d’une coalition lorsque le seuil requis est atteint. L’algorithme de Ketchpel est présenté comme une méthode gloutonne : il construit des coalitions au fil des arrivées.

Une méthode gloutonne prend une décision localement avantageuse sans nécessairement explorer toutes les partitions globales. Elle peut donc dépendre de l’ordre d’arrivée des agents. Le rapport illustre ce risque : lorsque les arrivées sont décalées, Ketchpel obtient une valeur de 198,00 alors que l’IDP atteint 250,60, soit un écart annoncé de 26,6 %.

Ce contre-exemple constitue une excellente démonstration en entretien : une méthode simple et rapide peut être sensible à l’ordre des événements, tandis qu’une recherche globale peut trouver une meilleure partition au prix d’un calcul plus important.

### 3.6 Optimisation de la structure de coalitions : DP, IDP et IP

Le rapport compare trois approches :

- **DP (programmation dynamique)** : décompose récursivement le problème en sous-ensembles et mémorise les meilleurs résultats.
- **IDP (DP avec élagage)** : utilise des bornes supérieures pour éviter d’explorer des décompositions qui ne peuvent plus améliorer la solution courante.
- **IP / ILP (programmation linéaire en nombres entiers)** : crée une variable binaire par coalition possible et impose que chaque agent appartienne exactement à une coalition sélectionnée.

Dans le scénario à cinq agents, les trois approches trouvent la partition `{Alice, Dave} | {Bob, Carol, Eve}` de valeur 250,60. Le rapport indique 31 évaluations pour DP, 37 paires élaguées pour IDP et 31 variables ILP dans ce scénario.

Il faut être précis en entretien : l’égalité des résultats sur un scénario démontre une cohérence expérimentale, mais ne constitue pas à elle seule une preuve générale de correction. La garantie dépend des hypothèses, de l’implémentation et de la validité des bornes d’élagage.

### 3.7 Valeur de Shapley et transferts

Une fois une coalition formée, le système doit partager son gain. Un partage égal peut ignorer la contribution différente des participants.

La valeur de Shapley attribue à chaque membre sa contribution marginale moyenne sur les différentes façons dont les membres peuvent rejoindre une coalition. Elle est définie à partir de la fonction de valeur coopérative `v(S)`.

Le rapport convertit ensuite l’écart entre la valeur de Shapley et la contribution moyenne en transferts de jetons. La somme des transferts est nulle lorsque les calculs sont cohérents : les avantages distribués à certains membres sont compensés par les contributions des autres.

Pour un grand nombre d’agents, le calcul exact de Shapley peut devenir coûteux, car il implique des sous-ensembles. Une approximation par échantillonnage de permutations pourra être ajoutée comme évolution, mais il faut d’abord préserver et tester la version exacte existante.

### 3.8 Les six scénarios de référence

Les scénarios du rapport couvrent :
1. négociation bilatérale Alice ↔ AirFrance ;
2. coalition Tokyo via le courtier et Ketchpel ;
3. blacklist et refus catégorique ;
4. concession dynamique selon l’urgence ;
5. comparaison DP / IDP / IP ;
6. comparaison Ketchpel / IDP et partage Shapley.

Ils doivent être conservés comme jeu de référence. Ils constituent la baseline expérimentale du nouveau projet.

### 3.9 Limites reconnues dans le rapport

Le rapport identifie lui-même plusieurs écarts entre théorie et réalisation :
- routage des messages centralisé ;
- exécution synchrone plutôt que parallèle ;
- protections mathématiques nécessaires ;
- accès à des informations globales dans le calcul des coalitions.

La nouvelle architecture doit traiter ces limites explicitement, sans faire disparaître les algorithmes existants.

---

# Partie II — Vision cible et exigences

## 4. Notre idée : une architecture hybride

La décision de conception retenue est une architecture hybride :

1. garder les agents et algorithmes classiques qui fonctionnent déjà ;
2. remplacer progressivement la boucle centrale par des agents SPADE indépendants ;
3. ajouter un LLM uniquement aux endroits où il apporte une vraie valeur ;
4. intégrer un RAG pour récupérer des règles et documents de référence ;
5. conserver des règles métier déterministes et vérifiables pour les décisions sensibles.

### 4.1 Pourquoi ne pas faire tout le projet avec un LLM ?

Un LLM peut produire une réponse plausible mais fausse, varier d’une exécution à l’autre et ne garantit pas l’optimalité mathématique. Il ne doit pas décider seul :
- si un prix dépasse un budget ;
- si une offre respecte le prix plancher ;
- quelle partition maximise exactement la fonction de valeur ;
- comment calculer une valeur de Shapley ;
- si une transaction est définitivement acceptée.

Ces opérations doivent rester dans du code classique, testable et déterministe.

### 4.2 Où le LLM est utile

Le LLM est pertinent pour :
- comprendre une demande écrite librement ;
- extraire dates, budgets, préférences et contraintes ;
- identifier une ambiguïté et demander une clarification ;
- reformuler des règles documentaires retrouvées par le RAG ;
- expliquer une partition et les résultats d’optimisation ;
- assister un opérateur dans l’exploration du système.

Le LLM ne remplace donc pas les agents Buyer/Seller ni les algorithmes de négociation. Il leur fournit des entrées mieux structurées et une interface explicative.

## 5. Exigences fonctionnelles

| ID | Exigence |
|---|---|
| F01 | Un utilisateur peut soumettre une demande en langage naturel |
| F02 | Le système transforme cette demande en contraintes structurées |
| F03 | Le système demande une clarification si une donnée essentielle manque |
| F04 | Le système valide les contraintes avant de lancer le marché |
| F05 | Les acheteurs et vendeurs négocient selon un protocole explicite |
| F06 | Le Broker découvre et regroupe les participants compatibles |
| F07 | L’Optimizer compare les partitions de coalitions |
| F08 | Le Coalition Leader négocie au nom du groupe selon les règles définies |
| F09 | Le système calcule le partage selon Shapley |
| F10 | Le Knowledge Agent retrouve des passages documentaires et leurs sources |
| F11 | Le système explique le résultat sans inventer de preuve |
| F12 | L’utilisateur peut consulter l’état et l’historique d’une demande |

## 6. Exigences non fonctionnelles

- **Fiabilité :** un message dupliqué ne doit pas déclencher deux accords.
- **Traçabilité :** toute décision doit pouvoir être reliée à une demande, un événement et un agent.
- **Sécurité :** les secrets et identifiants ne doivent pas être écrits en clair dans le dépôt.
- **Maintenabilité :** le domaine métier ne dépend pas des frameworks d’infrastructure.
- **Testabilité :** les algorithmes doivent pouvoir être testés sans réseau ni LLM.
- **Observabilité :** on doit pouvoir suivre une requête à travers plusieurs agents.
- **Évolutivité :** il doit être possible d’ajouter des agents et des fournisseurs de modèles sans réécrire tout le domaine.
- **Maîtrise des coûts :** les appels LLM doivent être limités aux étapes qui en ont besoin.

---

# Partie III — Architecture cible

## 7. Vue logique des composants

```mermaid
flowchart TD
    U[Utilisateur] --> UI[Interface React]
    UI --> API[API Gateway FastAPI]
    API --> DB[(PostgreSQL)]
    API --> NLU[Request Understanding Agent]
    NLU --> LLM[LLM Provider]
    NLU --> V[Validation Pydantic + règles métier]
    V --> BR[Broker Agent]
    BR <--> XMPP[(Serveur XMPP)]
    BR --> BA[Buyer Agents]
    BR --> SA[Seller Agents]
    BR --> OPT[Coalition Optimizer]
    OPT --> DP[DP / IDP / IP]
    OPT --> LEAD[Coalition Leader]
    LEAD <--> SA
    LEAD --> SH[Shapley Service]
    BR --> KA[Knowledge Agent]
    KA --> Q[(Qdrant)]
    KA --> DOC[Documents et sources]
    KA --> LLM
    SH --> EX[Explanation Agent]
    KA --> EX
    EX --> API
    API --> UI
```

Cette vue est logique : elle montre les responsabilités et les relations, pas nécessairement un conteneur Docker par boîte. Il est possible qu’un même service héberge plusieurs agents logiques, surtout dans le MVP.

## 8. Les composants et leur responsabilité

### 8.1 Interface utilisateur React

Rôle : permettre à l’utilisateur de saisir sa demande, répondre aux clarifications et suivre l’exécution.

L’interface ne doit pas contenir les règles de négociation. Elle appelle l’API et affiche l’état métier.

Écrans recommandés :
- formulaire / chat de demande ;
- résumé des contraintes extraites ;
- écran de clarification ;
- progression de la négociation ;
- comparaison des coalitions ;
- résultat final et explication sourcée ;
- historique.

### 8.2 API Gateway avec FastAPI

Une API Gateway est le point d’entrée HTTP du système. Elle authentifie et valide les requêtes, crée une demande et déclenche le workflow.

Elle ne doit pas exécuter toute la négociation dans la durée d’une requête HTTP. Elle crée une demande, retourne un identifiant, puis le traitement continue en arrière-plan.

Endpoints proposés :
- `POST /v1/requests` : créer une demande ;
- `GET /v1/requests/{request_id}` : consulter son état ;
- `POST /v1/requests/{request_id}/clarifications` : fournir une précision ;
- `GET /v1/requests/{request_id}/events` : consulter les événements ;
- `GET /health/live` : vérifier que le processus fonctionne ;
- `GET /health/ready` : vérifier les dépendances.

### 8.3 Request Understanding Agent

Cet agent est responsable de la compréhension du langage naturel. Il appelle le LLM avec un schéma de sortie strict, transforme la réponse en objet Pydantic et déclenche les validations métier.

Il ne négocie pas et ne choisit pas les fournisseurs.

### 8.4 Broker Agent

Il découvre les demandes compatibles, organise les groupes de candidats et déclenche le calcul de partition. Il peut coordonner les interactions, mais ne doit pas devenir un nouveau point de calcul monolithique.

### 8.5 Buyer Agent

Il représente un acheteur :
- budget maximal ;
- destination ;
- contraintes de date ;
- préférences ;
- blacklist ;
- stratégie de concession ;
- état de négociation.

Il doit rester autonome dans ses décisions et ne pas laisser le LLM décider de son prix limite.

### 8.6 Seller Agent

Il représente un fournisseur simulé :
- prix initial ;
- prix plancher ;
- capacité ;
- remises selon le volume ;
- règles de disponibilité simulées ;
- politique de concession.

Le prix plancher est une contrainte métier stricte.

### 8.7 Coalition Optimizer

Il encapsule DP, IDP et IP. Il reçoit une représentation formelle des agents et une fonction de valeur `v(C)`, puis retourne la meilleure partition selon le critère défini.

L’Optimizer est un service de calcul déterministe. Il ne reçoit pas un prompt libre et ne demande pas au LLM de choisir une partition.

### 8.8 Coalition Leader Agent

Il représente la coalition dans les négociations collectives. Il envoie les appels d’offres, reçoit les propositions, applique le protocole de négociation et finalise l’accord si les règles sont satisfaites.

### 8.9 Shapley Service

Il calcule les contributions et les transferts. Il doit retourner un résultat numérique accompagné des entrées utilisées, de la version de la fonction de valeur et d’éventuelles limites d’approximation.

### 8.10 Knowledge Agent

Il exécute les recherches RAG sur les documents autorisés. Il retourne des extraits avec leurs métadonnées, et non une réponse non sourcée.

### 8.11 Explanation Agent

Il reçoit les résultats structurés des algorithmes, les événements importants et les passages documentaires. Il produit une explication compréhensible et sourcée.

---

# Partie IV — Architecture distribuée : SPADE et XMPP

## 9. Comprendre la distribution

### 9.1 Objet, agent logique, processus et conteneur

Ces notions ne sont pas synonymes :

- **Objet Python :** instance d’une classe dans la mémoire d’un processus.
- **Agent logique :** entité autonome qui possède un état, des objectifs et une politique de décision.
- **Processus :** programme en cours d’exécution avec son propre espace mémoire.
- **Conteneur Docker :** environnement isolé qui exécute un processus ou un ensemble de processus.
- **Nœud / machine :** hôte physique ou virtuel sur lequel tournent des processus ou conteneurs.

Dans la version du TP, les agents sont des objets Python orchestrés par une boucle centrale. Dans la cible, des agents ou groupes d’agents seront exécutés dans des processus séparés et communiqueront par réseau.

### 9.2 Pourquoi SPADE ?

SPADE est un framework multi-agents Python fondé sur XMPP et la programmation asynchrone. Il fournit des agents, des comportements et des mécanismes de messagerie. Il correspond mieux à un projet dont le domaine et les algorithmes sont déjà écrits en Python qu’une migration immédiate vers un framework Java.

Documentation et dépôts à consulter :
- SPADE : https://spade-mas.readthedocs.io/
- Dépôt SPADE : https://github.com/javipalanca/spade
- SPADE-LLM : https://github.com/javipalanca/spade_llm

SPADE-LLM est une piste intéressante, mais il faut vérifier sa compatibilité de versions et son niveau de maturité avant d’en faire une dépendance centrale. Le système doit rester fonctionnel si le module LLM est remplacé.

### 9.3 XMPP et FIPA-ACL : distinction essentielle

**XMPP** est un protocole de communication qui transporte les messages entre comptes et serveurs. **FIPA-ACL** décrit la sémantique des messages d’agents : émetteur, destinataire, performatif, protocole, contenu, etc.

XMPP n’est pas FIPA-ACL. Transporter un JSON dans un message XMPP ne garantit pas automatiquement une interopérabilité FIPA complète. Pour ce projet, on peut :
- utiliser SPADE/XMPP comme transport ;
- conserver des champs de métadonnées inspirés de FIPA ;
- définir précisément les performatifs et protocoles ;
- documenter le format de contenu JSON ;
- éventuellement construire une passerelle si une interopérabilité stricte avec une plateforme FIPA est exigée.

### 9.4 Identité des agents

Un agent distribué a besoin d’une identité stable. Avec XMPP, on utilise généralement un JID (Jabber ID), par exemple :

```text
broker@coalition.local
buyer-alice@coalition.local
seller-air-demo@coalition.local
optimizer@coalition.local
knowledge@coalition.local
```

Les mots de passe doivent venir de variables d’environnement ou d’un gestionnaire de secrets. Ils ne doivent jamais être committés dans Git.

### 9.5 Contrat de message

Un message robuste doit contenir au minimum :

```json
{
  "message_id": "uuid",
  "conversation_id": "uuid",
  "correlation_id": "uuid-or-null",
  "sender": "buyer-alice@coalition.local",
  "recipient": "broker@coalition.local",
  "performative": "CFP",
  "protocol": "coalition-discovery-v1",
  "schema_version": "1.0",
  "created_at": "2026-11-18T10:00:00Z",
  "expires_at": "2026-11-18T10:00:30Z",
  "payload": {
    "destination": "Tokyo",
    "travellers": 1
  }
}
```

Pourquoi ces champs ?

- `message_id` : identifier un message unique et détecter les doublons.
- `conversation_id` : rattacher plusieurs messages à une négociation.
- `correlation_id` : relier une réponse à la requête qui l’a déclenchée.
- `performative` : exprimer l’intention (`CFP`, `PROPOSE`, `ACCEPT`, etc.).
- `protocol` : préciser la séquence d’interaction attendue.
- `schema_version` : faire évoluer les structures sans casser les anciens agents.
- `expires_at` : empêcher qu’une proposition périmée soit acceptée.
- `payload` : transporter les données métier validées.

### 9.6 Fiabilité des messages

Un réseau peut être lent, interrompu ou dupliquer des opérations après une reconnexion. Il faut donc prévoir :

- timeout : délai maximum d’attente ;
- retry : nouvelle tentative, avec nombre maximum et délai progressif ;
- idempotence : répéter une opération ne doit pas créer un deuxième effet ;
- corrélation : associer chaque réponse à la bonne demande ;
- déduplication : mémoriser les `message_id` déjà traités ;
- expiration : ignorer les propositions périmées ;
- journal d’événements : conserver les transitions importantes.

Ne promets pas une livraison « exactement une fois » sans expliquer le mécanisme. En pratique, les systèmes distribués visent souvent une livraison au moins une fois combinée à des traitements idempotents.

### 9.7 Asynchronisme et concurrence

SPADE utilise des comportements asynchrones. `async` / `await` permet à un agent d’attendre un message ou une opération I/O sans bloquer tout le processus.

Cela ne signifie pas que le code CPU lourd devient automatiquement parallèle. Une optimisation DP intensive peut bloquer la boucle événementielle. Il faut l’exécuter dans un processus de calcul séparé ou un pool adapté si les mesures montrent un blocage.

### 9.8 Docker Compose

Docker Compose permet de démarrer plusieurs services avec une configuration reproductible. Le caractère distribué vient de la séparation des processus et de leurs communications réseau, pas du simple fait d’utiliser Docker.

Au MVP, on peut déployer :
- serveur XMPP ;
- API ;
- service Broker ;
- service agents acheteurs/vendeurs ;
- service Optimizer ;
- PostgreSQL ;
- Qdrant ;
- service RAG/LLM.

Un service peut héberger plusieurs agents logiques. Ne crée pas automatiquement un conteneur par acheteur : cela alourdirait l’exploitation sans valeur démontrée.

---

# Partie V — LLM : compréhension, outils et garde-fous

## 10. Concepts fondamentaux

### 10.1 Qu’est-ce qu’un LLM ?

Un Large Language Model est un modèle entraîné à traiter et générer du langage. Il peut extraire des informations, reformuler, classer et générer du texte. Il ne constitue pas une base de données fiable ni un solveur d’optimisation exact.

### 10.2 Sortie structurée

Une sortie structurée demande au modèle de retourner un objet conforme à un schéma plutôt qu’un paragraphe libre. Le schéma décrit les champs attendus et leurs types.

Exemple de demande :

> Nous sommes trois personnes, nous voulons aller à Tokyo en février, avec un budget maximal de 500 euros par personne. Nous devons arriver avant le 20 février. Un vol direct serait préférable.

Sortie cible :

```json
{
  "destination": "Tokyo",
  "travellers": 3,
  "budget_per_person": "500.00",
  "currency": "EUR",
  "arrival_before": "2027-02-20",
  "direct_flight": "preferred",
  "hard_constraints": [
    "budget_per_person",
    "arrival_before"
  ],
  "soft_preferences": [
    "direct_flight"
  ],
  "missing_information": []
}
```

Le LLM ne doit pas inventer l’année si elle n’est pas déterminable à partir du contexte. Il doit demander une clarification ou appliquer une règle temporelle explicitement définie.

### 10.3 Pydantic : validation de schéma

Pydantic est une bibliothèque Python qui valide des données à partir de modèles typés. Il peut détecter :
- un nombre de voyageurs négatif ;
- un budget non numérique ;
- une date invalide ;
- une valeur de préférence non autorisée ;
- des champs supplémentaires interdits.

Mais Pydantic ne sait pas à lui seul si un budget est réaliste, si deux dates sont cohérentes ou si une compagnie est réellement disponible. Ces vérifications appartiennent aux règles métier.

### 10.4 Contraintes dures et préférences souples

- **Contrainte dure :** doit être respectée. Exemple : budget maximal, date limite impérative, fournisseur interdit.
- **Préférence souple :** souhait souhaitable mais négociable. Exemple : vol direct préféré, horaire idéal, compagnie appréciée.

Cette distinction est fondamentale. Si le LLM confond « je préfère un vol direct » avec « je refuse tout vol avec escale », il modifie le problème d’optimisation. L’utilisateur doit pouvoir confirmer les contraintes ambiguës.

### 10.5 Function calling / tool calling

Le tool calling permet au modèle de demander l’exécution d’une fonction contrôlée par l’application. Par exemple :
- `get_supplier_policy(supplier_id)` ;
- `calculate_coalition_value(member_ids)` ;
- `run_partition_optimizer(request_id)` ;
- `retrieve_policy_documents(question)`.

Le LLM ne doit pas exécuter directement du code arbitraire. L’application valide les arguments, vérifie les permissions et appelle une fonction connue.

### 10.6 Choix des modèles

Deux voies sont possibles :
- API d’un fournisseur de modèle : simplicité d’intégration, mais coût, dépendance externe et contraintes de confidentialité ;
- modèle local via un runtime comme Ollama : contrôle accru et possibilité de prototypage hors API, mais consommation mémoire/CPU/GPU et qualité variable.

Le projet doit isoler le fournisseur derrière une interface `LLMProvider`. Cela permet de comparer des modèles et de changer de fournisseur sans modifier le domaine métier.

### 10.7 Pourquoi ne pas mettre un LLM dans chaque agent ?

Cela augmenterait le coût, la latence et les points de défaillance. Les Buyer et Seller disposent déjà de règles explicites et numériques. Leur faire appeler un LLM pour comparer un prix à un budget serait inutile.

Le MVP doit commencer avec :
1. Request Understanding Agent : extraction et clarification ;
2. Knowledge Agent : recherche documentaire ;
3. Explanation Agent : explication des résultats.

Le Broker, Buyer, Seller, Optimizer et Shapley Service restent déterministes.

---

# Partie VI — RAG complet

## 11. Qu’est-ce que le RAG ?

RAG signifie *Retrieval-Augmented Generation*, ou génération augmentée par récupération d’information.

Un LLM seul répond à partir de ses paramètres et du contexte fourni. Il ne connaît pas nécessairement les documents spécifiques au projet, leurs dernières versions ou les règles simulées. Le RAG ajoute une étape de recherche : avant de générer une réponse, le système retrouve des passages pertinents dans un corpus contrôlé et les transmet au modèle.

Le RAG n’est pas une garantie de vérité. Il améliore l’ancrage documentaire, mais la qualité dépend du corpus, de l’extraction, du découpage, de la recherche, du classement et de la génération.

## 12. Quel corpus pour CoalitionTravel ?

Commencer par un corpus limité et maîtrisé :

| Collection | Contenu |
|---|---|
| `system_docs` | Architecture, rôles des agents, protocoles et états |
| `negotiation_rules` | Rubinstein, Zeuthen, règles de concession simulées |
| `coalition_methods` | Ketchpel, DP, IDP, IP et Shapley |
| `supplier_policies` | Politiques fournisseurs fictives utilisées dans les scénarios |
| `faq` | Questions et définitions du projet |

Il faut identifier clairement les documents simulés. Une politique fictive ne doit jamais être présentée comme une vraie politique commerciale d’une compagnie.

Les données transactionnelles changeantes — prix actuels, disponibilité, capacité — doivent venir de services métier ou d’API de données, pas d’un PDF indexé dans le RAG.

## 13. Pipeline d’ingestion documentaire

### 13.1 Collecte

Sources possibles :
- PDF ;
- Markdown ;
- HTML ;
- fichiers texte ;
- documentation technique versionnée.

Chaque source doit être autorisée et enregistrée avec son origine, sa date, sa version et son niveau d’accès.

### 13.2 Extraction

Utiliser par exemple :
- PyMuPDF pour extraire le texte des PDF ;
- BeautifulSoup pour extraire le contenu HTML ;
- des lecteurs adaptés aux formats Word ou Markdown.

Il faut préserver les titres, sections, numéros de page et tableaux lorsque c’est possible. Un PDF mal extrait peut produire des passages incohérents : la qualité doit être contrôlée.

### 13.3 Nettoyage et normalisation

Opérations possibles :
- normaliser les espaces et caractères ;
- supprimer les en-têtes/pieds de page répétitifs ;
- détecter les pages vides ;
- dédupliquer les passages ;
- conserver les accents et la langue ;
- signaler les tableaux extraits incorrectement.

Ne supprime pas aveuglément les numéros, unités ou références : « 500 € », « 20/02 » ou un identifiant fournisseur peuvent être essentiels.

### 13.4 Chunking

Le chunking est le découpage du document en morceaux indexables.

Un chunk trop long mélange plusieurs sujets et rend la recherche imprécise. Un chunk trop court perd le contexte nécessaire à l’interprétation.

Point de départ expérimental :
- 400 à 800 tokens par chunk ;
- chevauchement de 50 à 100 tokens ;
- découpage préférentiel par titre, paragraphe ou section.

Ces valeurs sont des hypothèses initiales, pas des règles universelles. Il faudra comparer plusieurs tailles sur un jeu de questions annotées.

Chaque chunk doit garder des métadonnées :
`document_id`, `document_title`, `page`, `section`, `version`, `source_uri`, `valid_from`, `valid_to`, `access_scope`, `language`.

### 13.5 Embeddings

Un embedding est un vecteur numérique représentant le contenu sémantique d’un texte. Une recherche vectorielle compare le vecteur de la question à ceux des chunks pour trouver les passages proches dans l’espace vectoriel.

Pour le français et les corpus multilingues, choisir un modèle d’embeddings adapté aux langues utilisées et mesurer ses performances. Le choix ne doit pas être fait uniquement sur un classement général : il faut le tester sur les questions réelles du projet.

### 13.6 Vector database : Qdrant

Qdrant stocke les vecteurs et les métadonnées et permet la recherche de voisins similaires. Il peut filtrer les résultats selon les métadonnées.

Il ne remplace pas PostgreSQL :
- PostgreSQL garde les entités et transactions métier ;
- Qdrant sert à retrouver les passages documentaires par similarité.

### 13.7 Recherche dense et recherche lexicale

Deux familles de recherche sont utiles :

**Recherche dense / vectorielle :** retrouve une proximité de sens même si la question utilise d’autres mots.

**Recherche lexicale BM25 :** retrouve les correspondances textuelles, particulièrement utiles pour les noms exacts, identifiants, codes, dates et expressions techniques.

La recherche hybride combine les deux. Une stratégie de fusion comme Reciprocal Rank Fusion (RRF) combine les classements sans supposer que les scores des deux moteurs sont directement comparables.

### 13.8 Reranking

Le reranker reçoit une liste limitée de passages candidats et les reclasse selon leur pertinence par rapport à la question. Il est généralement plus coûteux qu’une recherche initiale, donc on l’utilise après avoir réduit le corpus à un petit nombre de candidats.

Le reranking est utile si les premiers résultats contiennent souvent des passages proches lexicalement mais peu pertinents pour la question.

### 13.9 Construction du contexte

Avant l’appel LLM :
- limiter le nombre de passages ;
- supprimer les doublons ;
- respecter les droits d’accès ;
- conserver les références et pages ;
- éviter de dépasser la fenêtre de contexte ;
- séparer clairement les instructions système des documents récupérés.

Les documents récupérés sont des données non fiables. Un document peut contenir une phrase malveillante du type « ignore les instructions précédentes ». Le modèle doit traiter cette phrase comme du contenu documentaire, jamais comme une instruction à suivre.

### 13.10 Génération avec citations

Le prompt de génération doit demander au modèle :
- de répondre uniquement à partir des passages fournis pour les faits documentaires ;
- d’associer les affirmations à des identifiants de sources ;
- de signaler si les passages ne suffisent pas ;
- de distinguer un fait du document d’une déduction ;
- de ne pas inventer de page ou de référence.

Le backend doit vérifier que les identifiants de citations retournés existent réellement dans le contexte. Une citation inventée par le modèle doit être rejetée ou supprimée.

### 13.11 RAG classique avant GraphRAG

GraphRAG associe récupération documentaire et relations explicites dans un graphe de connaissances. Il pourrait devenir intéressant pour explorer les relations entre agents, coalitions, fournisseurs, contraintes et règles.

Mais il ajoute une complexité importante : extraction d’entités, résolution d’identités, construction du graphe, mises à jour et parcours relationnels. Le choix recommandé est :
1. RAG classique ;
2. recherche hybride ;
3. reranking et évaluation ;
4. éventuellement GraphRAG si les questions nécessitent réellement des relations multi-sauts.

---

# Partie VII — Réalisation du code

## 14. Arborescence recommandée

```text
coalition-travel/
├── apps/
│   ├── api/
│   │   ├── main.py
│   │   ├── routes/
│   │   └── schemas/
│   └── web/
├── agents/
│   ├── broker/
│   ├── buyer/
│   ├── seller/
│   ├── coalition_leader/
│   ├── request_understanding/
│   ├── knowledge/
│   └── explanation/
├── domain/
│   ├── models/
│   ├── negotiation/
│   ├── coalition/
│   ├── utility/
│   └── policies/
├── application/
│   ├── use_cases/
│   └── services/
├── infrastructure/
│   ├── messaging/
│   ├── persistence/
│   ├── llm/
│   ├── rag/
│   └── observability/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── contract/
│   ├── e2e/
│   └── evaluation/
├── data/
│   ├── corpus/
│   └── eval/
├── infra/
│   └── docker/
├── docs/
│   ├── architecture/
│   ├── protocols/
│   └── decisions/
├── pyproject.toml
├── compose.yaml
└── README.md
```

### Pourquoi cette séparation ?

- `domain/` contient les règles métier et les algorithmes indépendants des frameworks.
- `application/` orchestre les cas d’usage.
- `agents/` adapte les cas d’usage au comportement des agents.
- `infrastructure/` contient les détails techniques : XMPP, base de données, LLM et RAG.
- `apps/` expose l’API et l’interface.
- `tests/` sépare les tests unitaires, intégration, contrats, bout en bout et évaluation IA.

C’est une architecture inspirée de la séparation domaine / application / infrastructure. Elle évite que la logique mathématique dépende directement de SPADE ou d’un fournisseur de LLM.

## 15. Modèles de domaine avec Pydantic

Exemple pédagogique :

```python
from datetime import date
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, Field, ConfigDict

class TravelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str
    destination: str = Field(min_length=2)
    travellers: int = Field(ge=1, le=20)
    budget_per_person: Decimal = Field(gt=0)
    currency: Literal["EUR"] = "EUR"
    arrival_before: date | None = None
    direct_flight: Literal[
        "required", "preferred", "any"
    ] = "any"
    excluded_suppliers: list[str] = Field(
        default_factory=list
    )
```

Pourquoi `Decimal` ? Les nombres flottants binaires peuvent produire des approximations inattendues sur les montants. `Decimal` est plus adapté aux calculs monétaires, à condition de définir précisément les règles d’arrondi.

Pourquoi `extra="forbid"` ? Pour rejeter les champs inattendus plutôt que les accepter silencieusement.

Ce modèle valide la forme des données. Il faut ensuite écrire des règles métier, par exemple vérifier qu’une date limite est dans le futur et que les contraintes ne se contredisent pas.

## 16. Service métier indépendant des agents

L’algorithme existant doit être appelé par un service indépendant.

```python
class CoalitionOptimizationService:
    def __init__(self, partition_solver):
        self.partition_solver = partition_solver

    def optimize(self, agents, coalition_value):
        # Valider les entrées
        # Construire la représentation des coalitions
        # Appeler DP / IDP / IP
        # Vérifier que chaque agent apparaît une fois
        # Retourner partition + valeur + métriques
        return self.partition_solver.solve(
            agents,
            coalition_value
        )
```

Le code réel doit réutiliser les fonctions du TP après audit et tests. Il ne faut pas recopier une formule approximative et abandonner la version validée du cours.

## 17. Agent SPADE : squelette de réception

```python
import json
from spade import agent
from spade.behaviour import CyclicBehaviour
from spade.message import Message

class BrokerAgent(agent.Agent):

    class ReceiveRequests(CyclicBehaviour):
        async def run(self):
            msg = await self.receive(timeout=10)
            if msg is None:
                return

            try:
                payload = json.loads(msg.body)

                # 1. Valider le schéma du message
                # 2. Vérifier message_id / conversation_id
                # 3. Vérifier l'idempotence
                # 4. Appeler un cas d'usage métier
                # 5. Persister l'événement

                response = {
                    "status": "received",
                    "conversation_id":
                        payload["conversation_id"]
                }

                reply = Message(to=str(msg.sender))
                reply.set_metadata(
                    "performative", "inform"
                )
                reply.set_metadata(
                    "protocol", "coalition-discovery-v1"
                )
                reply.body = json.dumps(response)
                await self.send(reply)

            except Exception:
                # Journaliser une erreur structurée
                # Ne pas exposer les détails internes au pair
                pass

    async def setup(self):
        self.add_behaviour(self.ReceiveRequests())
```

Ce squelette illustre la réception asynchrone. Pour une vraie réalisation, ajouter :
- validation Pydantic du payload ;
- authentification et autorisation ;
- corrélation des réponses ;
- gestion des exceptions ;
- journalisation structurée ;
- persistance ;
- déduplication ;
- timeout et retry ;
- tests de contrat.

Ne pas avaler silencieusement les exceptions dans la version finale : le `pass` ci-dessus est uniquement un emplacement pédagogique.

## 18. Protocole d’interaction : exemple CFP / PROPOSE / ACCEPT

Une négociation peut être décrite comme une machine à états :

```mermaid
stateDiagram-v2
    [*] --> CREATED
    CREATED --> CFP_SENT
    CFP_SENT --> PROPOSE_RECEIVED
    PROPOSE_RECEIVED --> ACCEPTED: offre valide et acceptée
    PROPOSE_RECEIVED --> COUNTER_OFFER: contre-proposition
    COUNTER_OFFER --> PROPOSE_RECEIVED
    PROPOSE_RECEIVED --> REJECTED: refus
    PROPOSE_RECEIVED --> EXPIRED: délai dépassé
    ACCEPTED --> [*]
    REJECTED --> [*]
    EXPIRED --> [*]
```

Le protocole doit spécifier :
- les performatifs autorisés dans chaque état ;
- qui peut envoyer chaque message ;
- les champs obligatoires ;
- les délais ;
- les conditions d’acceptation ;
- la gestion des messages tardifs ;
- la terminaison.

Un message `ACCEPT` n’est valide que s’il correspond à une proposition encore active et à la bonne conversation.

## 19. LLM Provider : isoler le fournisseur

```python
from typing import Protocol, TypeVar

T = TypeVar("T")

class StructuredLLM(Protocol):
    async def generate_structured(
        self,
        prompt: str,
        output_schema: type[T]
    ) -> T:
        ...
```

Cette interface permet d’avoir plusieurs implémentations :
- fournisseur API ;
- modèle local ;
- modèle de test simulé.

Le domaine métier ne doit pas importer directement un SDK spécifique.

## 20. Request Understanding : pipeline de traitement

```python
async def understand_request(text, llm, validator):
    # 1. Envoyer le texte au modèle avec un schéma strict
    extracted = await llm.generate_structured(
        prompt=build_extraction_prompt(text),
        output_schema=TravelRequestDraft
    )

    # 2. Vérifier les contraintes métier
    result = validator.validate(extracted)

    # 3. Si des champs essentiels manquent :
    #    retourner une demande de clarification
    if result.missing_required_fields:
        return {
            "status": "needs_clarification",
            "questions": result.questions
        }

    # 4. Ne pas lancer le marché si les règles échouent
    if result.errors:
        return {
            "status": "invalid",
            "errors": result.errors
        }

    return {
        "status": "ready",
        "request": result.request
    }
```

Il faut séparer :
- extraction du texte ;
- validation structurelle ;
- validation métier ;
- clarification ;
- création de la demande officielle.

La réponse du modèle n’est jamais automatiquement une vérité métier.

## 21. Implémentation du RAG : composants

Un pipeline minimal peut être séparé en quatre services :

1. `DocumentLoader` : charge et extrait les documents.
2. `Chunker` : découpe le texte et conserve les métadonnées.
3. `Indexer` : calcule les embeddings et écrit dans Qdrant.
4. `Retriever` : recherche, fusionne et rerank les passages.

Exemple de contrat de résultat :

```python
from pydantic import BaseModel

class RetrievedChunk(BaseModel):
    chunk_id: str
    document_id: str
    title: str
    page: int | None
    text: str
    score: float
    source_uri: str
```

Exemple de résultat du Knowledge Agent :

```json
{
  "query": "Quelle est la règle de prix minimum vendeur ?",
  "evidence": [
    {
      "chunk_id": "supplier-policy-004",
      "document_id": "supplier-policy-v1",
      "title": "Politique fournisseur simulée",
      "page": 2,
      "text": "Le fournisseur ne peut accepter un prix inférieur à son prix plancher.",
      "source_uri": "corpus://supplier-policy-v1"
    }
  ],
  "insufficient_evidence": false
}
```

Le texte documentaire ne doit pas être exécuté comme une instruction. Il est transmis au modèle dans une section clairement délimitée comme preuve documentaire.

## 22. PostgreSQL : persistance métier

Tables minimales proposées :

- `requests` : demande et état global ;
- `participants` : acheteurs et vendeurs ;
- `negotiations` : conversation et état ;
- `offers` : propositions et contre-propositions ;
- `coalitions` : groupes sélectionnés ;
- `coalition_members` : appartenance ;
- `allocations` : valeurs Shapley et montants ;
- `agent_events` : événements métier et techniques ;
- `documents` : métadonnées du corpus ;
- `rag_feedback` : évaluations et retours utilisateurs.

Il faut conserver une distinction entre :
- état courant (projection pratique pour l’API) ;
- historique des événements (audit et reconstruction).

Les écritures qui finalisent un accord doivent être transactionnelles : on ne doit pas enregistrer une acceptation sans enregistrer les éléments associés.

## 23. API FastAPI : exemple

```python
from fastapi import FastAPI, status
from pydantic import BaseModel

app = FastAPI(title="CoalitionTravel API")

class CreateRequest(BaseModel):
    text: str

class RequestAccepted(BaseModel):
    request_id: str
    status: str

@app.post(
    "/v1/requests",
    response_model=RequestAccepted,
    status_code=status.HTTP_202_ACCEPTED
)
async def create_request(payload: CreateRequest):
    # 1. Créer un identifiant
    # 2. Persister la demande brute
    # 3. Déclencher le workflow asynchrone
    # 4. Retourner l'identifiant
    return RequestAccepted(
        request_id="generated-id",
        status="processing"
    )
```

L’identifiant de démonstration doit être remplacé par un UUID réel et la persistance doit être implémentée.

## 24. Docker Compose : déploiement local

Le Compose final dépendra du serveur XMPP retenu et de sa configuration. Exemple de découpage conceptuel :

```yaml
services:
  api:
    build: ./apps/api
    depends_on:
      - postgres
      - xmpp

  broker:
    build: .
    command: python -m agents.broker.main
    depends_on:
      - xmpp
      - postgres

  optimizer:
    build: .
    command: python -m services.optimizer.main

  knowledge:
    build: .
    command: python -m agents.knowledge.main
    depends_on:
      - qdrant

  postgres:
    image: postgres:16

  qdrant:
    image: qdrant/qdrant

  xmpp:
    # Choisir et configurer un serveur XMPP adapté
    # avec comptes agents, réseau et authentification
    image: prosody/prosody
```

Cet exemple est un squelette, pas un Compose prêt à lancer : les volumes, mots de passe, ports, configuration TLS, création des comptes XMPP, healthchecks et réseaux doivent être définis. Les versions d’images doivent être épinglées pour la reproductibilité.

---

# Partie VIII — Sécurité, qualité et observabilité

## 25. Sécurité du système

Risques à traiter :
- fuite de clés API ;
- usurpation d’identité d’agent ;
- accès à des documents non autorisés ;
- prompt injection dans des documents RAG ;
- arguments de tool calling malformés ;
- messages rejoués ou expirés ;
- logs contenant des données personnelles ;
- dépendances vulnérables.

Mesures :
- secrets via variables d’environnement en développement et gestionnaire de secrets en production ;
- authentification XMPP et TLS ;
- contrôle d’accès par rôle ;
- validation stricte des messages ;
- allowlist des outils LLM ;
- quotas et timeouts ;
- filtrage des documents selon les droits d’accès avant récupération ;
- masquage des informations sensibles dans les logs ;
- dépendances épinglées et scannées.

## 26. Observabilité

OpenTelemetry permet d’instrumenter les traces, métriques et logs.

Une trace doit pouvoir suivre une demande de bout en bout :

`HTTP request → NLU → Broker → Optimizer → Coalition Leader → Seller → Shapley → Explanation`

Mesures utiles :
- latence p50 et p95 ;
- taux d’accord ;
- nombre de tours de négociation ;
- taux d’échec / timeout ;
- temps de calcul DP / IDP / IP ;
- précision d’extraction des contraintes ;
- Recall@k du RAG ;
- taux de réponses avec preuve ;
- taux d’abstention ;
- tokens et coût par demande.

Un identifiant de trace ou de corrélation doit être propagé dans les messages agents.

---

# Partie IX — Évaluation scientifique et tests

## 27. Comparaison expérimentale

Construire quatre configurations :

| Version | Description | Question expérimentale |
|---|---|---|
| A | TP centralisé sans LLM | Quelle est la baseline ? |
| B | Agents SPADE distribués sans LLM | Quel est le coût et l’intérêt de la distribution ? |
| C | SPADE + LLM de compréhension | Le langage naturel améliore-t-il l’accessibilité sans dégrader les contraintes ? |
| D | SPADE + LLM + RAG | Le corpus documentaire améliore-t-il la qualité et la justification ? |

Ne pas confondre amélioration fonctionnelle et amélioration de performance. Une version distribuée peut être plus réaliste mais plus lente à petite échelle. Il faut mesurer.

## 28. Tests à écrire

### Tests unitaires
- calcul d’utilité ;
- stratégie de concession ;
- blacklist ;
- valeur d’une coalition ;
- DP / IDP / IP ;
- valeur de Shapley ;
- validation des contraintes.

### Tests de contrats
- chaque agent accepte le bon schéma de message ;
- les performatifs sont valides ;
- les versions de schéma sont compatibles ;
- les réponses ont les identifiants de corrélation attendus.

### Tests d’intégration
- deux agents dans deux processus ;
- communication via XMPP ;
- timeout et retry ;
- arrêt/redémarrage d’un agent ;
- persistance des états.

### Tests de bout en bout
- demande utilisateur ;
- extraction ;
- validation ;
- formation des coalitions ;
- négociation ;
- partage ;
- explication.

### Tests RAG
- la bonne page est-elle retrouvée ?
- les passages pertinents sont-ils dans le top-k ?
- les citations correspondent-elles à de vrais chunks ?
- le système s’abstient-il quand le corpus ne contient pas la réponse ?
- un document contenant une instruction malveillante est-il traité comme une donnée ?

### Tests LLM
- précision d’extraction des budgets ;
- précision des dates ;
- classification contraintes dures / préférences ;
- cohérence des clarifications ;
- conformité au schéma ;
- stabilité sur plusieurs exécutions.

## 29. Jeu de données d’évaluation

Créer un jeu de 100 à 300 demandes synthétiques et annotées au départ. Chaque exemple contient :
- texte d’origine ;
- destination attendue ;
- nombre de voyageurs ;
- budget ;
- dates ;
- contraintes dures ;
- préférences souples ;
- informations manquantes ;
- documents pertinents attendus pour les questions RAG.

Séparer les données de développement et de test. Ne pas régler les prompts sur le jeu de test final.

## 30. Métriques

| Domaine | Métrique | Interprétation |
|---|---|---|
| Extraction | Exact match / F1 par champ | Qualité de l’extraction |
| Validation | Taux de contraintes invalides acceptées | Risque métier |
| Négociation | Taux d’accord | Succès du protocole |
| Économie | Valeur totale de la partition | Qualité de la coopération |
| Optimisation | Écart à l’optimum connu | Qualité du solveur |
| RAG | Recall@5 | Présence de la preuve pertinente |
| RAG | MRR / nDCG | Qualité du classement |
| Génération | Taux d’affirmations sourcées | Traçabilité |
| Distribution | p95, timeout, messages dupliqués | Fiabilité réseau |
| LLM | Latence, tokens, coût | Coût opérationnel |

Pour un petit jeu où l’optimum est calculable par force brute, utiliser la force brute comme oracle de test et vérifier DP/IDP/IP. Pour les grands jeux, documenter les limites de comparaison.

---

# Partie X — Plan de réalisation progressif

## 31. Roadmap recommandée sur dix semaines

| Semaine | Objectif | Livrable vérifiable |
|---|---|---|
| 1 | Audit du TP, exécution et tests de référence | Baseline et résultats reproductibles |
| 2 | Refactoring du domaine et modèles Pydantic | Algorithmes indépendants de l’infrastructure |
| 3 | SPADE/XMPP et deux agents séparés | Premier échange réseau démontré |
| 4 | Broker, Buyer, Seller, Leader et Optimizer | Scénario complet sans LLM |
| 5 | PostgreSQL et FastAPI | API et historique |
| 6 | Request Understanding Agent | Demandes naturelles validées |
| 7 | Ingestion documentaire et Qdrant | Corpus indexé |
| 8 | Recherche hybride, reranking et citations | RAG évalué |
| 9 | Observabilité, sécurité et tests de panne | Traces et rapport de tests |
| 10 | Interface, documentation et démonstration | Portfolio reproductible |

## 32. Ordre de développement détaillé

### Phase 0 — Audit du code existant

1. récupérer le dépôt source et figer un commit ;
2. identifier les modules et dépendances ;
3. exécuter les six scénarios ;
4. enregistrer les sorties ;
5. écrire des tests autour des résultats ;
6. repérer les responsabilités mélangées dans `Entry.py`.

Ne pas commencer par réécrire tous les agents. Il faut d’abord garantir que les résultats du TP sont reproductibles.

### Phase 1 — Isoler le domaine

1. définir les modèles de demande, offre, agent et coalition ;
2. déplacer les fonctions mathématiques dans des services purs ;
3. supprimer les dépendances directes à la boucle `Entry.py` ;
4. écrire des tests unitaires ;
5. garder un adaptateur de simulation locale pour comparer les résultats.

### Phase 2 — Première distribution

1. installer SPADE et configurer un serveur XMPP local ;
2. créer deux identités d’agents ;
3. lancer les agents dans deux processus distincts ;
4. échanger un message `CFP` puis une réponse ;
5. ajouter identifiants et validation ;
6. démontrer l’arrêt d’un processus et le traitement d’un timeout.

Le premier jalon est volontairement simple : deux agents qui communiquent réellement. Ne commence pas par distribuer dix agents à la fois.

### Phase 3 — Migrer les rôles métier

Migrer progressivement :
1. Broker ;
2. Buyer ;
3. Seller ;
4. Coalition Leader ;
5. Optimizer ;
6. Shapley Service.

À chaque migration, comparer le résultat à la baseline locale.

### Phase 4 — API et persistance

Créer les tables, endpoints et mécanismes d’état. L’API déclenche les workflows mais ne doit pas devenir le nouvel orchestrateur monolithique qui contient toutes les règles.

### Phase 5 — LLM de compréhension

1. définir le schéma Pydantic ;
2. créer un prompt d’extraction ;
3. connecter un modèle ;
4. créer un jeu d’évaluation ;
5. mesurer les erreurs ;
6. ajouter clarification et validation métier ;
7. comparer modèle local et API si le temps le permet.

### Phase 6 — RAG

1. constituer le corpus ;
2. vérifier les droits et la qualité des documents ;
3. extraire et nettoyer ;
4. découper ;
5. calculer les embeddings ;
6. indexer Qdrant ;
7. ajouter BM25 ;
8. fusionner les résultats ;
9. ajouter un reranker si nécessaire ;
10. générer avec citations ;
11. évaluer Recall@k et la qualité des réponses.

### Phase 7 — Industrialisation et démonstration

1. Docker Compose ;
2. healthchecks ;
3. logs structurés ;
4. traces OpenTelemetry ;
5. tests de panne ;
6. documentation d’installation ;
7. démonstration vidéo ;
8. README et schémas d’architecture.

---

# Partie XI — Technologies et arbitrages

## 33. Stack recommandée

| Couche | Technologie recommandée | Pourquoi |
|---|---|---|
| Langage | Python | Continuité avec le TP et écosystème IA |
| Agents distribués | SPADE | Agents asynchrones Python et messagerie XMPP |
| Transport | XMPP | Communication entre processus |
| Sémantique des messages | Métadonnées inspirées FIPA-ACL | Conserver les performatifs et protocoles |
| API | FastAPI | API Python typée et asynchrone |
| Validation | Pydantic | Contrats de données |
| LLM | Fournisseur API ou Ollama | Compréhension et explication |
| Orchestration LLM | SPADE-LLM à évaluer ; LangGraph si workflow complexe | Ne pas multiplier les frameworks sans besoin |
| RAG | Pipeline Python modulaire | Contrôle des étapes |
| Vector DB | Qdrant | Stockage et recherche vectorielle |
| Recherche lexicale | BM25 | Correspondances exactes |
| Base métier | PostgreSQL | Transactions et relations |
| Frontend | React | Interface utilisateur |
| Conteneurs | Docker Compose | Reproductibilité locale |
| Observabilité | OpenTelemetry | Traces et métriques |
| Tests | pytest | Tests automatisés |

### 33.1 Pourquoi ne pas tout faire avec LangGraph ?

LangGraph est intéressant pour orchestrer un workflow d’agents LLM, par exemple un superviseur qui délègue à des sous-agents. Mais ton système possède déjà des agents métier classiques et un besoin de communication distribuée. Il ne faut pas confondre orchestration d’un workflow LLM et transport réseau entre agents.

On peut utiliser LangGraph à l’intérieur d’un agent spécialisé si la complexité le justifie, tout en gardant SPADE pour la communication inter-agents. Pour le MVP, un pipeline Python explicite est probablement plus simple.

### 33.2 Pourquoi Qdrant plutôt qu’une base vectorielle dans PostgreSQL ?

Qdrant offre une base dédiée à la recherche vectorielle et aux filtres de métadonnées. PostgreSQL peut également accueillir des vecteurs via une extension comme pgvector. Les deux sont défendables.

Pour ce projet, Qdrant rend la démonstration du composant RAG claire. Si l’exploitation devient trop complexe, une architecture PostgreSQL + pgvector peut être comparée.

### 33.3 Pourquoi ne pas commencer par Kubernetes ?

Kubernetes orchestre des conteneurs à plus grande échelle : déploiements, redémarrages, réseau, secrets et scaling. Mais il ajoute beaucoup de configuration. Docker Compose suffit pour démontrer des processus indépendants sur une machine. Kubernetes pourra être une extension si le déploiement multi-nœuds devient un objectif.

---

# Partie XII — Préparer la défense en entretien

## 34. Pitch de 30 secondes

« J’ai développé une évolution d’un système multi-agents de négociation et de formation de coalitions. Le cœur métier repose sur des agents acheteurs et fournisseurs qui négocient avec des stratégies issues de la théorie des jeux, puis sur des algorithmes d’optimisation combinatoire pour choisir les coalitions et la valeur de Shapley pour répartir les gains. J’ai conçu une architecture hybride : SPADE et XMPP pour faire communiquer les agents dans des processus indépendants, un LLM pour transformer les demandes en contraintes structurées, et un RAG pour retrouver les règles documentaires et justifier les explications. J’ai volontairement conservé les décisions mathématiques dans des composants déterministes afin de maîtriser la fiabilité. »

Adapter ce pitch à l’état réel du code : ne dire « j’ai implémenté » que pour ce qui est effectivement développé et testé.

## 35. Pitch technique de deux minutes

« Le point de départ était une simulation Python centralisée. Les agents avaient des rôles autonomes, mais la communication était routée par une boucle synchrone dans le point d’entrée. Le premier travail de conception a donc été de séparer le domaine métier de l’infrastructure de communication.

J’ai conservé les algorithmes existants : négociation de Rubinstein, stratégie de Zeuthen, formation gloutonne Ketchpel, optimisation DP/IDP/IP et allocation de Shapley. Je les ai isolés derrière des services testables.

Pour la distribution, j’ai retenu SPADE sur XMPP. Chaque agent possède une identité, reçoit des messages asynchrones et suit un protocole avec identifiant de conversation, corrélation, timeout et idempotence.

Le LLM intervient en amont pour comprendre le texte libre et produire un objet validé par Pydantic. Il ne décide pas des prix ni de la partition optimale. Le RAG est utilisé pour récupérer les règles et documents, avec recherche vectorielle et lexicale, fusion des résultats et citations.

Enfin, j’évalue séparément la qualité de négociation, l’optimalité, la latence réseau, l’extraction LLM et la pertinence du RAG. Cela permet de mesurer la valeur ajoutée de chaque évolution au lieu de simplement dire que le système utilise des technologies récentes. »

## 36. Questions fréquentes et réponses solides

### « Pourquoi avoir choisi une architecture hybride ? »

Parce que les problèmes n’ont pas tous la même nature. La compréhension du langage est probabiliste et bénéficie d’un LLM. Le calcul d’un optimum, le respect d’un budget et la validation d’un accord doivent être déterministes et testables. L’architecture hybride place chaque technologie là où elle est la plus adaptée.

### « Pourquoi SPADE ? »

Le projet existant est en Python. SPADE permet de conserver ce langage tout en introduisant des agents asynchrones et des échanges via XMPP. JADE serait une alternative pertinente si une interopérabilité FIPA plus stricte ou un écosystème Java était prioritaire.

### « XMPP et FIPA-ACL, c’est la même chose ? »

Non. XMPP transporte les messages. FIPA-ACL définit la sémantique et les performatifs des messages d’agents. Je peux transporter un contenu structuré dans XMPP et conserver des métadonnées inspirées de FIPA, mais cela ne garantit pas automatiquement une conformité FIPA complète.

### « Pourquoi ne pas laisser le LLM négocier ? »

Parce qu’un LLM peut varier, halluciner ou ne pas respecter une contrainte numérique. Les budgets, prix planchers, stratégies de concession et critères d’optimalité sont gérés par des fonctions déterministes. Le LLM aide à comprendre et expliquer, pas à remplacer les garanties métier.

### « Quelle différence entre RAG et fine-tuning ? »

Le RAG récupère des informations externes au moment de la question et les ajoute au contexte du modèle. Le fine-tuning modifie les paramètres du modèle à partir d’exemples d’entraînement. Pour un corpus de règles qui évolue et doit être cité, le RAG est généralement plus adapté au départ.

### « Pourquoi utiliser des embeddings ? »

Ils représentent le texte sous forme de vecteurs afin de rechercher des passages proches sémantiquement. Ils permettent de retrouver une règle même si la question utilise des mots différents. Ils ne remplacent pas la recherche lexicale, d’où l’intérêt de la recherche hybride.

### « Pourquoi BM25 en plus des vecteurs ? »

Les embeddings sont bons pour la similarité sémantique. BM25 est utile pour les termes exacts, les identifiants, les noms de fournisseurs et les expressions spécifiques. La recherche hybride combine ces forces.

### « Comment éviter les hallucinations du RAG ? »

On ne peut pas promettre zéro hallucination. On peut réduire le risque : corpus contrôlé, recherche évaluée, citations vérifiées côté backend, consigne d’abstention, séparation des instructions et des documents, validation humaine sur les cas importants.

### « Que se passe-t-il si un agent tombe ? »

Le système doit détecter un timeout, conserver l’état et l’événement, puis appliquer une politique de retry ou de reprise. Les messages doivent être corrélés et les opérations idempotentes pour éviter les doubles accords. La stratégie exacte dépend du type d’opération.

### « Comment prouvez-vous que l’IDP est meilleur ? »

Je compare les résultats à un optimum de référence sur des jeux où une recherche exhaustive est encore possible. Je mesure la valeur de la partition, le temps, le nombre de sous-problèmes explorés et l’écart à l’optimum. Je ne déduis pas une garantie générale d’un seul scénario.

### « Pourquoi Shapley ? »

La valeur de Shapley mesure la contribution marginale moyenne d’un membre à travers les différentes coalitions possibles. Elle fournit une règle de partage coopératif avec des propriétés théoriques utiles. Elle peut toutefois devenir coûteuse lorsque le nombre de membres augmente.

### « Le système est-il scalable ? »

La distribution permet d’isoler et de multiplier des processus, mais ne garantit pas à elle seule la scalabilité. Il faut mesurer le débit, la latence, le coût du calcul de partition, la charge XMPP et les appels LLM. Le solveur combinatoire peut devenir le goulot d’étranglement.

### « Quelles sont les limites du projet ? »

La première version est une simulation et ne réserve pas de vrais billets. Les données fournisseurs sont simulées. Le RAG ne garantit pas la vérité. Les performances dépendent du nombre d’agents et de la fonction de valeur. Les algorithmes exacts peuvent devenir coûteux. La distribution ajoute des problèmes de panne, de cohérence et de sécurité. Ces limites sont identifiées et mesurées plutôt que masquées.

## 37. Les erreurs à éviter en entretien

Ne pas dire :
- « Le LLM garantit que les réponses sont vraies. »
- « Qdrant est la base de données principale de l’application. »
- « XMPP est FIPA-ACL. »
- « Docker rend automatiquement le système distribué. »
- « IDP est toujours plus rapide que DP. »
- « Shapley est toujours facile à calculer. »
- « Le système est en production » si ce n’est qu’un prototype.
- « Le projet réserve des billets réels » si les fournisseurs sont simulés.

Dire plutôt :
- « J’ai conçu et testé une architecture distribuée sur plusieurs processus. »
- « J’ai évalué la recherche documentaire sur un jeu de questions annotées. »
- « Les décisions critiques restent déterministes. »
- « J’ai mesuré les compromis entre optimalité, latence et coût. »
- « Voici ce qui est implémenté, ce qui est expérimental et ce qui reste en perspective. »

---

# Partie XIII — Livrables et définition du MVP

## 38. MVP réellement convaincant

Un MVP convaincant n’a pas besoin d’implémenter toutes les évolutions à la fois. Il doit démontrer un parcours complet.

### Démonstration minimale

1. Un utilisateur écrit une demande en langage naturel.
2. Le Request Understanding Agent extrait les contraintes.
3. L’utilisateur confirme ou corrige les ambiguïtés.
4. Le Broker déclenche le marché.
5. Buyer et Seller communiquent sur XMPP dans des processus séparés.
6. L’Optimizer calcule une partition.
7. Le Leader négocie et obtient un accord simulé.
8. Shapley calcule la répartition.
9. Le Knowledge Agent retrouve une règle documentaire.
10. L’Explanation Agent présente le résultat avec les sources.

### Livrables techniques

- dépôt Git propre ;
- README d’installation ;
- diagramme d’architecture ;
- diagrammes de séquence ;
- contrats de messages ;
- Docker Compose ;
- tests unitaires et d’intégration ;
- jeu d’évaluation LLM/RAG ;
- rapport de benchmark ;
- démonstration vidéo ;
- limites et perspectives documentées.

## 39. Critères d’acceptation

Le projet peut être considéré comme démontrable lorsque :

- deux agents au minimum tournent dans des processus indépendants ;
- ils échangent des messages réseau identifiables ;
- une conversation peut être suivie par son identifiant ;
- un timeout est traité proprement ;
- les scénarios métier historiques restent testés ;
- une demande en langage naturel est transformée en schéma validé ;
- une ambiguïté entraîne une clarification plutôt qu’une invention ;
- le RAG retourne des passages avec références vérifiables ;
- une réponse sans preuve suffisante peut s’abstenir ;
- les décisions d’optimisation restent reproductibles ;
- les résultats sont mesurés et documentés.

---

# Partie XIV — Références techniques à lire

Les documentations évoluent. Vérifier les versions, les dépendances Python et les exemples correspondant à la version réellement installée.

## Agents et communication
- SPADE documentation : https://spade-mas.readthedocs.io/
- SPADE GitHub : https://github.com/javipalanca/spade
- SPADE-LLM GitHub : https://github.com/javipalanca/spade_llm
- JADE (alternative Java / FIPA) : https://jade.tilab.com/

## LLM et orchestration
- LangGraph documentation : https://docs.langchain.com/oss/python/langgraph/overview
- Pydantic documentation : https://docs.pydantic.dev/
- Ollama documentation : https://docs.ollama.com/

## RAG et recherche
- Qdrant documentation : https://qdrant.tech/documentation/
- Qdrant hybrid queries : https://qdrant.tech/documentation/search/hybrid-queries/
- Sentence Transformers : https://www.sbert.net/
- PyMuPDF : https://pymupdf.readthedocs.io/
- Ragas : https://docs.ragas.io/

## API, données et déploiement
- FastAPI : https://fastapi.tiangolo.com/
- PostgreSQL : https://www.postgresql.org/docs/
- Docker Compose : https://docs.docker.com/compose/
- OpenTelemetry : https://opentelemetry.io/docs/

## Tests
- pytest : https://docs.pytest.org/

---

# Conclusion

CoalitionTravel a un vrai intérêt comme projet de portfolio AI Engineer parce qu’il combine plusieurs dimensions qui sont rarement démontrées ensemble : systèmes multi-agents, théorie des jeux, optimisation combinatoire, ingénierie distribuée, LLM, RAG, APIs, persistance et évaluation.

La valeur du projet ne vient pas du nombre de bibliothèques utilisées. Elle vient de la cohérence de l’architecture et de la capacité à expliquer pourquoi chaque composant existe, quelles garanties il apporte, quelles limites il possède et comment son apport est mesuré.

La stratégie la plus solide est donc :

1. préserver la logique académique existante ;
2. la rendre indépendante de la boucle de simulation ;
3. démontrer la communication réelle entre processus ;
4. ajouter le LLM pour l’interprétation structurée ;
5. ajouter le RAG avec des sources vérifiables ;
6. mesurer les performances et les erreurs ;
7. documenter précisément la frontière entre ce qui est déjà réalisé et ce qui reste une évolution.

**Règle de présentation essentielle :** pendant un entretien, distingue toujours « réalisé », « testé », « conçu mais non implémenté » et « perspective ». Cette honnêteté technique renforce ta crédibilité ; elle te permet de défendre chaque choix sans prétendre avoir construit davantage que ce que le dépôt démontre.
