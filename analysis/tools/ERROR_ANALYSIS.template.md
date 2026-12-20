# Analyse d'erreurs — RIFT, conditions A, B, C et D (validation, 150 requêtes)

> **Nature du document.** Analyse **a posteriori**, par lecture des sorties **enregistrées** des quatre exécutions officielles. Aucune inférence n'a été lancée, aucun résultat historique n'a été modifié, le split de test n'a jamais été lu (garde `forbid_test_split` active dans tous les outils).
> **Provenance des nombres.** Ils viennent de `error_analysis.json` (outil `tools/error_analysis.py`) et de `results_comparison.json` (`tools/build_results.py`) ; ce texte est rendu par `tools/render_docs.py` : un nombre cité n'est pas saisi à la main lorsqu'il existe dans les données.
> **Annotateur.** L'assistant IA qui a produit l'analyse, **seul** ; pas de second annotateur (§1.3 et §9).

## 0. Constats principaux

1. **Les dates dominent les erreurs de toutes les conditions.** Les cinq champs de dates portent {{E:aggregates.wrong_fields_by_cluster.A.dates}} des {{R:main_table.A.error_taxonomy.wrong_fields}} champs faux de A, {{E:aggregates.wrong_fields_by_cluster.B.dates}} des {{R:main_table.B.error_taxonomy.wrong_fields}} de B, {{E:aggregates.wrong_fields_by_cluster.C.dates}} des {{R:main_table.C.error_taxonomy.wrong_fields}} de C et {{E:aggregates.wrong_fields_by_cluster.D.dates}} des {{R:main_table.D.error_taxonomy.wrong_fields}} de D. Le « raisonnement temporel » (dates relatives, année absente, durée) est la **première origine** d'événements dans les quatre conditions ({{C:aggregates.events_by_origin.A.raisonnement_temporel}}, {{C:aggregates.events_by_origin.B.raisonnement_temporel}}, {{C:aggregates.events_by_origin.C.raisonnement_temporel}} et {{C:aggregates.events_by_origin.D.raisonnement_temporel}} événements).
2. **Dans ce montage, ajouter des démonstrations fait plus de dégâts que de réparations.** {{D:regress.B}} (B), {{D:regress.C}} (C) et {{D:regress.D}} (D) requêtes justes en A deviennent fausses ; {{D:gain.B}}, {{D:gain.C}} et {{D:gain.D}} requêtes fausses en A deviennent justes. Les nouveaux événements de B sont au nombre de {{D:ctx_events.B}}, dont {{C:context_effect.origin_of_events_absent_in_A_but_present_in_condition.B.raisonnement_temporel}} de raisonnement temporel (premier poste). La **cause** n'est pas établie : le format d'entraînement (C1) et la qualité des démonstrations ne sont pas séparables (aucune ablation).
3. **Le Guard n'agit que sur une classe étroite d'erreurs** : des valeurs sans base dans la requête (type de voyage non énoncé, date impossible, vol direct sans indice, compagnie mentionnée sans être exclue). Il rejette {{D:rejected_total}} champs : {{E:guard_overlay_D.fate_of_rejected_fields.raw_wrong->correct (fixed)}} deviennent justes, {{E:guard_overlay_D.fate_of_rejected_fields.raw_wrong->still_wrong (omission)}} sont vidés mais restent faux, {{E:guard_overlay_D.fate_of_rejected_fields.raw_correct->wrong (false rejection)}} sont de **faux rejets** (aucune requête perdue). En revanche {{E:guard_overlay_D.wrong_fields_in_D_by_guard_decision.unverified_wrong_kept}} des {{E:guard_overlay_D.wrong_fields_in_D_total}} champs faux de D ({{D:guard_wrong_share_unverified|pct1}} %) sont des valeurs vues par le Guard, marquées `unverified` et **conservées** (dont {{D:unverified_kept_dates}} de dates), et {{E:guard_overlay_D.wrong_fields_in_D_by_guard_decision.supported_wrong}} sont de **faux supports** (la citation existe, le rôle est faux).
4. **Plafond d'un garde qui ne sait que remettre à « inconnu »** : {{E:reset_only_guard_ceiling.per_condition.B.fixable_by_a_perfect_reset_only_guard}} requêtes de B (sur {{E:reset_only_guard_ceiling.per_condition.B.failing_scored_queries}} en échec notées) seraient corrigeables par un oracle (EM {{D:ceiling_B_em_pct|f1}} %) ; D en corrige {{E:reset_only_guard_ceiling.per_condition.B.fixed_by_the_actual_guard_D}}. Les {{E:reset_only_guard_ceiling.per_condition.B.not_fixable}} autres exigeraient de **réparer** la valeur, ce que D ne fait pas par conception.
5. **Parsing.** {{E:aggregates.parse_failures_total}} échecs (2 par condition), tous du même type : la somme des effectifs des profils ne vaut pas le nombre de voyageurs. Ce sont des échecs du **modèle** (comptage), pas du Guard.
6. **Récupération des démonstrations.** Le seul indice exploitable concerne les **profils** : pour les {{D:prof.B.ref_total}} requêtes notées dont la référence a des profils, la récupération dense (B) fournit au moins une démonstration avec profils à {{D:prof.B.ref_with_demo}} d'entre elles, la récupération hybride (C) à {{D:prof.C.ref_with_demo}} ; les erreurs de profils sur ces requêtes sont {{D:prof.B.ref_wrong}} (B) contre {{D:prof.C.ref_wrong}} (C). Hors profils, aucun signal. Les valeurs fausses ne sont **pas** plus souvent présentes dans une démonstration vue que les valeurs justes ({{E:demonstration_association.by_condition.B.rate_in_demo_given_wrong|pct1}} % contre {{E:demonstration_association.by_condition.B.rate_in_demo_given_correct|pct1}} % en B) : pas d'indice d'un recopiage généralisé.
7. **{{D:queries_correct_in_all_four}} requêtes sont justes dans les quatre conditions, {{D:queries_wrong_in_all_four}} sont fausses dans les quatre** (§7) ; {{E:aggregates.distinct_failing_queries}} requêtes échouent dans au moins une condition.
8. **Limites** : annotateur unique, association sans causalité, une exécution déterministe par condition, aucune ablation (§9).

