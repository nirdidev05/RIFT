# Protocole d'évaluation comparative : `qwen2.5:7b` contre `qwen2.5-7b-coalition-s0`

**Enregistré le 2026-12-08, avant toute sortie du modèle ajusté sur les 150 exemples de validation
et sur les 9 cas réels.** L'empreinte SHA-256 de ce fichier est écrite dans le manifeste de chaque
exécution (`manifest.json`) : un seuil changé après coup se voit. Tout écart au protocole est noté dans
`EVALUATION_JOURNAL.md`, avec la date et la raison ; on n'efface rien.

## 1. Question

Avec le prompt de production et les mêmes options, le modèle ajusté extrait-il la demande de voyage
(15 champs du contrat `TravelRequestDraft`) plus fidèlement que le modèle de base, sur des exemples
qu'il n'a pas vus à l'entraînement ?

## 2. Ce qui est comparé (tout est figé)

| | Modèle de base | Modèle ajusté |
|---|---|---|
| Nom Ollama | `qwen2.5:7b` | `qwen2.5-7b-coalition-s0` |
| Digest | `845dbda0ea48…` (mesure du 2026-12-07/08) | `bb3ac2b926d0…` (`finetuning/model_freeze.json`) |
| Poids | Q4_K_M de la bibliothèque Ollama | GGUF fusionné puis Q4_K_M, SHA-256 `1731fe44…8d0805` |
| Gabarit et message système | ceux d'Ollama | copiés du modèle de base (identiques, vérifié par l'API) |
| Entraînement | aucun | QLoRA r=16, graine 0, 3 époques, 237 pas, jeu 0.2.1 (1 250 exemples) |

- **Jeu mesuré** : `data/finetuning/v0.2.1/eval_validation.jsonl`, 150 exemples, SHA-256 `d35f46fc…c7804`
  (celui de `finetuning/dataset_freeze.json`). Le jeu de test (300) n'est **pas** lu ici.
- **Requête** : prompt `travel-request-extraction-v3`, transport `all-keys-required-v1`, température 0,
  graine 0, délai 300 s. Le message système et le message utilisateur envoyés sont identiques, octet pour
  octet, à ceux de l'entraînement (vérifié sur les 150 exemples) et l'ordre des clés du schéma est celui
  des étiquettes.
- **Extraction brute** : l'évaluateur existant (`coalition-travel-eval`) n'applique pas la couche
  d'ancrage `ground_draft`. Les conditions « avec règles déterministes » se calculent hors ligne (§4, S5).
- **Mesure du modèle de base** : déjà faite, `baseline_validation_v0.2.1_qwen2.5-7b_seed0.json`
  (0 / 150 réponses entièrement justes). Elle est contrôlée sur un bloc (§5, X2) mais pas refaite en entier.

## 3. Mesure principale

**`request_exact_match`** : part des 150 exemples dont les 15 champs sont tous justes, avec la définition
de l'évaluateur (`score_extractions` : valeurs numériques comparées par valeur, chaînes sans casse, identifiants
de profil et ordre des profils ignorés). Un appel en échec compte comme faux.

- Appariement par identifiant (150 paires). **Test : McNemar exact bilatéral, α = 0,05.**
- **Effet** : différence de proportions (ajusté − base) avec l'intervalle de confiance à 95 % par
  rééchantillonnage apparié (10 000 tirages, graine 0, percentiles). Intervalles de Wilson à 95 % pour
  chaque proportion.

## 4. Règle de décision (fixée avant de voir les résultats)

Le fine-tuning est **justifié sur la validation** si les cinq critères sont réunis :

