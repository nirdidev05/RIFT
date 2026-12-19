# Préparation de la condition C — décisions et vérifications techniques

Statut : architecture fixée par le responsable du projet. **Implémentée le 19 décembre 2026 sous forme de code reconstruit** (BM25, RRF, packer commun, compteur GGUF, pipeline, runner) : voir l'addendum en fin de document. Les paramètres de ce document sont inchangés. Les sections « Audit », « Python 3.14 » et « Comptage des démos » décrivent l'état du 18 décembre 2026 ; leur statut réconcilié figure dans la note qui suit chacun de leurs titres.

## Décisions fixées par le responsable

| Point | Décision |
|---|---|
| Corpus | 1 250 exemples train gelés, corpus/data/annotated_examples_v0.2.1.jsonl, SHA-256 a12829c7a2edadc19730e8f0b71c9503c133f6c561b38bed77a9a7603c3ec42b. |
| Dense partagé B/C | intfloat/multilingual-e5-base, commit modèle et tokenizer d128750597153bb5987e10b1c3493a34e5a4502a; préfixes query: et passage: ; mean pooling masqué, normalisation L2, cosinus; plafond 512 tokens, sans troncature implicite. Similarité décroissante; égalités exactes départagées par example_id croissant. |
| BM25 C | rank_bm25.BM25Okapi, k1=1.5, b=0.75. N’inclure que les scores strictement positifs; aucun score positif donne une liste vide. Tri score décroissant, égalités par example_id croissant. |
| Top-K / RRF | Dense Top 20; BM25 jusqu’à 20 positifs. RRF sur leur union, k=60, rang 1-based, branche absente = 0; égalité RRF par example_id croissant. Aucun mélange direct des scores bruts. Aucun reranker. |
| Packing | B et C partagent le même packer : visiter les candidats dans l’ordre final; maximum 5 démos complètes; budget global maximal de 2 000 tokens; si un bloc complet ne rentre pas dans le budget restant, le sauter et essayer le suivant; ne jamais tronquer. |
| Gold | gold_output interdit pour indexation, embedding, filtrage, score, rang ou ordre des candidats. Après calcul complet du classement et gel de son ordre, le responsable autorise à résoudre le gold pour sérialiser et compter les blocs au packing. Sa longueur peut influer sur l’acceptation d’une démo dans le budget, mais jamais sur score, rang ni ordre du classement. |

## Faits vérifiés dans le checkout

Le JSONL est présent, fait 1 011 050 octets et son hash actuel correspond au hash gelé ci-dessus. Il n’a pas été modifié. scripts/experiment_adapter.py est indépendant du retrieval et accepte les démonstrations déjà sélectionnées. Aucune implémentation B, aucun index ou lockfile retrieval n’existe dans ce checkout; la compatibilité effective de B/C reste une dépendance d’intégration.

L’adaptateur sérialise chaque démo sous forme d’un objet JSON compact aux clés ordonnées example_id, query_text, gold_output, avec ensure_ascii=False, séparateurs (',', ':'), puis un saut de ligne. Il neutralise les balises <request> et <knowledge_context> présentes dans le texte de la démo, puis échappe les chevrons en séquences Unicode JSON. La section fixe Selected demonstrations (input/output examples; not additional travel requests):\n précède la concaténation. Selon le budget expérimental fixé, le comptage couvre les blocs complets concaténés (ID, clés, query neutralisée, gold, JSON escaping, ponctuation, séparateurs et newline par démo); le libellé de section, system prompt, date de référence et requête cible restent hors budget. Tokeniser la concaténation exacte, et non sommer des longueurs indépendantes, pour préserver les frontières de tokens.

Le manifeste model/model_manifest.json ne fixe pas la révision du tokenizer Qwen. Le GGUF est disponible localement, mais aucun binaire/liaison llama.cpp ni serveur Ollama n’a été utilisé dans cette phase.

## Spécification du tokenizer BM25 — fixée

