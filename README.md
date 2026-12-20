# RIFT — Retrieval Impact on Field-level Tasks

A reproducible testbed for retrieval and evidence-based guarding in travel request extraction (course: Large Language Models, instructor Bruno Yun).

Demo video: https://youtu.be/fWs7tFMc1Ts

Authors: Walid Benbouta, Rayen Laarif, Aro Randriamanantena. Paper (ECAI 2025 demonstration format): [`report/RIFT_ECAI_Report.pdf`](report/RIFT_ECAI_Report.pdf), LaTeX source in `report/latex_source/`.

RIFT compares four approaches on **one frozen model** (`qwen2.5-7b-coalition-s0`, fine-tuned Qwen2.5-7B-Instruct, Q4_K_M, served by Ollama) that extracts 15 structured fields from French/English travel requests:

| | Approach | Where |
|---|---|---|
| A | prompt only | `scripts/condition_a_pipeline.py` |
| B | dense RAG (E5, top 20, ≤5 demonstrations ≤2000 tokens) | `scripts/dense_retrieval.py`, `scripts/dense_retriever.py`, `scripts/demo_packer.py` |
| C | hybrid RAG (dense + BM25 + RRF k=60) | `scripts/condition_c_pipeline.py`, `scripts/bm25_retriever.py`, `scripts/rrf_fusion.py` |
| D | B + deterministic evidence Guard `d-guard-7` | `rift_d/guard.py`, `scripts/condition_d_pipeline.py` |

Validation results (150 synthetic requests, exact match): **A 133 (88.7 %)**, B 111 (74.0 %), C 115 (76.7 %), D 118 (78.7 %). D vs B: +4.67 points, 7 exact-match gains, 0 exact-match regressions, exact McNemar p = 0.0156
(5 vs 0, p = 0.0625 without the two supplier-rule fixes). Prompt-only A is the most accurate; the validation set is only partially independent of the Guard design. Details and limits are in the paper.

## Repository map

| Path | Content |
|---|---|
| `scripts/`, `rift_d/`, `corpus/`, `model/`, `tests/` | pipelines, Guard, frozen retrieval corpus, model manifest, 637 tests |
| `demo_kit/` | terminal demonstration of A, B, C, D on one request (`./run_demo.sh --replay --validation-id val-0007 --show-reference`; live mode needs the model) |
| `analysis/` | comparison of the four official runs (JSON, reports, figures) and `verify_headline_numbers.py` (recomputes the paper's numbers, standard library only) |
| `report/` | the paper (PDF + LaTeX) |
| `PROTOCOL.md`, `EXPERIMENT_PLAN.md`, `D_CONDITION.md`, `D_FREEZE.json` | protocol, plan, condition D and its freeze |
| `MODEL_SETUP.md` | model registration in Ollama (previous README) |
| `requirements.txt` | hash-pinned dependencies of the evaluated environment (CPython 3.14.2) |

## Checks without the model

```bash
python3 analysis/verify_headline_numbers.py
python3 -B -m scripts.run_protocol tests      # with requirements.txt installed: Ran 637 tests, OK (skipped=8)
cd demo_kit && ./run_demo.sh --replay --validation-id val-0007 --show-reference   # recorded outputs, labelled as such
```

The 4.7 GB model file has no public URL yet (see `MODEL_SETUP.md`); the CoalitionTravel project (validation data and official scorer) is needed to rerun the experiments. The RIFT runs never open the test split.
