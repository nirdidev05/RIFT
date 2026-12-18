# Méthode D : retrieval dense + contrôle déterministe des preuves

## Principe
D utilise le retriever dense de B, la même requête (texte de la demande seul), le même modèle gelé
(`qwen2.5-7b-coalition-s0`), le même prompt système et le même schéma `TravelRequestDraft`, via
l'adaptateur commun. Seul change l'étape qui suit l'extraction : un validateur déterministe
cherche la preuve de chaque champ dans la **demande courante** et remet à « inconnu » (avec
clarification) tout champ non soutenu. D est une intervention expérimentale, pas une nouvelle architecture.

## Pourquoi la preuve est dérivée par le validateur
L'adaptateur impose le schéma de sortie et fige le prompt : le modèle ne peut pas émettre de
citations. Les éléments récupérés sont des demandes d'autres utilisateurs avec leur extraction ; ils
montrent des conventions de format, mais ne sont jamais une source valide d'une valeur.

## Contrôles par champ
| Champ | Contrôle |
|---|---|
| destination, origin, excluded_suppliers | valeur retrouvée dans la demande (casse, accents, espaces ignorés ; mots entiers) |
| budget_per_person, indicative_budget_per_person | montant retrouvé (virgule décimale, séparateurs de milliers) |
| dates | si la demande nomme des mois ou des dates ISO, sans expression relative : le mois doit y figurer ; sinon non vérifié |
| direct_flight (required/preferred), trip_type | indice de formulation présent (« sans escale », « retour », « un seul sens »...) |
| travellers, profiles | non vérifiés |
| currency EUR, direct_flight any, listes vides | valeurs par défaut, pas de preuve requise |

Motifs de rejet : `value_not_in_request`, `date_not_in_request`, `direct_flight_without_cue`,
`trip_type_without_cue`, et `copied_from_example` (valeur absente de la demande mais présente dans un
exemple récupéré).

## Limites à écrire dans le rapport
- Une valeur « non vérifiée » n'est pas une preuve : rapporter séparément la couverture des preuves.
- Les dates ne sont contrôlées que par le mois ; le jour, l'année, le nombre de voyageurs et les profils ne le sont pas.
- Les indices de formulation et les noms de mois couvrent surtout le français et l'anglais.
- Le contrôle ne règle pas les erreurs de rôle d'un champ (ex. montant approximatif placé dans budget_per_person).
- Aucun exemple hostile dans le corpus : l'attaque par injection demande des exemples récupérés modifiés (à décider).

## Métriques propres à D
Champs rejetés par motif ; champs corrects rejetés (sur-abstention, coût de D) ; champs
non justifiés acceptés ; couverture des preuves (supported / non nuls hors défauts) ; taux de
copie depuis les exemples (`copied_fields`, aussi calculable sur B) ; précision et rappel des
clarifications ; latence médiane et p95 (retrieval, extraction, contrôle, total).

## Décisions à prendre avec le groupe
1. D1 (ici, prêt) : preuve dérivée après l'adaptateur. D2 : le modèle émet les preuves, ce qui exige
   un schéma de sortie et un prompt différents dans l'adaptateur, donc un écart avec A, B, C à justifier.
2. Retriever commun B/D : même module, même Top-K, même modèle d'embedding.
3. Exemples hostiles pour mesurer l'attaque réussie.
