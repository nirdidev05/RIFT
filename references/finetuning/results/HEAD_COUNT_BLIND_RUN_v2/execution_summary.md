# Résumé descriptif de l'exécution : lot aveugle HEAD_COUNT v2 (aucune comparaison avec le référentiel)

## A. Intégrité de l'expérience

- statut final : completed (tous les cas exécutés une fois, dans l'ordre, sans erreur propre à un cas)
- cas prévus : 60 ; cas archivés : 60 ; une fois chacun, dans l'ordre du fichier : True
- erreurs propres à des cas (archivées, le lot a continué) : 0 
- erreur interne de l'orchestrateur (arrête le lot) : aucune
- aucune lecture à ambiguïté non exclue n'a été acceptée : True
- structure et cohérence de chacune des entrées archivées conformes : True
- empreintes du code figé, des entrées, de l'orchestrateur (source et copie archivée), ensemble des modules chargés (égalité stricte) et fichier des sorties brutes identiques à ce qui était attendu : True
- aucune relance : le marqueur extérieur et le verrou `LAUNCH_LOCK.json` ont été créés avant le premier appel, vérifiés avant chaque cas et après le dernier, et ne sont pas supprimés
- marqueur extérieur et verrou intacts à l'ouverture de l'archive et juste avant sa clôture : True

## B. Comportement observé (sorties du lecteur seulement)

- cas par mode : {'request': 58, 'answer': 2}
- provenance `explicit` : 16 ; `derived` : 10 ; autre valeur renvoyée : aucune
- provenance non applicable (aucun total renvoyé, donc aucune provenance calculée) : 34
- provenance `model_only` : non_applicable (aucun total proposé par un modèle n'est fourni au composant testé)
- décisions dérivées : {'accepted_from_text': 26, 'clarification_needed': 34} (règle : no total read -> clarification_needed; total read and ambiguous is False -> accepted_from_text; total read but ambiguous is not False -> clarification_needed, its reading and provenance still recorded (the loop would ask 'Combien de personnes voyagent ?'))
- raisons de décision : {'total_read': 26, 'no_total': 34}
- abstentions avec indicateur d'ambiguïté (lectures concurrentes, aucun total) : 24
- abstentions sans ambiguïté signalée (rien lu) : 10
- total lu mais ambiguïté non exclue (provenance enregistrée, non accepté) : 0
- erreurs propres à des cas, archivées : 0, par nature : aucune
- erreur interne de l'orchestrateur (arrête le lot) : aucune
- lignes brutes illisibles : 0
- durée de l'appel au lecteur par cas (ms) : médiane 0.136, maximum 1.974
- durée totale de traitement par cas (ms) : médiane 0.161, maximum 1.997
- champs non applicables, consignés comme tels : profils, sortie de modèle, total proposé par un modèle, provenance `model_only`, texte de la question de clarification, code de sortie par cas

## C. Cas à examiner après ouverture du référentiel (choisis d'après les sorties, sans deviner les réponses attendues)

- erreurs propres à des cas : aucune
- lectures ambiguës : ['HC2-011', 'HC2-013', 'HC2-017', 'HC2-022', 'HC2-025', 'HC2-029', 'HC2-030', 'HC2-031', 'HC2-033', 'HC2-035', 'HC2-037', 'HC2-039', 'HC2-040', 'HC2-041', 'HC2-042', 'HC2-043', 'HC2-044', 'HC2-046', 'HC2-047', 'HC2-049', 'HC2-050', 'HC2-052', 'HC2-054', 'HC2-058']
- abstentions silencieuses : ['HC2-007', 'HC2-014', 'HC2-020', 'HC2-023', 'HC2-028', 'HC2-032', 'HC2-034', 'HC2-051', 'HC2-053', 'HC2-056']
- total lu mais non accepté, ambiguïté non exclue : aucun
- totaux lus par déduction (`derived`) : ['HC2-002', 'HC2-003', 'HC2-006', 'HC2-009', 'HC2-010', 'HC2-012', 'HC2-016', 'HC2-019', 'HC2-038', 'HC2-060']
- cas en mode `answer` : ['HC2-059', 'HC2-060']

## D. Limites

- les cas sont adversariaux et ont été conçus pendant le développement par un modèle ;
- leur passage ne démontre pas une généralisation à des demandes réelles inédites ;
- le lot n'est pas un benchmark indépendant ;
- aucune conclusion sur l'exactitude ne peut être tirée avant la comparaison ultérieure au référentiel ;
- seul le lecteur déterministe est évalué : la provenance `model_only` et les profils ne sont pas exercés ;
- les 2 cas `answer` (HC2-059, HC2-060) exercent `read_total(text, answer=True)`, le mode de lecture des réponses où un nombre isolé est autorisé (`bare_number_allowed=True` en production) ; ils ne couvrent pas les autres configurations de `bare_number_allowed` en production.