| | Critère |
|---|---|
| R1 | `request_exact_match` ajusté ≥ 0,80 (120 / 150), McNemar p < 0,05 en faveur de l'ajusté, et borne basse de l'IC 95 % de la différence > 0 |
| R2 | aucun des 15 champs ne perd plus de 0,02 d'exactitude (3 exemples) par rapport au modèle de base |
| R3 | appels en échec de l'ajusté ≤ 3 (ceux du modèle de base), après la règle de relance X3 du §5 |
| R4 | sur les 9 cas réels, aucun cas où l'ajusté a moins de champs justes que le modèle de base (même jour, même prompt v3) |
| R5 | effectifs affirmés faux ou inventés (`travellers` non nul et différent de l'étiquette, étiquette nulle comprise) : ajusté ≤ base (3) |

Si R1 échoue, le modèle ajusté n'est pas retenu sur cette preuve. Si R1 est vérifié mais pas un des
autres, le résultat est « justifié avec réserve » et le critère manquant est examiné cas par cas : rien
n'est adopté automatiquement. Le seuil de 0,80 est un plancher d'utilité choisi **en connaissant** le
contrôle de génération fait sur Kaggle (voir §7) ; il n'est pas déduit de la mesure complète.

**Mesures secondaires** (sans pouvoir de décision ; même test apparié, Holm sur les 15 champs, famille
α = 0,05) :

- S1 exactitude de chaque champ ; S2 `status_exact_match` et fausses clarifications (attendu `ready`,
  prédit `needs_clarification`) ; S3 `profile_exact_match`.
- S4 par famille de cas (préfixe du `case_type` : `a` cas limites, `b` budget, `d` dates, `l` lieux,
  `p` profils, `pref` préférences, `v` voyageurs), effectifs et Wilson 95 %, **descriptif seulement** :
  71 types pour 150 exemples, soit environ 2 par type.
- S5 **conditions avec règles déterministes** (A pour la base, B pour l'ajusté, `finetuning/README.md` §7) :
  `ground_draft` appliqué hors ligne aux sorties brutes enregistrées, mêmes tests. Calculé avec la version
  de `clarification.py` du moment ; son SHA-256 est inscrit dans le rapport.
- S6 effectif de voyageurs : omis (attendu non nul, prédit nul), inventé (attendu nul, prédit non nul),
  faux (deux valeurs non nulles différentes), pour chaque modèle.
- S7 latence (médiane, p95) : informatif, dépend de la machine (MacBook Air sans ventilateur).

## 5. Contrôles de validité

- **X1 décodage.** Le GGUF ajusté embarque les paramètres d'échantillonnage de Qwen (`temp` 0,7, `top_k` 20,
  `top_p` 0,8, `penalty_repeat` 1,05) que le GGUF de la bibliothèque Ollama n'a pas, et ce serveur
  (0.40.16) contient les clés `general.sampling.*`. À température 0, `top_k` et `top_p` ne changent pas le
  jeton le plus probable ; la pénalité de répétition le pourrait. Un sondage sur des textes à répétitions
  (4 jeux d'options, deux modèles) a donné des sorties identiques, ce qui ne prouve rien sur la tâche réelle.
  Contrôle : le modèle ajusté est rejoué sur le bloc 1 (15 exemples) avec ces trois paramètres fixés aux valeurs
  par défaut d'Ollama (`repeat_penalty` 1,1, `top_k` 40, `top_p` 0,9). **Règle : si le brouillon d'un seul
  exemple diffère, les 150 sont rejoués avec le réglage fixé, qui devient la mesure principale ; l'autre est
  rapportée à côté.**
- **X2 reproductibilité du modèle de base.** Le bloc 1 (val-0016 à val-0030, qui contient l'appel en échec
  val-0018) est rejoué avec le modèle de base dans la même session. Les brouillons sont comparés champ à
  champ à ceux de la mesure enregistrée. **Règle : plus de 2 exemples sur 15 différents, ou un échec qui ne se
  reproduit pas, et la mesure de base est refaite en entier avant de conclure.**
- **X3 appels en échec.** Une erreur de transport ou un délai dépassé (`LLMProviderError`) vient de la machine,
  pas du modèle : l'exemple est rejoué une fois, seul, et le résultat du rejeu est retenu. Une sortie qui ne
  respecte pas le schéma (`StructuredOutputError`) est définitive.
- **X4 les 9 cas réels** (`regression_real_failures.jsonl`) sont mesurés avec les deux modèles le même jour.
  Ils ont été choisis **parce que le modèle de base y avait échoué** : le biais de sélection joue en faveur de
  l'ajusté, donc R4 est un contrôle de bon sens, pas une preuve de généralisation.

## 6. Exécution

Blocs de 15 exemples (10 blocs), un fichier de résultat par bloc, reprise possible : l'évaluateur n'écrit
son fichier qu'à la fin, et la machine peut s'arrêter (batterie, veille ; la mesure de base avait duré 20 h
pour 1 h 54 de calcul). Avant le premier bloc, `finetuning/freeze_model.py check --require-ollama` doit réussir
(les poids servis sont les poids figés) et le digest est passé à l'évaluateur (`--model-digest`).
`caffeinate -ims` ; chargeur branché et couvercle ouvert.

## 7. Ce que cette expérience ne démontre pas (limites déclarées à l'avance)

1. **Même distribution.** Les exemples de validation viennent du même générateur (gabarits, banques de
   formulations) que ceux d'entraînement. Un score élevé montre que le modèle a appris les conventions du
   projet dans cette distribution, **pas** qu'il généralise à des formulations de vraies personnes. Seuls les
   9 cas réels sortent de ce cadre, et ils sont peu nombreux et choisis.
2. **Une seule graine d'entraînement.** McNemar mesure l'incertitude due au choix des 150 exemples, pas
   celle de l'entraînement. La conclusion porte sur cet artefact, pas sur la méthode.
3. **La validation n'est pas vierge.** Elle a servi à l'`eval_loss` de sélection du point de reprise (le meilleur
   est le dernier, l'arrêt anticipé ne s'est pas déclenché), à deux entraînements (0.2.0 puis 0.2.1, ce second
   décidé par un audit des étiquettes, pas par des scores) et à un contrôle de génération sur Kaggle
   (adaptateur NF4, décodage libre, 60 exemples de validation : 57 exacts, 60 JSON valides). Le jeu de test
   (300) reste intact et sert une seule fois, à confirmer.
4. **Pas de meilleur prompt comme concurrent.** Le modèle de base est mesuré avec le prompt de production,
   sans exemples ni consignes supplémentaires. Cette expérience ne dit pas ce qu'un prompt amélioré ou des
   exemples dans le contexte donneraient, ni ce que coûterait de maintenir un modèle ajusté.
5. **Extraction brute.** La chaîne de production applique ensuite `ground_draft` et des règles déterministes. Le
   gain mesuré ici n'est pas celui de la chaîne complète : c'est ce que S5 examine.
6. **Artefact déployé.** On mesure le GGUF fusionné puis quantifié en Q4_K_M, pas l'adaptateur NF4 de
   l'entraînement : une perte due à la fusion et à la quantification fait partie du résultat.
7. **Déterminisme.** Température 0 et graine 0 ne garantissent pas des sorties identiques au bit près
   sur GPU Metal ; X2 le mesure. La version d'Ollama de la mesure de base n'est pas enregistrée dans le
   fichier (le serveur actuel est la 0.40.16).
8. **Révision de la base.** La révision Hugging Face de `Qwen/Qwen2.5-7B-Instruct` n'a pas été enregistrée
   par l'entraînement.

## 8. Ce qui était connu avant l'écriture de ce protocole

- Mesure complète du modèle de base sur la validation (0 / 150 ; `travellers` 0,23 dont 109 omissions et
  3 inventions ; `profiles` 0,08 ; `direct_flight` 0,33 ; `departure_before` 0,36) et sa mesure antérieure,
  avec le prompt v2, sur les 9 cas réels (0 / 9 entièrement justes).
- Les courbes d'entraînement et le contrôle de génération Kaggle ci-dessus (échecs aux positions 34, 45 et 46
  de ses 60 exemples).
- Le test de fumée du modèle importé et le sondage d'échantillonnage utilisent des phrases inventées, hors
  validation, test et cas réels. **Aucune sortie du modèle ajusté, via Ollama, sur un exemple de validation
  ou sur un cas réel n'avait été vue.**

## Écarts

Les écarts au protocole se notent dans `EVALUATION_JOURNAL.md` : on y ajoute, on n'y efface rien. Ce
protocole ne change plus après son enregistrement, parce que son empreinte est recopiée dans les manifestes.