La même fonction de prétraitement s’applique sans variante à chaque document du corpus et à chaque requête entrante, avant l’appel à BM25Okapi. Ordre normatif :

1. Normaliser toute la chaîne en Unicode NFKD.
2. Appliquer casefold().
3. Retirer tous les caractères dont la catégorie Unicode est exactement Mn.
4. Avant la tokenisation générale, détecter les dates numériques à trois composantes avec le motif Python Unicode `(?<!\d)\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}(?!\d)`. Les deux séparateurs peuvent être choisis indépendamment parmi tiret, barre oblique et point. Les composantes sont des chiffres décimaux Unicode (`\d`); aucune validation calendrier ni interprétation jour/mois/année n’est faite. Émettre chaque correspondance entière, séparateurs inclus, comme un seul token. Les frontières empêchent de prendre une partie d’une suite numérique plus longue.
5. Dans les intervalles non capturés par le motif date, émettre les séquences maximales contiguës dont chaque caractère a une catégorie Unicode commençant par L ou N (lettre ou nombre). Tout autre caractère sépare les tokens. Réunir les tokens de dates et les séquences restantes dans l’ordre original.
6. Ne supprimer aucun stopword; ne pas lemmatiser ni supprimer les nombres.

Ainsi, `31/12/2026`, `31-12-2026`, `31.12.2026` et les formes à séparateurs mixtes admises par le motif sont chacun un token, sans normaliser les séparateurs. Un texte comme `Réservation ABC123, hôtel!` donne des tokens de mots/nombres après accentuation NFKD puis retrait Mn; `ABC123` reste une séquence alphanumérique unique, tandis que la ponctuation délimite. Les mêmes fonctions et paramètres doivent être appelés côté documents et côté requêtes.

Tests requis :

- Accents français : `réservation` et `reservation` donnent des tokens identiques après pipeline; tester aussi les lettres accentuées majuscules.
- Casse : `PARIS`, `Paris` et `paris` sont équivalents.
- Dates : chaque séparateur `-`, `/`, `.` et un cas de séparateurs mixtes donne une composante date unique; tester longueurs aux bornes, composantes impossibles au calendrier (acceptées lexicalement), et suites numériques voisines refusées comme sous-match.
- Ponctuation : virgules, apostrophes, parenthèses, tirets hors date et ponctuation finale séparent les séquences selon catégories L/N.
- Identifiants : `PNR7A` et `AB1234` restent un token chacun; `AB-1234` produit deux tokens puisque le tiret non daté est séparateur.
- Parité d’entrée : un document et une requête contenant exactement la même chaîne donnent exactement la même séquence de tokens, y compris accents, date et ponctuation; tests par la fonction de prétraitement commune et par BM25Okapi.
- Stopwords : les mots fonctionnels demeurent dans les tokens.

## Dense : ordre et reproductibilité numérique

Le classement Dense trie la similarité cosinus décroissante. Une égalité est une égalité exacte des scores float32 effectivement comparés; alors seulement départager par example_id Unicode lexicographique croissant. Ne pas regrouper les scores proches par epsilon dans la fonction de classement. Le tie-break ne modifie pas les scores.

Contrat d’exécution à appliquer identiquement en B et C (exigences à valider en runtime avant le gel de l’implémentation) :