## 1. Méthode, définitions et limites de l'annotation

### 1.1 Unité d'analyse

Un **événement** est une **famille de champs fausse**, pour une requête, dans une condition. Dix familles : `dates` (cinq champs : `departure_after`, `departure_before`, `arrival_before`, `return_after`, `return_before`), `budget` (`budget_per_person`, `indicative_budget_per_person`), `destination`, `origin`, `travellers`, `profiles`, `direct_flight`, `excluded_suppliers`, `trip_type`, `currency`. Une requête peut porter plusieurs événements. Les **échecs de parsing** (aucune sortie exploitable) sont comptés à part : ils ne sont pas des événements de champ.

Chiffres d'ensemble : {{E:aggregates.events_total}} événements (toutes conditions), correspondant à **{{E:aggregates.distinct_error_events}} couples distincts (requête, famille)** annotés une fois chacun, et {{E:aggregates.parse_failures_total}} échecs de parsing.

### 1.2 Trois couches

1. **Étiquettes automatiques** (reproductibles, sans jugement) : nature officielle de l'erreur (inventé / incorrect / omis), valeur présente ou non dans la sortie de l'une des démonstrations montrées (même égalité que `_equals_example` du Guard), champ de la référence dont la valeur correspond (confusion candidate), décision du Guard pour D.
2. **Annotation manuelle** de chacun des 64 couples distincts : un **mécanisme** pris dans une liste fermée de 29, qui détermine une **origine** parmi 10. Les annotations sont stockées comme **données** dans `tools/error_analysis.py` et **validées automatiquement** contre l'énumération des événements (aucun événement sans annotation, aucune annotation sans événement). Le catalogue complet est en annexe A.
3. **Audit post hoc avec le Guard gelé** `d-guard-7` appliqué aux sorties enregistrées de A, B et C (§6).

### 1.3 Annotateur et biais

L'annotation est faite par l'assistant IA qui a produit ce document, **sans second annotateur** : aucun accord inter-annotateurs n'est mesurable. Le classement en mécanismes et le passage mécanisme → origine sont des **choix de conception** (par exemple une année erronée est classée `raisonnement_temporel`, un lecteur pourrait la ranger en `ambiguite`). Mesures de limitation : listes fermées, annotations toutes publiées (annexe A), validation automatique, étiquettes objectives distinctes du jugement. **Une correction a été faite en cours d'analyse** : le scoreur officiel ignore `profile_id` (« étiquettes techniques », vérifié dans `evaluation.py`) ; deux notes qui attribuaient une erreur de profils à des identifiants ont été corrigées (§4.3).

### 1.4 Correspondance avec les origines demandées

