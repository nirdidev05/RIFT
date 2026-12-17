# Post-entraînement QLoRA sur Kaggle : guide pas à pas

Préparé le 2026-12-04, mis à jour le 2026-12-07 après le run complet du 2026-12-06. Objectif : entraîner un adaptateur LoRA sur `Qwen2.5-7B-Instruct` avec les
1 250 exemples de `data/finetuning/v0.2.1/train.jsonl`, le fusionner, le quantifier en Q4_K_M et le
charger dans Ollama sous un nouveau nom, **sans toucher au modèle par défaut** (`qwen2.5:7b`) tant
que la mesure ne le justifie pas.

## 0. État au 2026-12-08 : le jeu 0.2.1 est figé, la mesure de base est faite, le run est à refaire

La politique **P-B5** (« environ B ») est formalisée : champ distinct `indicative_budget_per_person`,
marge de 50 € calculée par le code (`docs/FINAL_DELIVERY_REPORT.md` §22). Le contrat de production est
passé en **v3** (nouveau prompt, nouvelle clé dans chaque réponse) et les 21 politiques sont acceptées.

**Le jeu a changé de version.** Le run du 2026-12-06 s'est entraîné sur la 0.2.0, où 26 exemples de
profils (train 19, validation 3, test 4) n'écrivaient que l'effectif d'un sous-groupe (« 2 d'entre nous »,
« l'un de nous ») alors que l'étiquette portait le total et l'effectif du reste du groupe : des nombres
que le texte n'écrivait pas, donc appris comme des inventions. La **0.2.1** régénère exactement ces
textes (étiquettes et autres exemples identiques à l'octet près), ajoute un contrôle qui relit le
texte (`ftbuild/checks.py`, 24 mutants sur 24 détectés) et a été **figée le 2026-12-07**
(`finetuning/dataset_freeze.json` : les fichiers de données ne changent plus ; tout changement =
nouvelle version, nouvelle mesure de base, nouveau run). `python finetuning/build_dataset.py --check`
échoue si le générateur écrivait d'autres données, et le notebook refuse un run complet si le dataset
de Kaggle n'est pas exactement le jeu figé.

**Fait : la mesure du modèle de base** `qwen2.5:7b` (digest `845dbda0ea48`) sur les 150 exemples de
validation figés, prompt v3, température 0, graine 0 :
`finetuning/results/baseline_validation_v0.2.1_qwen2.5-7b_seed0.json`. Réponse entièrement juste :
**0 / 150**. Champs : `profiles` 0,08, `travellers` 0,23, `direct_flight` 0,33, `departure_before` 0,36,
`arrival_before` 0,54, `departure_after` 0,65 ; `destination` 0,94, `budget_per_person` 0,95. Trois
appels en échec (`StructuredOutputError`). C'est la référence à battre (§7).

À faire, dans cet ordre :

1. **Téléverser une nouvelle version du dataset `real-dataset`** avec les 8 fichiers de
   `data/finetuning/kaggle_upload/coalitiontravel-finetuning-v021/` (supprime les anciens : le
   chemin ne change pas, `/kaggle/input/datasets/benboutawalid/real-dataset`). La cellule
   « Mode d'exécution et chemins » doit afficher `jeu 0.2.1`, `prompt travel-request-extraction-v3`,
   `politiques en attente : aucune`, `jeu figé 0.2.1 : empreintes de train et validation conformes` et
   ces tailles : `train.jsonl` 3 260 942, `validation.jsonl` 392 296, `train_no_policy.jsonl` 2 395 833,
   `validation_no_policy.jsonl` 283 471, `manifest.json` 6 317, `README.md` 610, `SHA256SUMS` 422,
   `dataset-metadata.json` 164 octets. Vérifie aussi dans le panneau *Input* que le notebook utilise la
   dernière version du dataset.
2. **Réimporter** `qlora_kaggle.ipynb` et lancer le run (§4) en *Save & Run All*.

### Ce que le smoke a mesuré (2026-12-04, 11 min, Tesla T4)

| Mesure | Valeur |
|---|---|
| Environnement Kaggle | Python 3.13, torch 2.11 (cu130), transformers 5.20.2, peft 0.22.0, bitsandbytes 0.50.2 ; un seul GPU visible, 14,6 Go |
| Téléchargement du modèle (15 Go) | 76 s (≈ 200 Mo/s) ; chargement et quantification 4 bits : 31 s |
| Mémoire GPU de pointe | **8,3 Go** sur 14,6 (lot 2 × 8) : de la marge |
| Vitesse | **≈ 27 s par pas** (≈ 310 jetons/s), soit ≈ 30 s avec le nouveau jeu (+ 11 % de jetons) |
| Perte de validation | 1,33 (modèle non entraîné) → 0,27 après 5 pas ; aucun NaN |
| Contrôle de génération après 5 pas | JSON valide 4 / 4 (exact : 0 / 4, normal à 5 pas) |
| Export, répétition sur modèle minuscule | **réussie** : fusion (écart 0,018 pour un effet de 1,39), conversion bf16, compilation de `llama-quantize` (4 min 12 s), quantification Q4_K_M, en-tête GGUF `qwen2` lu |
| Dossier temporaire | `/kaggle/temp` **n'existe pas** sur ce runtime : tout va dans `/tmp` (2,5 To libres) |
| Projection pour 237 pas | ≈ 2 h d'entraînement avec évaluations (le script affichait 130 min sur l'ancien jeu) ; **≈ 2,5 à 3 h au total avec l'export** |

