# RIFT — configuration reproductible du modèle

RIFT prépare une comparaison à quatre bras sur le même modèle CoalitionTravel : A Prompt-only, B Dense, C Hybrid BM25 + dense + RRF, D Guarded. Le composant Dense partagé B/C est implémenté. La condition C (BM25 + Dense + RRF, packer commun, pipeline, runner) est implémentée sous forme de code **reconstruit** sur la branche `feat/condition-c-hybrid` (désormais dans `main`). La condition B (Dense seul, même packer, même compteur GGUF, même adaptateur et mêmes paramètres que C) est intégrée sur la branche `integration/condition-b-dense` (voir `B_IMPLEMENTATION.md`) ; D reste sur sa branche (voir `TEAM_INTEGRATION.md`).

## Modèle épinglé

GGUF Qwen2.5-7B-Instruct fine-tuné sur CoalitionTravel v0.2.1, Q4_K_M. Nom Ollama : qwen2.5-7b-coalition-s0. Taille 4,683,073,632 octets. SHA-256 1731fe442315dbca7113323d66118961a28473dbfa3503060ea74d118a8d0805. Le manifeste modèle est model/model_manifest.json.

Le fichier exact existe dans le checkout source CoalitionTravel, pas dans RIFT. Aucune URL publique portant ce fichier/hash n’a été confirmée. L’installation sur machine neuve est donc bloquée jusqu’à publication par le propriétaire d’une URL HTTPS stable. GitHub Releases ne convient pas, limite officielle par asset <2 GiB (https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases), contre 4.68 GB pour ce GGUF.

Le SHA-256 local vérifie les octets du GGUF. Le champ digest de Ollama /api/tags est le hash de l’identité enregistrée (manifest, layers et configuration) ; ce n’est pas le hash du fichier. Le script contrôle les deux. Le Modelfile emploie le chemin relatif du GGUF afin que le chemin propre à une machine n’entre pas dans la configuration générée.

## Prérequis

macOS ou Linux, Python 3, Ollama 0.40.16, service Ollama actif, espace disque suffisant. Le modèle source du template qwen2.5:7b doit avoir le digest indiqué au manifeste. Référence d’installation versionnée : https://github.com/ollama/ollama/releases/tag/v0.40.16.

## Checklist d’une machine propre

1. Cloner : git clone https://github.com/nirdidev05/RIFT.git ; cd RIFT.
2. Préparer la config : cp .env.example .env. Le code de setup charge .env automatiquement sans écraser les variables exportées.
3. Installer/démarrer Ollama 0.40.16 ; vérifier ollama --version.
4. Installer le modèle source de template : ollama pull qwen2.5:7b. Le setup vérifie son digest.
5. Le propriétaire doit publier le GGUF exact et donner son URL HTTPS. Définir RIFT_GGUF_URL dans .env. **Actuellement bloqué : URL absente.**
6. Lancer ./scripts/setup_model.sh. Il vérifie la taille/hash du GGUF, runtime/base/template, crée un Modelfile à chemin relatif, enregistre le nom canonique et contrôle le digest exact.
7. Vérifier : python3 scripts/model_setup.py verify puis python3 scripts/model_setup.py smoke.
8. L’adaptateur partagé est disponible dans `scripts/experiment_adapter.py`. Vérifier une inférence réelle avec `RIFT_RUN_EXPERIMENT_LIVE=1 python3 -m unittest discover -s tests/integration` sur une machine où le modèle gelé est enregistré.

### Statut connu

| Étape | Statut |
|---|---|
| Clone du dépôt | Testé |
| Installation Ollama 0.40.16 | Client 0.40.16 présent ; serveur local non démarré ici |
| Téléchargement depuis un hôte d’équipe | Bloqué : aucun hôte/URL confirmé |
| Taille et SHA-256 du GGUF local source | Testés, concordants |
| Rejet de checksum invalide/fichier manquant | Tests unitaires exécutés |
| Enregistrement et digest Ollama réel | Non testés : serveur local non démarré |
| Inférence smoke réelle | Non testée : serveur local non démarré et modèle non vérifié |
| Adaptateur expérimental | Implémenté et testé avec Ollama simulé ; inférence réelle non vérifiée ici |

## Configuration gelée

Les clés .env reconnues sont OLLAMA_BASE_URL, OLLAMA_MODEL, OLLAMA_TIMEOUT_SECONDS, OLLAMA_SEED et RIFT_GGUF_URL. Chaque commande Python lit .env. Le nom modèle alternatif est refusé.

Contrat CoalitionTravel : endpoint /api/chat, prompt travel-request-extraction-v3, system prompt SHA-256 c0754028…7bde126d, transport schema all-keys-required-v1, temperature 0, seed 0, repeat_penalty 1.05, top_k 20, top_p 0.8, stream false. Le smoke transmet chaque paramètre runtime; le Modelfile vérifie les sampling defaults. Aucun fallback n’est permis.

## Fichiers et tests