| Origine demandée | Traduction dans cette analyse |
| :--- | :--- |
| Information manquante | `info_manquante` (valeur fournie alors que la requête ne l'énonce pas) |
| Ambiguïté | `ambiguite` (contradiction, hors plage, date impossible, convention non documentée) |
| Mauvaise récupération de démonstrations | **pas annotable événement par événement** (aucun contrefactuel) : traitée aux §4.2 et §4.3 par des associations (effet du contexte, présence des valeurs dans les démonstrations, alignement structurel) |
| Confusion de champ | `confusion_de_champs` |
| Hallucination | `hallucination` (valeur sans aucune base dans la requête) |
| Parsing | `parsing` (§8) |
| Rejet par le Guard / absence de vérification | `guard` (faux rejets) et §5 (superposition des décisions du Guard sur les champs faux de D) |
| *(ajoutées)* | `raisonnement_temporel`, `comptage_structure`, `omission_modele`, `normalisation` |

## 2. Vue d'ensemble

Chaque cellule : événements (champs faux).

<!--GEN:CLUSTERS-->

![Champs faux par champ](figures/fr/png/fig_field_heatmap.png)

*Figure 3 de `RESULTS_COMPARISON.md` — Valeurs fausses par champ.*

Les dates concentrent les erreurs partout. Après les dates, les familles les plus touchées sont : pour A {{D:after_dates.A}} ; pour B {{D:after_dates.B}} ; pour C {{D:after_dates.C}} ; pour D {{D:after_dates.D}}. **A** a le moins de champs faux dans presque toutes les familles ; exceptions : `origin` (1 en A, aucun ailleurs), `travellers` (4 en A, B et D, 2 en C) ; égalité avec C sur `profiles` (1) et avec D sur `direct_flight` (0).

## 3. Origines des erreurs

### 3.1 Répartition par origine

Le total **inclut** les échecs de parsing (2 par condition), contrairement au tableau du §2 qui les place à part.

<!--GEN:ORIGINS-->

![Événements par origine](figures/fr/png/fig_origin_heatmap.png)

*Figure E1 — Événements d'erreur par origine et par condition (parsing inclus).*

### 3.2 Mécanismes (liste fermée, effectifs d'événements)

<!--GEN:MECHANISMS-->

### 3.3 Lecture origine par origine

* **Raisonnement temporel** (A {{C:aggregates.events_by_origin.A.raisonnement_temporel}}, B {{C:aggregates.events_by_origin.B.raisonnement_temporel}}, C {{C:aggregates.events_by_origin.C.raisonnement_temporel}}, D {{C:aggregates.events_by_origin.D.raisonnement_temporel}}). Deux mécanismes : les **dates relatives ou approximatives** (`REL_DATE` : « dans quinze jours », « le mois prochain », « lundi prochain », « à 7 jours près » ; {{C:aggregates.events_by_mechanism.A.REL_DATE}}, {{C:aggregates.events_by_mechanism.B.REL_DATE}}, {{C:aggregates.events_by_mechanism.C.REL_DATE}}, {{C:aggregates.events_by_mechanism.D.REL_DATE}} événements) et l'**année** (`YEAR`, date sans année dans le texte : {{C:aggregates.events_by_mechanism.A.YEAR}}, {{C:aggregates.events_by_mechanism.B.YEAR}}, {{C:aggregates.events_by_mechanism.C.YEAR}}, {{C:aggregates.events_by_mechanism.D.YEAR}}). Les trois requêtes « dans quinze jours » (val-0023, val-0076, val-0110) échouent dans les quatre conditions, avec un écart d'un à cinq jours. Le passage de A à B/C/D multiplie ces erreurs par 2 à 3 (§4.1). L'analyse **ne dit pas pourquoi** ; une hypothèse (non testée) est que les démonstrations portent des dates absolues liées à d'autres dates de référence.
* **Confusion de champ, de rôle ou de portée** (A {{C:aggregates.events_by_origin.A.confusion_de_champs}}, B {{C:aggregates.events_by_origin.B.confusion_de_champs}}, C {{C:aggregates.events_by_origin.C.confusion_de_champs}}, D {{C:aggregates.events_by_origin.D.confusion_de_champs}}). Presque tout concerne `excluded_suppliers` : un lieu pris pour une compagnie (val-0055, val-0128), une exclusion de sous-groupe placée au niveau global (val-0076, val-0127), une liste partiellement fausse (val-0078). **A commet déjà trois d'entre elles** (val-0055, val-0076, val-0127) : ces erreurs de rôle et de portée ne dépendent pas des démonstrations. Les erreurs de **polarité** (compagnie citée positivement ou sans gêne, inscrite comme exclusion : val-0059, val-0069) n'apparaissent **qu'en B et C** ; ce sont celles que le Guard corrige. Dernier cas : « Plutôt un retour avant le 25 février » lu comme préférence de vol direct par B et C (val-0138), corrigé par le Guard.
* **Ambiguïté ou entrée invalide** (A {{C:aggregates.events_by_origin.A.ambiguite}}, B {{C:aggregates.events_by_origin.B.ambiguite}}, C {{C:aggregates.events_by_origin.C.ambiguite}}, D {{C:aggregates.events_by_origin.D.ambiguite}}). Ce sont presque les mêmes requêtes dans toutes les conditions : effectif hors plage (val-0041), effectifs contradictoires (val-0045), « aller simple » avec date de retour (val-0121), « fin février » (val-0115, val-0142), date impossible 31/04 (val-0095). La référence est « inconnu » ou laisse le champ vide ; **toutes les conditions choisissent une valeur plausible au lieu de s'abstenir**. Le Guard ne corrige que la date impossible ; pour l'effectif hors plage et l'effectif contradictoire, il marque `unverified` mais conserve la valeur, et pour val-0121 il trouve la citation « Aller simple » et déclare `supported` (faux support).
* **Information manquante** (A {{C:aggregates.events_by_origin.A.info_manquante}}, B {{C:aggregates.events_by_origin.B.info_manquante}}, C {{C:aggregates.events_by_origin.C.info_manquante}}, D {{C:aggregates.events_by_origin.D.info_manquante}}). Deux mécanismes : un `trip_type` **supposé** alors que la requête ne l'énonce pas (val-0007, val-0070, val-0071 en B ; val-0007, val-0071 en C), et un budget en devise étrangère (« 500 CHF », val-0090) placé dans le budget indicatif. **A ne suppose jamais un type de voyage non énoncé** (aucun événement `info_manquante` ; son seul écart sur `trip_type` est la contradiction de val-0121). Hypothèse non testée : dans le corpus, 942 démonstrations sur 1250 (75.4 %) ont un `trip_type` renseigné (audit, étape 1), ce qui pousse B et C vers une valeur non nulle. Le Guard corrige les trois cas de `trip_type` de B (règle `trip_type_without_cue`) mais pas le budget en CHF (`unverified`, `other_currency_not_converted`).
* **Hallucination** (A {{C:aggregates.events_by_origin.A.hallucination}}, B {{C:aggregates.events_by_origin.B.hallucination}}, C {{C:aggregates.events_by_origin.C.hallucination}}, D {{C:aggregates.events_by_origin.D.hallucination}}). Une fenêtre de dates ±3 jours autour d'une date exacte (B, val-0063 ; le Guard la rejette, `date_day_mismatch`, mais le champ reste faux car la référence a une date), une destination absente de la requête (C, val-0006 « Casablanca »), une préférence de vol direct sans indice (C, val-0067), une date de retour inventée (C, val-0084). Dans deux des quatre cas la valeur inventée figure dans une démonstration montrée (val-0006, val-0084), **compatible avec un recopiage, sans le prouver** (n = 2). A n'a aucun événement de ce type.
* **Omission du modèle** (A {{C:aggregates.events_by_origin.A.omission_modele}}, B {{C:aggregates.events_by_origin.B.omission_modele}}, C {{C:aggregates.events_by_origin.C.omission_modele}}, D {{C:aggregates.events_by_origin.D.omission_modele}}). « Sans retour » non converti en `one_way` (val-0049, val-0073 : B et D, A correct) ; C seul oublie un budget énoncé, un « one-way » et la force de « sans correspondance ».
* **Comptage des voyageurs et structure des profils** (A {{C:aggregates.events_by_origin.A.comptage_structure}}, B {{C:aggregates.events_by_origin.B.comptage_structure}}, C {{C:aggregates.events_by_origin.C.comptage_structure}}, D {{C:aggregates.events_by_origin.D.comptage_structure}}). Profils créés alors que les groupes partagent les mêmes contraintes (val-0030, val-0135), exclusions ou contraintes mal portées par les profils (val-0076, val-0116, val-0120, val-0127), voyageurs mal comptés (val-0031, val-0076). **C est la seule condition qui évite presque cette classe** ({{C:aggregates.events_by_origin.C.comptage_structure}} événement contre {{C:aggregates.events_by_origin.B.comptage_structure}} en B et en D) : voir §4.3.
* **Normalisation** (B {{C:aggregates.events_by_origin.B.normalisation}}, D {{C:aggregates.events_by_origin.D.normalisation}}) : « 250,50 € » devenu 250 (val-0033). Le Guard rejette 250 (`value_not_in_request`), le champ devient vide donc reste faux.
* **Parsing** ({{C:aggregates.events_by_origin.A.parsing}} par condition) : §8.
* **Guard** (D {{C:aggregates.events_by_origin.D.guard}}) : deux **faux rejets** sur `trip_type` (val-0023, val-0044), le Guard ne reconnaissant pas « On reviendra, mais je ne sais pas encore quand » comme indice d'un aller-retour. Ils **n'ont coûté aucune requête** : ces deux requêtes échouaient déjà pour des dates relatives.

## 4. Effet du contexte : ce que changent les démonstrations

### 4.1 A contre B, C, D (comparaison appariée)

A et B partagent modèle, prompt, schéma et paramètres de génération ; B ajoute le bloc de démonstrations (C : un autre mécanisme de récupération ; D : B plus le Guard). Une requête juste en A et fausse en B n'est donc fausse qu'une fois les démonstrations ajoutées.

<!--GEN:CONTEXT-->

Régressions communes à B et C : {{D:regress_common_BC}} requêtes ; propres à B : {{D:regress_specific_B}} ; propres à C : {{D:regress_specific_C}}. Le raisonnement temporel est le premier poste des nouveaux événements de B ({{C:context_effect.origin_of_events_absent_in_A_but_present_in_condition.B.raisonnement_temporel}} sur {{D:ctx_events.B}}, soit {{D:ctx_temporal_share_B|pct1}} %). **Limite** : c'est une association par construction, **qui ne sépare pas** « un bloc de démonstrations est présent » (décalage de format par rapport à l'entraînement, point C1 de l'audit : les 1250 prompts d'entraînement ont un `<knowledge_context>` vide) de « les démonstrations récupérées sont mauvaises ». Aucun contrôle avec démonstrations aléatoires ou vides n'existe.

