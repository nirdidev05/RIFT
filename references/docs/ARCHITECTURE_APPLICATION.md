# Architecture de l'application (API + interface)

Cette page décrit la couche applicative ajoutée en décembre 2026 au-dessus du moteur existant. Le moteur
(agents, négociation, formation de coalitions, Shapley) n'a pas changé de règle : [FINAL_ARCHITECTURE.md](FINAL_ARCHITECTURE.md)
reste la référence du cœur. Les chiffres de test, d'évaluation et les limites : [FINAL_MISSION_REPORT.md](FINAL_MISSION_REPORT.md).

## 1. Les couches

```mermaid
flowchart TB
    subgraph UI["Présentation — Streamlit (coalition_travel/ui)"]
        P1[Tableau de bord]; P2[Tester le modèle]; P3[Simulation]; P4[Agents]; P5[Coalitions]; P6[Shapley]; P7[Historique]; P8[Documents RAG]
    end
    subgraph API["API — FastAPI (coalition_travel/api)"]
        E[endpoints fins<br/>/health /sessions /llm/test /runs /rag/*]
    end
    subgraph APP["Application (coalition_travel/application)"]
        SVC[travel_service<br/>cas d'usage]
        SES[request_session<br/>clarification pas à pas]
        REP[simulation_report<br/>rapports en données]
        RAG[rag_service]
        STG[stage_trace<br/>observateur d'étapes]
    end
    subgraph CORE["Métier — inchangé"]
        AG[BuyerAgent · MandateLeader · SellerAgent]
        NEG[négociation alternée]
        COAL[candidates · DP / IDP / force brute]
        SHAP[Shapley exact + arrondi au centime]
        HC[lecteur déterministe du nombre de voyageurs]
    end
    subgraph INFRA["Infrastructure (coalition_travel/infrastructure)"]
        OLL[llm/ollama · OllamaCall · contrôle du modèle servi]
        CHK[llm/model_check · identité gelée]
        HIS[(history/sqlite_store)]
        KNW[(knowledge/sqlite_store)]
        MIL[optimization/exact_milp · contrôle de recherche]
        CFG[config.py · .env]
    end
    UI -- HTTP/JSON --> API --> SVC
    SVC --> SES --> HC
    SVC --> REP
    SVC --> STG
    SVC -->|plan_lot| CORE
    SVC --> OLL
    SVC --> CHK
    SVC --> HIS
    RAG --> KNW
    API --> RAG
    REP --> MIL
    CFG -.-> SVC
```

Règles tenues par le code et vérifiées par des tests :

- **Aucune logique métier dans l'API ni dans l'interface** : un endpoint appelle une méthode du service ; une page
  affiche ce que l'API renvoie (`tests/test_api.py`, `tests/test_ui.py`).
- **Le moteur tourne sans Streamlit ni FastAPI** : la ligne de commande `coalition-travel-plan` et les scénarios
  historiques n'importent ni l'un ni l'autre ; `plan_trip` pilote la même `RequestSession` que l'API.
- **Un seul chemin pour la clarification** : `RequestSession` (extraite de l'ancienne commande, sans changement
  de règle) sert la ligne de commande (entrée standard) et l'API (une requête par réponse).
- **Le RAG est isolé** : aucun module de planification ne l'importe (`test_the_planning_path_never_imports_the_rag_modules`).
- **Le Broker n'est pas sur le chemin** : le rapport des agents le déclare, et un test lance la planification dans un
  processus neuf pour vérifier que `BrokerAgent` n'est jamais importé.

## 2. Parcours d'une demande

```mermaid
sequenceDiagram
    actor P as Personne
    participant UI as Interface
    participant API as API
    participant S as Service + RequestSession
    participant O as Ollama (modèle affiné)
    participant M as Moteur (agents, coalitions, Shapley)
    participant H as Historique SQLite

    P->>UI: texte libre
    UI->>API: POST /sessions
    API->>S: start_session
    S->>H: run créé
    S->>O: extraction (schéma imposé, température 0)
    O-->>S: JSON + modèle servi (vérifié = modèle demandé)
    S->>S: ancrage dans le texte · validation déterministe
    alt information manquante, incertaine ou à confirmer
        S-->>UI: question (Précision n/3)
        P->>UI: réponse
        UI->>API: POST /sessions/{id}/answer
        API->>S: lecture déterministe d'abord, modèle en secours
    end
    S-->>UI: demande prête (résumé, provenance du nombre de voyageurs)
    P->>UI: « Valider et lancer la simulation »
    UI->>API: POST /sessions/{id}/simulate {confirm:true}
    API->>S: simulate
    S->>M: plan_lot (observateur d'étapes)
    M-->>S: références, négociations, coalitions, optimum, allocation
    S->>H: étapes, durées, rapports, proposition
    S-->>UI: 11 étapes mesurées + rapports
```

