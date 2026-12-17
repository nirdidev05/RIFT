# CoalitionTravel — négociation multi-agents et coalitions de voyageurs

**Plateforme expérimentale locale** de simulation de négociation et de formation de
coalitions de voyageurs.

À partir d'une demande de voyage en langage naturel, le système :

1. extrait les faits ;
2. les valide ;
3. simule les négociations entre agents acheteurs et vendeurs ;
4. forme les coalitions optimales ;
5. répartit les économies de façon exacte ;
6. explique sa **proposition simulée**.

**Application complète** (décembre 2026) : un backend **FastAPI**, une interface **Streamlit**
(tableau de bord, test du modèle, simulation en 11 étapes, agents, coalitions, Shapley, historique
SQLite, documents RAG) et le **modèle affiné** `qwen2.5-7b-coalition-s0` comme modèle par défaut.
Démarrage : [Application](#application-api--interface).

> Les fournisseurs, les prix, les vols et les places sont **fictifs**. Rien n'est
> réservé, payé ni émis. Les agents s'exécutent dans **un seul processus Python,
> de façon synchrone** : ce n'est ni un moteur de réservation ni un système distribué.

---

## Le problème

Des voyageurs qui partent vers la même destination peuvent obtenir de meilleurs tarifs
en se regroupant : paliers de prix par nombre de places, négociation de groupe. Cela
soulève trois questions :

1. **Qui regrouper ?** C'est la formation de coalitions, une partition optimale (P4).
2. **À quel prix ?** C'est la négociation entre agents aux informations privées :
   budgets des acheteurs, planchers des vendeurs (P3).
3. **Comment répartir l'économie ?** C'est l'allocation exacte : valeur de Shapley et
   projection sous contraintes de budget (P5).

## La chaîne

```
texte → extraction LLM (Ollama, schéma Pydantic) → validation déterministe
      → clarification → résolution des lieux → sélection des données v1/v2
      → profils et unités → admissibilité → références individuelles (négociations)
      → négociations collectives → formation optimale P4 → allocation exacte P5
      → explications → proposition publique (texte ou JSON)
```

Le LLM **n'extrait que les faits exprimés**. Il ne décide ni des prix, ni des offres,
ni de la disponibilité, ni des coalitions, ni des paiements. Toutes les décisions sont
déterministes et reproductibles.

Détails : [docs/FINAL_ARCHITECTURE.md](docs/FINAL_ARCHITECTURE.md), avec diagrammes
Mermaid, frontières du workflow et modèle mathématique.

## Installation

Python 3.11 ou plus récent est recommandé. Le code respecte la grammaire 3.10 et la suite
complète y est exécutée (une réserve propre à macOS ; voir les limites).

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev,app]'   # « app » : FastAPI, Streamlit, Plotly, pandas
cp .env.example .env                    # configuration (facultatif : les défauts suffisent)
```

Sans l'extra `app`, le moteur, la ligne de commande et les tests hors API/interface fonctionnent
(les tests de l'API et de l'interface sont alors ignorés).

## Démonstration

**Sans LLM.** La démonstration est reproductible, à partir d'une demande structurée :

```bash
coalition-travel-plan --draft-json demo/lyon_alger.json --reference-date 2027-01-15
coalition-travel-plan --draft-json demo/lyon_alger.json --reference-date 2027-01-15 --yes --json
```

**Avec un LLM local.** Il faut [Ollama](https://ollama.com/) et un modèle téléchargé :

```bash
# modèle par défaut : le modèle affiné qwen2.5-7b-coalition-s0 (OLLAMA_MODEL=... pour un autre).
# Aucun repli silencieux : si le modèle est absent, la commande échoue avec le remède à appliquer.
coalition-travel-plan --prompt "Deux personnes de Lyon à Alger, aller-retour du 15 au 25 février 2027, 500 euros chacun"
```

**Le script de démonstration officiel,** avec ses scénarios alternatifs, est
[demo/README.md](demo/README.md).

**Codes de sortie :**

| Code | Sens |
|---|---|
| 0 | proposition |
| 1 | erreur technique |
| 2 | clarification nécessaire |
| 3 | demande invalide |
| 4 | non validée |
| 64 | usage incorrect |
| 130 | interruption |

## Modèle affiné

Le modèle d'extraction par défaut est **`qwen2.5-7b-coalition-s0`** : Qwen2.5-7B-Instruct ajusté (QLoRA,
jeu `0.2.1`, 1 250 exemples), fusionné, quantifié en Q4_K_M et enregistré dans Ollama. Son identité est
**gelée et vérifiable** (`finetuning/model_freeze.json`).

```bash
ollama pull nomic-embed-text            # embeddings du RAG (facultatif)
# Enregistrer le modèle affiné (le GGUF de 4,7 Go n'est pas dans Git ; Modelfile : finetuning/kaggle/make_modelfile.py)
ollama create qwen2.5-7b-coalition-s0 -f Modelfile.finetuned
# Vérifier qu'Ollama sert bien le modèle gelé (digest, gabarit, GGUF) :
coalition-travel-verify-model            # ou : PYTHONPATH=Multi-Agent python -m coalition_travel.infrastructure.llm.model_check
coalition-travel-verify-model --deep     # recalcule aussi les SHA-256 des GGUF et de l'adaptateur (quelques secondes)
```

- **Changer de modèle sans toucher au code** : `OLLAMA_MODEL=qwen2.5:7b` dans l'environnement ou `.env`.
  `COALITION_BASE_MODEL` ne sert qu'aux comparaisons explicites.
- **Jamais de repli silencieux** : l'adaptateur vérifie que le modèle qui répond est celui qui est demandé ;
  un modèle absent donne une erreur explicite avec son remède ; l'interface n'écrit « modèle affiné »
  que si son identité est vérifiée.
- **Un GGUF invalide** (5,9 Mo d'octets nuls) avait été laissé à la racine : il a été **déplacé** (pas
  supprimé) vers `artifacts/quarantine/`, avec le constat qui l'a fait écarter.
- Résultats d'évaluation du modèle : [docs/FINAL_MISSION_REPORT.md](docs/FINAL_MISSION_REPORT.md) (validation
  et jeu de test, **présentés séparément**).

## Application (API + interface)

```bash
./run_app.sh                       # vérifie le modèle puis démarre le backend (:8000) et l'interface (:8501)
# ou séparément :
uvicorn coalition_travel.api.app:app --host 127.0.0.1 --port 8000        # backend (docs : /docs)
streamlit run Multi-Agent/coalition_travel/ui/app.py                      # interface (COALITION_API_URL)
```

| Page | Ce qu'elle montre (toutes les valeurs viennent de l'API) |
|---|---|
| Tableau de bord | état réel d'Ollama, du modèle (identité vérifiée), de SQLite, du catalogue, du RAG ; compteurs ; dernière exécution |
| Tester le modèle LLM | un appel réel : modèle demandé/servi, réponse brute, champs extraits, anomalies, validation (A à F) |
| Simulation complète | texte → questions éventuelles → validation explicite → 11 étapes mesurées → proposition |
| Agents et négociation | agents utilisés (le Broker est déclaré non utilisé), échanges d'offres et concessions |
| Formation des coalitions | candidates, coûts, économies, choix, comparaison IDP / DP / force brute / MILP |
| Allocation Shapley | valeur de Shapley exacte, parts finales arrondies au centime, sommes vérifiées |
| Historique et traçabilité | toutes les exécutions, étapes, erreurs, exports JSON et CSV |
| Documents (RAG) | consulter, ajouter, chercher (scores), répondre avec sources — isolé du moteur de calcul |

**Par où commencer.** Le menu a quatre sections. **1 · Lancer une simulation** : *Simulation complète* est la seule page qui crée
une demande, fait négocier les agents et forme les coalitions (deux clics : *Comprendre ma demande*, puis *Valider cette demande
et lancer la simulation*). **2 · Comprendre le résultat** : *Agents*, *Coalitions* et *Shapley* montrent le détail de la dernière
simulation et restent vides tant qu'aucune n'a été lancée. **Outils et suivi** : *Tester le modèle LLM* vérifie seulement ce que
le modèle comprend d'un texte (le JSON) et **ne crée ni demande ni coalition** ; le tableau de bord, l'historique et les documents.
Pour voir une coalition, choisissez l'exemple « Demande couverte par le catalogue ».

Le catalogue de démonstration couvre **Lyon → Alger** et **Marseille → Alger** le **15 février 2027** (retour les
25 ou 27) : une demande hors de ces dates est comprise et validée, puis la simulation dit honnêtement qu'aucune offre
ne la couvre. Des exemples sont proposés dans l'interface (*Demande couverte*, *Dates hors catalogue*…).

Architecture, schémas de composants et de parcours : [docs/ARCHITECTURE_APPLICATION.md](docs/ARCHITECTURE_APPLICATION.md).

## Données synthétiques

| Données | Fichier | Version |
|---|---|---|
| Catalogue v1 (Tokyo, Rome) | `data/catalog/catalog_v1.json` | figé par manifeste |
| Catalogue v2 (forfaits aller-retour Lyon/Marseille → Alger) | `data/catalog/catalog_v2.json` | figé par manifeste |
| Référentiel des lieux et alias | `data/catalog/places_v1.json` | figé par manifeste |
| Carnets de demandes en attente | `data/demand/demand_pool_v1.jsonl`, `_v2.jsonl` | figés par manifeste |
| Jeux d'évaluation de l'extraction (v1, v2, v3, profils) | `data/eval/` | versionnés |
| Corpus RAG, requêtes et jugements | `data/eval/rag/` | versionnés |
| Documents RAG hostiles | `data/eval/rag/hostile_documents_v1.jsonl` | versionné |
| Scénarios économiques de référence | `data/scenarios/economic_scenarios_v1.json` | versionné |

Les catalogues contiennent des termes privés de vendeurs fictifs. Ils ne sortent jamais
dans les propositions publiques (tests T-CONF).

## Tests et qualité

```bash
PYTHONHASHSEED=0 python -m pytest -q                    # hors ligne : aucun appel à Ollama
COALITION_REAL_OLLAMA=1 python -m pytest -q -m real_ollama   # tests RÉELS (Ollama et modèle affiné requis)
ruff check Multi-Agent/coalition_travel Multi-Agent/plan_trip.py tests
ruff format --check Multi-Agent/coalition_travel Multi-Agent/plan_trip.py tests
```

- **Contenu de la suite :** contrats, P1 à P5, golden master des démonstrations
  historiques, confidentialité, commande de bout en bout, documents hostiles et limites
  d'entrée ; **configuration, adaptateur Ollama tracé, vérification d'identité du modèle, lecteur du
  nombre de voyageurs (couche de sûreté), session de clarification, rapports, historique, service,
  API, interface (Streamlit AppTest), RAG et les 10 scénarios de bout en bout**.
- **Hors ligne par défaut :** les tests qui exigent le vrai Ollama portent le marqueur `real_ollama` et sont
  rapportés « non exécuté » sans `COALITION_REAL_OLLAMA=1` ; une fois demandés, un Ollama absent est un
  échec, jamais un saut silencieux. Les 10 scénarios simulés (`test_e2e_scenarios.py`) sont rejoués avec le
  vrai modèle dans `test_e2e_real_ollama.py`.
- **Intégration continue :** [.github/workflows/ci.yml](.github/workflows/ci.yml),
  hors ligne.

## Évaluations

| Évaluation | Commande | Résultats |
|---|---|---|
| Extraction LLM (3 modèles locaux, prompts v1 et v2) | `coalition-travel-eval --model …` | [docs/FINAL_LLM_EVALUATION.md](docs/FINAL_LLM_EVALUATION.md) |
| Modèle affiné contre modèle de base : validation (150) puis jeu de test figé (300) | `finetuning/eval_blocks.py` (protocoles dans `finetuning/results/`) | [docs/FINAL_MISSION_REPORT.md](docs/FINAL_MISSION_REPORT.md) |
| Retrieval RAG (3 modèles d'embedding, découpages, Top-K, seuils) | `coalition-travel-eval-rag --model … --database …` | [docs/FINAL_RAG_EVALUATION.md](docs/FINAL_RAG_EVALUATION.md) |
| Injection par document récupéré | `python Multi-Agent/evaluate_injection.py --model …` | idem |
| Formation P4 (performance, exploratoire) | `python Multi-Agent/evaluate_formation.py …` | [docs/p4_results/](docs/p4_results/) |
| Allocation P5 | `python Multi-Agent/evaluate_allocation.py …` | [docs/p5_results/](docs/p5_results/) |
| Scénarios économiques | `python Multi-Agent/evaluate_scenarios.py` | [docs/FINAL_PERFORMANCE_REPORT.md](docs/FINAL_PERFORMANCE_REPORT.md) |

## Optimisation et allocation

- **P4.** Partition optimale exacte par programmation dynamique ou `idp_search`, avec un
  MILP HiGHS en contrôle croisé. Les valeurs doivent être égales, et la partition est
  vérifiée à l'exécution. Une composante trop grande est signalée
  (`component_too_large`), jamais approximée.
- **P5.** Valeur de Shapley exacte en rationnels, projection sur
  `0 ≤ y ≤ référence`, centimes entiers par la méthode du plus fort reste.
  Garanties :
  - Σ paiements = coût négocié ;
  - aucun paiement au-dessus de la référence ni du budget.

## Documentation

- [docs/FINAL_MISSION_REPORT.md](docs/FINAL_MISSION_REPORT.md) : **rapport de la mission finale** (verdict
  honnête, évaluation du modèle sur la validation et sur le jeu de test, tests, limites).
- [docs/ARCHITECTURE_APPLICATION.md](docs/ARCHITECTURE_APPLICATION.md) : API, interface, historique, schémas de
  composants et de parcours.
- [docs/HEAD_COUNT_SAFETY_LAYER.md](docs/HEAD_COUNT_SAFETY_LAYER.md) : lecteur du nombre de voyageurs (couche de
  sûreté, mesures, limites).
- [docs/FINAL_DELIVERY_REPORT.md](docs/FINAL_DELIVERY_REPORT.md) : rapport de livraison
  final.
- [docs/FINAL_PROJECT_AUDIT.md](docs/FINAL_PROJECT_AUDIT.md) : audit et matrice d'état.
- [docs/FINAL_ARCHITECTURE.md](docs/FINAL_ARCHITECTURE.md) : architecture réelle et
  cible.
- [docs/FINAL_SECURITY_REVIEW.md](docs/FINAL_SECURITY_REVIEW.md) : sécurité et
  robustesse.
- [docs/FINAL_PERFORMANCE_REPORT.md](docs/FINAL_PERFORMANCE_REPORT.md) : performances.
- [docs/FINAL_DEFENSE_DOSSIER.md](docs/FINAL_DEFENSE_DOSSIER.md) : dossier de
  soutenance.
- [docs/AI_ENGINEER_INTERVIEW_GUIDE.md](docs/AI_ENGINEER_INTERVIEW_GUIDE.md) : guide
  d'entretien.
- `docs/PHASE_*.md` : rapports des phases P0 à I4. Ils restent la trace historique.

## Démonstrations historiques

`coalition-travel` (ou `python Multi-Agent/Entry.py`) exécute les démonstrations
d'origine du TP :

- négociation bilatérale et négociation de groupe ;
- broker, liste noire, effet de la date limite ;
- DP, IDP et IP contre un oracle exhaustif ;
- ordres d'arrivée, jeux non superadditifs.

Leur sortie est figée par un golden master
(`tests/golden/entry_run_scenarios_2026-11-19.txt`).

## Limites

1. **Données fictives** et propositions simulées.
2. **Agents locaux et synchrones.** Pas de SPADE/XMPP. L'API et l'interface sont des couches de démonstration
   locales (pas d'authentification, un seul utilisateur) ; les sessions de dialogue vivent en mémoire.
3. **Extraction par LLM imparfaite.** Les scores réels et les erreurs sont dans le
   rapport LLM. La personne valide toujours la demande résumée avant toute simulation.
4. **RAG isolé du moteur :** il a sa page dans l'interface, mais aucun prix, aucune négociation ni
   coalition ne lit un document (un test le vérifie). Son modèle de réponse n'est pas le modèle affiné.
5. **Python 3.10.** Le golden master d'`Entry.py` dépend de l'ordre d'affichage des
   ensembles, qui change avec l'algorithme de hachage des chaînes (`siphash24` sous 3.10,
   `siphash13` ensuite). Le test choisit donc entre deux références, et un autre test vérifie
   qu'elles ne diffèrent que par cet ordre. Sur macOS 27, la seule roue SciPy installable
   pour 3.10 (1.14.1) est défaillante : un test MILP y échoue, ce qui n'arrive pas sous
   Linux. Voir [docs/FINAL_PROJECT_AUDIT.md](docs/FINAL_PROJECT_AUDIT.md), §5.
6. **Composantes bornées.** La formation exacte est limitée en taille.