### 4.2 Les valeurs fausses viennent-elles des démonstrations ?

Test descriptif sur les champs à forte cardinalité (destination, origine, dates, budgets) : la valeur prédite figure-t-elle dans la sortie d'une démonstration montrée ? Pour les champs fermés (`trip_type`, `direct_flight`, compagnies), toute valeur figure dans l'une des cinq démonstrations : l'étiquette ne discrimine pas et ils sont exclus.

<!--GEN:DEMO-->

En B et en C, les valeurs **fausses** ne sont **pas** plus souvent présentes dans une démonstration que les valeurs justes (au contraire ; {{E:demonstration_association.by_condition.B.wrong_total}} et {{E:demonstration_association.by_condition.C.wrong_total}} valeurs fausses, différence non testée). La ligne D porte sur la sortie **gardée** : le Guard a déjà retiré une partie des valeurs fausses, il reste {{E:demonstration_association.by_condition.D.wrong_total}} valeurs fausses dont les mêmes {{E:demonstration_association.by_condition.D.wrong_in_demo}} présentes en démonstration que pour B ; ce taux n'est pas interprétable séparément. L'hypothèse d'un recopiage **généralisé** n'est donc pas soutenue. Elle n'est pas exclue pour des cas isolés (val-0006, val-0084) ni pour un effet sur l'abstention ou le format. Aucun des {{D:rejected_total}} rejets du Guard ne porte le motif `copied_from_example`.