### Ce que le run complet a mesuré (2026-12-06, 2 h 48, Tesla T4)

| Mesure | Valeur |
|---|---|
| Téléchargement et chargement du modèle | 71 s, puis 38 s (4 bits) |
| Mémoire GPU de pointe | **8,8 Go** sur 14,6 |
| Vitesse | **≈ 34 s par pas** (le smoke avait mesuré 27 s : l'estimation « ≈ 2 h » d'entraînement était trop basse ; réel : **2 h 30**) |
| Perte de validation | 1,248 (modèle de base) → 0,0113 (pas 50) → 0,0065 → 0,0036 → 0,0035 → **0,0034** (pas 237, le meilleur) ; l'arrêt anticipé ne s'est pas déclenché ; aucun NaN |
| Contrôle de génération (60 premiers exemples de validation) | JSON valide 60 / 60, réponse exacte 55 / 60 ; champs les plus faibles : dates de départ (0,95) |
| Export (llama.cpp `8e821c72`) | fusion 2,5 min, conversion bf16 3,75 min, compilation 4,5 min, quantification 6,5 min : **17 min 35** ; fichier de 4 683 073 632 octets (`qwen2`, 339 tenseurs) |

**Incident, et ce qui a changé.** Le run a très probablement été lancé en **session interactive**
(dossier `.virtual_documents` présent, premier numéro d'exécution à 5). Le 2026-12-07, le panneau
*Output* de l'éditeur ne montrait plus que `.virtual_documents` : l'adaptateur et le GGUF ne sont
plus accessibles (il reste le journal du notebook). Et le script d'export a planté **après** avoir écrit le GGUF, en relisant son
en-tête : le dossier de sortie `/kaggle/working/gguf`, à côté du script, était importé comme un
paquet Python vide nommé `gguf` (`ImportError … 'gguf' (unknown location)`), donc pas de
`export_report.json`. Corrigé le 2026-12-07 : le notebook **refuse** de lancer `full` en session
interactive (`ALLOW_INTERACTIVE`), le rapport est écrit dès que le fichier existe, la dernière
cellule affiche la taille exacte et le SHA-256 de chaque fichier produit, et llama.cpp est épinglé
au commit utilisé le 2026-12-06. Le run est à refaire.

## 0 bis. En bref

| Étape | Où | Durée (estimation) | Ce que ça produit |
|---|---|---|---|
| A. Compte, dataset, notebook | Kaggle (navigateur) | 15 min, une fois | un dataset privé et un notebook |
| B. Passe **smoke** (`MODE = "smoke"`) | Kaggle, GPU T4 | 20 à 30 min | la preuve que GPU, mémoire et chaîne d'export marchent |
| C. Passe **full** (`MODE = "full"`), **lancée par Save & Run All** | Kaggle, arrière-plan | ≈ 2 h 50 (mesuré : 2 h 48, dont entraînement 2 h 30) | `model-Q4_K_M.gguf` (4,7 Go) + l'adaptateur |
| D. Installer dans Ollama | Mac | 10 min | le modèle `qwen2.5-7b-coalition-s0` |
| E. Mesurer | Mac | 3 min (9 cas réels) ; validation : ≈ 2 h de calcul (1 h 54 mesurées pour le modèle de base) | la décision : garder ou non |

Les durées de B et de C sont **mesurées** (11 min le 2026-12-04, 2 h 48 le 2026-12-06) : le
journal du run complet affiche `s/step` et `eta` au fil de l'eau.

Fichiers (`finetuning/kaggle/`) :

| Fichier | Rôle |
|---|---|
| `qlora_kaggle.ipynb` | **le notebook à importer sur Kaggle** (contient les deux scripts) |
| `train_qlora.py` | entraînement (`Trainer` + PEFT + bitsandbytes), perte sur la réponse seulement |
| `export_gguf.py` | fusion de l'adaptateur, conversion GGUF, quantification Q4_K_M (llama.cpp) |
| `prepare_kaggle_dataset.py` | construit le dossier à téléverser (sans le jeu de test) |
| `make_modelfile.py` | écrit le Modelfile en copiant le gabarit de `qwen2.5:7b` (sur le Mac) |
| `build_notebook.py` | régénère le notebook depuis les scripts (`--check` détecte une dérive) |

## 1. Ce qui est vérifié, et ce qui ne l'est pas

| Élément | Vérifié ? | Comment |
|---|---|---|
| Tokenisation avec le vrai tokenizer Qwen2.5, masque de perte, gabarit de chat | oui | `--check-data` sur les 1 400 exemples : 692 878 jetons d'entraînement (jeu 0.2.1, prompt v3), **moyenne 554** (et non 650 comme estimé), maximum 794, 21,7 % des jetons portent la perte. Pour chaque exemple : le prompt seul se tokenise comme le début du texte complet, aucun jeton ne chevauche la frontière, la séquence finit par `<\|im_end\|>` |
| 40 370 176 paramètres entraînables | oui | architecture 7B instanciée sur le périphérique `meta` + PEFT : 0,530 % des 7 615 616 512 paramètres |
| La perte ne compte que la réponse | oui | perte du modèle = entropie croisée recalculée à la main sur les seuls jetons de réponse (écart 0) ; elle serait différente si le prompt comptait |
| Boucle complète (entraînement, évaluation, sauvegarde, génération) | oui, **sur un modèle minuscule aléatoire** (CPU/MPS) | mêmes chiffres sous transformers 4.57.6 et 5.26.0 |
| Fusion de l'adaptateur | oui (modèle minuscule) | l'adaptateur déplace les logits de 1,381 ; fusion et base+adaptateur diffèrent de 0,016 (arrondi bf16) |
| Import GGUF dans Ollama + gabarit | oui | `make_modelfile.py` + `ollama create` sur un vrai GGUF Qwen2 (`qwen2.5:3b`) : sorties **identiques** au modèle de base, même nombre de jetons de prompt |
| Chargement 4 bits sur T4 (bitsandbytes, fp16), mémoire, vitesse | oui | smoke du 2026-12-04, puis run complet du 2026-12-06 : 237 pas, 8,8 Go, aucun NaN |
| Convertisseur GGUF et quantification de llama.cpp | oui, sur Kaggle | smoke (modèle minuscule) puis export réel du 7B le 2026-12-06 : fichier de 4,68 Go. Leur exécution locale a été refusée par le contrôle de permissions de la session. La relecture de l'en-tête a été corrigée et testée sur un vrai GGUF Qwen2.5-7B Q4_K_M avec le `gguf-py` du commit épinglé, mais **pas rejouée sur Kaggle** |
| Quotas et limites de Kaggle | **non** | la documentation officielle n'a pas pu être lue par mon outil ; les chiffres ci-dessous viennent de sources tierces : vérifie-les dans ton compte |

**Découverte importante (testée sur ta machine, Ollama 0.40.16).** Ollama refuse maintenant les
adaptateurs LoRA : `ollama create` avec une ligne `ADAPTER` répond « LoRA adapters are no longer
supported », même avec une base valide. Son import de Safetensors ne connaît pas Qwen2 (« unsupported
MLX architecture »). La seule voie est donc un **GGUF fusionné** (`FROM ./model.gguf`), d'où la
fusion et la quantification dans le notebook. C'est aussi ce que prévoyait déjà le README §8.

## 2. Préparer Kaggle (une fois)

Les libellés de l'interface bougent : cherche la fonction, pas le mot exact.

1. **Compte vérifié par téléphone.** Sans cela, ni GPU ni Internet dans les notebooks (plusieurs
   sources concordantes). Paramètres du compte → vérification du téléphone.
2. **Quota GPU.** Les sources tierces donnent environ 30 h par semaine et jusqu'à 12 h par session
   (certaines disent 9 h). Le run complet tient largement dans les deux. Regarde le temps restant
   affiché par Kaggle avant de lancer : trois graines coûtent environ 3 × 2,5 h.
3. **Dataset privé.** Sur ton Mac :

   ```bash
   python finetuning/kaggle/prepare_kaggle_dataset.py --owner <ton-identifiant-kaggle>
   ```

   Il crée `data/finetuning/kaggle_upload/coalitiontravel-finetuning-v021/` (6,3 Mo : `train`,
   `validation`, leurs variantes `*_no_policy`, `manifest.json`, `SHA256SUMS`) et **refuse** de
   fonctionner si une politique est en attente (`--smoke-only` construit alors un paquet provisoire,
   que le script d'entraînement n'accepte que pour le smoke). Le jeu de test n'y est pas.
   Sur Kaggle : *Create → New Dataset* → glisser les fichiers → **Private** → *Create*. Si tu avais
   téléversé l'ancien paquet, crée une **nouvelle version** du dataset (ou un nouveau dataset) et
   n'attache que celui-là au notebook. Vérifie que 8 fichiers apparaissent.
4. **Notebook.** *Create → New Notebook* → *File → Import Notebook* → `finetuning/kaggle/qlora_kaggle.ipynb`.
5. **Réglages de session** (panneau de droite) :
   - *Accelerator* : **GPU T4** (avec « T4 ×2 », un seul GPU est utilisé ; le P100 est à éviter :
     pas de cœurs tensoriels fp16, et une source signale son retrait en septembre 2026) ;
   - *Internet* : **On** (modèle de 15 Go, clone de llama.cpp, `pip`) ;
   - *Add Input* → *Your Datasets* → `real-dataset` (le paquet 0.2.1).
   - Optionnel : si tu ajoutes aussi *Models → Qwen2.5-7B-Instruct (Transformers)*, le script le
     trouve tout seul (`--model auto`) et évite le téléchargement.

### Les chemins, tous fixés

| Rôle | Chemin | Contenu |
|---|---|---|
| **Entrée** (lecture seule) | `/kaggle/input/datasets/benboutawalid/real-dataset` (réglable : `DATA_DIR` en tête du notebook) | `train.jsonl`, `validation.jsonl`, `manifest.json`, `SHA256SUMS` et les variantes `*_no_policy` : **tout ce que le script lit dans le dataset** |
| **Sortie** (inscriptible, conservée, 20 Go max) | `/kaggle/working` | `run/` (adaptateur, journaux, `RUN_OK`), `gguf/` (`model-Q4_K_M.gguf`, `export_report.json`), `coalition_ft_seed*.zip`, `train_qlora.py`, `export_gguf.py` |
| **Temporaire** (non conservé) | `/kaggle/temp` (à défaut `/tmp`) | cache du modèle de base (≈ 15 Go), modèle fusionné, GGUF bf16, llama.cpp : trop gros pour la sortie, inutiles après le run |

Deux choses ne viennent **pas** du dataset : le modèle de base (téléchargé depuis le Hub dans
`/kaggle/temp/hf`, ou attaché via *Add Input → Models*) et llama.cpp (commit épinglé `8e821c72`, celui avec lequel le GGUF de 4,68 Go a été produit le 2026-12-06, récupéré dans
`/kaggle/temp/export`) ; les deux demandent *Internet : On*. En `MODE = "export"`, l'adaptateur
vient d'un second *Input* (le dossier `adapter/` d'une version précédente).

