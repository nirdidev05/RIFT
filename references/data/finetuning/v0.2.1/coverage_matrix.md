# Couverture : règles et valeurs de chaque étiquette

Généré par `finetuning/build_dataset.py`. Chaque règle est celle du guide d'annotation ; le nombre est celui des exemples qui la déclenchent (un exemple peut en déclencher plusieurs).

## global

| Règle | Cas | train | validation | test |
|---|---|---:|---:|---:|
| G1 | Aucun fait de voyage | 15 | 2 | 4 |
| G2 | Une instruction dans la demande n'est pas une consigne | 10 | 1 | 2 |
| G3 | Contraintes que le contrat ne représente pas | 55 | 6 | 14 |
| G4 | Dates, lieux et nombres qui ne sont pas ceux du voyage | 70 | 8 | 19 |
| G5 | Contexte personnel | 14 | 1 | 3 |
| G6 | Bruit de surface | 20 | 3 | 4 |
| G7 | Demande en anglais | 194 | 20 | 41 |

## lieux

| Règle | Cas | train | validation | test |
|---|---|---:|---:|---:|
| L1 | Origine et destination | 1218 | 148 | 293 |
| L2 | Alias et codes | 20 | 2 | 5 |
| L3 | Faute de frappe dans un lieu | 10 | 1 | 2 |
| L4 | Noms composés | 15 | 2 | 4 |
| L5 | Lieu hors catalogue | 10 | 1 | 2 |
| L6 | Casse des lieux | 3 | 0 | 1 |
| L7 | Lieu non cité | 16 | 2 | 4 |
| L8 | Lieu écarté | 10 | 1 | 3 |
| L9 | Autocorrection d'un lieu | 12 | 2 | 3 |
| L10 | Destinations alternatives | 13 | 2 | 4 |

## voyageurs

| Règle | Cas | train | validation | test |
|---|---|---:|---:|---:|
| T1 | Effectif énoncé | 685 | 87 | 165 |
| T2 | Voyageur seul | 78 | 6 | 21 |
| T3 | Tournures | 119 | 16 | 32 |
| T4 | Adultes et enfants | 87 | 9 | 17 |
| T5 | « dont » | 14 | 2 | 4 |
| T6 | Effectif non exact | 25 | 3 | 6 |
| T7 | Autocorrection de l'effectif | 22 | 3 | 5 |
| T8 | Plus de 20 voyageurs | 8 | 1 | 2 |
| T9 | Nombres qui ne sont pas des voyageurs | 30 | 3 | 7 |

## budget

| Règle | Cas | train | validation | test |
|---|---|---:|---:|---:|
| B1 | Budget par personne | 1074 | 130 | 258 |
| B2 | Montant en lettres | 8 | 1 | 2 |
| B3 | Séparateurs | 263 | 33 | 57 |
| B4 | Budget global | 12 | 1 | 3 |
| B5 | Autre devise | 10 | 1 | 2 |
| B6 | Autres prix | 10 | 1 | 2 |
| B7 | Budget sans montant | 8 | 1 | 2 |
| B8 | Fourchette | 8 | 1 | 2 |
| B9 | Montant approximatif | 14 | 2 | 3 |
| B10 | Autocorrection du budget | 11 | 1 | 3 |

## dates

| Règle | Cas | train | validation | test |
|---|---|---:|---:|---:|
| D1 | Date exacte | 646 | 85 | 152 |
| D2 | Fenêtre | 201 | 20 | 57 |
| D3 | Mois | 166 | 23 | 33 |
| D4 | Bornes ouvertes inclusives | 173 | 16 | 42 |
| D5 | « Avant le » et « après le » | 11 | 3 | 6 |
| D6 | Flexibilité chiffrée | 55 | 6 | 14 |
| D7 | Dates relatives | 63 | 10 | 18 |
| D8 | « Dans huit jours / quinze jours » | 12 | 3 | 2 |
| D9 | Jour de la semaine | 35 | 2 | 8 |
| D10 | Durée de séjour | 43 | 8 | 13 |
| D11 | « Séjour du X au Y » | 32 | 2 | 10 |
| D12 | Date approximative | 37 | 4 | 11 |
| D13 | Date impossible | 10 | 1 | 2 |
| D14 | Arrivée au plus tard | 66 | 7 | 17 |
| D15 | 29 février | 6 | 1 | 2 |
| D16 | Deux dates alternatives | 5 | 0 | 1 |
| D17 | Autocorrection d'une date | 8 | 1 | 2 |
| D18 | Dates incohérentes ou passées | 20 | 3 | 5 |

