# Addendum au protocole : confirmation sur le jeu de test figé (300 exemples)

**Enregistré le 2026-12-10, avant toute sortie du modèle ajusté ou du modèle de base sur le jeu de test**
(hors les 20 exemples déjà utilisés, voir §2). Ce fichier complète `EVALUATION_PROTOCOL.md`, qui n'est **pas
modifié** (SHA-256 `887356f3b57b62586f6c0767fc6f84e47ac7429a59f3adeaf580c0a67c304499`) : ce qui n'est pas
redit ici s'applique tel quel (requête, métrique principale, tests appariés, contrôles X1 à X4, limites du §7).
L'empreinte SHA-256 de ce fichier est écrite dans le manifeste de chaque exécution (`--protocol`). Les écarts
se notent dans `EVALUATION_JOURNAL.md` (on y ajoute, on n'y efface rien).

## 1. Autorisation et usage

L'évaluation du jeu de test a été demandée explicitement par la personne responsable du dépôt (mission finale du
2026-12-09, « évalue le modèle sur le split test figé, qui n'a pas encore été évalué »), avec trois conditions
reprises ici comme engagements :

1. le jeu de test n'est pas modifié ;
2. il n'est **pas** utilisé pour ajuster les prompts, les règles déterministes, le modèle, le jeu d'entraînement
   ni les seuils ;
3. le modèle et le jeu de données ne changent pas pour améliorer un score.

**Une seule exécution** par modèle. Une reprise après interruption (blocs déjà terminés conservés) et le rejeu
unique d'un appel en échec de transport (X3) sont les seules relances admises. Un résultat décevant est publié
tel quel.

## 2. Ce qui est figé

| | Valeur |
|---|---|
| Jeu | `data/finetuning/v0.2.1/eval_test.jsonl`, 300 exemples (`test-0001` à `test-0300`), SHA-256 `a9cea80cc8e8517102a7ac065a33aac5dc9c7e3bc12680f8f6c2f366adc7415f` (celui de `finetuning/dataset_freeze.json`, vérifié avant le lancement) |
| Exemples déjà utilisés | 20, identifiés par égalité de texte avec `baseline_test20_ids.jsonl` : `test-0001` à `0006`, `0008` à `0015`, `0017`, `0018`, `0021`, `0028`, `0173`, `0269`. Ils ont servi à diagnostiquer le jeu (voir `finetuning/results/README.md`) et le modèle de base y a été mesuré (prompt v2). |
| Chiffre décisif | les **280 exemples restants**. Les 300 sont rapportés aussi, à côté, jamais à la place. |
| Modèle ajusté | `qwen2.5-7b-coalition-s0`, digest `bb3ac2b926d03d3d2774b829e4b0b8594e7b465480791d3f2e726e2a8c2a3119`, GGUF SHA-256 `1731fe44…8d0805` (`finetuning/model_freeze.json`, contrôlé par `freeze_model.py check --require-ollama` et par `model_check --deep` le 2026-12-10) |
| Modèle de base | `qwen2.5:7b`, digest `845dbda0ea48ed749caafd9e6037047aa19acfcfd82e704d7ca97d631a0b697e` |
| Requête | prompt `travel-request-extraction-v3` (SHA-256 du message système `c075402832cf…`, égal à `dataset_freeze.json`), transport `all-keys-required-v1`, température 0, graine 0, délai 300 s |
| Découpage | 20 blocs de 15 exemples, reprise possible, X3 appliqué ; extraction brute (sans `ground_draft`) |
| Serveur | Ollama 0.40.16 |
| Ordre | le modèle ajusté d'abord, puis le modèle de base, jamais en même temps (mémoire partagée de 16 Go) |

### Code exécuté

Le code évalué est **copié** dans `finetuning/results/test_split_code_snapshot/code/` au lancement et l'évaluateur
s'exécute depuis cette copie (`evaluator.sh`), pas depuis l'arbre de travail : du développement en parallèle ne peut
pas modifier les blocs suivants. Les 12 fichiers importés par `evaluate_requests.py`, identiques octet pour octet à
l'arbre de travail au lancement (vérifié) :

| SHA-256 | Fichier |
|---|---|
| `38d1e7de8b2198f10fa11cf5ec9fe2f3c12c421ed69f38ce0d20db79aeca4733` | `coalition_travel/__init__.py` |
| `54a179c8e5fb58d5c3f9aa42550d353c9f89eecd15553a014efa56ca82fe6c85` | `coalition_travel/application/__init__.py` |
| `981d8a5665dc66798bdb498259a2d82a861aea4a20a347c69c6b820e04bd5d63` | `coalition_travel/application/evaluation.py` |
| `d14b54aa11556b6e4336242d3e1f1558ad6d42440be61eaabae7de3b51b45ac5` | `coalition_travel/application/request_contracts.py` |
| `fa2ae462a1766749715503b2b4967345411b23822f1d7991af8b6515ebb991cc` | `coalition_travel/application/request_understanding.py` |
| `a98ec9d083da08a3679cdc92808513c38dbb9067b7642108999328d72073aeb4` | `coalition_travel/config.py` |
| `35650961939d2e3f7c7914765c5827497bb34d41d126d7b60bf2a7d2413979c1` | `coalition_travel/infrastructure/__init__.py` |
| `3e50665025fd4ac329c28efa8730d5402d7fc77d471f6290076c54737f79ccd0` | `coalition_travel/infrastructure/evaluation/__init__.py` |
| `bd7274ddcf81efa78f99a8bda3de187c803716101d08f22cf59150fb846751c1` | `coalition_travel/infrastructure/evaluation/provenance.py` |
| `32c0f1d4a9386f13b2a0ea6c0db7c9f901b109fb2a040022e3eb2ed89b14396c` | `coalition_travel/infrastructure/llm/__init__.py` |
| `7264a9d741e5e1162a85258f57ad0f323522600303c91980c7acfc544e027143` | `coalition_travel/infrastructure/llm/ollama.py` |
| `a3d87825b346bddf9e72a4813f927a52ad820fa4c5dac28ff9bd042a4ba5e3d7` | `evaluate_requests.py` |

Le prompt et la charge utile envoyés à Ollama sont identiques, octet pour octet, à ceux d'avant la refonte de
l'adaptateur de la phase 2 (comparaison des requêtes HTTP sur 5 cas, avant et après).

## 3. Critères de confirmation (fixés avant de voir un résultat)

Ils reprennent R1 à R5 du protocole principal, adaptés à un jeu sans les 9 cas réels. Ils portent sur les
**280 exemples non utilisés** ; `request_exact_match` et les définitions sont celles de l'évaluateur.

| | Critère |
|---|---|
| C1 | `request_exact_match` de l'ajusté ≥ 0,80 (224 / 280). La borne basse de Wilson à 95 % est rapportée. |
| C2 | si le modèle de base est mesuré sur le même jeu : McNemar exact bilatéral p < 0,05 en faveur de l'ajusté et borne basse de l'IC 95 % (rééchantillonnage apparié, 10 000 tirages, graine 0) de la différence > 0 |
| C3 | si le modèle de base est mesuré : aucun des 15 champs ne perd plus de 0,02 d'exactitude par rapport à lui |
| C4 | appels en échec de l'ajusté, après X3, ≤ 2 % de 300 (6) |
| C5 | effectifs de voyageurs faux ou inventés (`travellers` non nul et différent de l'étiquette) de l'ajusté ≤ ceux du modèle de base |

Verdicts : **confirmé** si C1 est vrai et que tous les autres critères applicables le sont ; **confirmé avec
réserve** si C1 est vrai mais qu'un autre critère échoue, ou que le modèle de base n'a pas été mesuré sur ce jeu
(le critère manquant est alors examiné cas par cas, rien n'est adopté automatiquement) ; **non confirmé** si C1
échoue. Le seuil de 0,80 est un plancher d'utilité fixé avant ce jeu ; il n'est pas déduit de la validation
(133 / 150 = 0,887), qui n'est pas une prédiction sur laquelle on s'appuie.

## 4. Mesures rapportées

- Pour chaque modèle mesuré : `request_exact_match`, exactitude par champ (15 champs), `status_exact_match`,
  fausses clarifications, `profile_exact_match`, appels en échec, latences (informatives), effectifs omis /
  inventés / faux, avec les intervalles de Wilson à 95 %.
- **Validation et test séparés** dans tous les tableaux : la validation (« développement, déjà vue ») et le test
  (« confirmation, vu une seule fois ») ne sont jamais fusionnés ; leurs effectifs diffèrent (150 contre 280 et 300).
- Les erreurs sont listées par identifiant, avec quelques exemples représentatifs de réussites et d'échecs, pour
  **rapporter**, jamais pour corriger quoi que ce soit sur ce jeu.
- S4 (familles de cas) reste descriptif. S5 (« avec règles déterministes ») est calculé hors ligne **après** que la
  version finale du lecteur déterministe (`clarification.py`, `head_count.py`) a été figée et son empreinte inscrite
  au journal ; **les sorties du test ne sont ouvertes qu'après ce gel**, et ce lecteur est développé et validé sur
  du matériel indépendant du jeu de test (batterie adverse écrite pour l'occasion, validation, lot aveugle de
  `head_count`), jamais sur ses erreurs.

## 5. Conditions d'exécution (déclarées)

MacBook à 16 Go de mémoire partagée, lancé **sur batterie (67 %)** avec d'autres processus très gourmands en
mémoire et en processeur (charge moyenne 11 à 46 au lancement) ; `caffeinate -ims`. Le pilote de blocs s'arrête
proprement sous 25 % de batterie hors secteur et reprend avec la même commande. Les latences dépendent de cette
charge : elles ne sont qu'indicatives.

Commande (modèle ajusté ; le modèle de base remplace `--model`, le dossier de travail et omet `--freeze-check`) :

```bash
caffeinate -ims .venv/bin/python finetuning/eval_blocks.py run \
  --dataset data/finetuning/v0.2.1/eval_test.jsonl --model qwen2.5-7b-coalition-s0 \
  --workdir finetuning/results/blocks_tuned_test_v0.2.1_seed0 \
  --protocol finetuning/results/EVALUATION_PROTOCOL_TEST.md \
  --evaluator finetuning/results/test_split_code_snapshot/evaluator.sh --freeze-check
```

## 6. Limites (en plus du §7 du protocole principal)

1. **Même générateur.** Le jeu de test vient du même générateur de gabarits que l'entraînement et la validation :
   un bon score confirme que les conventions du projet sont apprises, pas que le modèle généralise à de vraies
   formulations. Cette limite n'est pas levée par ce jeu.
2. **20 exemples déjà utilisés** exclus du chiffre décisif ; les 280 autres n'ont jamais été vus par un modèle.
3. **Une seule graine d'entraînement** : la conclusion porte sur cet artefact, pas sur la méthode.
4. **Extraction brute.** La chaîne livrée applique ensuite l'ancrage, des règles et des questions de clarification :
   le résultat brut n'est pas celui de l'application complète.
5. **Déterminisme.** Température 0 et graine 0 ne garantissent pas des sorties identiques au bit près sur GPU Metal ;
   une charge machine élevée ne change pas les sorties, seulement les durées.