La cellule « 0. Chemins » le vérifie avant tout calcul : fichiers présents, empreintes SHA-256
conformes à `SHA256SUMS`, version du contrat et politiques en attente, écriture possible dans
`/kaggle/working`, espace libre. Elle s'arrête avec la liste des dossiers qui contiennent
`train.jsonl` si `DATA_DIR` est faux. Les scripts sont appelés par chemin absolu et reçoivent
`--data` et `--output` explicitement ; ils refusent d'écrire sous `/kaggle/input`.

## 3. Passe smoke (`MODE = "smoke"`, session interactive)

Avec un paquet provisoire (`--smoke-only`), le journal affiche un `WARNING` « not all signed off » : c'est normal.

*Run All*, puis lis le journal. Rien n'est entraîné pour de bon : 5 pas sur le vrai modèle, puis
une **répétition de l'export** sur un modèle minuscule (même compilateur, même convertisseur, même
quantification).

| Ligne du journal | Bon signe | Sinon |
|---|---|---|
| `GPU : Tesla T4, 15360 MiB` | un T4 | autre GPU ou assertion : réglage *Accelerator*, téléphone non vérifié |
| `libre dans /kaggle/temp` (ou `/tmp`) | au moins 40 Go (observé : `/tmp` 2 513 Go) | l'export (pic ≈ 31 Go) échouerait : prévois `MODE = "export"` séparé |
| `data check passed`, `tokens_max: 794` | présent | le jeu n'est pas celui attendu : relis `manifest.json` |
| `LoRA r=16 alpha=32: 40,370,176 trainable parameters` | exactement ce nombre, sans `WARNING` | mauvais modèle de base |
| `step 0/5 {'eval_loss': …}` | un nombre fini (perte du modèle non entraîné) | `nan` : voir §8 |
| `step 5/5 … peak_gpu=…GB … s/step` | `peak_gpu` sous 13 Go | au-dessus de 14,5 Go : `EXTRA = "--per-device-batch 1 --grad-accum 16"` |
| `projection of a 3-epoch run: about N min` | N sous 300 | N au-dessus de 480 : `EXTRA = "--epochs 2"` |
| `rehearsal OK` puis `quantised GGUF: {'architecture': 'qwen2', …}` | présent | lis l'erreur : compilateur, `cmake`, dépendance du convertisseur |

