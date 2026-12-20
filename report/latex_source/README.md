# RIFT — ECAI 2025 demonstration-track paper (Overleaf project)

*RIFT: Retrieval Impact on Field-level Tasks, a Reproducible Testbed for Retrieval and Evidence-Based Guarding in Travel Request Extraction.*

This folder is a self-contained LaTeX project: upload the zip to Overleaf (New Project, Upload Project), set the main document to `main.tex`, and compile.

* `ecai.cls` is the official ECAI template class, **unmodified** (SHA-256 `607a1587a5e306f00db94f559a47859c89a83e13f164d9687c0ca1d070123701`).
* The paper was compiled here with Tectonic (XeTeX engine) and checked at 3 pages of content plus 1 page of references. Overleaf's default engine is pdfLaTeX,
  which could not be tested on the authors' machine: if a font or bibliography error appears, try XeLaTeX.
* Bibliography: BibTeX (`references.bib`), run automatically by Overleaf.
* **Placeholders to complete before submission** (nothing is invented): the author names (`\author` block), the affiliation (`\address`), the public code URL
  (`\CODEURL`), the public video URL (`\VIDEOURL`) and the sentence on the use of AI assistants (environment `ack`).
* Provenance of the numbers: no number of the text is typed by hand. The macros of `generated/numbers.tex` and the two tables are produced by `tools/make_tables.py`
  from the consolidated analysis of the four official runs (`results_comparison.json`, `error_analysis.json`; these inputs are not part of this project). The script recomputes the
  contrasts independently and stops on any disagreement; `generated/numbers.json` is the audit trail (it records the SHA-256 of its input).
  `tools/make_em_figure.py` draws `figures/fig_em_by_condition.pdf`; `figures/src/` holds the LaTeX sources of the two figures. The `tools/` scripts are provided for provenance
  and are not needed to compile.