### 4.3 Alignement structurel des démonstrations (profils, compagnies, vol direct)

Pour une famille de champs, on appelle **soutien** le fait qu'au moins l'une des cinq démonstrations montrées a une valeur non vide (liste non vide pour `profiles` et `excluded_suppliers`, valeur autre que `any` pour `direct_flight`). Le tableau croise la référence (la requête a-t-elle une valeur ?) et le soutien, et compte les requêtes où la famille est fausse (D montre les mêmes démonstrations que B). Requêtes notées uniquement (hors échecs de parsing).

<!--GEN:RETRIEVAL-->

Lecture :

* **Profils** : parmi les {{D:prof.B.ref_total}} requêtes notées dont la référence a des profils, B (dense) en soutient {{D:prof.B.ref_with_demo}}, C (hybride) {{D:prof.C.ref_with_demo}}. Erreurs de profils sur ces requêtes : B {{D:prof.B.ref_wrong}} ({{D:prof.B.ref_with_demo_wrong}} avec soutien, {{D:prof.B.ref_without_demo_wrong}} sans), C {{D:prof.C.ref_wrong}}. Pour les requêtes **sans** profil de référence, les erreurs sont des sur-structurations (B {{D:prof.B.noref_wrong}}, C {{D:prof.C.noref_wrong}} : val-0030 et val-0135 ; val-0135 est commun). **Le plus gros écart d'événements entre B et C est sur les profils** ({{C:aggregates.events_by_cluster.B.profiles}} contre {{C:aggregates.events_by_cluster.C.profiles}}), et il s'accompagne d'une différence de soutien. Mais l'association est partielle : en B, {{D:prof.B.ref_with_demo_wrong}} requêtes sur {{D:prof.B.ref_with_demo}} échouent **malgré** une démonstration à profils, et val-0116 échoue sans soutien alors que C, avec une démonstration, réussit. Avec {{D:prof.B.ref_total}} requêtes, **aucune conclusion causale** : c'est un indice que la récupération lexicale (BM25) ramène mieux la structure « sous-groupes » que la récupération dense seule.
* **Compagnies exclues et vol direct** : le soutien est presque toujours présent, les erreurs sont rares et ne s'organisent pas selon le soutien ; **aucun signal**.

