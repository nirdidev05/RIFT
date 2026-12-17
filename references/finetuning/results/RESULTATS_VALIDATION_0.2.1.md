# Résultats de la comparaison sur la validation figée 0.2.1

Rédigé pour : toi et le jury. Tous les chiffres viennent de
[`comparison_validation_v0.2.1.md`](comparison_validation_v0.2.1.md) (rapport mécanique) et de ses données
[`.json`](comparison_validation_v0.2.1.json). Les règles sont celles de
[`EVALUATION_PROTOCOL.md`](EVALUATION_PROTOCOL.md), écrites avant la mesure ; le déroulement est dans
[`EVALUATION_JOURNAL.md`](EVALUATION_JOURNAL.md). **Les analyses marquées « a posteriori » ne font pas partie
du protocole** : elles éclairent un résultat, elles ne le changent pas.

Modèle de base `qwen2.5:7b` contre modèle ajusté `qwen2.5-7b-coalition-s0` (GGUF Q4_K_M figé), 150 exemples,
prompt de production v3, température 0, graine 0, extraction brute.

## 1. Verdict selon le protocole : justifié, avec une réserve

| | Critère | Résultat | Satisfait |
|---|---|---|---|
| R1 | exact ajusté ≥ 0,80, p < 0,05, borne basse de l'IC > 0 | **133 / 150** (0,89 ; Wilson 95 % 0,83 à 0,93) contre **0 / 150**. McNemar exact p < 0,0001 (0 exemple où la base seule est juste, 133 où l'ajusté seul l'est). Différence 0,89, IC 95 % 0,83 à 0,93 | oui |
| R2 | aucun champ ne perd plus de 3 exemples | aucun champ ne régresse en net : les 15 sont meilleurs. Sur 12 des 15 champs la base seule était juste dans 1 à 4 exemples ; l'ajusté seul l'était dans 3 à 135 exemples selon le champ | oui |
| R3 | appels en échec ajusté ≤ base | 2 contre 3 (deux `StructuredOutputError`, aucun rejeu nécessaire) | oui |
| R4 | aucun des 9 cas réels ne régresse | 8 / 9 entièrement justes contre 0 / 9 ; `real-06` échoue pour les deux | oui |
| R5 | effectifs faux ou inventés : ajusté ≤ base | **4 contre 3** | **non** |

R1 est vérifié et R5 ne l'est pas : le protocole prévoit alors « justifié avec réserve », la réserve étant examinée
cas par cas (§3). Rien n'est adopté automatiquement.

## 2. Les chiffres qui comptent

| Mesure | Base | Ajusté |
|---|---:|---:|
| Réponse entièrement juste | 0 / 150 | 133 / 150 |
| `travellers` | 0,23 | 0,96 |
| `profiles` | 0,08 | 0,98 |
| `direct_flight` | 0,33 | 0,99 |
| `departure_before` | 0,36 | 0,93 |
| `arrival_before` | 0,54 | 0,99 |
| Profils exacts | 12 | 147 |
| Statut exact | 84 | 144 |
| Fausses clarifications (attendu `ready`, prédit `needs_clarification`) | 58 / 61 | 1 / 61 |
| Appels en échec | 3 | 2 |
| Latence médiane, p95 (informatif : machine sans ventilateur) | 31 s, 129 s | 15 s, 30 s |

Les 15 champs sont meilleurs chez l'ajusté ; 11 des 15 sont significatifs après correction de Holm (famille de
15 tests). Les 4 autres (`destination`, `budget_per_person`, `currency`, `excluded_suppliers`) étaient déjà entre 0,92 et
0,98 chez la base. La base fait 0 / 150 parce qu'elle remplit presque toujours `profiles` avec un seul groupe qui contient
l'effectif et laisse `travellers` nul (109 omissions sur 137 étiquettes non nulles), et parce qu'elle met
`direct_flight` à « preferred » au lieu de « any ». Les familles les plus faibles de l'ajusté : `p` (profils) 14 / 19,
`l` (lieux) 13 / 16, `v` (voyageurs) 26 / 30.

