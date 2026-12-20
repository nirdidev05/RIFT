# RIFT — installation et lancement de la démonstration

Document de l'étape 4 (préparation de la démonstration). Il décrit ce qui est installé, ce que le lanceur fait, comment l'exécuter, et ce qui a été vérifié ou **non** vérifié. Les preuves sont dans `verification/final/`.

## 1. Ce qu'est la démonstration

RIFT est un projet de scripts (pas d'interface graphique). La démonstration est donc une exécution **en terminal** du lanceur `demo_kit/rift_demo.py`, un fichier mince placé **hors du dépôt**, qui importe le dépôt RIFT en lecture seule et fait passer **une même requête** de voyage par les quatre approches :

| Approche | Ce que fait le pipeline |
|---|---|
| **A** prompt seul | prompt gelé + requête, aucune démonstration |
| **B** RAG dense | E5 multilingue → top-20 → au plus 5 démonstrations complètes ≤ 2 000 tokens → même prompt |
| **C** RAG hybride | Dense + BM25 fusionnés par RRF (k = 60) → même tassement |
| **D** RAG dense + Guard | B, puis un contrôle déterministe des preuves sur la sortie analysée (jamais de réparation) |

Même modèle (`qwen2.5-7b-coalition-s0`, Q4_K_M, Ollama 0.40.16), même prompt `travel-request-extraction-v3`, même schéma à 15 champs, température 0, graine 0, JSON strict. L'application CoalitionTravel (API + interface Streamlit, dépôt `technique-ia-tp`) est un autre composant : elle n'est pas utilisée ici, et aucune interface n'a été inventée.

## 2. Environnement vérifié (`--check`, machine de développement)

| Élément | Valeur constatée | Vérifié |
|---|---|---|
| Dépôt RIFT | branche `integration/condition-b-dense`, commit `06100020d49a…` (local, jamais poussé) | oui |
| Python (venv `var/venv-c`) | 3.14.2 | oui |
| Paquets | numpy 2.5.5 · torch 2.16.0 · transformers 4.57.6 · pydantic 2.14.4 · rank-bm25 0.2.2 | oui |
| Corpus de récupération gelé | 1 250 exemples d'entraînement, SHA-256 `a12829c7…ec42b` (contrôlé à chaque exécution) | oui |
| Encodeur | `intfloat/multilingual-e5-base` révision `d1287505…`, instantané local (mode hors-ligne) | oui |
| Compteur de tokens | `llama-tokenize` b12177 + GGUF gelé | oui |
| GGUF gelé | 4 683 073 632 octets, SHA-256 `1731fe44…8d0805` ; **trois copies identiques** (blob Ollama + deux fichiers du dépôt CoalitionTravel) | oui |
| Ollama (client) | 0.40.16 (version épinglée) | oui |
| Ollama (serveur) | **non démarré** volontairement | — |
| Modèle `qwen2.5-7b-coalition-s0` dans Ollama | **absent** : le blob du GGUF existe mais aucun manifeste ne le référence | oui (absence constatée) |

Mémoire de la machine au moment de la préparation : 16 Go de RAM, swap déjà utilisé à 5,6 / 7,2 Go. Un redémarrage avant l'enregistrement est recommandé (l'équipe l'avait déjà constaté lors des runs officiels).

## 3. Installation sur une machine préparée comme le dépôt le prévoit

```bash
python3 -m venv var/venv-c
var/venv-c/bin/python -m pip install --require-hashes -r results/diagnostic/e5_runtime_validation/requirements-runtime.lock
var/venv-c/bin/python -m pip install --no-deps --require-hashes -r requirements-condition-c.txt
var/venv-c/bin/python -m pip install "pydantic>=2.8,<3"
var/venv-c/bin/python scripts/setup_gguf_tokenizer.py        # llama-tokenize b12177, empreintes vérifiées
```

Le GGUF (4,68 Go) n'est **pas** dans le dépôt et **aucune URL publique ne le porte** (README de RIFT : « installation sur machine neuve bloquée jusqu'à publication par le propriétaire d'une URL HTTPS stable »). Sur une machine sans copie locale du GGUF, la démonstration en direct est impossible, et `--retrieval-only` et `--self-test` aussi (le compteur de tokens exige le GGUF gelé pour mesurer le prompt, sans quoi le lanceur s'arrête, code 2) ; seuls `--replay` et `--export-recorded` n'en ont pas besoin, et `--check` signale l'absence.

## 4. Enregistrer le modèle dans Ollama (étape à faire une fois, **non exécutée ici**)

L'adaptateur refuse tout autre modèle : le nom doit être `qwen2.5-7b-coalition-s0` et le digest renvoyé par `/api/tags` doit valoir `bb3ac2b926d03d3d…3119`. Il n'y a aucun repli.

```bash
# 1. Serveur Ollama sans purge au démarrage : le blob du GGUF n'est référencé par aucun manifeste, un démarrage normal peut le supprimer.
OLLAMA_NOPRUNE=1 OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_KEEP_ALIVE=30m ollama serve        # noter le PID

# 2. Placer le GGUF où le script d'enregistrement l'attend (ignoré par Git : *.gguf). Un lien physique ne consomme aucun espace.
ln ~/.ollama/models/blobs/sha256-1731fe442315dbca7113323d66118961a28473dbfa3503060ea74d118a8d0805  <dépôt>/model/model-Q4_K_M.gguf

# 3. Procédure officielle du dépôt (le modèle de base qwen2.5:7b est déjà présent)
cd <dépôt>
var/venv-c/bin/python scripts/model_setup.py verify        # taille et SHA-256 du GGUF
var/venv-c/bin/python scripts/model_setup.py register      # génère model/Modelfile.finetuned, `ollama create`, contrôle du digest épinglé
var/venv-c/bin/python scripts/model_setup.py smoke
```