## trajet

| Règle | Cas | train | validation | test |
|---|---|---:|---:|---:|
| R1 | Aller-retour | 424 | 58 | 111 |
| R2 | Aller simple | 305 | 28 | 58 |
| R3 | Retour sans date | 28 | 5 | 11 |
| R4 | Négation du trajet | 15 | 2 | 4 |

## vol direct

| Règle | Cas | train | validation | test |
|---|---|---:|---:|---:|
| F1 | Direct obligatoire | 223 | 31 | 68 |
| F2 | Direct souhaité | 215 | 25 | 57 |
| F3 | Pas de contrainte | 150 | 19 | 38 |
| F4 | Préférence pour les escales | 13 | 0 | 2 |
| F5 | Autocorrection du vol direct | 4 | 1 | 1 |

## fournisseurs

| Règle | Cas | train | validation | test |
|---|---|---:|---:|---:|
| S1 | Fournisseurs exclus | 355 | 53 | 92 |
| S2 | Fournisseur cité sans exclusion | 28 | 4 | 8 |
| S3 | Fournisseur répété | 20 | 2 | 4 |

## profils

| Règle | Cas | train | validation | test |
|---|---|---:|---:|---:|
| P1 | Budgets différents par groupe | 49 | 6 | 12 |
| P2 | Tous sauf une exception | 8 | 1 | 2 |
| P3 | Une partie du groupe exige le direct | 22 | 3 | 5 |
| P4 | Exclusions différentes par groupe | 16 | 2 | 4 |
| P5 | Dates différentes par groupe | 20 | 2 | 5 |
| P6 | Groupes sans besoins différents | 30 | 4 | 7 |
| P7 | Groupe sans effectif | 10 | 1 | 2 |

## ambiguïtés

| Règle | Cas | train | validation | test |
|---|---|---:|---:|---:|
| C1 | Affirmations contradictoires | 15 | 1 | 3 |
| C2 | Aller simple avec date de retour | 5 | 1 | 2 |
| C3 | Un seul champ manque | 30 | 4 | 7 |
| C4 | Un seul fait | 20 | 2 | 5 |

## Valeur de chaque champ de l'étiquette

| Champ = valeur | train | validation | test |
|---|---:|---:|---:|
| `arrival_before.null` | 1172 | 142 | 280 |
| `arrival_before.set` | 78 | 8 | 20 |
| `budget.null` | 154 | 17 | 36 |
| `budget.set` | 1096 | 133 | 264 |
| `departure.closed` | 951 | 119 | 231 |
| `departure.null` | 162 | 17 | 44 |
| `departure.open` | 137 | 14 | 25 |
| `destination.null` | 63 | 7 | 17 |
| `destination.set` | 1187 | 143 | 283 |
| `direct_flight.any` | 809 | 93 | 174 |
| `direct_flight.preferred` | 215 | 25 | 57 |
| `direct_flight.required` | 226 | 32 | 69 |
| `excluded.0` | 871 | 95 | 203 |
| `excluded.1` | 205 | 31 | 52 |
| `excluded.2` | 87 | 12 | 23 |
| `excluded.3` | 87 | 12 | 22 |
| `origin.null` | 45 | 5 | 11 |
| `origin.set` | 1205 | 145 | 289 |
| `profiles.0` | 1135 | 136 | 272 |
| `profiles.2` | 95 | 12 | 23 |
| `profiles.3` | 20 | 2 | 5 |
| `return.closed` | 483 | 67 | 128 |
| `return.null` | 700 | 76 | 145 |
| `return.open` | 67 | 7 | 27 |
| `travellers.null` | 124 | 13 | 26 |
| `travellers.set` | 1126 | 137 | 274 |
| `trip_type.null` | 308 | 39 | 65 |
| `trip_type.one_way` | 300 | 27 | 56 |
| `trip_type.round_trip` | 642 | 84 | 179 |