Sans validation explicite (`confirm: true`), l'API refuse (422) : **rien n'est négocié avant que la personne
valide** (décision ID-10 du projet).

## 3. Les 11 étapes de la simulation et d'où vient chaque mesure

| # | Étape | Source de la mesure |
|---|---|---|
| 1 | Compréhension | durée de l'appel Ollama (`OllamaCall`), modèle demandé/servi, code HTTP |
| 2 | Validation | événements `validation` de la session (déterministe, sans modèle) |
| 3 | Clarification | questions et réponses de la session |
| 4 | Création de la requête | étape `units` de `plan_lot` |
| 5 | Activation des agents | pas de durée propre : les agents sont instanciés pendant les négociations (dit dans l'étape) |
| 6 | Recherche des offres | étape `admissibility` |
| 7 | Négociation | étapes `references` + `negotiations` |
| 8 | Formation des coalitions | étapes `candidates` + `formation` |
| 9 | Optimisation | étape `solve` (IDP, recoupée par DP et force brute) ; comparaison rejouée sur le même jeu |
| 10 | Shapley | étape `allocation` |
| 11 | Proposition finale | construction du JSON public de la proposition |

Les événements viennent d'un **observateur** optionnel (`stage_trace`) passé à `plan_lot` : il ne change aucun
résultat (les empreintes sont identiques avec ou sans observateur, `tests/test_simulation_report.py`) et rien n'est
animé : une étape non exécutée est « ignorée » (par exemple la clarification quand aucune question n'est posée).

## 4. L'API

| Méthode et chemin | Rôle |
|---|---|
| `GET /health`, `GET /dashboard` | état mesuré de chaque composant ; compteurs de l'historique |
| `GET /models`, `GET /models/verify[?deep=true]` | modèles configurés/installés ; identité du modèle servi |
| `GET /catalog`, `GET /examples` | catalogue de démonstration (prix publics) ; demandes d'exemple |
| `POST /llm/test` | un appel au modèle, expliqué (demande, appel, brut, champs, anomalies, validation) |
| `POST /sessions`, `GET /sessions/{id}`, `POST /sessions/{id}/answer` | dialogue de clarification |
| `POST /sessions/{id}/simulate` | simulation après validation explicite |
| `GET /runs`, `/runs/{id}`, `/runs/{id}/events`, `/runs/{id}/artifacts/{nom}`, `DELETE /runs/{id}` | historique |
| `GET /exports/runs.json`, `/exports/runs.csv`, `/exports/events.csv` | exports |
| `GET/POST/DELETE /rag/...` | documents, passages, recherche avec scores, réponses avec sources |

Erreurs : un refus du service porte son code HTTP et un `remedy` ; une défaillance du serveur de modèle est un
**502** nommant le modèle et la commande à lancer ; une panne de la planification est un **500** JSON dont
l'exécution est enregistrée en erreur. La documentation interactive est à `/docs`.

## 5. Historique et traçabilité (SQLite)

Trois tables : `runs` (demande d'origine, modèle demandé/servi, statut, durée, résumé), `events` (chaque étape,
dans l'ordre, avec sa durée et sa charge JSON) et `artifacts` (documents nommés : réponse brute, validation,
rapports, proposition). Une exécution est enregistrée **quel que soit son issue**, erreurs comprises, et
`DELETE /runs/{id}` en supprime toute trace. Les traces contiennent des longueurs de texte et des identifiants,
pas de secret (il n'y en a pas) ; la demande est conservée parce que l'historique l'affiche, localement.

## 6. Décisions et limites

- **Sessions en mémoire** (2 h, 200 au plus) : un redémarrage de l'API les perd (l'historique survit).
- **Un utilisateur, pas d'authentification** : démonstration locale.
- **Catalogue étroit** (2 trajets, une date) : c'est celui du projet ; l'interface le montre et l'explique.
- **MILP** : objet de recherche, affiché à part et jamais utilisé pour décider.
- **Lecteur du nombre de voyageurs** : lexiques fermés (prénoms, énumérations non sommées : abstention impossible sans
  lexique) ; limites listées en tests `xfail` stricts (`tests/test_head_count_safety.py`).