model/model_manifest.json fixe l’identité et les paramètres. scripts/model_setup.py charge .env, valide les URLs, télécharge et vérifie le poids, génère le Modelfile, enregistre et lance le smoke. scripts/setup_model.sh lance la procédure macOS/Linux. scripts/experiment_adapter.py fournit l’appel partagé A–D et la trace JSONL. Les tests unitaires simulent Ollama; tests/integration/test_experiment_adapter_live.py appelle le modèle local sans mock et reste désactivé sans RIFT_RUN_EXPERIMENT_LIVE=1.

Tests unitaires : python3 -m unittest discover -s tests.
Test du modèle et de l’adaptateur, uniquement sur une machine préparée : RIFT_RUN_OLLAMA_INTEGRATION=1 RIFT_RUN_EXPERIMENT_LIVE=1 python3 -m unittest discover -s tests/integration.

Ne pas prétendre qu’une inférence ou une connexion application a réussi sans exécution réelle.

## Build the frozen retrieval corpus

The complete CoalitionTravel v0.2.1 training split is materialized in `corpus/data/annotated_examples_v0.2.1.jsonl`. Rebuild it from the exact CoalitionTravel checkout; the builder verifies all declared source hashes, audit correspondence, the existing `TravelRequestDraft` validation contract, train-only IDs, and the frozen output digest before writing.

```bash
python3 scripts/build_corpus.py --source-root /path/to/technique-ia-tp
```

The CoalitionTravel Python dependencies, including Pydantic v2, must be available to that Python interpreter. The same checkout may be selected with `RIFT_COALITIONTRAVEL_ROOT` instead of `--source-root`. Expected result: 1,250 records, 1,011,050 bytes, SHA-256 `a12829c7a2edadc19730e8f0b71c9503c133f6c561b38bed77a9a7603c3ec42b`.

Run the corpus integrity tests with the source checkout available:

```bash
RIFT_COALITIONTRAVEL_ROOT=/path/to/technique-ia-tp python3 -m unittest discover -s tests
```

Validation and test are evaluation-query splits only; the builder never places their records in the retrieval corpus.

## Shared Dense retriever (B/C)

`scripts/dense_retriever.py` is the single exact Dense implementation for both B and C. Both conditions should construct it through `load_shared_dense_retriever()` and call `retrieve(query_text)`; it has no condition flag or condition-specific preprocessing. It verifies the frozen 1,250-record corpus SHA-256, exposes only `example_id` and `query_text` to retrieval, then computes and retains passage embeddings once for reuse. Gold JSON is skipped by the corpus parser and is not part of a result. The caller may resolve gold values only after the returned ranked order is frozen, then pass the selected demonstrations to the shared adapter.

The encoder uses `intfloat/multilingual-e5-base` at revision `d128750597153bb5987e10b1c3493a34e5a4502a`, with `query: ` for incoming requests and `passage: ` for corpus requests. It uses the pinned fast tokenizer, special tokens, no truncation, a strict 512-token check, CPU/FP32 inference, attention-mask-aware mean pooling, L2 normalization and 768-dimensional vectors. Search is exact float32 dot product over normalized vectors (cosine), Top 20, score descending, with exact score ties ordered by `example_id` ascending. The model and corpus embeddings are loaded once per retriever instance and kept in memory; no vector database or index file is created.

Create the shared component and retrieve candidates:

```python
from scripts.dense_retriever import load_shared_dense_retriever

retriever = load_shared_dense_retriever()
results = retriever.retrieve("Je cherche un vol de Paris à Rome.")
# Each result has example_id, query_text, score and rank; no gold_output.
```

On the validated CPython 3.14 macOS ARM64 E5 environment, dependencies are pinned and wheel-hashed in `results/diagnostic/e5_runtime_validation/requirements-runtime.lock`. Install from that lock in the dedicated environment with:

```bash
python3 -m pip install --require-hashes -r results/diagnostic/e5_runtime_validation/requirements-runtime.lock
```

Run the focused Dense tests, then the full suite:

```bash
python3 -m unittest discover -s tests -p 'test_dense_retriever.py' -v
python3 -m unittest discover -s tests
```

One optional real E5 pipeline test is available using the already cached pinned snapshot (no network fallback):

```bash
RIFT_RUN_E5_DENSE_INTEGRATION=1 python3 -m unittest discover -s tests -p 'test_dense_retriever.py' -v
```

Condition B (`scripts/dense_retrieval.py`) imports this same module and factory; condition C adds BM25/RRF on top of the same Dense results without recomputing or changing them.

## Protocole expérimental A / B / C

Le protocole de comparaison (A prompt seul, B Dense, C BM25+Dense+RRF) est décrit dans [PROTOCOL.md](PROTOCOL.md).
Rien ne lance d'inférence réelle par défaut : `python -m scripts.run_protocol verify|tests|preflight` ne rappellent jamais le
modèle ; l'expérience officielle (`run`) exige `--confirm-official-run`.

## Condition B : Dense seul (intégrée)

