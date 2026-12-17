# Fine-tuning de l'extraction (QLoRA) : jeu de données v0.2.1 (figé) et protocole

**Statut : synthétique, vérifié par machine, non relu exemple par exemple. Les 21 décisions
d'étiquetage sont acceptées : le verrou d'entraînement est ouvert. Le jeu 0.2.1 est FIGÉ depuis le
2026-12-07** (`finetuning/dataset_freeze.json`) : le modèle de base est mesuré dessus (0 / 150
réponses entièrement justes sur la validation, voir `finetuning/results/`), puis le modèle ajusté le
sera sur les mêmes fichiers. Un premier entraînement a eu lieu le 2026-12-06 sur la 0.2.0 ; ses
fichiers sont perdus et le run est à refaire sur la 0.2.1.
Les 21 décisions de `data/finetuning/v0.2.1/POLICIES.md` sont acceptées par l'utilisateur
(P-B5 le 2026-12-04 avec sa propre règle ; les 20 autres le même jour, sur le plan conceptuel, après
vérification de leur application). Le verrou est mécanique : `python finetuning/build_dataset.py --require-signoff`
refuse (code 3) tant qu'une décision n'est pas passée à `accepted` dans
`finetuning/policy_decisions.json` ; le manifeste porte `training_ready`.

## 1. Rôle dans l'architecture

```
phrase libre ──► modèle (fine-tuné)  ──► règles déterministes ──► validation par la personne
                 lit et structure          vérifient et filtrent      confirme avant toute simulation
```

Le fine-tuning vise la première étape : mieux transformer une formulation libre en
`TravelRequestDraft`. Il ne remplace ni la validation déterministe ni la confirmation humaine.

## 2. Pourquoi le lot v0.1.0 a été remplacé

Le lot v0.1.0 (`CoalitionTravel_finetuning_dataset_v0.1.0.zip`, 600 exemples) a été audité avant tout
usage. Tout est mesuré, rien n'est supposé :