## 3. La réserve R5, cas par cas

| Exemple | Texte (extrait) | Attendu | Obtenu | Question posée par le tour de confirmation |
|---|---|---|---|---|
| `val-0031` (idiome) | « ma femme, nos deux enfants et moi » | 4 | 5 | « Votre demande semble indiquer 4 voyageur(s), mais 5 ont été compris… » |
| `val-0041` (hors bornes) | « Il y a 22 personnes qui voyagent » | nul | 2 | « Je n'ai pas trouvé le nombre de voyageurs… (proposition : 2) » |
| `val-0045` (contradiction) | « 2 personnes qui voyagent… Le groupe compte 4 personnes » | nul | 4 | « … (proposition : 4) » |
| `val-0076` (profils) | « 5 personnes : sans Orvalis. 2 personnes : sans Northstar » | 7 | 5 (profils 2 et 3) | « … (proposition : 5) » |

- **4 contre 3 n'est pas une différence que 150 exemples permettent de distinguer**, et deux de ces erreurs
  (`val-0041`, `val-0045`) sont communes aux deux modèles.
- **R5 est écrite en nombre absolu d'erreurs, ce qui avantage l'abstention** (défaut de conception de ma part, non
  corrigé après coup). La base n'affirme un effectif que 28 fois sur 147 réponses, l'ajusté 137 fois. *A posteriori* :
  part des effectifs affirmés qui sont faux, base 3 / 28 (10,7 %), ajusté 4 / 137 (2,9 %).
- *A posteriori*, avec le tour de confirmation du travail sur les effectifs (code non encore relu) : les 4 effectifs
  faux de l'ajusté ont une provenance `model_only` et déclenchent **tous** une question, aucun ne passe sans question.
  Pour la base, 2 de ses 3 erreurs (`val-0045`, `val-0140`) passeraient sans question, parce que son groupe unique
  dans `profiles` porte une taille écrite dans le texte. **Coût :** 33 effectifs sur 137 déclenchent une question,
  dont 29 étaient justes (22 % des effectifs justes) : c'est la contrepartie de la prudence du lecteur.

## 4. Ce que la couche d'ancrage fait au modèle ajusté (S5, hors ligne)

Avec `ground_draft` appliqué aux sorties brutes, l'ajusté tombe de **133 à 126** exemples exacts et la base reste à
0 / 150 (`travellers` passe de 0,23 à 0,75, `profiles` reste à 0,08). Huit exemples exacts en brut deviennent
inexacts, un devient exact (`val-0095`). **Les huit pertes ont une seule cause** : `find_trip_type` efface `trip_type`
quand le texte n'emploie pas ses formules.

- Aller simple non reconnu : « un seul sens », « seulement l'aller », « aller unique », « aller uniquement »
  (`val-0017`, `0025`, `0029`, `0037`, `0061`).
- Aller-retour non reconnu : « nous rentrons… », « séjour du … au … » (`val-0118`, `0145`, `0148`).

L'étiquette et le modèle ajusté ont raison selon le guide d'annotation ; la règle déterministe est plus étroite.
Pour la base, l'ancrage améliore `trip_type` (0,74 → 0,89). Je n'ai rien modifié : étendre cette règle, ou ne pas
effacer un `trip_type` que le modèle ajusté donne, est une décision à prendre.

## 5. Les 17 réponses non exactes de l'ajusté