- Modèle et tokenizer : mêmes fichiers du commit E5 `d128750597153bb5987e10b1c3493a34e5a4502a`, dont l’empreinte des fichiers téléchargés sera inscrite au manifeste. Tokenizer fast épinglé à cette même révision; IDs tokenizer identiques attendus entre machines.
- Prétraitement : seules les chaînes prévues avec leurs préfixes exacts query: et passage: ; aucune autre normalisation spécifique à B ou C.
- Pooling : moyenne masquée des derniers états cachés, somme pondérée par attention_mask / somme du masque; exclure le padding.
- Dtype : poids, calcul de pooling, vecteurs finaux et scores en FP32; pas d’autocast ni de quantification.
- Device de référence recommandé : CPU uniquement, un seul thread intra-op et inter-op; aucun basculement automatique vers MPS/CUDA. Même version PyTorch/NumPy et même code dans les deux conditions. Si le responsable retient un autre device, il faut une nouvelle comparaison de parité documentée.
- Déterminisme : modèle en eval, inférence sans gradients, algorithmes déterministes activés; pas de dropout, opérations aléatoires ni dépendance à l’ordre d’itération des candidats. Tri final toujours avec le score puis example_id.
- Tolérances de contrôle entre exécutions/machines autorisées : token IDs strictement identiques; maximum de l’écart absolu par coordonnée d’embedding normalisé ≤1e-6; écart absolu maximum des cosinus ≤1e-6. Ces tolérances servent à comparer les sorties, pas à définir une égalité de classement. Les classements doivent également être identiques; toute inversion, même si les scores sont à l’intérieur de la tolérance, signale un échec de reproductibilité à investiguer.
- B et C doivent importer/utiliser la même fonction d’encodage et le même calcul de cosinus, avec le même manifeste, dtype, device, pooling, normalisation et règles de tri. C ne recalcule ni ne modifie les embeddings Dense.

Tests Dense requis : égalité exacte de cosinus départagée par ID croissant; scores proches mais inégaux restent triés par leur valeur, sans epsilon; répétition du même encodage stable dans l’environnement de référence; comparaison d’embeddings et cosinus conforme aux tolérances ci-dessus; ordre final identique. Un écart hors tolérance ou un classement différent bloque le partage d’index B/C.

Les versions exactes CPU BLAS/PyTorch, l’adoption du device CPU comme référence commune et l’atteignabilité des tolérances restent à confirmer par un smoke de reproductibilité autorisé; aucune validation numérique n’a été exécutée dans cette phase.

## Audit de longueur E5 — exécuté le 19 décembre 2026 (texte ci-dessous = état historique du 18)

> **Statut réconcilié.** L'audit (phase 2.3.4) a été exécuté avec la commande ci-dessous, au tokenizer épinglé : 1 250 enregistrements sur 1 250 tokenisés, minimum 6, maximum **127**, p50 58, p95 83,55, p99 98, **0 enregistrement au-dessus de 512** ; SHA-256 du corpus identique avant et après. Le rapport (`AUDIT_REPORT.md`, `length_audit.json`) existe dans l'ancien dossier de travail, **pas dans ce checkout**. Les phrases « statistiques inconnues » et « préflight bloquant » plus bas sont périmées.

Les statistiques demandées sont inconnues : nombre et pourcentage >512, maximum, p50, p95, p99 et IDs concernés. Le snapshot E5 et les modules tokenizer ne sont pas disponibles dans l’environnement; aucune installation ni récupération de tokenizer n’a été faite. Les statistiques ne doivent pas être estimées.

La carte E5 et les fichiers de configuration indiquent XLM-R, une longueur maximale de 512, BOS <s> et EOS </s>. L’audit doit compter exactement "passage: " + query_text, add_special_tokens=True, truncation=False; l’encodage doit comprendre les tokens spéciaux que ce tokenizer ajoute (attendus : BOS et EOS, à confirmer par num_special_tokens_to_add(pair=False) et special_tokens_map). Ce sont des réglages documentés, pas un décompte effectué.

### Commande reproductible dans un environnement autorisé

