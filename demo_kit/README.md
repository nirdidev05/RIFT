# Kit de démonstration RIFT (A, B, C, D sur une même requête)

Ce dossier **n'est pas** du code d'expérience : c'est un lanceur mince (`rift_demo.py`) qui **importe** le dépôt RIFT en lecture seule, construit les pipelines A, B, C et D avec les mêmes classes et les mêmes paramètres que les runners officiels, et affiche chaque étape pour une seule requête. RIFT n'a pas d'interface graphique ; aucune interface n'est inventée ici (l'application CoalitionTravel, avec son API et son interface Streamlit, est un autre composant du projet et n'est pas utilisée).

| Mode | Appelle le modèle ? | Ce que ça prouve | Étiquette affichée |
|---|---|---|---|
| `--check` | non | environnement prêt (paquets, corpus gelé, GGUF, tokenizer, Ollama) | VÉRIFICATION DE L'ENVIRONNEMENT |
| `--retrieval-only` | non | récupération (E5, BM25, RRF) et tassement réels ; taille réelle du prompt ; identiques aux runs officiels | SANS GÉNÉRATION |
| `--live` | **oui** (Ollama, modèle épinglé) | la démonstration elle-même | EN DIRECT |
| `--replay` | non | affiche les sorties officielles enregistrées | REPLAY : sorties ENREGISTRÉES, pas en direct |
| `--self-test` | non (modèle **simulé**) | le banc (adaptateur, pipelines, Guard) reproduit les sorties officielles quand on lui rejoue les sorties du modèle | TEST DU BANC : modèle SIMULÉ, jamais une démonstration |
| `--export-recorded` | non | copie les lignes officielles d'identifiants donnés dans `recorded/` | EXPORT |

Un mode ne peut pas prendre l'étiquette d'un autre : le mode est imprimé dans chaque bloc et écrit dans `demo_report.json` (`live`, `simulated`, `recorded`).

## Lancer

```bash
./run_demo.sh --check
./run_demo.sh --retrieval-only --validation-id val-0001 val-0007 val-0023
./run_demo.sh --self-test      --validation-id val-0001 val-0007 val-0023 --show-reference
./run_demo.sh --replay         --validation-id val-0007 --show-reference
./run_demo.sh --live           --validation-id val-0001 --show-reference      # nécessite Ollama et le modèle enregistré (voir DEMO_SETUP.md)
./run_demo.sh --live --text "Deux voyageurs de Lyon vers Alger fin juin, budget 250 € chacun" --reference-date 2027-05-10
```

`run_demo.sh` choisit l'interpréteur du dépôt (`<dépôt>/var/venv-c/bin/python`) et passe tous les arguments. Variables facultatives : `RIFT_REPO`, `RIFT_PYTHON`, `RIFT_COALITIONTRAVEL_ROOT` (vue de validation et scoreur officiel ; inutile pour les trois requêtes enregistrées), `RIFT_GGUF_PATH`.

## Garanties

- **Split de test inaccessible** : tout se déroule sous `forbid_test_split()` ; seule la vue de validation (150 requêtes) peut être chargée.
- **Rien n'est écrit dans le dépôt** : les traces vont dans `--out` (par défaut `output/<horodatage>/`), le programme refuse un `--out` situé dans le dépôt.
- **Aucune sortie fabriquée** : si l'environnement est incomplet, le programme s'arrête avant tout calcul (code 2) ; si Ollama tombe, l'adaptateur renvoie `provider_error` et l'échec est affiché, jamais remplacé.
- **Le Guard ne répare rien** : il vérifie la sortie analysée contre le texte de la demande ; un champ non justifié est remis à « inconnu » et listé dans « à clarifier ». La sortie brute du modèle et la sortie gardée sont affichées côte à côte.
- **Aucun chemin personnel à l'écran** : à l'affichage, le dossier personnel est remplacé par `~` (affichage seulement, `RIFT_DEMO_SHOW_PATHS=1` le désactive ; les rapports JSON écrits sur disque ne sont pas modifiés). Utile pour filmer la démonstration.
- **Référence après coup** : `--show-reference` n'affiche la référence de validation et le verdict du scoreur officiel qu'après les générations ; aucun pipeline ne la reçoit.

## Fichiers

| Fichier | Rôle |
|---|---|
| `rift_demo.py` | lanceur (un seul fichier, 700 lignes environ) |
| `run_demo.sh` | enveloppe : interpréteur du dépôt, environnement sûr |
| `recorded/val-0001.json`, `val-0007.json`, `val-0023.json` | lignes officielles des quatre conditions pour ces trois requêtes de **validation**, avec empreinte du fichier source ; aucune référence (réponse attendue) n'y figure |
| `output/` | sorties d'une exécution (non livrées) |

## Codes de sortie

`0` réussite · `2` environnement incomplet · `3` une condition a échoué (par exemple `provider_error`) · `4` le banc n'a pas reproduit l'enregistrement officiel (`--self-test`, `--retrieval-only`).
