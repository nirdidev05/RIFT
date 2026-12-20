# Analysis of the four official runs (A, B, C, D)

Everything here is computed on the **validation split only** (150 synthetic requests), from the raw outputs of the four official runs, with the official scorer of the
CoalitionTravel project. The test split is never opened (the computation runs under the repository's `forbid_test_split` guard).

| File | Content |
|---|---|
| `results_comparison.json` | main table, per-field and per-family results, paired statistics (exact McNemar, Holm, paired bootstrap), Guard decisions, and the exact-match flag of each condition for each of the 150 requests (`per_query`) |
| `error_analysis.json` | the 64 annotated error events (single annotator: an AI assistant; published for audit), with their mechanisms |
| `RESULTS_COMPARISON.md`, `ERROR_ANALYSIS.md` | the two readable reports (French) |
| `figures/fr/` | the figures of those reports (vector PDF and PNG) |
| `verify_headline_numbers.py` | recomputes the headline numbers of the paper from `per_query` alone (standard library; `python3 verify_headline_numbers.py`) |
| `tools/` | the scripts that produced the files above |

The scripts of `tools/` are provided for provenance. They need the RIFT repository (`RIFT_REPO`), the official run folders under it, the CoalitionTravel project with its validation
view and scorer (`RIFT_COALITIONTRAVEL_ROOT`) and the project interpreter: both environment variables are required, and the scripts cannot run from this package alone.
Local absolute paths that appeared in the original outputs were replaced by `<RIFT_REPO>`, `<COALITIONTRAVEL_ROOT>` and similar markers; no number was changed.