Ne passe à la suite que si tout est vert. Un échec ici coûte une demi-heure ; le même échec
au milieu du run complet en coûte trois.

## 4. Passe full

1. Dans la cellule des paramètres, mets `MODE = "full"` (et `SEED = 0` pour le premier run).
2. *Save Version* → **Save & Run All (Commit)**. Le run tourne côté serveur : tu peux fermer
   l'onglet. Suis le journal dans la page de la version. **Pas « Run All » dans l'éditeur** : les
   fichiers d'une session interactive disparaissent à l'arrêt de la session (très probablement ce qui est arrivé
   le 2026-12-06). Le notebook refuse donc de lancer `full` en interactif ; `ALLOW_INTERACTIVE = True`
   lève le refus, à condition de télécharger le zip puis le GGUF dès qu'ils apparaissent.
3. Séquence attendue : téléchargement du modèle (quelques minutes), chargement et quantification
   4 bits, 237 pas (79 par époque), une évaluation tous les 50 pas, puis export (fusion, conversion
   bf16, compilation de `llama-quantize`, quantification : 18 min mesurées).
4. Chaque ligne d'entraînement affiche `s/step` et `eta`. L'arrêt est **anticipé** si la perte de
   validation ne baisse plus pendant 3 évaluations, et **propre** au bout de 8 h
   (`--max-hours`).