Détail des requêtes à profils (référence non vide) :

<!--GEN:PROFILES_DETAIL-->

**Identifiants de profil.** Dans val-0127, B et D nomment les profils « direct / flexibles », identifiants présents dans une démonstration et absents de la référence (« groupe-1 / groupe-2 ») ; dans val-0135, B, C et D créent « famille-1 … famille-3 », présents dans une démonstration. C'est la trace la plus nette d'un **recopiage de libellé**, mais le scoreur officiel **ignore** `profile_id` : cela n'a **aucun effet sur les scores**. Dans val-0127 l'erreur de profils vient de l'exclusion « Mistral Jet » non portée par le profil du groupe concerné (portée), pas des identifiants ; dans val-0030, « enfants » est un mot naturel, l'observation n'est pas concluante.

## 5. Condition D : superposition des décisions du Guard sur les champs faux

Chaque champ faux de D est rattaché à la décision que le Guard avait prise sur la valeur **brute** (identique à la sortie de B). Deux jeux de nombres coexistent et diffèrent légèrement : les tables du Guard dans `RESULTS_COMPARISON.md` §7 utilisent l'égalité JSON **stricte** ({{R:guard.against_reference.totals.counts.unverified_wrong}} `unverified` faux, {{R:guard.against_reference.totals.counts.supported_wrong}} `supported` faux), celle-ci utilise l'égalité du **scoreur officiel** ({{E:guard_overlay_D.wrong_fields_in_D_by_guard_decision.unverified_wrong_kept}} et {{E:guard_overlay_D.wrong_fields_in_D_by_guard_decision.supported_wrong}}). L'écart de 4 champs a été vérifié : `excluded_suppliers` « SkyWays » ≠ « skyways » et `origin` « Bordeaux » ≠ « bordeaux » (val-0009, casse), et deux `profiles` dont seuls les identifiants diffèrent (val-0047, val-0147) sont faux en égalité stricte, justes pour le scoreur.

### 5.1 Champs faux de D par décision du Guard

<!--GEN:OVERLAY-->

### 5.2 Par origine

<!--GEN:OVERLAY_ORIGIN-->

Lecture : sur les {{R:main_table.D.error_taxonomy.wrong_fields}} champs faux de D, **{{D:guard_wrong_share_unverified|pct1}} %** sont des valeurs que le Guard a examinées et déclarées `unverified` (preuve partielle) sans les rejeter ; **{{D:unverified_kept_dates}} de ces {{D:unverified_kept_total}}** ({{D:unverified_kept_dates_share|pct1}} %) sont des dates, les autres des profils ({{D:unverified_kept_profiles}}), des effectifs ({{D:unverified_kept_travellers}}) et un budget. Le Guard ne sait pas vérifier une date relative ni une année déduite ; il le **signale** (`unverified`) sans le corriger. Les {{D:reset_wrong_dates}} champs de dates rejetés puis restés faux sont des **années** pour {{D:reset_wrong_years}} d'entre eux (les autres : la fenêtre de dates inventée de val-0063) : le Guard détecte que l'année n'est pas justifiée, mais la référence contient bien une date ; vider le champ ne la restitue pas.

### 5.3 Sort des champs rejetés

<!--GEN:FATE-->

### 5.4 Les sept requêtes corrigées

Chacune est un cas où **la référence est « inconnu » ou la valeur par défaut** et où B avait inventé une valeur : le rejet suffit.

<!--GEN:FIXED-->

### 5.5 Plafond d'un garde « reset-only » et sensibilité à la réserve d'indépendance

Une requête en échec est corrigeable par un garde qui ne sait que remettre un champ à « inconnu » si et seulement si **tous** ses champs faux ont l'inconnu ou la valeur par défaut pour référence. Un oracle qui rejetterait exactement les champs faux atteindrait :

<!--GEN:CEILING-->

D corrige {{E:reset_only_guard_ceiling.per_condition.B.fixed_by_the_actual_guard_D}} requêtes sur {{E:reset_only_guard_ceiling.per_condition.B.fixable_by_a_perfect_reset_only_guard}} possibles ({{D:ceiling_B_reached_pct|f1}} %) ; ses corrections sont un sous-ensemble du plafond (vérifié). **Sensibilité** (post hoc, descriptive) : {{D:sens.supplier_fixed}} des {{D:sens.fixed}} requêtes corrigées (val-{{D:sens.supplier_ids}}) le sont par la règle des fournisseurs (`supplier_mentioned_not_excluded`), l'une des deux familles de règles que vise la déclaration d'indépendance partielle (années et fournisseurs, élaborées après consultation des erreurs agrégées de B et C). Sans ces deux requêtes, il reste {{D:sens.remaining}} requêtes corrigées contre {{D:sens.broken}} cassée (+{{D:sens.diff_pp|f2}} pts) et le test exact de McNemar donne p = {{D:sens.p_exact|f4}}, **non significatif à 0.05**. Conséquence : la **direction** du résultat D − B (aucune requête cassée) ne dépend pas de ces deux requêtes ; sa **significativité** à 0.05 en dépend.

