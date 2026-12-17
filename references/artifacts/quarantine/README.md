# Quarantaine d'artefacts (rien n'est supprimé)

## `model-Q4_K_M.gguf.INVALID-all-zero-5946666B`

Ancien `model-Q4_K_M.gguf` de la racine du dépôt, écarté le 2026-12-09 après vérification :

| Contrôle | Résultat |
|---|---|
| Taille | 5 946 666 octets (le vrai modèle fait 4 683 073 632 octets) |
| Contenu | **100 % d'octets nuls** (0 octet non nul) ; l'en-tête n'est pas `GGUF` |
| SHA-256 | `83daa62489a1711fc36258a9fc8270dcf95178e7eb8480a3ccdaacbf78140627` |
| Date | 2026-12-08 19:46, soit avant le vrai fichier (19:58) : reste d'un téléchargement interrompu |
| Liens physiques | 1 (ce n'est pas le modèle) |
| Utilisation | aucune : ni code, ni script, ni Modelfile, ni Ollama ne le lisent (Ollama sert le blob `sha256-1731fe44…`) |

Le **vrai modèle** est `model-Q4_K_M 1.gguf` (racine du dépôt), un lien physique du fichier du bundle
`~/ft_out/coalition_seed0_ds021/model-Q4_K_M.gguf` ; SHA-256 `1731fe442315dbca7113323d66118961a28473dbfa3503060ea74d118a8d0805`,
égal à `finetuning/model_freeze.json`, à `export_report.json` et au blob d'Ollama.
Contrôle complet (hache le blob d'Ollama, les GGUF du dépôt et du bundle, l'adaptateur, le Modelfile) :
`PYTHONPATH=Multi-Agent python -m coalition_travel.infrastructure.llm.model_check --deep`
(ou `coalition-travel-verify-model --deep` après `pip install -e .`).

Ce dossier peut être supprimé par l'auteur du dépôt quand il le souhaite ; l'application ne le lit jamais.