Avec Python 3.14 et transformers/tokenizers déjà installés, AutoTokenizer ci-dessous récupère seulement les fichiers tokenizer du commit exact, pas les poids E5. Le script vérifie le hash du corpus avant de lire les 1 250 lignes; aucun fichier source n’est modifié.

    import hashlib, json, math
    from pathlib import Path
    from transformers import AutoTokenizer

    path = Path("corpus/data/annotated_examples_v0.2.1.jsonl")
    expected = "a12829c7a2edadc19730e8f0b71c9503c133f6c561b38bed77a9a7603c3ec42b"
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == expected
    rows = [json.loads(line) for line in raw.splitlines()]
    assert len(rows) == 1250

    revision = "d128750597153bb5987e10b1c3493a34e5a4502a"
    tok = AutoTokenizer.from_pretrained(
        "intfloat/multilingual-e5-base", revision=revision,
        use_fast=True, trust_remote_code=False,
    )
    pairs = []
    for row in rows:
        ids = tok("passage: " + row["query_text"],
                  add_special_tokens=True, truncation=False)["input_ids"]
        pairs.append((row["example_id"], len(ids)))
    values = sorted(n for _, n in pairs)
    def percentile(p):
        h = (len(values)-1)*p   # quantile linéaire type 7
        lo, hi = math.floor(h), math.ceil(h)
        return values[lo] + (values[hi]-values[lo])*(h-lo)
    over = [(i, n) for i, n in pairs if n > 512]
    print(json.dumps({
        "revision": revision, "records": len(pairs),
        "tokenizer_class": type(tok).__name__,
        "model_max_length": tok.model_max_length,
        "special_tokens_map": tok.special_tokens_map,
        "special_tokens_added_to_empty_input": tok.num_special_tokens_to_add(pair=False),
        "over_512_count": len(over), "over_512_percent": 100*len(over)/len(pairs),
        "max": max(values), "p50": percentile(.50),
        "p95": percentile(.95), "p99": percentile(.99),
        "over_512_ids_and_lengths": over,
    }, ensure_ascii=False, indent=2))

Aucune sortie du script n’a été observée ici. Le préflight reste bloquant jusqu’à exécution et archivage de cette sortie. Il n’y a pas de politique d’exclusion ou de troncature choisie sans les mesures. Les requêtes cibles doivent être encodées avec query: et les mêmes règles; une cible >512 provoque une erreur explicite de B/C, sans troncature, transformation ou fallback silencieux.

## Python 3.14 et paquets — vérification de métadonnées, pas runtime

> **Statut réconcilié.** La validation runtime (phase 2.3.5) est passée : torch 2.16.0 (roue cp314 macOS ARM64), transformers 4.57.6 (retenu, pas de dépendance `kernels`), tokenizers 0.22.1, numpy 2.5.5 ; CPU/FP32, un thread, algorithmes déterministes ; deux chargements indépendants donnent des identifiants de tokens identiques et un écart d'embedding de 0 (tolérance 1e-6) ; erreur de norme maximale 5,96e-8 ; pic mémoire 1 828 716 544 octets. Le verrouillage par empreintes est versionné dans `results/diagnostic/e5_runtime_validation/requirements-runtime.lock` (copie identique octet pour octet) ; la branche lexicale ajoute `requirements-condition-c.txt` (`rank-bm25==0.2.2`). Le tableau de métadonnées ci-dessous reste historique.

Environnement observé précédemment : macOS 27, Apple M1/arm64, 16 GB mémoire unifiée, Python 3.15.2; les dépendances IA n’y sont pas installées. Python 3.14 est l’environnement de référence demandé. Aucun package n’a été installé ni importé en Python 3.14 et aucun smoke test n’a eu lieu.

Métadonnées PyPI consultées le 18-12-2026 :