`scripts/dense_retrieval.py` (`ConditionBPipeline`) compose le Dense partagé, le packer commun `scripts/demo_packer.py`, le compteur GGUF et l'adaptateur sans réimplémenter aucun d'eux ; la seule différence avec C est le classement (Dense seul, sans BM25 ni RRF). Détails, décisions et limites : `B_IMPLEMENTATION.md`.

```bash
# Top 20 Dense d'une requête (aucun appel LLM)
var/venv-c/bin/python -m scripts.dense_retrieval "Deux voyageurs de Lyon vers Alger" --local-files-only

# Fumée technique sans modèle (retrieval + packing, traces dans var/)
RIFT_GGUF_PATH="/path/to/model-Q4_K_M.gguf" var/venv-c/bin/python -m scripts.run_condition_b_validation \
    --split validation --source-root /path/to/technique-ia-tp --retrieval-only --limit 8 --output-dir var/smoke_b

# Validation officielle (150 requêtes, appels réels au modèle figé) : même commande sans --retrieval-only/--limit.
# Elle écrit run_manifest.json, results.jsonl, summary.json, retrieval_traces/ et adapter_traces/ dans runs/condition_b/<experiment_id>/.
```

## Condition C : BM25 + Dense + RRF (code reconstruit)

Chaîne : Dense Top 20 (module partagé) et BM25 Top 20 strictement positifs, fusionnés par RRF non pondérée (k = 60), ordre
gelé, résolution du gold puis packing (5 démonstrations, 2 000 tokens comptés avec le vocabulaire du GGUF gelé), puis
`ExperimentAdapter.run(..., condition="C")`. Les spécifications sont celles de `C_PREPARATION.md` ; l'état d'intégration avec B et D
est dans `TEAM_INTEGRATION.md`.

| Fichier | Rôle |
|---|---|
| `scripts/bm25_retriever.py` | `tokenize_bm25` (tokeniseur normatif) et `BM25Retriever` (`rank-bm25==0.2.2`, k1 1,5, b 0,75, epsilon 0,25 par défaut de la bibliothèque, tracé et non optimisé) |
| `scripts/rrf_fusion.py` | `fuse_rrf` : union dédupliquée, rangs 1-based, fractions exactes, égalités par `example_id` |
| `scripts/demo_packer.py` | packer commun B/C, `FrozenCorpusGoldStore` (gold décodé à la demande), vérification d'identité avec le prompt |
| `scripts/gguf_token_counter.py`, `scripts/setup_gguf_tokenizer.py` | compteur du GGUF gelé (`llama-tokenize` b12177, vocabulaire seul) et son installation vérifiée par empreintes |
| `scripts/condition_c_pipeline.py` | `ConditionCPipeline`, `run_condition_c`, traces de retrieval (sans gold) |
| `scripts/run_condition_c_validation.py` | runner de validation / test avec le scorer officiel de CoalitionTravel |
| `scripts/dense_compat.py` | façade `search(query, k)` pour que D utilise le Dense partagé |

### Installation (macOS arm64, Python 3.14)

```bash
python3 -m venv var/venv-c
var/venv-c/bin/python -m pip install --require-hashes -r results/diagnostic/e5_runtime_validation/requirements-runtime.lock
var/venv-c/bin/python -m pip install --no-deps --require-hashes -r requirements-condition-c.txt
var/venv-c/bin/python -m pip install "pydantic>=2.8,<3"        # scorer officiel de CoalitionTravel
var/venv-c/bin/python scripts/setup_gguf_tokenizer.py          # llama-tokenize b12177, empreintes vérifiées
```

`var/` est ignoré par Git. Le compteur exige le GGUF gelé (SHA-256 `1731fe44…8d0805`) : `RIFT_GGUF_PATH=/chemin/model-Q4_K_M.gguf`.

### Tests

```bash
RIFT_COALITIONTRAVEL_ROOT=/chemin/technique-ia-tp var/venv-c/bin/python -m unittest discover -s tests
RIFT_RUN_GGUF_COUNTER=1 RIFT_GGUF_PATH=/chemin/model-Q4_K_M.gguf \
    var/venv-c/bin/python -m unittest tests.integration.test_gguf_token_counter_live   # smoke réel, ~30 s
```

Les tests unitaires utilisent des données artificielles et des doubles aux niveaux des interfaces ; aucun n'appelle un LLM.

### Validation officielle (150 requêtes)

Ollama 0.40.16 doit servir `qwen2.5-7b-coalition-s0` au digest épinglé.

```bash
RIFT_GGUF_PATH=/chemin/model-Q4_K_M.gguf \
var/venv-c/bin/python -m scripts.run_condition_c_validation \
    --split validation --source-root /chemin/technique-ia-tp
```

Sorties dans `runs/condition_c/<experiment_id>/` : `results.jsonl`, `summary.json`, `retrieval_traces/`, `adapter_traces/`.
`--retrieval-only` exécute tout sauf le modèle. `--split test` exige `--confirm-final-test` (lecture unique, après stabilisation).
Precision@K, Recall@K et nDCG ne sont pas calculés : le corpus contient des exemples d'entraînement, pas des jugements de
pertinence indépendants.
