# RIFT corpus specification: annotated CoalitionTravel examples v0.2.1

**Status:** corpus decision frozen; its canonical JSONL is materialized and verified at `corpus/data/annotated_examples_v0.2.1.jsonl`. This is a data artifact, not a retrieval implementation. The source dataset remains in the CoalitionTravel checkout.

## Decision and source

Use the 1,250 annotated training examples from CoalitionTravel dataset v0.2.1. Each item pairs the original travel request with its gold 15-field extraction. Do not index policy documents, prompts, validation records, test records, or the real-failure regression set. The source dataset describes itself as synthetic, machine-verified, and not human-reviewed (`data/finetuning/v0.2.1/README.md`, `manifest.json`).

The inspected source directory was `data/finetuning/v0.2.1/` in the CoalitionTravel checkout. Its `manifest.json` identifies version 0.2.1, frozen 2026-12-07; `finetuning/dataset_freeze.json` states that any data change requires a new dataset version. The dataset files are not copied into RIFT. The checksums and source-relative paths are recorded in `annotated_examples_v0.2.1.manifest.json`.

## Verified source structure and fields

The fine-tuning files contain `{"messages":[system,user,assistant]}` records. In the `user` message, the original request is delimited by `<request> ... </request>`; the surrounding reference date, extraction instruction and knowledge-context wrapper are not part of `query_text`. The assistant message is a compact JSON object and is the gold output. The same request and label are available in `audit_dataset.jsonl` as `text` and `expected`, with a stable audit ID such as `train-0001`.

All 1,250 train rows were mapped in order to the train rows of `audit_dataset.jsonl`; request text and parsed gold JSON matched for every row. The evaluation views also match the audit rows one-to-one for validation and test. All train, validation and test gold outputs parse as JSON and have exactly the ordered 15 top-level schema keys declared by `manifest.json` (`production_contract.request_keys`). Pydantic `TravelRequestDraft` validation passed for all 1,250 train outputs. It defines 15 top-level fields, with nested `profiles` entries validated as `TravelerProfileDraft` (`Multi-Agent/coalition_travel/application/request_contracts.py`).

The top-level keys, in contract order, are: `destination`, `travellers`, `budget_per_person`, `indicative_budget_per_person`, `currency`, `departure_after`, `arrival_before`, `direct_flight`, `excluded_suppliers`, `profiles`, `origin`, `trip_type`, `departure_before`, `return_after`, `return_before`.

Example excerpt from a real training request, with locations masked: “On aimerait rejoindre [DESTINATION] depuis [ORIGIN]. On prendra 6 bagages cabine. J'ai 5 jours de congé à poser.” Audit metadata (`id`, `split`, `category`, `recipe`, `lang`, `style`, `reference_date`, tags, policies, rationale, templates and precomputed hashes) is not embedded or attached to the prompt. No personal identifiers were found in the inspected synthetic split; the source request may contain public city/supplier names.

## Canonical retrieval record

One UTF-8 JSON object per line, ordered by source train row, serialized with compact separators and no ASCII escaping. The fields and types are:

```json
{"example_id":"train-0001","query_text":"original request only","gold_output":{"...":"15-field JSON object"},"source_split":"train","source_dataset_version":"0.2.1","source_record_hash":"sha256 of exact source train.jsonl record bytes, excluding its line terminator"}
```

`example_id` comes from the matching train row of `audit_dataset.jsonl`. The mapping is accepted only when the extracted request and parsed assistant JSON equal that audit row's `text` and `expected`. The source hash is SHA-256 over the exact UTF-8 bytes of the corresponding `train.jsonl` line, without LF/CRLF. `query_text` is the stripped text inside the request tags, byte-for-byte otherwise. `gold_output` is parsed JSON stored separately from retrieval text. Only `query_text` may be embedded and searched; attach `gold_output` to a prompt only after selecting the example. Do not embed IDs, reference dates, prompt wrappers, labels, output JSON, or audit metadata.

The machine-readable manifest records the SHA-256 of the materialized canonical JSONL serialization above, including one LF after every record. The artifact is committed in RIFT; no retrieval index is built in this phase.

## Leakage and duplicate audit

The source split counts are train 1,250, validation 150, test 300. IDs are unique in the audit file and separated by split. Validation and test evaluation files each matched their audit rows and IDs exactly. A corpus builder must require `source_split == "train"`, source only `train.jsonl`, and verify source-file SHA-256 before processing. It must fail closed on a malformed row, schema mismatch, duplicate ID, or audit mapping mismatch. Before writing, assert every record's source ID belongs to the train ID set and that its ID is absent from validation and test ID sets. Store the source record hash for every included record. These checks make the proposed inclusion auditable without using validation or test labels for retrieval.