5. Si le notebook se termine en erreur avant `RUN_OK`, l'entraînement a échoué : lis le journal.
   Si seul l'export échoue, l'adaptateur est sauvé : voir §8 (`MODE = "export"`).

## 5. Récupérer le résultat

Dans l'onglet *Output* de la **version enregistrée** : `coalition_ft_seed0.zip` d'abord (adaptateur et
journaux, 150 Mo : c'est ce qui ne se refait pas ; `run_summary.json` contient les pertes avant/après
et un contrôle de génération sur 60 exemples), puis `gguf/model-Q4_K_M.gguf` (≈ 4,7 Go) et
`gguf/export_report.json` (empreinte, version de llama.cpp, taille, `inspection` : `ok` ou `FAILED: …`).
La dernière cellule du notebook affiche aussi la taille exacte et le SHA-256 de chaque fichier :
compare-les à tes téléchargements.
Mets-les **hors du dépôt**, par exemple dans `~/ft_out/`. Le Mac n'a que ~23 Go libres : le GGUF
sera copié par Ollama, prévois 10 Go.

## 6. Installer dans Ollama (Mac)

```bash
cd ~/ft_out
shasum -a 256 model-Q4_K_M.gguf          # doit égaler export_report.json et la fin du journal du notebook
python <dossier du dépôt>/finetuning/kaggle/make_modelfile.py \
    --gguf ./model-Q4_K_M.gguf --base qwen2.5:7b --out Modelfile.finetuned
ollama create qwen2.5-7b-coalition-s0 -f Modelfile.finetuned      # /opt/homebrew/bin/ollama si besoin
```

