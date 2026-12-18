# Condition B — Implémentation du Dense Retrieval (partageable avec C)

Statut : implémentation complète du retriever Dense, de l’audit E5, de l’index FP32 local et du packer commun, vérifiés par tests unitaires et recherche réelle au 19 décembre 2026. Aucun fichier gelé du dépôt (`corpus/`, `model/`, `scripts/model_setup.py`, `scripts/experiment_adapter.py`) n’a été modifié.

## Contrat commun B/C implémenté

Module principal : `scripts/dense_retrieval.py` (tests : `tests/test_dense_retrieval.py`).

| Paramètre | Valeur figée | Vérification |
|---|---|---|
| Corpus | `corpus/data/annotated_examples_v0.2.1.jsonl` (1 250 `train`, SHA-256 LF `a12829c7a2edadc19730e8f0b71c9503c133f6c561b38bed77a9a7603c3ec42b`) | Refus si hash, taille (`1 011 050` o), split `train` ou IDs invalides. Sur Windows (`core.autocrlf=true`), normalisation CRLF uniquement sur option explicite `--allow-crlf` / `allow_crlf_normalization=True`. |
| Modèle / révision | `intfloat/multilingual-e5-base` @ `d128750597153bb5987e10b1c3493a34e5a4502a` | `E5DenseEncoder` refuse toute autre paire `model_id`/`revision`. `use_fast=True`, `trust_remote_code=False`. |
| Préfixes | `query: ` (requêtes) / `passage: ` (documents) | Constantes `QUERY_PREFIX` et `PASSAGE_PREFIX`. |
| Pooling / normalisation | Masked mean pooling + normalisation L2 en `float32` | Contrôle de finitude et de norme unitaire (`NORM_TOLERANCE = 1e-4`). |
| Dimensions | `768` (`E5_EMBEDDING_DIM = 768`) | Vérifié dans `E5DenseEncoder` et `DenseIndex.load()` (paramètre `expected_dim=768` par défaut). |
| Longueur maximale | `512` tokens, `truncation=False` | Erreur explicite si un texte (préfixé + tokens spéciaux) dépasse `512` ; aucune troncature implicite. |
| Device / déterminisme | CPU uniquement, `float32`, 1 thread intra/inter-op, `use_deterministic_algorithms(True)`, `model.eval()`, `torch.inference_mode()` | Aucun autocast, quantification, ni basculement CUDA/MPS. |
| Similarité / classement | Cosinus exact `float32` (`matrix @ query`), Top `20` | Tri `(-score, example_id)` strict, sans epsilon ; égalités exactes départagées par `example_id` Unicode croissant. |
| Périmètre B | Exclusivement Dense | Aucun BM25, aucun RRF, aucun reranker. |
| Séparation `gold_output` | `load_candidates()` retourne uniquement `(example_id, query_text)` | `GoldStore` / `load_gold_store()` sont résolus uniquement dans `pack_demonstrations()` après gel de l’ordre. |
| Packing commun B/C | Max `5` démos complètes, budget `2 000` tokens | `serialize_demo()` réutilise `_neutralise_delimiters` de `scripts/experiment_adapter.py`. Comptage sur la concaténation exacte via protocole `TokenCounter`. Un bloc trop long est sauté sans troncature et le candidat suivant est essayé. |
| Appel LLM | `run_condition_b()` → `ExperimentAdapter.run(..., condition="B")` | Ne modifie ni le modèle, ni le prompt `travel-request-extraction-v3`, ni le schéma `all-keys-required-v1`, ni `temperature=0` / `seed=0`. |

## Audit de longueur E5 — exécuté (débloqué)

Rapport complet archivé localement (ignoré par `.gitignore`) : `var/audits/e5_length_audit_v0.2.1.json`.

- Révision tokenizer : `d128750597153bb5987e10b1c3493a34e5a4502a` (`XLMRobertaTokenizerFast`)
- `model_max_length` : `512` ; `special_tokens_added_to_empty_input` : `2` (`<s>`, `</s>`)
- Entrée mesurée : `"passage: " + query_text`, `add_special_tokens=True`, `truncation=False`
- Enregistrements : **`1 250`**
- **`> 512` tokens : `0` (`0.0 %`)**
- Longueurs : `min = 6`, `p50 = 58.0`, `p95 = 83.55`, `p99 = 98.0`, **`max = 127`**

