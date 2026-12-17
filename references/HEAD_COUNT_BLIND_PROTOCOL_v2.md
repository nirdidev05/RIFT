# Protocole — lot aveugle HEAD_COUNT v2

## Objectif
Évaluer sur 60 formulations inédites le traitement du nombre de voyageurs et sa provenance dans CoalitionTravel : `explicit`, `derived`, `model_only`, ainsi que la décision d'accepter un effectif ou de demander une clarification.

Ce lot est un test adversarial de développement rédigé par un modèle. Il ne constitue pas un benchmark indépendant ni une preuve de généralisation.

## Fichiers
- À transmettre à Claude Code : `HEAD_COUNT_BLIND_CASES_v2.jsonl` et ce protocole.
- Référentiel réservé à l'évaluateur : `HEAD_COUNT_BLIND_GOLD_v2.jsonl`.
- Le fichier GOLD ne doit jamais être recherché, ouvert ou transmis au lecteur avant la fin de l'exécution unique et l'archivage des sorties brutes.

## Format des cas
Chaque ligne JSONL contient exactement :
- `id` : identifiant unique ;
- `mode` : `request` pour une demande initiale, `answer` pour une réponse à une question de clarification ;
- `text` : formulation utilisateur.

Les cas `answer` (HC2-059 et HC2-060) doivent être traités comme des réponses à la question « Combien de voyageurs au total ? ». Une réponse numérique nue ou une composition donnée en réponse peut alors renseigner l'effectif. Ne pas traiter ces textes comme des demandes initiales indépendantes.

## Politique de comptage pour l'évaluation
1. Compter les personnes qui prennent effectivement le vol, pas les personnes qui paient, réservent, organisent ou sont simplement mentionnées.
2. Compter un bébé qui voyage, même s'il est sur les genoux et n'a pas de siège séparé. Le siège et le statut de passager sont deux notions différentes.
3. Ne pas compter les personnes explicitement exclues du voyage.
4. Les bagages, sacs, chambres, étoiles d'hôtel, nuits, durées, escales, horaires, prix, dates, places de voiture et capacités d'hébergement ne sont pas des voyageurs.
5. Une somme de catégories de voyageurs peut donner un total `derived` si toutes les catégories sont certaines, exhaustives et cohérentes.
6. Une correction explicitement finale remplace l'information antérieure.
7. Une contradiction non résolue, une fourchette, une condition non tranchée ou un effectif approximatif doit conduire à l'abstention (`model_only` si le modèle propose malgré tout un total).
8. Pour un nombre exact explicitement déclaré, la provenance attendue est `explicit`. Pour un total calculé à partir de catégories ou de relations, elle est `derived`.
9. Une phrase contenant plusieurs nombres ne suffit pas à justifier un total : le lecteur doit distinguer ce que chaque nombre dénombre.
10. Un profil unique ne peut pas corroborer indépendamment le total proposé par le modèle. Les profils doivent être rattachés sémantiquement à des catégories de voyageurs et leurs effectifs écrits doivent être exhaustifs et cohérents.

## Exécution
- Vérifier les 60 lignes, les identifiants uniques, le protocole et les empreintes du code figé.
- Ne pas modifier le code métier, les prompts, le modèle, le dataset ou les règles pendant l'expérience.
- Préparer un verrou persistant empêchant une seconde exécution ; le créer avant le premier cas.
- Exécuter chaque cas une seule fois, dans l'ordre du fichier.
- Archiver les sorties brutes, les exceptions, les durées, les paramètres, les versions et les empreintes.
- Ne pas corriger ni rejouer une sortie, même si elle semble incorrecte.
- En cas d'erreur, suivre la règle d'arrêt du protocole et consigner précisément l'état partiel.
- Ne pas consulter le GOLD avant la fin de l'exécution et la validation de l'archive.

## Comparaison après le passage aveugle
Après autorisation explicite de l'évaluateur et remise du GOLD :
- aligner strictement les résultats par identifiant ;
- rapporter exactitude du total, exactitude de provenance et exactitude de décision séparément ;
- distinguer faux total, omission/abstention, mauvaise provenance, acceptation indue d'un cas incertain/contradictoire et erreur technique ;
- présenter les résultats par famille de cas, pas seulement un score global ;
- documenter les désaccords d'annotation et ne pas les masquer ;
- ne jamais ajouter ce lot au train, à la validation ou au test du modèle.

## Limites
- 60 cas, écrits par un modèle, avec une distribution artificielle et des formulations ciblées.
- Certaines expressions peuvent dépendre de conventions métier ; les cas doivent être relus après le passage.
- Les résultats mesurent la robustesse sur ce lot, pas la généralisation à l'ensemble des demandes réelles de recherche de vols.
- Les résultats d'une exécution unique ne mesurent pas la variabilité entre plusieurs générations si le pipeline inclut un LLM stochastique.
