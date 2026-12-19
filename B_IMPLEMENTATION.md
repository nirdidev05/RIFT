# Condition B — Dense Retrieval (refactorisé sur `scripts/dense_retriever.py`)

## 1. Synchronisation & architecture

- **Main intégré :** La branche local `feat/dense-retrieval-b` a été fusionnée avec `origin/main` (commit `5fe19ebb57fba274c26284fd82b54e1af81412a2`).
- **Aucune duplication :** L'implémentation propre d'encodeur E5, de calcul cosinus, de masked mean pooling, de normalisation L2 et de chargement du corpus a été intégralement supprimée de `scripts/dense_retrieval.py`.
- **Composant unique de référence :** `scripts/dense_retriever.py` est désormais l'unique brique Dense pour B et C.

## 2. Rôle conservé dans `scripts/dense_retrieval.py`

`scripts/dense_retrieval.py` ne gère plus que l'orchestration spécifique à B :
1. `GoldStore` / `GoldStore.load()` : lit séparément `gold_output` du fichier de corpus sans le charger ni le décoder durant la phase de retrieval.
2. `serialize_demo()` : formate les démonstrations de manière strictement identique à `scripts/experiment_adapter.py` (neutralisation des balises `<request>`/`<knowledge_context>` et échappement JSON `<` / `>`).
3. `pack_demonstrations()` : prend les candidats classés `DenseResult` de `DenseRetriever`, résout leur `gold_output` uniquement à cette étape, et empile les démonstrations complètes dans la limite de 5 démos et 2 000 tokens (les blocs trop longs sont sautés sans découpage).
4. `run_condition_b()` : enchaîne `retriever.retrieve()` -> `pack_demonstrations()` -> `ExperimentAdapter.run(..., condition="B")`.

## 3. Comparaison B vs Dense partagé (`scripts/dense_retriever.py`)

Les résultats de recherche de la condition B reposent directement sur `DenseRetriever` :

- **Candidats :** Exactement les 1 250 exemples `train` (`load_frozen_corpus()`).
- **Modèle & Révision :** `intfloat/multilingual-e5-base` @ `d128750597153bb5987e10b1c3493a34e5a4502a`.
- **Préfixes :** `query: ` (requêtes) et `passage: ` (passages corpus).
- **Parité des scores et classements :**

Requête test : *"Deux voyageurs de Lyon vers Alger, aller simple le 15 janvier 2027, budget environ 500 EUR par personne."*

| Rang | `example_id` | Score Cosinus exact |
|---:|---|---:|
| 1 | `train-0689` | `0.890338` |
| 2 | `train-0708` | `0.887816` |
| 3 | `train-0019` | `0.883486` |
| 4 | `train-0338` | `0.878758` |
| 5 | `train-0775` | `0.877451` |

Écart absolu de score et de rang entre `scripts/dense_retrieval.py` et `scripts/dense_retriever.py` : **0.000000** (parité stricte).

## 4. Tests exécutés et résultats

Toutes les suites de tests unitaires ont été exécutées avec succès :
`python -m unittest discover -s tests -v`

- `test_corpus_builder.py` : 7 OK, 1 skipped (intégration checkout TP)
- `test_dense_retriever.py` : 19 OK, 1 skipped (mode intégration snapshot E5 via env `RIFT_RUN_E5_DENSE_INTEGRATION=1`)
- `test_dense_retrieval.py` : 5 OK (tests d'orchestration B, packing 2000 tokens/max 5, sérialisation et non-lecture préalable du GoldStore)
- `test_experiment_adapter.py` : 14 OK
- `test_model_setup.py` : 12 OK

Total : **59 tests exécutés, 57 OK, 2 skipped, 0 échec.**

En mode intégration E5 réel (`RIFT_RUN_E5_DENSE_INTEGRATION=1`) : `20/20 OK` sur `test_dense_retriever.py`.

## 5. Précisions sur l'environnement expérimental & blocages restants

- **Tests unitaires et Dense réel :** Les tests unitaires simulent Ollama et le modèle E5. La recherche Dense réelle avec `intfloat/multilingual-e5-base` a été exécutée et validée sur CPU FP32.
- **Inférence LLM réelle (Ollama local) :** L'instance Ollama locale sur cette machine est en **`0.40.24`** avec le digest enregistré `41df9729a6ea6f25a3141fc86f9fed20170276ea46ae48034b30577227cf14a0`. `scripts/experiment_adapter.py` exige strictement la version `0.40.16` et le digest `bb3ac2b9...` épinglés. Par conséquent, les inférences réelles LLM restent désactivées ici et ne constituent pas une validation officielle de l'environnement expérimental.
- **Finitions pour Windows Git :** Fichier `.gitattributes` ajouté à la racine pour forcer `eol=lf` sur `*.jsonl`, afin d'éviter que `core.autocrlf=true` ne modifie le hash SHA-256 du corpus gelé (`a12829c7...`).
- **Packer commun B/C futur :** Le packer actuel reste propre à B dans `scripts/dense_retrieval.py`. Dès qu'un packer commun B/C sera défini sur `main`, B basculera dessus.