| Constat | Mesure | Conséquence si on entraînait dessus |
|---|---|---|
| `direct_flight: null` | 240 exemples sur 600 | `TravelRequestDraft` le refuse (`Literal` non nullable) : le modèle apprendrait une sortie invalide |
| Prompt système différent de la production | prompt français de 456 caractères contre le prompt anglais de production (1 489 caractères à l'audit, 1 725 depuis le prompt v3) + gabarit `<request>` | le modèle s'entraîne sur une entrée qu'il ne verra jamais |
| Ordre des clés différent | `origin` en premier ; le schéma de transport impose `destination` | le décodage contraint masque les jetons que le modèle a appris à produire |
| `departure_before` absent du texte | 30 exemples | un fait inventé est enseigné |
| Diversité | 20 débuts de phrase, 600 dates ISO sur 600, une seule date de référence | mémorisation des gabarits ; le jeu de test ne mesure pas la généralisation |
| « Nous sommes 1 » | 87 exemples | langue artificielle |
| Cas absents (propres au manifeste) | profils, demandes incomplètes, ambiguïtés, contradictions, corrections, multilingue | ce sont précisément les cas qui échouent en production |

La proposition de revue reprend deux de ces écarts : son exemple de sortie contient
`"profiles": null` et `"direct_flight": null` (invalides), et des clés partielles (le schéma de
transport `all-keys-required-v1` exige toutes les clés).

## 3. Ce que contient la v0.2.1

La 0.2.1 remplace la 0.2.0 : 26 exemples de profils (train 19, validation 3, test 4) n'écrivaient
que l'effectif d'un sous-groupe (« 2 d'entre nous », « l'un de nous ») alors que l'étiquette portait
le total et l'effectif du reste du groupe, des nombres que le texte n'écrivait pas. Seuls ces
textes sont régénérés (étiquettes et autres exemples identiques à l'octet près) ; un contrôle relit
désormais le texte (`ftbuild/checks.py`). Le jeu est **figé** : `build_dataset.py --check` échoue si le
générateur écrivait d'autres fichiers de données ; tout changement exige une nouvelle version.

| | train | validation | test |
|---|---:|---:|---:|
| Exemples | 1 250 | 150 | 300 |
| Par catégorie (5) | 250 | 30 | 60 |
| Formulations distinctes utilisées | 850 | 375 | 223 |

Les cinq catégories sont celles de la revue : voyageurs et formulations, dates et flexibilité,
profils et préférences, origines/destinations/budgets, demandes ambiguës/incomplètes/négations.
74 recettes (une difficulté chacune), 159 banques de formulations, 77 règles d'étiquetage,
français (85 %) et anglais (15 %).

**Génération.** L'étiquette n'est jamais « devinée » depuis une phrase. Une recette décide d'abord
la vérité (lieux, effectif, budget, intentions de dates), en dérive l'étiquette par du calcul
(`dates.py`, `scenario.py`), puis formule le texte avec des banques de phrases. Texte et
étiquette sont donc cohérents par construction ; les contrôles du §4 vérifient qu'ils le sont
réellement.

**Formulations jamais vues.** Chaque banque est découpée par indice en rôles : l'entraînement
n'utilise que ses formulations, la validation ajoute les siennes, le test n'utilise que des
formulations absentes de l'entraînement, avec des dates de référence, des lieux et des
fournisseurs que l'entraînement ne contient pas. Un contrôle le prouve (identifiants de
gabarits disjoints, similarité maximale test/entraînement de 0,17 en trigrammes).

**Les « prompts difficiles »** sont des familles de cas, chacune avec sa règle expliquée :

- *Pièges de lecture* : nombres qui ne sont pas des voyageurs (valises, étoiles, âge d'un enfant),
  prix qui ne sont pas le budget (hôtel, taxi), dates et lieux étrangers à la demande, fournisseur
  cité sans être exclu.
- *Négations et corrections* : « sans escale », « pas obligé que ce soit direct », « pas
  d'aller simple », « 3... non, 4 », « pas Marseille, plutôt Alger ».
- *Ambiguïtés* : effectif approximatif, « 2 ou 3 », deux destinations, deux valeurs
  contradictoires, date floue, date impossible, devise étrangère, budget global.
- *Calendrier* : année implicite, 29 février 2028, « dans huit jours », « lundi prochain »,
  « avant le 20 » (19), durée de séjour, flexibilité chiffrée à cheval sur deux mois.
- *Profils* : budgets, vol direct, exclusions ou dates différents par groupe ; la somme des
  effectifs doit valoir exactement `travellers` ; et le cas négatif où plusieurs familles sont
  décrites sans besoins différents (aucun profil).
- *Robustesse* : instruction glissée dans la demande, texte en minuscules, sans accents, fautes de
  frappe, majuscules, contraintes que le contrat ne représente pas.

**Expliquer les cas au modèle.** Le modèle ne peut pas produire d'explication : sa sortie est un
JSON imposé par un schéma. L'explication passe donc par quatre canaux :

1. *Les étiquettes elles-mêmes*, construites pour que chaque indice (négation, correction,
   distracteur) change la valeur attendue.
2. *Le champ `rationale` de chaque exemple* (`audit_dataset.jsonl/.csv`) : la règle appliquée, en
   français, pour les relecteurs et pour les analyses d'erreurs.
3. *`ANNOTATION_GUIDE.md`* : les dix règles d'or, puis chaque règle avec un exemple réel.
4. *Le prompt système de production*, que le fine-tuning internalise. Un prompt v3 qui reprendrait
   le guide serait une autre expérience, à mesurer sur un jeu neuf.

Faire produire un raisonnement avant le JSON est possible (« chaîne de pensée »), mais cela
supprime le décodage contraint par schéma et change le pipeline : ce n'est pas fait ici.

## 4. Contrôles qualité

`python finetuning/build_dataset.py` reconstruit tout, hors ligne, et refuse d'écrire si un
contrôle échoue. Résultat : **0 erreur, 0 avertissement**.

| Contrôle | Ce qu'il garantit |
|---|---|
| Format | message système identique à la production ; message utilisateur identique à ce que l'adaptateur Ollama envoie pour ce texte ; clés dans l'ordre du schéma de transport |
| Contrat réel | chaque étiquette passe `TravelRequestDraft.model_validate_json` ; somme des profils = `travellers` ; montants exactement représentables |
| Ancrage | lieux et fournisseurs recopiés tels qu'écrits ; chiffres du budget et de l'effectif présents ; chaque date citée dans le texte ; année déduite = prochaine occurrence |
| Non-invention | un champ vide ne correspond à aucun fait écrit (date, effectif, montant) |
| Hygiène | aucun doublon ; similarité entre jeux ≤ 0,34 ; aucun recouvrement avec les jeux d'évaluation existants (≤ 0,13) ; aucune fuite de lieu, de fournisseur, de date de référence ou de gabarit du test vers l'entraînement |
| Couverture | chaque règle a au moins 3 exemples d'entraînement et 1 de test (`coverage_matrix.md`) |
| Déterminisme | deux constructions donnent les mêmes octets ; `--check` compare aux fichiers du dépôt |
| **Conformité aux politiques** | `check_policies` vérifie sur chaque exemple que l'étiquette obéit à chacune des 21 décisions qu'il porte (0 écart) |
| **Balayage de corruptions** | chaque politique est attaquée sur **tous** les exemples qui la portent (583 corruptions : montant approximatif pris pour un plafond, marge écrite dans l'étiquette, date réparée en silence, effectif ramené à 20, préférence inversée...) : les 583 sont détectées ; une sonde génère exprès 88 montants à décimales pour P-B5 |
| **Test de mutation** | 23 exemples corrompus exprès (destination absente du texte, date décalée d'un jour, « avant le » lu inclusif, mauvaise année, effectif tiré d'une valise, fournisseur inventé, prompt dérivé, clés dans le désordre, `direct_flight` null, budget global divisé, « environ B » pris pour un plafond, effectif au-delà de 20 ramené à 20, préférence pour les escales inversée...) : les 23 sont détectés |

Les contrôles, la relecture d'échantillons et la comparaison avec le modèle de base ont fait
corriger de vrais défauts du générateur pendant la construction : un connecteur qui mettait en
minuscule le nom d'un fournisseur, des accords au singulier (« 1 adultes »), des formulations
négatives absentes du jeu de test, et un trajet ambigu (« Saint-Denis-Lyon »).

## 5. Décisions à valider

Entre 27 % et 29 % des exemples dépendent d'au moins une décision qui n'est pas dictée par le
contrat. Le registre (`POLICIES.md`) classe chacune par ce qui arrive si elle est mauvaise :

- **une question de plus** (la valeur reste `null`) : P-D3, P-D4, P-D6, P-B2, P-B3, P-T1, P-T2,
  P-L1, P-L2, P-C1, P-C2 ; le pire cas coûte une question, jamais une erreur silencieuse ;
- **une valeur fausse utilisée** (visible dans le résumé avant toute simulation) : P-D1, P-D2,
  P-D5, P-D8, P-D9, P-B4, P-B5 ; ce sont les plus risquées, car la valeur passe dans la négociation ;
- **un refus par la validation** : P-D7 ; **une information perdue** : P-F1, P-PROF-1.

Les quatre décisions relevées par la revue du 2026-12-04 (P-T1, P-F1, P-B4, P-PROF-1) sont
analysées dans `POLICIES.md` avec ce que le code fait réellement. L'avis de l'assistant est de
les garder toutes les quatre, avec un correctif d'application pour P-T1. Le plus incertain reste
**P-B2** : le modèle de base divise spontanément un budget global (5 250 € pour 4 voyageurs
donne 1 312,5), alors que l'étiquette est `null`.

**Décision prise : P-B5 (formalisée le 2026-12-04).** « Environ B » n'est pas un plafond. Le
contrat gagne un champ distinct, `indicative_budget_per_person` : le modèle y écrit B et laisse
`budget_per_person` à `null`. C'est **l'application** qui calcule le plafond, B + 50 (500 donne
550, inclusif comme tout plafond du système), l'affiche dans le résumé (« plafond calculé :
environ 500,00 € + marge de 50,00 € ») et le garde dans le document de la demande. Un plafond
énoncé l'emporte toujours. La marge est une constante du code (`INDICATIVE_BUDGET_MARGIN`) :
« environ 90 » donne 140 et « environ 2 000 » donne 2 050, et passer à une marge proportionnelle
ne demanderait aucun réentraînement. Le déclencheur reste volontairement étroit : un marqueur
d'approximation explicite (environ, autour de, à peu près, dans les, plus ou moins, budget
indicatif). **Pas encore couverts** : la règle de doute (« disons 500 », « plutôt 500 ») et les
demandes qui donnent à la fois un plafond et un montant indicatif. Voir `docs/FINAL_DELIVERY_REPORT.md` §22.

Si les décisions ne sont pas validées, les fichiers `*_no_policy.jsonl` (915 / 108 / 214 exemples)
en sont exempts.

## 6. Première mesure du modèle de base (non entraîné)

> **Historique : à refaire.** Cette mesure porte sur le prompt `travel-request-extraction-v2` et
> sur l'ancien jeu. Le contrat est passé en v3 (champ indicatif, une phrase de plus dans le
> prompt) : la référence à utiliser pour juger l'entraînement est la mesure du modèle de base sur
> les 150 exemples de validation **avec le prompt v3**, pas celle-ci.