### 5.6 Limites du Guard révélées par les erreurs

* **Support lexical ≠ support sémantique.** Les {{E:guard_overlay_D.wrong_fields_in_D_by_guard_decision.supported_wrong}} faux supports (val-0055, val-0076, val-0127, val-0128 sur `excluded_suppliers` ; val-0121 sur `trip_type`) sont des valeurs dont **la citation existe dans la requête**, mais avec le mauvais rôle (un lieu, une exclusion de sous-groupe, une contradiction).
* **Rejet de la liste entière.** val-0078 : « CloudWing » est faux, « Lumina Air » est juste ; le Guard rejette tout le champ et perd la bonne valeur. La granularité du rejet est le champ, pas l'élément.
* **`unverified` n'est pas un rejet déguisé.** Traiter `unverified` comme un rejet supprimerait {{R:guard.against_reference.totals.counts.unverified_correct}} valeurs justes pour en attraper {{R:guard.against_reference.totals.counts.unverified_wrong}} fausses (seuls {{D:unverified_wrong_share|pct1}} % des `unverified` sont faux) : le Guard conserve par conception.
* **Faux rejets** : couverture lexicale des indices (« On reviendra, mais je ne sais pas encore quand »). Sans coût net ici, mais à surveiller.

## 6. Audit post hoc : le Guard gelé appliqué aux sorties de A, B et C

Le Guard `d-guard-7` (SHA-256 `{{E:post_hoc_guard_audit.guard_sha256}}`) est appliqué **maintenant** aux sorties enregistrées. **Statut : audit post hoc, aucune inférence, résultat non officiel.** Les décisions sont comparées à la référence en égalité stricte.

<!--GEN:AUDIT-->

* **Déterminisme** : les décisions recalculées sur la sortie de B sont **identiques** à celles que D avait stockées pour {{E:post_hoc_guard_audit.determinism_check.identical_decisions}} requêtes sur {{E:post_hoc_guard_audit.determinism_check.queries_compared}} (statuts, rejets avec motifs, `unverified`, clarifications, citations) ; la sortie brute de D donne des décisions identiques pour {{E:post_hoc_guard_audit.determinism_check.D_raw_recomputed_identical}} requêtes. Le Guard est déterministe et D = B + Guard est confirmé au niveau des décisions.
* **Les erreurs de A sont moins souvent des valeurs sans base.** Le Guard rejetterait {{D:audit_unsupported_wrong.A}} des {{D:audit_evaluable_wrong.A}} champs évaluables faux de A ({{E:post_hoc_guard_audit.A.against_reference.detection_rate|pct1}} %), {{D:audit_unsupported_wrong.B}} des {{D:audit_evaluable_wrong.B}} de B ({{E:post_hoc_guard_audit.B.against_reference.detection_rate|pct1}} %), {{D:audit_unsupported_wrong.C}} des {{D:audit_evaluable_wrong.C}} de C ({{E:post_hoc_guard_audit.C.against_reference.detection_rate|pct1}} %). Pour A, {{D:audit_kept_wrong.A}} champs faux sur {{D:audit_evaluable_wrong.A}} sont marqués `supported` ou `unverified` : des dates relatives, des effectifs, des rôles ou des portées, que le Guard ne sait pas réfuter.
* **Aucune conclusion de performance** : « A + Guard » n'a pas été évalué (aucune sortie corrigée n'a été re-notée, ce serait un cinquième bras hors protocole). Le plafond d'un garde « reset-only » sur A est de {{E:reset_only_guard_ceiling.per_condition.A.fixable_by_a_perfect_reset_only_guard}} requêtes sur {{E:reset_only_guard_ceiling.per_condition.A.failing_scored_queries}} en échec.
* **Réserve** : les règles du Guard sur les années et les fournisseurs ont été écrites après consultation des erreurs **agrégées** de B et C sur cette validation ; l'audit sur B et C n'est donc pas indépendant pour ces règles.

## 7. Les requêtes fausses dans les quatre conditions

{{D:queries_wrong_in_all_four}} requêtes échouent partout (et {{D:queries_correct_in_all_four}} réussissent partout). Pour chaque événement de ces requêtes (une ligne par couple requête × famille), le mécanisme annoté :