| Nature | Nb | Exemples |
|---|---:|---|
| Dates (décalage de quelques jours, mauvaise année, date inventée) | 7 | `val-0023`, `0046`, `0047`, `0095`, `0110`, `0115`, `0149` |
| Effectif de voyageurs | 4 | §3 |
| Sortie invalide : total différent de la somme des profils | 2 | `val-0099` (6 au lieu de 14), `val-0117` (6 pour 4 profilés) |
| Compagnies exclues | 2 | `val-0055` (« Strasbourg » prise pour une compagnie), `val-0127` (exclusion d'un sous-groupe étendue à tous) |
| Origine | 1 | `val-0035` (« Nice to Athènes » : origine nulle) |
| `trip_type` | 1 | `val-0121` (demande contradictoire) |

## 6. Écart avec le contrôle de génération fait sur Kaggle

Sur les 60 premiers exemples de validation (les mêmes), l'adaptateur 4 bits en génération libre faisait **57 / 60** ;
le GGUF fusionné Q4_K_M servi par Ollama fait **52 / 60** : les 3 mêmes échecs (`val-0035`, `0046`, `0047`) et 5 de
plus (`val-0023`, `0031`, `0041`, `0045`, `0055`). Sur 60 exemples l'écart n'est pas significatif (McNemar exact
p = 0,0625) et sa cause n'est pas isolée (fusion, quantification, décodage contraint par le schéma, gabarit).
Hypothèse non testée : un export Q8_0 réduirait l'écart.

## 7. Contrôles de validité

- **X2** : la base rejouée sur `val-0016` à `val-0030` donne 15 brouillons identiques à la mesure enregistrée, et l'échec
  de `val-0018` se reproduit. La mesure de base est reproductible, elle n'est pas refaite.
- **X1** : avec l'échantillonnage d'Ollama fixé (`repeat_penalty` 1,1, `top_k` 40, `top_p` 0,9), 15 brouillons sur 15
  sont identiques : les paramètres d'échantillonnage embarqués dans le GGUF n'ont pas changé la mesure. Aucune
  nouvelle mesure n'est nécessaire.
- **Intégrité** : les agrégats écrits par l'évaluateur sont retrouvés à l'identique à partir des exemples dans les 11 fichiers.
- **Prompt** : 150 messages sur 150 identiques, octet pour octet, à ceux de l'entraînement. Aucun appel de l'ajusté
  n'a eu besoin d'être rejoué pour une erreur de transport.

## 8. Ce que ces résultats ne montrent pas

- **Même distribution.** Les exemples viennent du générateur qui a produit l'entraînement : on mesure l'adaptation aux
  conventions du projet, pas la robustesse à de vraies formulations. Les 9 cas réels sont peu nombreux et ont été
  choisis parce que la base y échouait.
- **Une graine, une validation déjà vue** (voir §7 du protocole), **un test non lu.**
- **Pas de meilleur prompt comme concurrent.** La base échoue surtout sur des règles de forme (profils, valeurs par
  défaut) qu'un prompt plus strict ou quelques exemples dans le contexte pourraient réduire. Cette expérience ne le dit pas.
- **Extraction brute, pas la chaîne de production** (§4) ; **artefact déployé**, avec la perte du §6.

Pour renforcer la défense : lire le test (300) une seule fois ; entraîner les graines 1 et 2 ; écrire un corpus de
formulations réelles indépendant du générateur ; ajouter une base « prompt amélioré avec exemples » ; exporter un Q8_0
pour isoler la perte de quantification.

## 9. Reproduire

```bash
.venv/bin/python finetuning/freeze_model.py check --require-ollama
.venv/bin/python finetuning/eval_blocks.py run --dataset data/finetuning/v0.2.1/eval_validation.jsonl \
  --model qwen2.5-7b-coalition-s0 --workdir finetuning/results/blocks_tuned_validation_v0.2.1_seed0 --freeze-check
.venv/bin/python finetuning/compare_runs.py --dataset data/finetuning/v0.2.1/eval_validation.jsonl \
  --baseline finetuning/results/baseline_validation_v0.2.1_qwen2.5-7b_seed0.json \
  --tuned finetuning/results/blocks_tuned_validation_v0.2.1_seed0 \
  --control finetuning/results/blocks_base_control_validation --pinned finetuning/results/blocks_tuned_pinned_validation \
  --real9-base finetuning/results/blocks_base_real9_v3 --real9-tuned finetuning/results/blocks_tuned_real9_v3 \
  --out finetuning/results/comparison_validation_v0.2.1
```

Les analyses *a posteriori* (§3, §4, §6) sont dans `posthoc/`, telles qu'elles ont été exécutées le 2026-12-08.
Elles utilisent le code du moment (`clarification.py` SHA-256 `ebeec7e7…`, `head_count.py` SHA-256 `eb6d74ce…`).

## 10. Mise à jour du 2026-12-08, après la relecture des effectifs et deux revues de `find_trip_type`

Les §3 et §4 décrivent le code **d'avant** ces correctifs, ce que dit leur mention « code non encore relu ». Les
chiffres de cette section sont des **résultats de développement** (règles mises au point en regardant ces données) :
ils ne sont pas une mesure indépendante. Les rapports recalculés sont
[`..._after_trip_type.md`](comparison_validation_v0.2.1_after_trip_type.md) (version relue par ChatGPT) et
[`..._after_trip_type_corrected.md`](comparison_validation_v0.2.1_after_trip_type_corrected.md) (version corrigée) ;
l'original est conservé. Les sorties brutes et la décision du protocole sont identiques d'un rapport à l'autre.

| Condition B, sur les mêmes 150 sorties | Code d'origine | Version relue | **Version corrigée** |
|---|---:|---:|---:|
| Ajusté ancré, réponses entièrement justes (brut : 133) | 126 | 134 | **133** |
| Ajusté ancré, `trip_type` juste | 136 | 146 | **145** |
| Ajusté ancré, statut exact | 137 | 144 | **145** |
| Base ancrée, `trip_type` juste (brut : 111) | 133 | 142 | **140** |
| Base ancrée, réponses entièrement justes | 0 | 0 | 0 |
| Valeurs `trip_type` fausses conservées par l'ancrage (ajusté) | 1 | 1 | **0** |

- **Provenance des effectifs** : un profil unique ne corrobore plus le total que le modèle a donné. Les trois erreurs
  de la base déclenchent une question ; elle paie 5 questions de plus sur des totaux justes (7 sur 25).
- **`find_trip_type`, version corrigée** : des idiomes ancrés ; un indice du texte n'est retenu que s'il dit ce que dit
  le modèle (sinon la personne est interrogée) ; un `round_trip` du modèle n'est conservé sans indice que si sa date de
  retour est la **fin d'une plage de séjour** (« séjour du 17 au 21 décembre »), c'est-à-dire la première date après le
  « au » de la plage, et non une date quelconque du texte ni une date qui la suit (une réunion le 24).
  Sur 133 textes où la date de départ est écrite, la règle relue « appuyait » un retour recopié du départ dans les 133 ;
  la règle corrigée dans 0, avec la même couverture des aller-retour muets (13 sur 28).
- **Coût du veto, à ne pas masquer** : l'indice contredit l'étiquette dans 13 cas sur 1025 (train et validation), tous des
  négations de l'aller simple que la règle lit à l'envers. Sur les 150 sorties, le veto retire 2 contradictions réelles
  (`val-0046`, `val-0121`) et efface 2 valeurs justes (`val-0075`, `val-0084` : « pas de vol aller simple, on veut
  revenir »). Ce coût disparaîtra avec la lecture de la négation, qui reste à faire.
- **Ce qui ne change pas** : les 6 faux positifs que la règle avait déjà (`simple`, `retour` et `back` nus) restent ;
  28 exemples `round_trip` de train et validation restent muets (13 retours déduits d'une durée, 2 dates anglaises que
  `find_dates` ne lit pas).
- **Troisième relecture** : la fin de séjour est la première date après le connecteur, et non la dernière date d'une fenêtre
  de 40 caractères. Les chiffres de la table ne changent pas, aucune des 150 sorties n'ayant cette forme. Sur les 25 vraies
  plages de séjour de train et validation, l'état relu retenait 2 fois une date fausse, la **date de départ**, quand la
  deuxième borne était illisible (« 7th of October 2027 »).
- **Le « 0 faux » du lecteur d'effectifs** sur le corpus écrit à la main et sur le jeu 0.2.1 est un résultat de
  développement ; le lot aveugle écrit par ChatGPT (60 cas) n'a pas encore été passé.