Mesure du 2026-12-04 avec `qwen2.5:7b` (Ollama, température 0, graine 0, prompt
`travel-request-extraction-v2`, transport `all-keys-required-v1`) et l'évaluateur existant :
extraction brute, sans la couche d'ancrage. Les échantillons sont **petits** (9 et 20) : ce sont
des ordres de grandeur, pas un classement. Résultats bruts dans `finetuning/results/` ; le test
complet de 300 exemples n'a pas été lancé (environ 2 heures sur le Mac M1).

| Mesure | 9 vrais échecs | 20 exemples de test |
|---|---:|---:|
| Demande entièrement juste | 0 / 9 | 0 / 20 |
| Statut de validation correct | 7 / 9 | 10 / 20 |
| Destination / origine / budget corrects | 9/9, 9/9, 9/9 | 20/20, 20/20, 19/20 |
| `travellers` laissé à `null` alors qu'un effectif est écrit | 6 / 8 | 14 / 18 |
| Profil inventé alors qu'aucun groupe n'est décrit | 6 / 8 | 17 / 18 |
| `direct_flight` rempli alors que l'étiquette est `any` | 9 / 9 | 10 / 10 |
| `departure_before` absent alors qu'une borne est écrite | 4 / 4 | 14 / 18 |
| Fenêtre de retour absente alors qu'un retour est écrit | 3 / 3 | 6 / 7 |
| `arrival_before` rempli à tort | 5 / 9 | 10 / 17 |
| `trip_type` faux | 2 / 9 | 6 / 20 |
| `departure_after` inventé (étiquette `null`) | 3 / 3 | 2 / 3 |
| Latence médiane par demande | 20,1 s | 22,8 s |

