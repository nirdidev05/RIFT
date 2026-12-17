# CoalitionTravel fine-tuning dataset v0.2.1

Version 0.2.1 (frozen on 2026-12-07: the data files never change); it supersedes 0.2.0.

Synthetic, template-generated training data for structured travel-request extraction (chat `messages`: system / user / assistant, assistant = compact JSON).

- `train.jsonl` (1,250) and `validation.jsonl` (150): used by `train_qlora.py`.
- `*_no_policy.jsonl`: the same without the examples that depend on a labelling policy (ablation).
- `manifest.json`: provenance, hashes and sign-off state; `SHA256SUMS`: file hashes.

The held-out test set is deliberately not included.
