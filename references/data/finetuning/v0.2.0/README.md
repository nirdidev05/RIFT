# CoalitionTravel : jeu de fine-tuning de l'extraction, v0.2.0

**Statut : BROUILLON synthétique, vérifié par machine, non relu par un humain.**
Verrou d'entraînement : **21 décision(s) acceptée(s), 0 en attente
→ PRÊT** (registre : `POLICIES.md`,
décisions : `finetuning/policy_decisions.json`).

| Fichier | Rôle |
|---|---|
| `train.jsonl`, `validation.jsonl`, `test.jsonl` | `{"messages": [system, user, assistant]}`, au format exact de l'inférence de production |
| `eval_validation.jsonl`, `eval_test.jsonl` | mêmes exemples au format de `coalition-travel-eval` (expériences A à D) |
| `*_no_policy.jsonl` | repli : les exemples qui ne dépendent d'aucune décision de `POLICIES.md` (915 / 108 / 214) |
| `regression_real_failures.jsonl` | 9 phrases réelles qui ont fait échouer le modèle ; **jamais** dans l'entraînement |
| `audit_dataset.jsonl` / `.csv` | texte, étiquette, statut de validation, étiquettes de cas, politiques et explication de chaque exemple |
| `ANNOTATION_GUIDE.md` | les règles expliquées, avec un exemple chacune |
| `POLICIES.md` | les décisions à valider |
| `coverage_matrix.md` | couverture de chaque règle et de chaque valeur de champ |
| `quality_report.json` | contrôles automatiques et test de mutation |
| `manifest.json` | provenance, empreintes, limites |

Tailles : train 1250, validation 150, test 300
(5 catégories : voyageurs, dates, profils, lieux_budgets, ambigu ; 250 / 30 / 60 par catégorie).
Langues : {"train": {"fr": 1056, "en": 194}, "validation": {"fr": 130, "en": 20}, "test": {"fr": 259, "en": 41}}.

## Format

Le message `system` et le message `user` sont **capturés depuis l'adaptateur Ollama réel**
(prompt `travel-request-extraction-v3`, empreinte `c075402832cf6e86…`) et revérifiés exemple par
exemple. Le message `assistant` est le JSON compact avec toutes les clés, dans l'ordre du
schéma de transport. Entraîner sur ce format garantit que le modèle voit à l'entraînement ce
qu'il verra en production.

## Reconstruire et vérifier

```bash
source .venv/bin/activate
python finetuning/build_dataset.py            # écrit data/finetuning/v0.2.0/
python finetuning/build_dataset.py --check    # reconstruit en mémoire, rejoue tous les contrôles
```

## Empreintes

- `ANNOTATION_GUIDE.md` : `00297c34806841c2e141964e0497308b4d427615e7456260e5a8f30dab60ae6f`
- `POLICIES.md` : `02aa60436ea21c6e4d23f0152a1aa9ae1f1891bc4c905c46b921c077bb0bfb10`
- `audit_dataset.csv` : `9783d2c8d25d9f03a372b803e93c12bea172d112101f337190acb4e89eaec2ed`
- `audit_dataset.jsonl` : `a4e880dbd6e5054cbf492708e6dfa19b14ea7a0f77447fd75152ebcf6eadf8ed`
- `coverage_matrix.md` : `937f8231f918dba9d88a1252d2e596b1c288c1243fa9df8bd3337b9fb50ef3bd`
- `eval_test.jsonl` : `e3e0a7be57d53c1c0835ce3321d90ea70467cc407f8a7eaf2811a7c18712c041`
- `eval_test_no_policy.jsonl` : `850f9128973356931de706444e086bdd7ab5d30427cc4ec942699b1124efefa9`
- `eval_validation.jsonl` : `552343a7056f030743e700d767a9c50b4a690955dc90639084976c1a19658316`
- `quality_report.json` : `46b900a5ffdbf0e21907493a719a1b93b3c71e391b21e1014febc9b6c5d3fb80`
- `regression_real_failures.jsonl` : `f54d1eb489b001cb138a9fecd246240f50d1782fadebd72dc082799c8410bf00`
- `regression_real_failures.messages.jsonl` : `8686088db0885d6a1b1c06c66bcfb59f7593e12ae33ce1d622c962dba7c320ae`
- `test.jsonl` : `babf4523b4427bb148a3b0d1ac6e99ab2a9aaea9c6fd70590eaebb37e6446be2`
- `train.jsonl` : `e626a403fd81d8558226ad7b3943f258169fea247bb17f3485ddf5e3cf843c53`
- `train_no_policy.jsonl` : `652a533ff396747686552df20fb79328bb9c093572db7e637198b17f73ef0096`
- `validation.jsonl` : `04d876e49cc729b8acc89091d588e127094dcefd55bda93fb0f8e2061aad5bea`
- `validation_no_policy.jsonl` : `9702a5bbc1ed5a229e5b9fd3a4f31288d89e260d9d7b01fe31644b05411c79a7`
