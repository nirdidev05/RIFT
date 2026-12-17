# RIFT — setup local du modèle CoalitionTravel

Ce dépôt prépare la comparaison de quatre conditions d’extraction sur le même modèle fine-tuné : A prompt-only, B dense retrieval, C hybrid BM25 + dense + RRF, D guarded retrieval. Les stratégies de retrieval ne sont pas implémentées dans cette phase. Les documents historiques et références déjà présents sont conservés sous references/.

## État vérifié de l’artefact

Le modèle cible est Qwen2.5-7B-Instruct fine-tuné sur CoalitionTravel v0.2.1, export GGUF Q4_K_M. Nom Ollama attendu : qwen2.5-7b-coalition-s0. Taille : 4,683,073,632 octets. SHA-256 : 1731fe442315dbca7113323d66118961a28473dbfa3503060ea74d118a8d0805. Le manifeste détaillé est model/model_manifest.json. L’empreinte a été vérifiée sur le fichier local du checkout CoalitionTravel ; aucun artefact identique n’est inclus ici.

Aucun hébergement public de ce fichier exact n’a été trouvé. Le propriétaire du projet doit publier le GGUF sur un hôte approuvé et fournir une URL HTTPS stable avant qu’un nouveau membre puisse télécharger le modèle. GitHub Releases ne convient pas : chaque asset doit être inférieur à 2 GiB, tandis que ce fichier fait 4.68 GB ([limite officielle](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases)). Le script refuse une URL vide et vérifie taille et SHA-256 avant l’enregistrement. Ne remplacez pas le fichier par l’adaptateur, le modèle de base ou un GGUF régénéré.

## Prérequis

- macOS ou Linux ; Python 3 ; Ollama CLI et service local ; environ 5 GB libres pour le GGUF (plus la mémoire requise par le runtime).
- Pour reconstruire le Modelfile, Ollama 0.40.16 et le modèle qwen2.5:7b dont le digest est épinglé dans le manifeste. Le setup vérifie le tag et son template avant de créer le modèle fine-tuné.

Installez Ollama depuis [ollama.com/download](https://ollama.com/download), démarrez le service et vérifiez `ollama --version`. La version de référence enregistrée est 0.40.16.

## Installation

```sh
git clone https://github.com/nirdidev05/RIFT.git
cd RIFT
cp .env.example .env
# Après publication du modèle, mettre l’URL HTTPS fournie par le propriétaire dans .env
set -a
. ./.env
set +a
ollama pull qwen2.5:7b
./scripts/setup_model.sh
```

À ce jour, la commande de setup s’arrêtera tant que `RIFT_GGUF_URL` n’aura pas une vraie URL. Ne mettez pas d’URL supposée. La copie locale CoalitionTravel peut être vérifiée manuellement avec `python3 scripts/model_setup.py verify` après l’avoir placée sous `models/coalition_seed0_ds021/model-Q4_K_M.gguf`.

Le script télécharge seulement si aucune copie locale n’existe. Il refuse un fichier de taille ou d’empreinte incorrecte, copie le template Ollama seulement s’il correspond au SHA-256 gelé, crée le modèle canonique, vérifie le digest du modèle enregistré et lance une inférence smoke JSON sans fallback.

## Configuration et contrat d’inférence

Copiez `.env.example` vers `.env` ; ce dernier est ignoré par Git. `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `OLLAMA_TIMEOUT_SECONDS` et `OLLAMA_SEED` reprennent les noms de configuration CoalitionTravel. Les appels d’extraction de référence utilisent `/api/chat`, le prompt `travel-request-extraction-v3`, le schéma de transport `all-keys-required-v1`, température 0, seed 0 et stream désactivé. Les conditions A/B/C/D doivent conserver ces valeurs et ne changer que leur contexte de retrieval ou leur contrôle explicitement prévu. Le modèle absent ou un digest différent doit faire échouer le contrôle ; aucun autre modèle ne doit être choisi silencieusement.

Après setup, vérifiez `ollama list` et `python3 scripts/model_setup.py smoke`. Cela teste l’API Ollama et l’identité enregistrée. RIFT ne contient pas encore l’adaptateur applicatif CoalitionTravel : ce smoke test ne remplace donc pas un test de l’application intégrée.

## Fichiers ajoutés

- `model/model_manifest.json` : identité du GGUF, fine-tuning, hashes, digest Ollama, modèle source du template et contrat d’inférence.
- `model/README.md` : provenance de l’artefact et blocage d’hébergement.
- `scripts/model_setup.py` : téléchargement contrôlé, vérification, génération du Modelfile, enregistrement et smoke test.
- `scripts/setup_model.sh` : séquence macOS/Linux pour initialiser le modèle.
- `tests/test_model_setup.py` : tests de vérification du hash, de taille et de fichier manquant.
- `.env.example` : réglages non secrets ; `.gitignore` exclut poids, bases locales, sorties et `.env`.

## Problèmes courants

- **Aucune URL configurée :** attendre que le propriétaire publie le GGUF exact, puis définir `RIFT_GGUF_URL`.
- **Échec de checksum :** arrêter ; ne pas enregistrer le fichier. Demander au propriétaire de vérifier l’upload et le hash.
- **Ollama inaccessible :** démarrer le service et vérifier `OLLAMA_BASE_URL`.
- **Version/digest/template différent :** ne pas poursuivre l’expérience ; aligner Ollama et le modèle source sur les valeurs du manifeste.
- **Modèle fine-tuné absent :** pas de fallback. Refaire le setup et confirmer le digest attendu.

## Validation de ce dépôt

Les tests unitaires locaux peuvent être lancés avec `python3 -m unittest discover -s tests`. L’inférence réelle nécessite Ollama, la version de référence et le GGUF hébergé. Tant que l’URL de distribution n’existe pas, l’installation complète sur une machine neuve reste bloquée par l’action propriétaire décrite plus haut.