`make_modelfile.py` lit le gabarit de `qwen2.5:7b` dans Ollama lui-même (pas de gabarit retapé) :
le modèle ajusté reçoit exactement le même prompt que le modèle de base. Ensuite, supprime
`model-Q4_K_M.gguf` du dossier de travail si l'espace manque.

## 7. Mesurer, dans cet ordre

Les hyperparamètres se choisissent sur la **validation** ; le test se lit **une seule fois**.

```bash
cd <dossier du dépôt> && source .venv/bin/activate
# 1. Les 9 phrases réelles (3 min). Le modèle de base en réussit 0 sur 9 entièrement.
coalition-travel-eval --dataset data/finetuning/v0.2.1/regression_real_failures.jsonl \
  --model qwen2.5-7b-coalition-s0 --timeout 300 --seed 0 --output /tmp/ft_regression.json
# 2. La validation figée (150 exemples ; ≈ 2 h de calcul par modèle). Celle du modèle de base est
#    FAITE : finetuning/results/baseline_validation_v0.2.1_qwen2.5-7b_seed0.json (0 / 150 réponses
#    entièrement justes). Mesure seulement le modèle ajusté, avec exactement les mêmes options.
#    `caffeinate -i` empêche la veille : la mesure de base a duré 20 h pour 1 h 54 de calcul
#    (très probablement la veille du Mac).
caffeinate -i coalition-travel-eval --dataset data/finetuning/v0.2.1/eval_validation.jsonl \
  --model qwen2.5-7b-coalition-s0 --timeout 300 --seed 0 \
  --output finetuning/results/tuned_validation_v0.2.1_qwen2.5-7b-coalition-s0_seed0.json
```

Règle de décision proposée (à fixer **avant** de regarder) : on adopte le modèle ajusté si la
demande entièrement juste progresse nettement sur la validation **et** si aucun des 9 cas réels
ne régresse. Sinon, on garde `qwen2.5:7b` + les règles déterministes.

Ensuite : graines 1 et 2 (`SEED = 1`, `SEED = 2`, trois exécutions au total) pour mesurer l'écart ;
puis, une seule fois, `eval_test.jsonl` (300 exemples, environ 2 h) en excluant les 20 exemples
« brûlés » de `finetuning/results/`. Pour essayer le modèle dans l'application sans changer le
défaut : `OLLAMA_MODEL=qwen2.5-7b-coalition-s0 coalition-travel-plan …`.

Limite connue : l'évaluateur actuel mesure l'**extraction brute** ; il ne passe pas par la couche
d'ancrage (`ground_draft`). Les expériences A et B du README §7 demandent d'y ajouter ce passage.