| Version | Compatibilité déclarée / wheel constatée | Lecture |
|---|---|---|
| torch==2.16.0 | Wheel cp314-cp314-macosx_14_0_arm64 disponible. | Wheel macOS ARM64/Python 3.14 existe. Ne prouve pas l’import, Metal, ou les performances. |
| transformers==5.27.1 | Wheel universel; Requires-Python >=3.11, classifier Python 3.14. Requiert entre autres kernels>=0.19.1,<0.20, tokenizers>=0.23.1,<0.24, Hub >=2.4,<3, safetensors>=0.8. | Le wheel Transformers convient par tag, mais la release kernels vérifiée n’offre pas de wheel standard CPython 3.14/macOS ARM64 (seulement CPython 3.14t sur ce couple). L’installation binaire complète n’est pas établie; construire depuis source n’a pas été essayé. |
| transformers==4.57.6 | Wheel universel; Requires-Python >=3.9, sans classifier Python 3.14; dépendance tokenizers>=0.22.0,<=0.23.0. | Candidate pour éviter la dépendance kernels; autorisé par le Requires-Python mais pas explicitement classifié en 3.14. Compatibilité runtime non testée. |
| tokenizers==0.22.1 | Wheel cp39-abi3-macosx_11_0_arm64, Requires-Python >=3.9. | Tag abi3 compatible en principe avec CPython 3.14 standard et la contrainte Transformers 4.57.6. Aucun import effectué. |
| numpy==2.5.5 | Wheels cp314-cp314-macosx_11_0_arm64 et macosx_14_0_arm64 disponibles. | Artefact CPython 3.14 ARM64 existe; cohérence d’exécution avec Torch pas testée. |
| rank-bm25==0.2.2 | Wheel pur Python py3-none-any; entrée BM25Okapi pré-tokenisée. | Pas de binaire natif; exécution Python 3.14 non testée. |
| huggingface_hub==0.36.2, safetensors==0.8.0 | Hub wheel py3-none-any, Requires-Python >=3.8; Safetensors a un wheel cp310-abi3 macOS ARM64 et Requires-Python >=3.10. | Tags/métadonnées plausibles; Hub 0.36.2 respecte la contrainte de Transformers 4.57.6 (<1.0, >=0.34). Aucun import testé. |

Recommandation provisoire pour l’essai de résolution : torch==2.16.0, transformers==4.57.6, tokenizers==0.22.1, numpy==2.5.5, rank-bm25==0.2.2; laisser le résolveur déterminer puis verrouiller les transitives nécessaires (huggingface-hub==0.36.2, safetensors==0.8.0, packaging, regex, PyYAML, etc.). Ce choix de Transformers 4.57.6 demande validation du responsable car il remplace la candidate 5.27.1; il n’est pas une garantie de runtime. Ne pas ajouter Sentence-Transformers, FAISS, scikit-learn, vector database ou framework de retrieval. Si Transformers 5.27.1 est conservé, résoudre d’abord le wheel manquant de kernels pour CPython 3.14 standard/macOS ARM64, sans prétendre que l’installation est confirmée.

## Comptage des démos avec le tokenizer GGUF

> **Statut réconcilié.** Phase 2.3.6 : llama.cpp b12177 (commit `6c01da627`, la révision livrée avec Ollama 0.40.16) ouvre le GGUF gelé en mode vocabulaire seul (`--no-bos --no-parse-special`) ; blocs de démonstration comptés 248, 237, 255 et 162 tokens, concaténation de ces quatre blocs 902 tokens (2 969 octets UTF-8), répétable. Phase 2.3.6.1 : Ollama 0.40.16 renvoie le même `prompt_eval_count` (44, 902 et 958 sur les chaînes brutes de contrôle, deux appels chacun, `num_predict=1` pour la calibration). Limite connue : le comportement d'un prompt contenant le littéral `</s>` n'a pas été testé. Ces rapports ne sont **pas** dans ce checkout ; la méthode est reconstruite dans `scripts/gguf_token_counter.py` et `scripts/setup_gguf_tokenizer.py`.

Le compte faisant foi doit utiliser le tokenizer intégré au GGUF exact, pas un tokenizer Hugging Face Qwen supposé identique. Approche minimale à valider ensuite : API vocab-only de llama.cpp, liée à la révision de llama.cpp réellement utilisée par Ollama, ouvrir le GGUF en mode vocab-only et tokeniser la concaténation JSON ci-dessus avec ajout de tokens spéciaux désactivé (add_special=false) et interprétation de tokens spéciaux désactivée (parse_special=false). Cette voie lit les métadonnées/vocabulaire sans charger les poids ni lancer d’inférence. Ne pas ajouter BOS/EOS à chaque démo. La révision Ollama/llama.cpp n’a pas été identifiée dans cette phase; l’API proposée doit être confirmée contre la version épinglée avant implémentation.