**Lecture.** Sur les 29 demandes, le modèle lit bien ce qui se lit mot à mot : lieux 29 / 29,
budget par personne 28 / 29 (la seule erreur est la division d'un budget global). Ses échecs
sont **structurels et toujours les mêmes** :

- `direct_flight` n'est jamais `any` : 19 fois sur 19 il invente une préférence ;
- l'effectif est rangé dans un profil inventé (23 / 26) et `travellers` reste vide (20 / 26) ;
- les dates de fin vont dans `arrival_before` au lieu de `departure_before` ou des champs de retour
  (fenêtre de départ manquante 18 / 22) ;
- `trip_type` est deviné (8 / 29 faux) et `departure_after` reçoit la date de référence.

Ce sont des confusions de format que le fine-tuning corrige en principe bien ; l'échantillon est
trop petit pour chiffrer le gain, et le test contient aussi des cas dépendant des décisions du §5
(par exemple le modèle de base divise un budget global : 1 312,5 pour 5 250 € et 4 voyageurs).
Une première mesure de la même famille avait fait corriger un défaut de mon propre générateur :
le trajet « Saint-Denis-Lyon », que personne ne pouvait lire, a été retiré avant la mesure finale.

## 7. Protocole des expériences A à D

| Exp. | Modèle | Règles déterministes (`clarification.py`) |
|---|---|---|
| A | `qwen2.5:7b` | actuelles |
| B | `qwen2.5:7b` + LoRA | actuelles |
| C | `qwen2.5:7b` | aucune |
| D | `qwen2.5:7b` + LoRA | aucune |

Ce que l'outil actuel permet, et ce qui manque :

- `coalition-travel-eval --dataset data/finetuning/v0.2.1/eval_test.jsonl --model <modèle>` mesure
  **l'extraction brute** : c'est donc la condition **C/D**. Pour A/B, il faut appliquer
  `ground_draft` (couche d'ancrage de `clarification.py`) à la sortie avant le calcul : quelques
  lignes à ajouter à l'évaluateur, non faites ici. **Fait hors ligne** pour le modèle ajusté et la base :
  `finetuning/compare_runs.py` applique `ground_draft` aux sorties enregistrées (voir
  `results/RESULTATS_VALIDATION_0.2.1.md` §4).
- Disponibles : exactitude par champ, exact match, précision et rappel des clarifications, latence.
- À définir : **taux d'informations inventées** = part des champs vides ou par défaut dans
  l'étiquette que la prédiction remplit (ex. `direct_flight: preferred` sans indice). Mémoire :
  `ollama ps` ou `/usr/bin/time -l`.
- Les formulations jamais vues sont le jeu de test (`eval_test.jsonl`). Les 9 vrais échecs
  (`regression_real_failures.jsonl`) ne servent qu'à mesurer, jamais à entraîner.
- Statistique : sur 300 exemples, l'intervalle à 95 % d'une proportion de 50 % est d'environ
  ±5,7 points. Entraîner au moins 3 graines et rapporter l'écart.
- Règle : les hyperparamètres se choisissent sur la validation ; le test se lit une fois.

## 8. Entraînement QLoRA dans le cloud (matériel prêt, entraînement non lancé)

Mise en œuvre complète, guide et notebook : **`finetuning/kaggle/`** (`README_KAGGLE.md`).

- **Données** : `train.jsonl` (champ `messages`). Calculer la perte **sur les jetons de l'assistant
  seulement** ; sinon le prompt système de 1 725 caractères, identique partout, dilue
  l'apprentissage. **Mesuré** avec le tokenizer Qwen2.5 (prompt v3) : 692 764 jetons d'entraînement,
  moyenne 554 (et non 650), maximum 794 ; seuls 21,7 % des jetons portent la perte. 1 024 suffisent.
- **QLoRA** : base 4 bits NF4 avec double quantification ; calcul en **fp16 sur un T4** (le bf16
  n'est natif qu'à partir d'Ampere). LoRA `r=16`, `alpha=32`, `dropout=0,05` sur
  `q,k,v,o,gate,up,down` : **40 370 176** paramètres entraînables (vérifié en instanciant
  l'architecture 7B avec PEFT), soit 0,530 % des 7 615 616 512. Le chiffre de 114 688 est celui
  d'**une seule** matrice `q_proj` d'une couche. Pour `k_proj` et `v_proj` la sortie est de 512,
  car il n'y a que 4 têtes clé/valeur.
- **Optimisation** : taux d'apprentissage 2e-4, planning cosinus, 3 % de préchauffage, 3 époques
  (237 pas), lot 2 × 8 = 16, évaluation sur la validation tous les 50 pas, arrêt si la perte de
  validation ne baisse plus pendant 3 évaluations, meilleur point rechargé à la fin.
- **Matériel** : un T4 de 15 Go (Kaggle) doit suffire avec lot 2, checkpointing d'activations et
  perte sur la réponse seulement. Estimation, **non mesurée** : la passe `smoke` du notebook
  imprime la mémoire de pointe et une projection de la durée.
- **Déploiement dans Ollama** : **Ollama 0.40.16 refuse les adaptateurs LoRA** (« LoRA adapters are
  no longer supported », testé le 2026-12-04 avec une base valide) et son import de Safetensors ne
  connaît pas Qwen2. Il faut donc : fusionner l'adaptateur dans la base bf16, convertir en GGUF,
  quantifier en Q4_K_M (llama.cpp), puis `make_modelfile.py` (gabarit copié de `qwen2.5:7b`) et
  `ollama create`. **Risque** : la quantification change les sorties. Mesurer avec le modèle
  **déployé**, pas seulement avec le modèle fusionné.

## 9. Limites

- Génération par gabarits : la diversité de surface est bornée même si le test utilise des
  formulations inconnues de l'entraînement. Un paraphrasage par un grand modèle, filtré par les
  mêmes contrôles d'ancrage, est la suite naturelle.
- Aucun humain n'a relu le jeu ; 21 décisions restent à signer.
- Un seul tour de parole : pas de clarification en plusieurs tours.
- Contraintes non représentables ignorées par construction (bagages, classe, vol direct par trajet,
  liste blanche de fournisseurs). Un contrat qui les porterait changerait le problème.
- Pas de paires minimales (même phrase, un seul indice changé) : amélioration prévue.

## 10. Reproduire

```bash
source .venv/bin/activate
python finetuning/build_dataset.py            # écrit data/finetuning/v0.2.1/
python finetuning/build_dataset.py --check    # reconstruit, compare aux fichiers et au gel
coalition-travel-eval --validate-only --dataset data/finetuning/v0.2.1/eval_test.jsonl
```

Disposition : `finetuning/ftbuild/` (générateur : `contract.py` capture le prompt et le schéma de
production, `dates.py`, `banks.py`, `profiles.py`, `recipes_*.py`, `checks.py`, `rules.py`,
`export.py`), `data/finetuning/v0.2.1/` (sorties), `finetuning/results/` (mesures de base),
`finetuning/kaggle/` (entraînement QLoRA, export GGUF, notebook et guide Kaggle).