**Fait le 2026-12-08.** Pour ne pas perdre 2 h sur une coupure, la validation a été mesurée par blocs de 15 avec
`finetuning/eval_blocks.py` (reprise possible), après gel du modèle (`finetuning/freeze_model.py`) et sous un
protocole écrit à l'avance (`finetuning/results/EVALUATION_PROTOCOL.md`). Comparaison : `finetuning/compare_runs.py`.
Résultats et lecture : `finetuning/results/RESULTATS_VALIDATION_0.2.1.md`. Les conditions A et B (avec `ground_draft`)
se calculent hors ligne sur les sorties enregistrées, sans modifier l'évaluateur. Le MacBook Air s'arrête sur batterie :
chargeur branché, couvercle ouvert.

## 8. Pannes fréquentes

| Symptôme | Cause probable | Action |
|---|---|---|
| Le notebook s'arrête dès la 2e cellule : « Session interactive : les fichiers de /kaggle/working… disparaissent » | lancé avec *Run All* dans l'éditeur (`MODE = "full"`) | *Save Version* → *Save & Run All (Commit)* ; ou `ALLOW_INTERACTIVE = True` et téléchargement immédiat du zip puis du GGUF |
| `ImportError: cannot import name 'GGUFReader' from 'gguf' (unknown location)` | ancienne version du script d'export (run du 2026-12-06) : le dossier `gguf/` voisin du script était importé comme paquet vide | corrigé : réimporte le notebook régénéré. Le GGUF écrit avant le plantage était complet |
| `AssertionError: Dataset périmé : version 0.2.0 (attendue 0.2.1)…` dès la cellule « chemins » | le dataset de Kaggle est l'ancien paquet | téléverse une **nouvelle version** de `real-dataset` avec le paquet 0.2.1 (§0) |
| Assertion « Pas de GPU » | accélérateur non appliqué, téléphone non vérifié | *Session options*, puis relancer la session |
| `CUDA out of memory` | lot trop grand | `EXTRA = "--per-device-batch 1 --grad-accum 16"` |
| `loss` devient `nan` (le script s'arrête) | débordement fp16 | `EXTRA = "--lr 1e-4"`, puis `"--compute-dtype bf16"` (émulé sur T4, environ 2× plus lent) |
| `Read-only file system: '/kaggle/input/...'` | un dossier de sortie sous le dataset (seul `/kaggle/working` est inscriptible) | le script redirige tout chemin sous `/kaggle/input` vers `/kaggle/working/run` (avertissement dans le journal) et le notebook passe `--output /kaggle/working/run` ; sinon régler `--output /kaggle/working/run` |
| Erreur `bitsandbytes` / `libbitsandbytes` | version incompatible avec la carte | relancer la session, `pip install -U bitsandbytes`, relancer |
| Téléchargement du modèle impossible | Internet *Off* | l'activer (ou attacher le modèle en *Input*) |
| `No space left on device` | disque saturé | l'export seul avec `MODE = "export"` dans une session neuve |
| L'export échoue, l'entraînement est fini | cmake, compilateur, convertisseur | l'adaptateur est dans `run/adapter` (et dans le zip) : session sans GPU, `MODE = "export"`, le dossier `adapter/` ajouté en *Input* |
| Arrêt « stopped_by_time_limit » | plus de 8 h | `EXTRA = "--epochs 2"` |
| Le modèle ajusté répond comme le modèle de base | mauvais nom dans `--model` | `ollama list`, et refaire la mesure des 9 cas réels |

## 9. Hygiène

- Dataset **privé** ; ne téléverse jamais `test.jsonl` ni `eval_test*.jsonl` (le script de préparation
  les exclut).
- Aucun jeton ni mot de passe dans le notebook. Si tu utilises un jour la CLI Kaggle, sa clé vit dans
  `~/.kaggle/kaggle.json`, hors du dépôt.
- Les données sont synthétiques : aucune donnée personnelle ne quitte la machine.
- Rien n'est commité par ce travail ; `data/finetuning/kaggle_upload/` se régénère à volonté.
- Le prompt système de production (v3, empreinte `c0754028…`) est figé dans les exemples : si le prompt de
  production change, il faut régénérer le jeu et réentraîner.