Pour le comptage, produire les chaînes avec les mêmes appels de sérialisation que scripts/experiment_adapter.py, puis compter leur concaténation exacte, newline final compris. Recompter le bloc cumulé après chaque candidat. Enregistrer chaîne/IDs/compte dans les traces retrieval; aucun bloc tronqué.

Validation ultérieure contre Ollama : en mode raw (/api/generate, raw:true) envoyer le bloc concaténé seul et relever prompt_eval_count; faire un contrôle sans démos, puis un prompt raw avec et sans blocs. Comparer au tokenizer GGUF en isolant/calibrant le BOS et le même texte exact. Le comptage du runtime peut inclure tokens de préfixe et les frontières de token changent avec le texte adjacent : la différence du prompt complet est un contrôle de cohérence, pas nécessairement la longueur additive exacte des blocs. Ollama et llama.cpp n’ont pas été lancés/installés dans cette phase.

## Séparation retrieval → gold → packing et tests

Ordre strict :
1. Construire les candidats (example_id, query_text); appliquer les filtres train-only; calculer Dense et, pour C, BM25/RRF. Aucun accès gold.
2. Fermer et figer l’ordre déterministe des candidats (Dense pour B, RRF pour C).
3. Dans cet ordre, résoudre le gold du candidat visité, sérialiser la démo complète exactement comme l’adaptateur, puis compter avec le tokenizer GGUF. L’ajouter si le bloc entier tient; sinon le sauter et essayer le prochain. Gold influe uniquement sur ce test de capacité, après l’ordre du retrieval.
4. Arrêter à 5 blocs retenus ou fin de liste; passer les blocs retenus au même adaptateur, sans réordonnancement.

Tests à prévoir : (a) espionner le magasin gold pour prouver zéro lecture durant embedding, BM25, scoring, fusion et classement; (b) remplacer les gold en gardant IDs/queries fixes et vérifier identiques tokens BM25, embeddings, scores, rangs et ordre RRF; (c) modifier les longueurs gold et vérifier que seul le résultat de packing varie; (d) prouver que chaque chaîne comptée est identique au bloc envoyé, échappements et newline compris; (e) cas limite 2 000 exactement, démo trop longue sautée entièrement puis candidat suivant essayé, maximum cinq, aucun découpage; (f) vérifier que les IDs et l’ordre donnés à l’adaptateur sont ceux du packing.

## Contrat B/C

B doit employer exactement le même code Dense que C : révision et fichiers E5, tokenizer, préfixes, preprocessing, pooling, dtype/device policy, normalisation, cosine, corpus, filtres, tie-break et Top 20. B et C utilisent le même packer et limites de cinq démos/2 000 tokens. C n’ajoute que BM25 et RRF. L’implémentation B n’est pas dans ce checkout : la parité est un prérequis d’intégration non vérifié, jamais une hypothèse.

## Références de métadonnées consultées