Duplicate analysis used request text only. Exact duplicates were tested after Unicode NFKC normalization, case folding, tokenization to Unicode word sequences, and whitespace normalization. Near duplicates were tested pairwise with token 3-gram Jaccard similarity >= 0.85 and token-count ratio >= 0.80. Results: no exact duplicates within any split; no exact duplicates across train/validation, train/test, or validation/test; no pairs meeting the stated near-duplicate threshold across those split pairs. This lexical test does not claim semantic equivalence detection. The source quality report separately records maximum train-to-validation similarity 0.333 and train-to-test 0.171 under its own similarity method.

No records are silently excluded. Recommended exclusions from the retrieval index are all validation and test examples by split, plus all non-dataset material (regression real failures, policies and metadata). Keep all 1,250 training examples, including requests whose expected status is `needs_clarification` or `invalid`; these are labeled task cases, not malformed gold JSON. If a future integrity check fails, abort corpus generation and report the IDs and reasons; do not drop rows to produce an index.

## Dataset profile and inclusion choice

| Split | Records | French | English | ready | needs clarification | invalid |
|---|---:|---:|---:|---:|---:|---:|
| train | 1,250 | 1,056 | 194 | 492 | 738 | 20 |
| validation | 150 | 130 | 20 | 61 | 86 | 3 |
| test | 300 | 259 | 41 | 126 | 169 | 5 |

Train is balanced across five source categories at 250 examples each: voyageurs, ambigu, profils, dates and lieux_budgets. For train gold outputs, travellers is null in 124 cases; budget_per_person in 154; destination in 63; origin in 45; trip_type in 308. Profiles are empty in 1,135 examples, have two entries in 95, and three in 20. `direct_flight` values are any 809, required 226, preferred 215; currency is EUR for all 1,250. These counts describe the source labels, not model performance. The 738 train requests with missing required information and the 20 with validation contradictions are disjoint (`missing_fields` versus `validation_errors` in the audit file); the 20 errors comprise 6 departure-window order errors, 7 return-before-departure errors, 7 `departure_after` dates before the reference date and 7 `departure_before` dates before the reference date (records may carry more than one error). All 20 still have valid gold JSON; their expected status is `invalid`.

Recommendation: index the complete training split. At 1,250 examples it is small enough to preserve the intended training distribution and avoid an arbitrary selection rule. A filtered subset would reduce coverage and add a new experimental variable. The training split has 20 examples labeled `invalid` and 738 labeled `needs_clarification`; retain them because extraction and clarification are part of the task. Do not use validation/test performance to choose exclusions, thresholds or a subset.

## Reproduction checklist

1. Obtain the CoalitionTravel source checkout containing `data/finetuning/v0.2.1/`; do not substitute v0.1.0 or any archive whose file hashes fail.
2. Verify all source hashes in the JSON manifest, including `train.jsonl`, the matching audit file, `manifest.json` and `dataset_freeze.json`.
3. Extract the request text from each train user message and parse the assistant JSON. Map row order to the audit train IDs and require exact text/output equality.
4. Check 1,250 unique IDs, train-only membership, no ID overlap with validation/test, 15 required top-level keys, JSON/Pydantic validity, and duplicate counts using the definitions above.
5. Run `python3 scripts/build_corpus.py --source-root /path/to/technique-ia-tp`; it writes only after the canonical size and SHA-256 pass.
6. Run `RIFT_COALITIONTRAVEL_ROOT=/path/to/technique-ia-tp python3 -m unittest discover -s tests`. Record any failed check with affected IDs and reasons; never silently filter. No retrieval index is built in this phase.

## Known limits

The source dataset has automated validation but no human review. The canonical corpus JSONL is committed and checksum-verified, but no retrieval index has been built. The reference date is intentionally excluded from embeddings under the query-only policy; it remains part of the application prompt. Whether reference-date-aware query construction should be a future retrieval ablation requires a separate protocol decision, not a silent change to this corpus.

## Artifact verification record

All listed source checksums were recomputed from the CoalitionTravel checkout and matched the corresponding `manifest.json` or `dataset_freeze.json` declarations. The freeze file itself hashes to `e6faf50b0128603cbdf259e070807b642913bcd59e8f8ff71f15bf5053fc6a7e`; the dataset manifest hashes to `43059dcd677c3354183cb6f61ed3af16ee22046872a0b91a1341240f63593cbd`. The complete split and evaluation file hashes are in the machine-readable manifest, including the reduced `eval_test_no_policy.jsonl` (214 records); these are recorded as source evidence and are not candidate retrieval sources.