Effets de bord à connaître : `register` écrit `model/Modelfile.finetuned`, qui n'est **pas** couvert par `.gitignore` (il apparaît comme fichier non suivi) ; le lien `model/model-Q4_K_M.gguf` est ignoré. Si le digest enregistré diffère de la valeur épinglée, **l'adaptateur refusera le modèle par conception** : ne rien contourner, retirer le modèle créé (`ollama rm qwen2.5-7b-coalition-s0`) et signaler l'écart. Cette reproduction du digest n'a **pas** pu être vérifiée sans serveur.

## 5. Lancer

Depuis `demo_kit/` (voir `demo_kit/README.md` pour tous les modes) :

```bash
./run_demo.sh --check                                        # environnement ; doit être entièrement vert avant l'enregistrement vidéo
./run_demo.sh --retrieval-only --validation-id val-0001      # répétition sans modèle (≈ 50 s, dont 40 s d'indexation E5)
./run_demo.sh --live --validation-id val-0001 --show-reference
./run_demo.sh --live --validation-id val-0007 --show-reference
./run_demo.sh --live --validation-id val-0023 --show-reference
```

`--pause` attend la touche Entrée entre deux conditions (utile à l'écran). Les traces vont dans `demo_kit/output/<horodatage>/` ; `demo_report.json` y indique le mode (`live`, `simulated`, `recorded`).

Durées attendues d'une requête en direct (latences de génération **enregistrées** dans les runs officiels, à confirmer en direct) : A 13–16 s, B 29 s, C 17–24 s, D 17–27 s, soit 75 à 100 s pour les quatre conditions, plus ≈ 40 s d'indexation E5 au démarrage du processus et le chargement du modèle (non mesuré).

## 6. Fin de session

Arrêter uniquement le serveur démarré pour la démonstration, par son numéro de processus (`kill <PID>`), jamais par un `pkill` sur le nom. Supprimer au besoin `model/Modelfile.finetuned` et le lien `model/model-Q4_K_M.gguf`.

## 7. Dépannage

| Symptôme | Cause probable | Action |
|---|---|---|
| `Environnement incomplet pour ce mode` (code 2) | un contrôle de `--check` est rouge | lire la ligne `FAIL`, corriger, relancer ; aucun calcul n'a eu lieu |
| `ollama server unreachable` | serveur non démarré | §4, commande 1 |
| `pinned model registered : NOT REGISTERED` | modèle absent | §4 |
| `Registered model digest mismatch … Do not use this model for RIFT` | digest différent du digest épinglé | ne pas contourner ; retirer le modèle et signaler |
| `llama-tokenize not found` | binaire absent | `var/venv-c/bin/python scripts/setup_gguf_tokenizer.py` |
| `frozen GGUF not found` | GGUF introuvable | `--gguf <chemin>` ou `RIFT_GGUF_PATH` |
| `E5 snapshot (offline) FAIL` | révision absente du cache Hugging Face | placer l'instantané `d1287505…` dans `~/.cache/huggingface/hub` (le mode est volontairement hors-ligne) |
| génération très lente, expiration | mémoire saturée | redémarrer, fermer les applications, `OLLAMA_TIMEOUT_SECONDS=600` |
| `ContextBudgetError` | prompt + 1 024 tokens réservés > 4 096 | le prompt n'est jamais tronqué : requête trop longue, à signaler |
| `TestSplitAccessError` | un chemin du split de test a été ouvert | ne jamais contourner |

## 8. Ce qui est vérifié et ce qui ne l'est pas

Voir `DEMO_VERIFICATION.json` (lisible par machine) et les journaux de `verification/final/`. En résumé :

| Capacité | État | Preuve |
|---|---|---|
| installation, dépendances, configuration, corpus, retrievers (E5, BM25, RRF), tassement, taille du prompt | **vérifié** | `01_check`, `02_retrieval_only` |
| récupération, tassement et prompt **identiques** à ceux des runs officiels (ids des démonstrations, SHA-256 du bloc, hash du prompt) pour A, B, C, D | **vérifié** sur val-0001, val-0007, val-0023 | `02_retrieval_only`, `03_compare_independent` |
| adaptateur (analyse JSON, validation du schéma), pipelines A–D et Guard sur des sorties de modèle fournies | **vérifié** avec un modèle **simulé** (rejeu des sorties officielles) : sorties et décisions du Guard identiques à l'officiel | `04_self_test` |
| affichage des sorties officielles enregistrées, étiqueté « ENREGISTRÉ » | **vérifié** | `05_replay` |
| gestion d'erreur : Ollama arrêté, entrées invalides, garde du split de test | **vérifié** (8/8) | `06_live_without_ollama`, `07_error_handling` |
| **chargement du modèle affiné et génération réelle** | **NON vérifié** : modèle non enregistré, Ollama non démarré (autorisation et redémarrage mémoire attendus) | — |
| reproduction du digest épinglé après enregistrement | **NON vérifié** | — |
| identité des sorties en direct avec l'enregistrement officiel (déterminisme) | **NON vérifié** | — |

**Verdict de l'étape 4 : DEMO NEEDS WORK** (voir `DEMO_CHECKLIST.md`). Tout ce qui ne dépend pas d'une inférence est prêt et vérifié ; il reste une seule étape externe : enregistrer le modèle, démarrer Ollama, exécuter et contrôler une exécution en direct.