Snapshot E5 : https://huggingface.co/intfloat/multilingual-e5-base/commit/d128750597153bb5987e10b1c3493a34e5a4502a
Fiches PyPI consultées : [torch 2.16.0](https://pypi.org/project/torch/2.16.0/), [Transformers 5.27.1](https://pypi.org/project/transformers/5.27.1/) et [4.57.6](https://pypi.org/project/transformers/4.57.6/), [tokenizers 0.22.1](https://pypi.org/project/tokenizers/0.22.1/), [rank-bm25 0.2.2](https://pypi.org/project/rank-bm25/0.2.2/), [NumPy 2.5.5](https://pypi.org/project/numpy/2.5.5/), [huggingface-hub 0.36.2](https://pypi.org/project/huggingface-hub/0.36.2/), [safetensors 0.8.0](https://pypi.org/project/safetensors/0.8.0/) et [kernels 0.19.3](https://pypi.org/project/kernels/0.19.3/). Les métadonnées et wheels attestent de disponibilité déclarée, pas de runtime.

## Décisions déjà figées

- Corpus train gelé (1 250 exemples et hash indiqué plus haut), E5 au commit fixé avec préfixes query/passage et 512 tokens sans troncature.
- BM25Okapi k1=1.5, b=0.75; tokeniseur document/query identique décrit ci-dessus; scores >0 seulement; égalités BM25 par ID.
- Dense Top 20, cosinus décroissant et égalités exactes par ID; BM25 jusqu’à 20 positifs; RRF k=60, rangs à partir de 1 et égalités RRF par ID; aucun reranker.
- Packing commun B/C : au plus cinq blocs complets dans 2 000 tokens; candidat trop long sauté, jamais tronqué. Gold résolu seulement après classement/ordre fixés et utilisé pour sérialisation/comptage, jamais pour le retrieval.

## Statut des blocages techniques (réconcilié au 19 décembre 2026)

| # | Blocage du 18 décembre | Statut |
|---|---|---|
| 1 | Audit E5 des longueurs | Résolu : maximum 127 tokens, 0 au-dessus de 512. |
| 2 | Jeu minimal Python 3.14 | Résolu : transformers 4.57.6 retenu, import, encodage et déterminisme validés. |
| 3 | Référence CPU/FP32 et tolérances | Adoptée et appliquée par le Dense partagé. **Ouvert** : aucune comparaison numérique entre machines (l'index de B a été produit sous Windows, Python 3.13, torch 2.14). |
| 4 | Révision llama.cpp d'Ollama et comptage GGUF | Résolu : b12177, comptes identiques à `prompt_eval_count` sur les chaînes testées. |
| 5 | Parité de l'implémentation B | **Ouvert** pour le Dense (modules distincts, non comparés). Packer : comportement identique à celui de B démontré sur 300 classements aléatoires et 1 250 sérialisations. |

## Addendum — implémentation de la condition C (code reconstruit, 19 décembre 2026)

Tout le code ci-dessous est **reconstruit** à partir de ce document, jamais récupéré d'un ancien dossier. Aucun paramètre gelé n'a changé.

| Élément | Fichier |
|---|---|
| BM25Okapi (`rank-bm25==0.2.2`, k1 1,5, b 0,75, epsilon 0,25 explicite) et tokeniseur normatif | `scripts/bm25_retriever.py` |
| RRF non pondérée, k 60, arithmétique exacte | `scripts/rrf_fusion.py` |
| Packer commun (5 démos, 2 000 tokens), magasin de gold différé | `scripts/demo_packer.py` |
| Compteur de tokens du GGUF gelé et installation de `llama-tokenize` b12177 | `scripts/gguf_token_counter.py`, `scripts/setup_gguf_tokenizer.py` |
| Pipeline C et traces de retrieval | `scripts/condition_c_pipeline.py` |
| Runner de validation / test | `scripts/run_condition_c_validation.py` |
| Interface de compatibilité pour D | `scripts/dense_compat.py` |

Précisions d'implémentation : l'ordre RRF est décidé en fractions exactes (`fractions.Fraction`) pour que deux candidats ne soient à égalité que s'ils le sont mathématiquement ; `epsilon` est la valeur par défaut de la bibliothèque (un jeton présent dans plus de la moitié des documents garde un poids `epsilon × idf moyen` au lieu d'être ignoré, ce qui peut donner des scores strictement positifs à une requête composée de jetons fréquents) ; le texte compté est vérifié identique, à l'octet près, à la région de démonstrations du prompt que l'adaptateur enverra. Les éléments restant à intégrer entre branches sont listés dans `TEAM_INTEGRATION.md`.
