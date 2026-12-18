# RIFT — configuration reproductible du modèle

RIFT prépare une comparaison à quatre bras sur le même modèle CoalitionTravel : A Prompt-only, B Dense, C Hybrid BM25 + dense + RRF, D Guarded. Les méthodes ne sont pas implémentées à ce stade.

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