## Index Dense FP32 local généré

Chemin local (ignoré par `.gitignore`) : `var/indices/dense_e5_base_v0.2.1/`

- Forme : `1 250 × 768` (`float32`, L2-normalisé)
- SHA-256 `embeddings.npz` : `b0ca6c321f58d552614bc772f060b4ecbe67b04625b3172a5b5ae932c7d2ff13`
- Environnement de génération : Python `3.13.15`, `torch 2.14.0+cpu`, `transformers 4.57.6`, `tokenizers 0.22.1`, `huggingface-hub 0.36.2`, `safetensors 0.8.0`, `numpy 2.5.3` (Windows x64, CPU)

## Commandes reproductibles

```bash
# Tests unitaires complets (toutes suites)
python -m unittest discover -s tests -v

# Audit de longueur E5 (ajouter --allow-crlf sous Windows avec core.autocrlf=true)
python -m scripts.dense_retrieval --allow-crlf audit --output var/audits/e5_length_audit_v0.2.1.json

# Construction de l'index FP32 CPU
python -m scripts.dense_retrieval --allow-crlf build-index

# Recherche Top-K (sans lecture de gold_output)
python -m scripts.dense_retrieval --allow-crlf search "Deux voyageurs de Lyon vers Alger..." --top-k 20 --local-files-only
```

## Réutilisation directe par la condition C

Pour garantir une parité stricte B/C, **C ne doit pas réimplémenter l’encodeur Dense ni le packer** et peut importer directement :

- `load_candidates`, `load_gold_store`, `GoldStore`
- `E5DenseEncoder`, `DenseIndex`, `rank_cosine`
- `serialize_demo`, `pack_demonstrations`, `TokenCounter`

Pour vérifier la parité numérique multi-machines (`C_PREPARATION.md`) : comparer les token IDs (identiques), l’écart max par coordonnée d’embedding normalisé (`≤ 1e-6`), l’écart max de cosinus (`≤ 1e-6`) et l’ordre exact Top 20 contre `var/indices/dense_e5_base_v0.2.1/manifest.json`.

## Écarts et blocages restants avant benchmark complet

1. **Compteur de tokens GGUF vocab-only (`llama.cpp`)** : ni `llama_cpp` ni `gguf` ne sont installés dans l’environnement local. `pack_demonstrations()` exige explicitement une implémentation de `TokenCounter` (fail-closed, aucune approximation silencieuse). Il faudra brancher le tokenizer vocab-only du GGUF aligné sur la révision `llama.cpp` d’Ollama et le valider contre `prompt_eval_count`.
2. **Version et digest Ollama locaux** : `qwen2.5-7b-coalition-s0` est enregistré et répond `{"ok":true}` (GGUF SHA-256 `1731fe44...` et template SHA-256 `eb440283...` conformes), mais Ollama local est en **`0.40.24`** et le digest enregistré est `41df9729a6ea6f25a3141fc86f9fed20170276ea46ae48034b30577227cf14a0` (contre `0.40.16` et `bb3ac2b9...` épinglés dans `model/model_manifest.json`). `scripts/experiment_adapter.py` refuse cet écart jusqu’à alignement.
3. **Version Python de référence** : cette machine exécute Python `3.13.15` (`torch 2.14.0+cpu`), contre Python `3.14` (`torch 2.16.0`) envisagé dans `C_PREPARATION.md` ; `transformers==4.57.6` a été utilisé comme recommandé pour éviter `kernels`.
4. **Windows CRLF** : `core.autocrlf=true` convertit `annotated_examples_v0.2.1.jsonl` en CRLF (`1 012 300` o) au checkout ; le fichier n’a pas été modifié. Un `.gitattributes` (`*.jsonl text eol=lf`) éviterait ce décalage côté dépôt.
5. **Runner d’évaluation B** : à écrire une fois les points 1 et 2 alignés, pour exécuter A–D sur les 150 requêtes `validation` puis les 300 `test`.