<!--GEN:ALL_FAIL-->

Lecture : **quatre de ces requêtes** ont une référence « inconnu » ou vide pour le champ en cause (effectif hors plage val-0041, effectifs contradictoires val-0045, « fin février » val-0115, « aller simple » avec date de retour val-0121) : **aucune condition ne s'abstient**. Trois portent sur une **date relative** (val-0023, val-0076, val-0110). Trois sont des erreurs de **rôle ou de portée** sur les compagnies exclues (val-0055, val-0076, val-0127). Deux requêtes (val-0099 dans les quatre conditions, val-0127 en C) sont des **échecs de parsing**.

## 8. Échecs de parsing

<!--GEN:PARSE-->

Les {{E:aggregates.parse_failures_total}} échecs sont de la même nature : le modèle produit des profils dont les effectifs ne somment pas au nombre de voyageurs ; le contrat CoalitionTravel rejette la sortie (aucune réparation). Le JSON est toujours valide ({{R:main_table.A.schema_validity.json_valid.rate|pct1}} % dans les quatre conditions). val-0099 échoue dans les quatre conditions ; val-0117 en A, B et D ; val-0127 en C seulement. Ces requêtes sont toutes des requêtes à profils (`p_*`), donc un coût **spécifique à la structure de groupes**. Le Guard n'est pas en cause (`guard_contract_error` = {{R:guard.guard_contract_errors|len}}).

## 9. Ce que cette analyse ne permet pas de conclure

* **Aucun lien causal** : toutes les lectures (contexte, démonstrations, récupération) sont des **associations** sur 150 requêtes d'un jeu synthétique, une exécution déterministe par condition.
* **Annotation unique** : voir §1.3 ; les mécanismes `YEAR`, `REL_DATE` et `DATE_CONVENTION` auraient pu être regroupés autrement.
* **Mauvaise récupération** : non mesurable événement par événement. L'alignement structurel n'est qu'un indice (profils), pas un jugement de pertinence.
* **Recopiage** : non démontré, non exclu (cas isolés).
* **Le Guard est audité sur les mêmes 150 requêtes que celles dont les erreurs agrégées ont guidé deux familles de règles** (§5.5, §6).
* **Origine « guard »** : uniquement les faux rejets ; l'absence de vérification est traitée au §5, pas comme une origine d'erreur du modèle.
* **Taxonomie officielle** : pour les champs `[]` ou par défaut, l'erreur « inventé » est comptée « incorrect » (limite du scoreur), ce qui sous-estime les inventions sur `excluded_suppliers`, `profiles` et `currency`.

## 10. Pistes (non exécutées ; tout changement du Guard ou du prompt est exclu après coup)

Hypothèses à tester **sur une nouvelle évaluation**, pas sur cette validation :

1. **Garde par élément** pour les listes (val-0078) plutôt que par champ.
2. **Motifs `unverified` précis** (`conflicting_traveller_counts`, `travellers_count_unclear`) traités comme rejets : concerneraient val-0041 et val-0045 (référence « inconnu »), à chiffrer sur un jeu neuf.
3. **Réparation de l'année** à partir de `reference_date` : sortirait de la conception « reset-only » de D.
4. **Documenter la convention « fin <mois> »** dans le prompt (`DATE_CONVENTION`).
5. **Contrôle pour C1** : A contre B avec démonstrations vides ou aléatoires, pour séparer décalage de format et qualité de récupération.
6. **Récupération des profils** : tester si BM25 ramène mieux les démonstrations à profils sur un jeu de requêtes à profils plus grand.
7. **A + Guard** : cinquième bras éventuel, hors protocole actuel.

## Annexe A. Catalogue complet des 64 événements annotés

Une ligne par couple (requête, famille) ; « Cond. » liste les conditions où l'événement existe ; une **Exception** signale une condition dont le mécanisme diffère. Le texte vient des requêtes de validation et de leur référence.

<!--GEN:CATALOGUE-->

## Annexe B. Reproductibilité

```bash
export RIFT_COALITIONTRAVEL_ROOT=/chemin/vers/technique-ia-tp TOKENIZERS_PARALLELISM=false
PY=/chemin/vers/RIFT/var/venv-c/bin/python
$PY -B tools/error_analysis.py --out error_analysis.json     # énumère les événements, valide les 64 annotations, audit du Guard
python3 -B tools/render_docs.py                                # régénère ce document et RESULTS_COMPARISON.md
```

Entrées : sorties enregistrées des quatre runs officiels (`runs/…`), validation (150), corpus gelé (1250 exemples d'entraînement). Aucune inférence, aucun accès au split de test, aucun fichier du dépôt modifié.
