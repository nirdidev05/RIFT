# Intégration d'équipe RIFT — état au 19 décembre 2026

Base : `main` au commit `5fe19eb`. Travail de la condition C : branche locale `feat/condition-c-hybrid`, **non poussée**.
Branches distantes examinées en lecture seule, non modifiées et **non intégrées à `main`** : B `feat/dense-retrieval-b`
(`8981531`), D `d-guarded-retrieval` (`f6a5a69`). Tout le code de C est **reconstruit**.

## 1. Composant Dense canonique

`scripts/dense_retriever.py` : `load_shared_dense_retriever()` puis `retriever.retrieve(query_text)`, qui renvoie des
`DenseResult(example_id, query_text, score, rank)`. Paramètres gelés : `intfloat/multilingual-e5-base` révision
`d128750597153bb5987e10b1c3493a34e5a4502a`, préfixes `query: ` / `passage: `, moyenne masquée, L2, cosinus exact, CPU/FP32,
512 tokens sans troncature, Top 20, égalités par `example_id` croissant. Les embeddings du corpus sont calculés une fois par
instance. **B, C et D importent ce module ; personne n'écrit une autre implémentation E5.**

*(Constat historique du 19 décembre 2026, avant l'intégration de B décrite au § 6 : le module de B ne contient plus de Dense propre ni de packer.)* Écart alors constaté : B avait son propre `scripts/dense_retrieval.py` (E5 + index `.npz` + packer) et D un `rift_d/retriever.py` provisoire
(embeddings Ollama, Python pur). Tant qu'une parité n'est pas démontrée, ces deux modules ne sont pas équivalents au Dense de
référence. Procédure de parité : mêmes requêtes, même machine, mêmes versions (`requirements-runtime.lock`), même corpus ; les
identifiants et les rangs doivent être identiques et les scores et embeddings doivent respecter les tolérances du protocole
(≤ 1e-6) ; documenter toute différence d'environnement avant de conclure.

## 2. Contrat du packer commun (`scripts/demo_packer.py`)

```python
packed = pack_demonstrations(ranked, candidate_texts=..., gold_source=..., token_counter=...,
                             max_demos=5, max_tokens=2000)
```

* `ranked` : séquence **déjà classée** d'objets ayant `.example_id` (`DenseResult`, `FusedCandidate`...). L'ordre reçu n'est jamais modifié.
* Au plus 5 démonstrations ; budget global 2 000 tokens ; démonstrations complètes uniquement ; une démonstration qui ne tient pas
  est sautée et le candidat suivant est essayé ; arrêt à 5 acceptées ou en fin de liste.
* Le budget porte sur la **concaténation exacte** des blocs (retour à la ligne compris), jamais sur une somme de comptes.
* Le gold n'est demandé à `gold_source.get(example_id)` qu'**après** le classement, pour les seuls candidats visités.
  `FrozenCorpusGoldStore` le décode paresseusement depuis le corpus vérifié par SHA-256.
* Sérialisation : celle de l'adaptateur (clés `example_id`, `query_text`, `gold_output` ; `ensure_ascii=False` ; séparateurs
  compacts ; balises neutralisées par la fonction de l'adaptateur ; chevrons échappés ; `\n` par bloc).
  `assert_matches_adapter_prompt(packed, query_text, reference_date)` prouve que le texte compté est identique à celui envoyé.
* Compteur : `scripts/gguf_token_counter.py` (`GGUFTokenCounter`), vocabulaire du GGUF gelé via `llama-tokenize` b12177,
  `add_special=False`, `parse_special=False`. Installation : `python3 scripts/setup_gguf_tokenizer.py`. Aucune approximation de
  remplacement : tout écart d'identité lève une erreur.
* Résultat `PackedDemos` : `demonstrations`, `accepted_ids`, `skipped_ids`, `token_count`, `concatenated_text`, plus `decisions` et `block_sha256`.

## 3. Compatibilité attendue avec B

*(Section historique, écrite avant l'intégration : elle décrit la branche de B lue à `8981531`. L'intégration réalisée est décrite au § 6 ; le tableau ci-dessous donne la correspondance entre les anciens noms de B et les composants communs.)*

Équivalence constatée sur le code de la branche B lu à `8981531` (script de comparaison jetable, non versionné) : sérialisation
identique sur les 1 250 exemples du corpus ; `accepted_ids`, `skipped_ids`, `concatenated_text`, `token_count` et
`demonstrations` identiques sur 300 classements aléatoires (budgets de 0 à 2 000, dont 91 essais avec candidat sauté).

| B | Module commun |
|---|---|
| `serialize_demo`, `pack_demonstrations`, `PackedResult`, `TokenCounter`, `GoldStore` | `serialize_demo`, `pack_demonstrations`, `PackedDemos`, `TokenCounter`, `GoldSource` |
| paramètre `gold_store` | paramètre `gold_source` (tout objet ayant `.get(example_id)`) |
| attributs du résultat | mêmes noms ; ajouts `decisions` et `block_sha256` |
| compteur à fournir (non branché) | `GGUFTokenCounter` |

Pour B (recommandation d'alors) : remplacer ses imports de packer par `scripts.demo_packer`, brancher `GGUFTokenCounter`, et soit importer le Dense
partagé, soit démontrer la parité du sien (§ 1). `run_condition_b` n'a pas à changer. *(Fait depuis, avec une exception : `run_condition_b` a changé de signature, car il est remplacé par `ConditionBPipeline`, voir § 6.)*

## 4. Migration de D

D appelle `index.search(query, k) -> [(record, score)]`. `scripts/dense_compat.py` fournit cette interface au-dessus du Dense partagé :

```python
from scripts.dense_retriever import load_shared_dense_retriever
from scripts.dense_compat import SharedDenseSearchAdapter

index = SharedDenseSearchAdapter(load_shared_dense_retriever(), records_by_id)  # records_by_id : corpus de D par example_id
record = run_d(request, reference_date=..., index=index, k=5, adapter=adapter, experiment_id=..., query_id=...)
```

L'adaptateur ne classe, ne filtre et ne note rien (`k` ≤ 20, `query_text` des enregistrements vérifié contre le corpus partagé).
Le Guard, `guard.py` et le contrat `raw_output` / `guarded_output` restent **exclusivement dans D**. Restent à faire côté D :
(1) fusionner ou rebaser sur `main` (sa branche part de `d541b6b`, qui n'a pas `scripts/dense_retriever.py`) ; (2) passer la liste
classée par le packer commun au lieu de transmettre `k` démonstrations brutes ; (3) mesurer le Guard sur la validation sans
toucher au test (voir le message de cadrage de D).

## 5. Reste à intégrer entre les branches

1. Choisir et fusionner **un seul** Dense (celui de `main`) ; supprimer ou prouver équivalent le module de B ; remplacer le retriever de D.
2. B et D : packer et compteur communs (§ 2). D n'a pas de packer.
3. **Version d'Ollama et digest** : la machine de B exécute Ollama 0.40.24 (digest `41df9729…`) alors que le protocole épingle
   0.40.16 et `bb3ac2b9…` ; l'adaptateur refuse cet écart. Les résultats de machines différentes ne se combinent que si la version et le
   digest sont alignés. Le digest d'enregistrement reproduit par `setup_model.sh register` n'a jamais été vérifié (README : « non testé »).
4. **CRLF** : sous Windows, `core.autocrlf=true` change le fichier du corpus (1 012 300 octets) et donc son hash. Recommandation, à
   valider avant tout commit : `.gitattributes` avec `*.jsonl text eol=lf`.
5. Le GGUF (4,68 Go) n'a pas d'URL publique ; GitHub Releases limite chaque fichier à moins de 2 GiB.
6. Parité numérique multi-machines des embeddings (non faite).
7. Les diagnostics E5 et GGUF des phases 2.3.4 à 2.3.6.1 n'existent que dans l'ancien dossier de travail ; seul le fichier
   `requirements-runtime.lock` a été copié ici (identique octet pour octet).
8. Évaluation : mêmes requêtes et même scorer pour A à D. Validation (150) pour régler ou diagnostiquer ; test (300) lu une seule
   fois, après stabilisation. Le test de CoalitionTravel a déjà été partiellement consommé (16 blocs sur 20) lors de l'évaluation du
   modèle : à déclarer dans le rapport.

## 6. Mise à jour du 20 décembre 2026 : condition B intégrée

- `main` distant est à `4e307fc` (fusion de la PR n° 1, condition C au commit `c4f6b96`) ; le durcissement `3485657` du runner de C n'y figure pas encore.
- La branche `integration/condition-b-dense` part de `3485657`, fusionne `origin/main` puis le travail de B (`feat/dense-retrieval-b`, `08ed20a`), puis l'aligne sur les composants communs : Dense partagé, `scripts/demo_packer.py`, `GGUFTokenCounter`, `FrozenCorpusGoldStore` (gold lu à la demande, SHA-256 vérifié), même adaptateur et mêmes paramètres gelés. Voir `B_IMPLEMENTATION.md`.
- Point 1 du § 5 : le module de B n'est plus un Dense concurrent (il n'en contient plus). Points 2 : B utilise désormais le packer et le compteur communs. Point 4 : `.gitattributes` est repris de B.
- Les points 3, 5, 6, 7 et 8 restent ouverts. En particulier aucune inférence réelle de B n'a été exécutée ; la machine de B devra aligner Ollama sur 0.40.16 et le digest `bb3ac2b9…` avant toute exécution officielle.
- Rien n'a été poussé ni fusionné dans `main`.
