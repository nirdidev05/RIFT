# Lecteur du nombre de voyageurs : couche de sûreté (2026-12-10)

Cette page documente la modification de `Multi-Agent/coalition_travel/application/head_count.py` faite pendant la
mission finale. Le **patch complet de 607 lignes proposé plus tôt n'a pas été appliqué** : la revue contradictoire
avait montré 45 régressions dans sa couche de « lecture » (de nouvelles règles qui lisent un nombre) alors que sa
couche de « sûreté » (des règles qui s'abstiennent) n'en produisait aucune. Seule l'idée de la couche de sûreté est
reprise, réécrite en moins de 250 lignes, sans aucune nouvelle règle de lecture.

## Principes (ceux de la mission)

1. **Un faux positif est plus grave qu'une abstention.** Un nombre que le texte ne justifie pas, s'il coïncide avec
   celui du modèle, est accepté sans question : c'est l'erreur à éviter. Une abstention coûte une question.
2. **Le nombre de voyageurs doit être justifié** : `explicit` (le texte le dit), `derived` (somme ou idiome fermé) ou
   `model_only` (le modèle seul, redemandé à la personne). La couche ne change pas cette convention.
3. **Prudence sur les hésitations et les exclusions**, et **les nombres qui comptent autre chose ne sont pas des
   voyageurs** (places, chambres, vols, billets…).
4. **Une contradiction devient une question**, jamais un choix silencieux ; **`--yes` ne confirme jamais un nombre que
   le lecteur refuse de justifier** (la commande s'arrête avec le code 2, l'API pose la question).
5. Une abstention reste une **question**, pas un mur : les mêmes indices éloignés des personnes laissent la lecture
   intacte (« on part peut-être en mars » ne fait rien perdre).

## Ce que la couche fait

`read_total` applique d'abord les règles de lecture existantes (inchangées), puis `_unsafe` transforme la lecture en
abstention si le texte contient l'un de ces indices **à côté de personnes ou d'un compte, dans la même proposition** :

| Famille | Exemples |
|---|---|
| hésitation | « mon frère pourrait venir », « ma mère viendra peut-être », « il se peut que… », « might », « unsure » |
| condition | « nous serons 3 si mon frère vient », « if my sister comes » |
| rétractation | « non, 5 », « je me suis trompé… 5 », « correction : 4 personnes », « scratch that, 4 » |
| ajout | « ma sœur nous rejoint », « Paul se joindra à nous », « plus un chauffeur » |
| exclusion | « ma femme ne vient pas », « mon fils reste à l'école », « sauf Paul » (si une personne est dans la proposition) |
| restriction / alternative | « mais seuls 3 voyageront », « 2 sur les 6 », « pour 4 personnes, ou 5 », « (5 avec mon frère) » |
| auteur hors somme | « je pars avec 2 adultes et 1 enfant » (3 personnes comptées, l'auteur en plus) |
| autre compte | « pour 2 personnes. 3 billets. » |
| contradiction | « nous sommes 5 : 3 adultes et 1 enfant », « ma femme et moi, nous sommes 3 » |

Corrections de vocabulaire (sans nouvelle lecture) : la ligature « sœur » est repliée (« soeur »), les très jeunes
voyageurs (« infant », « nourrisson », « bambin », « jumeaux ») et d'autres personnes (« nounou », « conjoint »,
« guide »…) sont connus des lexiques, et un nombre suivi d'une chose comptée (« 2 chambres », « 3 valises », « 3 seats »)
n'est plus pris pour une taille de groupe.

## Mesures (matériel de développement, de la même main que la couche)

| Matériel | Lecteur gelé | Avec la couche |
|---|---|---|
| batterie adverse, 368 phrases écrites pour le faire échouer | **84** lectures fausses | **9** (0 régression, 75 corrigées, 9 lectures justes devenues abstentions) |
| 136 phrases paraphrasant les erreurs du lot aveugle v2 | 25 fausses | **0** |
| jeu de données d'entraînement et de validation (1 400 textes) | 1 116 justes, 0 fausse | **identique** |
| corpus écrit à la main des tests (56 lisibles, 51 illisibles) | aucune erreur | aucune erreur, mêmes lectures |

**Ce que ces chiffres ne prouvent pas.** La batterie et les paraphrases sont écrites par l'auteur de la couche : ce sont
des chiffres de développement, pas une mesure indépendante. Le jeu de données (1 400 textes) sert de contrôle de
non-régression (aucune lecture perdue, aucune nouvelle erreur) et il a révélé et fait corriger six indices trop larges
(« un seul sens » pris pour « seul », « Correction : le direct n'est pas nécessaire » pris pour une rétractation du
nombre, « tout sauf Orvalis » pris pour une exclusion de personne, « won't fly Brisolis », « j'ai déjà voyagé avec X »,
« si on peut »). Une mesure indépendante exigerait un nouveau lot écrit par quelqu'un d'autre, sans lui transmettre les
règles. Le jeu de **test** du modèle n'a jamais été utilisé pour concevoir ou régler cette couche : l'empreinte du lecteur
a été figée et inscrite au journal d'évaluation **avant** l'ouverture d'une seule sortie du test.

## Limites connues (tests `xfail` stricts : ils deviennent rouges le jour où une limite est levée)

- une personne seulement **nommée** (« ma femme et moi partons avec Paul ») : sans lexique de prénoms, impossible de
  s'abstenir sans s'abstenir sur « avec Orvalis » (une compagnie) ;
- une énumération qui contredit le total sans passer par une somme chiffrée (« nous sommes 4 : ma femme, mes trois
  enfants et moi ») ;
- « nous sommes 3, sauf Paul » (même raison que le prénom).

Ces cas restent redemandés quand le modèle est la seule source du nombre ; ils ne le sont pas quand le modèle et le
lecteur se trompent de la même façon.

## Étendre le lecteur

Un mot de lexique s'ajoute **avec un test** qui l'exerce (`tests/test_head_count_safety.py`). Une nouvelle règle de
*lecture* est hors du périmètre de cette couche : elle exigerait un lot indépendant avant d'être appliquée.

## Empreintes

`head_count.py` SHA-256 `c3c6da8b811e486f0a30a43c77b14659961727ae0504c5976f23663e31b8ca1e`, `clarification.py` SHA-256
`8f98c0ccff7a35a19d3618e326acece8eeb3d7464948f2b9a48a620d7fcdc2ae` (inchangé) : celles du gel inscrit au journal
`finetuning/results/EVALUATION_JOURNAL.md` avant l'ouverture des sorties du jeu de test.
