# CoalitionTravel : jeu de fine-tuning de l'extraction, v0.2.1

**Statut : BROUILLON synthétique, vérifié par machine, non relu par un humain.**
Version 0.2.1 (remplace la 0.2.0) : les exemples dont la phrase ne donnait que l'effectif d'un sous-groupe (« 2 d'entre nous », « l'un de nous ») disent maintenant aussi le nombre total de voyageurs : en 0.2.0 l'étiquette portait un total (et l'effectif du reste du groupe) que le texte n'écrivait jamais, donc un nombre inventé. Seuls ces textes sont régénérés (train 19, validation 3, test 4) ; toutes les étiquettes et tous les autres exemples sont identiques à l'octet près. Nouveau contrôle : avec des profils, le texte doit écrire le total ou l'effectif de chaque groupe.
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
python finetuning/build_dataset.py            # écrit data/finetuning/v0.2.1/
python finetuning/build_dataset.py --check    # reconstruit en mémoire, rejoue tous les contrôles
```

## Empreintes

- `ANNOTATION_GUIDE.md` : `966eeb5e9701dc649e9bf882368975908d08af587b54aadd6ec8fd1fdc7487c4`
- `POLICIES.md` : `02aa60436ea21c6e4d23f0152a1aa9ae1f1891bc4c905c46b921c077bb0bfb10`
- `audit_dataset.csv` : `dfff4030579e8d5bfce39dbba0a2b5a3ba74101eee19797bf32004056170a865`
- `audit_dataset.jsonl` : `89a7975ae94e94ee156f82207de0585819438fd3abb2d2411677158d92eee2f0`
- `coverage_matrix.md` : `a232631fa555f6eaa7e9cc8e9ed7b725c5b098c4c3cbf0ce65a53269821387d3`
- `eval_test.jsonl` : `a9cea80cc8e8517102a7ac065a33aac5dc9c7e3bc12680f8f6c2f366adc7415f`
- `eval_test_no_policy.jsonl` : `a023de678784162ab8f80fb93c1b04c73d263329c986f84d14f5e0608713cc0e`
- `eval_validation.jsonl` : `d35f46fcc11bdfa8964ad79e1a39be1ab52452751f452cac22a724021f4c7804`
- `quality_report.json` : `008b682d7191c73869a483804d3086b39d439b96782c8b5ac4ccd12f33805245`
- `regression_real_failures.jsonl` : `f54d1eb489b001cb138a9fecd246240f50d1782fadebd72dc082799c8410bf00`
- `regression_real_failures.messages.jsonl` : `8686088db0885d6a1b1c06c66bcfb59f7593e12ae33ce1d622c962dba7c320ae`
- `test.jsonl` : `dcb3c2c509ae312fe1dac559a0970aacf464db808f23a5ed9034e2ebd65ab3f8`
- `train.jsonl` : `7172631133e4546a6ac5278dfc194cb88cb360cd0719e31beb2877ecece0549d`
- `train_no_policy.jsonl` : `7e47867e90bd533c85ea8b9f6b4afc38c50d04577e324d3b110a428cc09de47e`
- `validation.jsonl` : `916005dca8d52937e4d592985409ab90221c86269f89d32381f5ad7298031681`
- `validation_no_policy.jsonl` : `e8398727c9b3824fd3c3e9ef206f514ad22f781ad41f171d8068d5f8e8ec3c45`
