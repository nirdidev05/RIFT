#!/usr/bin/env python3
"""Figures of the RIFT scientific analysis, drawn as vector TikZ and compiled with tectonic. READ-ONLY on the data.

Inputs: ``results_comparison.json`` and ``error_analysis.json`` (no number is typed by hand; every plotted value is read
from those files). Outputs ``figures/<lang>/<name>.tex`` and ``.pdf`` for ``--lang en`` (the report) and ``--lang fr``.

Colour: one fixed hue per CONDITION in every figure (colour follows the entity, never its rank), taken in order from the
validated categorical palette of the dataviz skill (blue, orange, aqua, yellow; validated: lightness band, chroma floor,
adjacent CVD separation >= 8 and normal-vision floor >= 15 all pass; contrast < 3:1 for orange/aqua/yellow, hence a visible
value label on every mark and the condition letter on every axis). Ink and grid use the skill's text and hairline tokens.
Sequential encodings use the skill's single-hue blue ramp (steps 100..700) and a numeric label in every cell.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent.parent
TECTONIC = "/opt/homebrew/bin/tectonic"

COND_COLOR = {"A": "257DE0", "B": "F47230", "C": "00B894", "D": "F2A600"}
INK, INK2, GRID, AXIS, SURFACE = "191919", "666666", "E7E7E7", "C2C2C2", "FFFFFF"
BLUE_RAMP = ["CCE3FD", "B6D5F8", "9DC8F7", "84B9F3", "6AABF1", "519CED", "338CED", "257DE0", "2370CD", "1B64BE", "1757AC", "0F4A96", "0E3D7E"]

T = {
    "en": {
        "names": {"A": "Prompt-only", "B": "Dense RAG", "C": "Hybrid RAG", "D": "Dense RAG + Guard"},
        "short": {"A": "prompt-only", "B": "dense", "C": "hybrid", "D": "dense + Guard"},
        "em_axis": "Exact match (\\%)",
        "em_note": "D vs B: +{d:.1f} pp, exact McNemar p = {p:.3f} ({a} vs {b} discordant)",
        "kinds": {"invented": "Invented", "incorrect": "Incorrect", "omitted": "Omitted"},
        "kinds_axis": "Wrong fields (scored queries)",
        "pairs_title": "Queries that only one of two conditions gets right (n = 150)",
        "pairs_note": "Colour = the condition that is right alone; length = number of queries",
        "fam_abc": "A/B/C family: confirmatory, Holm", "fam_db": "Separate family: confirmatory", "fam_expl": "Exploratory, post hoc",
        "p_holm": "p$_\\mathrm{Holm}$", "p_raw": "p", "p_expl": "p (Holm over the 2)",
        "origin_title": "Error events by origin", "origin_cols": "events",
        "origins": {"raisonnement_temporel": "Temporal reasoning", "confusion_de_champs": "Field / role confusion",
                    "comptage_structure": "Counting, profile structure", "ambiguite": "Ambiguity, invalid input",
                    "info_manquante": "Missing information", "omission_modele": "Omission (stated, not extracted)",
                    "hallucination": "Hallucination (no basis)", "normalisation": "Value normalisation",
                    "guard": "Guard false rejection", "parsing": "Parsing (profile sum $\\neq$ travellers)"},
        "field_title": "Wrong values by field", "latency_axis": "Mean time per query (s)",
    },
    "fr": {
        "names": {"A": "Prompt seul", "B": "RAG dense", "C": "RAG hybride", "D": "RAG dense + Guard"},
        "short": {"A": "prompt seul", "B": "dense", "C": "hybride", "D": "dense + Guard"},
        "em_axis": "Exact match (\\%)",
        "em_note": "D vs B : +{d:.1f} pts, McNemar exact p = {p:.3f} ({a} contre {b} discordantes)",
        "kinds": {"invented": "Inventé", "incorrect": "Incorrect", "omitted": "Omis"},
        "kinds_axis": "Champs faux (requêtes notées)",
        "pairs_title": "Requêtes réussies par une seule des deux conditions (n = 150)",
        "pairs_note": "Couleur = condition seule à réussir ; longueur = nombre de requêtes",
        "fam_abc": "Famille A/B/C : confirmatoire, Holm", "fam_db": "Famille séparée : confirmatoire", "fam_expl": "Exploratoire, post hoc",
        "p_holm": "p$_\\mathrm{Holm}$", "p_raw": "p", "p_expl": "p (Holm sur les 2)",
        "origin_title": "Événements d'erreur par origine", "origin_cols": "événements",
        "origins": {"raisonnement_temporel": "Raisonnement temporel", "confusion_de_champs": "Confusion de champ / rôle",
                    "comptage_structure": "Comptage, structure des profils", "ambiguite": "Ambiguïté, entrée invalide",
                    "info_manquante": "Information manquante", "omission_modele": "Omission (énoncée, non extraite)",
                    "hallucination": "Hallucination (sans base)", "normalisation": "Normalisation de valeur",
                    "guard": "Faux rejet du Guard", "parsing": "Parsing (somme profils $\\neq$ voyageurs)"},
        "field_title": "Valeurs fausses par champ", "latency_axis": "Temps moyen par requête (s)",
    },
}

PREAMBLE = r"""\documentclass[border=3pt]{standalone}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{helvet}
\renewcommand{\familydefault}{\sfdefault}
\usepackage{xcolor}
\usepackage{tikz}
""" + "".join(f"\\definecolor{{cond{c}}}{{HTML}}{{{h}}}\n" for c, h in COND_COLOR.items()) + (
    f"\\definecolor{{ink}}{{HTML}}{{{INK}}}\n\\definecolor{{inktwo}}{{HTML}}{{{INK2}}}\n"
    f"\\definecolor{{gridc}}{{HTML}}{{{GRID}}}\n\\definecolor{{axisc}}{{HTML}}{{{AXIS}}}\n"
) + "".join(f"\\definecolor{{ramp{i}}}{{HTML}}{{{h}}}\n" for i, h in enumerate(BLUE_RAMP)) + r"""\begin{document}
\pagecolor{white}\color{ink}\sffamily
"""
POSTAMBLE = "\\end{document}\n"


def bar(x0: float, x1: float, h: float, color: str, r: float = 0.07) -> str:
    """Bar from the baseline (square) with a rounded data end, clipped at the baseline."""
    return (f"\\begin{{scope}}\\clip ({x0:.3f},0) rectangle ({x1:.3f},{h + 1:.3f});"
            f"\\fill[{color},rounded corners={r}cm] ({x0:.3f},{-r:.3f}) rectangle ({x1:.3f},{h:.3f});\\end{{scope}}\n")


def legend_row(lang: str, x: float, y: float, step: float = 2.6, conditions: str = "ABCD") -> str:
    out = []
    for k, c in enumerate(conditions):
        xx = x + k * step
        out.append(f"\\fill[cond{c}] ({xx:.2f},{y:.2f}) rectangle ++(0.22,0.22);"
                   f"\\node[anchor=west,font=\\scriptsize] at ({xx + 0.3:.2f},{y + 0.11:.2f}) {{{c} {T[lang]['short'][c]}}};\n")
    return "".join(out)


def legend_grid(lang: str, x: float, y: float, cols: int = 2, xstep: float = 3.3, ystep: float = 0.36) -> str:
    out = []
    for k, c in enumerate("ABCD"):
        xx, yy = x + (k % cols) * xstep, y - (k // cols) * ystep
        out.append(f"\\fill[cond{c}] ({xx:.2f},{yy:.2f}) rectangle ++(0.22,0.22);"
                   f"\\node[anchor=west,font=\\scriptsize] at ({xx + 0.3:.2f},{yy + 0.11:.2f}) {{{c} {T[lang]['short'][c]}}};\n")
    return "".join(out)


def fig_em(res: dict, lang: str) -> str:
    t = T[lang]
    W, H = 6.4, 3.7
    ymax = 100.0
    s = H / ymax
    xs = {c: 0.8 + k * 1.55 for k, c in enumerate("ABCD")}
    out = ["\\begin{tikzpicture}[x=1cm,y=1cm]\n"]
    for v in (0, 25, 50, 75, 100):
        out.append(f"\\draw[gridc,line width=0.4pt] (0,{v * s:.3f}) -- ({W},{v * s:.3f});"
                   f"\\node[anchor=east,font=\\scriptsize,text=inktwo] at (-0.08,{v * s:.3f}) {{{v}}};\n")
    out.append(f"\\draw[axisc,line width=0.6pt] (0,0) -- ({W},0);\n")
    out.append(f"\\node[rotate=90,anchor=south,font=\\scriptsize,text=inktwo] at (-0.62,{H / 2:.2f}) {{{t['em_axis']}}};\n")
    for c in "ABCD":
        e = res["main_table"][c]["exact_match"]
        pct = e["rate"] * 100
        out.append(bar(xs[c] - 0.34, xs[c] + 0.34, pct * s, f"cond{c}"))
        out.append(f"\\node[anchor=south,font=\\footnotesize\\bfseries] at ({xs[c]:.2f},{pct * s + 0.03:.3f}) {{{pct:.1f}}};\n")
        out.append(f"\\node[anchor=north,font=\\footnotesize\\bfseries] at ({xs[c]:.2f},-0.1) {{{c}}};\n")
        out.append(f"\\node[anchor=north,font=\\scriptsize,text=inktwo,align=center] at ({xs[c]:.2f},-0.42) {{{t['short'][c]}\\\\{e['count']}/{e['n']}}};\n")
    # confirmatory D vs B annotation
    d = res["statistics"]["family_D_vs_B"]["contrast"]
    top = H + 0.35
    out.append(f"\\draw[inktwo,line width=0.5pt] ({xs['B']:.2f},{res['main_table']['B']['exact_match']['rate'] * 100 * s + 0.45:.2f}) |- ({(xs['B'] + xs['D']) / 2:.2f},{top:.2f}) -| ({xs['D']:.2f},{res['main_table']['D']['exact_match']['rate'] * 100 * s + 0.45:.2f});\n")
    out.append(f"\\node[anchor=south,font=\\scriptsize,align=center] at ({(xs['B'] + xs['D']) / 2:.2f},{top:.2f}) "
               f"{{{t['em_note'].format(d=d['difference_pp'], p=d['p_raw_mcnemar_exact'], a=d['D_only_correct'], b=d['B_only_correct'])}}};\n")
    out.append("\\end{tikzpicture}\n")
    return "".join(out)


def fig_pairs(res: dict, lang: str) -> str:
    t = T[lang]
    st = res["statistics"]
    rows = [
        ("A", "B", st["family_ABC"]["contrasts"]["A-B"], "holm", "fam_abc"),
        ("A", "C", st["family_ABC"]["contrasts"]["A-C"], "holm", None),
        ("B", "C", st["family_ABC"]["contrasts"]["B-C"], "holm", None),
        ("D", "B", st["family_D_vs_B"]["contrast"], "raw", "fam_db"),
        ("D", "A", st["exploratory_post_hoc"]["contrasts"]["D-A"], "expl", "fam_expl"),
        ("D", "C", st["exploratory_post_hoc"]["contrasts"]["D-C"], "expl", None),
    ]
    unit = 0.15            # cm per query
    centre = 5.2           # x of the zero line
    out = ["\\begin{tikzpicture}[x=1cm,y=1cm]\n"]
    y = 0.0
    ys = []
    for x_c, y_c, d, kind, fam in rows:
        if fam:
            y -= 0.62
            out.append(f"\\node[anchor=west,font=\\scriptsize\\bfseries,text=inktwo] at (0,{y + 0.3:.2f}) {{{t[fam]}}};\n")
            y -= 0.1
        ys.append(y)
        right, left = d[f"{x_c}_only_correct"], d[f"{y_c}_only_correct"]
        h = 0.32
        yy = y - h / 2
        out.append(f"\\fill[cond{x_c}] ({centre:.2f},{yy:.3f}) rectangle ({centre + right * unit:.3f},{yy + h:.3f});\n")
        out.append(f"\\fill[cond{y_c}] ({centre - left * unit:.3f},{yy:.3f}) rectangle ({centre:.2f},{yy + h:.3f});\n")
        out.append(f"\\node[anchor=west,font=\\scriptsize] at ({centre + right * unit + 0.07:.3f},{y:.3f}) {{{right}}};\n")
        out.append(f"\\node[anchor=east,font=\\scriptsize] at ({centre - left * unit - 0.07:.3f},{y:.3f}) {{{left}}};\n")
        out.append(f"\\node[anchor=east,font=\\footnotesize] at (1.0,{y:.3f}) {{{x_c} \\,vs\\, {y_c}}};\n")
        if kind == "holm":
            p, label = d["p_holm"], t["p_holm"]
        elif kind == "expl":
            p, label = d["p_holm_within_the_two_exploratory_contrasts_only"], t["p_expl"]
        else:
            p, label = d["p_raw_mcnemar_exact"], t["p_raw"]
        ptxt = f"{p:.3f}" if p >= 0.001 else f"{p:.1e}".replace("e-0", "\\!\\times\\!10^{-").replace("e-", "\\!\\times\\!10^{-") + "}"
        ptxt = ptxt if "10^" not in ptxt else "$" + ptxt + "$"
        out.append(f"\\node[anchor=west,font=\\scriptsize,text=inktwo] at ({centre + 26 * unit + 0.75:.2f},{y:.3f}) {{{label} = {ptxt}}};\n")
        y -= 0.5
    out.append(f"\\draw[axisc,line width=0.6pt] ({centre:.2f},0.05) -- ({centre:.2f},{y + 0.3:.2f});\n")
    out.append(f"\\node[anchor=south,font=\\footnotesize\\bfseries] at ({centre:.2f},0.12) {{{t['pairs_title']}}};\n")
    out.append(f"\\node[anchor=north,font=\\scriptsize,text=inktwo] at ({centre:.2f},{y + 0.25:.2f}) {{{t['pairs_note']}}};\n")
    out.append(legend_row(lang, 0.3, y - 0.55, step=2.9))
    out.append("\\end{tikzpicture}\n")
    return "".join(out)


def fig_kinds(res: dict, lang: str) -> str:
    t = T[lang]
    kinds = ("invented", "incorrect", "omitted")
    W, H, ymax = 6.4, 3.4, 50
    s = H / ymax
    out = ["\\begin{tikzpicture}[x=1cm,y=1cm]\n"]
    for v in (0, 10, 20, 30, 40, 50):
        out.append(f"\\draw[gridc,line width=0.4pt] (0,{v * s:.3f}) -- ({W},{v * s:.3f});\\node[anchor=east,font=\\scriptsize,text=inktwo] at (-0.08,{v * s:.3f}) {{{v}}};\n")
    out.append(f"\\draw[axisc,line width=0.6pt] (0,0) -- ({W},0);\n")
    out.append(f"\\node[rotate=90,anchor=south,font=\\scriptsize,text=inktwo] at (-0.62,{H / 2:.2f}) {{{t['kinds_axis']}}};\n")
    group_w, bw, gap = W / 3, 0.36, 0.04
    for g, k in enumerate(kinds):
        cx = g * group_w + group_w / 2
        out.append(f"\\node[anchor=north,font=\\footnotesize] at ({cx:.2f},-0.1) {{{t['kinds'][k]}}};\n")
        for j, c in enumerate("ABCD"):
            v = res["main_table"][c]["error_taxonomy"][k]
            x0 = cx + (j - 2) * (bw + gap) + gap / 2
            out.append(bar(x0, x0 + bw, v * s, f"cond{c}", r=0.05))
            out.append(f"\\node[anchor=south,font=\\scriptsize] at ({x0 + bw / 2:.3f},{v * s + 0.02:.3f}) {{{v}}};\n")
    out.append(legend_grid(lang, 0.0, H + 0.75))
    out.append("\\end{tikzpicture}\n")
    return "".join(out)


def ramp_color(value: int, vmax: int) -> tuple[str, str]:
    if value == 0:
        return "white", "inktwo"
    idx = min(len(BLUE_RAMP) - 1, int(round((value / max(vmax, 1)) * (len(BLUE_RAMP) - 1))))
    idx = max(idx, 1)
    text = "white" if idx >= 6 else "ink"
    return f"ramp{idx}", text


def heatmap(rows: list[tuple[str, list[int]]], title: str, lang: str, total_row: bool = True, label_w: float = 5.1, cell: float = 0.78) -> str:
    vmax = max(max(v) for _, v in rows)
    out = ["\\begin{tikzpicture}[x=1cm,y=1cm]\n"]
    out.append(f"\\node[anchor=south west,font=\\footnotesize\\bfseries] at (0,0.62) {{{title}}};\n")
    for j, c in enumerate("ABCD"):
        out.append(f"\\fill[cond{c}] ({label_w + j * cell + 0.06:.2f},0.3) rectangle ({label_w + (j + 1) * cell - 0.06:.2f},0.38);\n")
        out.append(f"\\node[font=\\footnotesize\\bfseries] at ({label_w + (j + 0.5) * cell:.2f},0.12) {{{c}}};\n")
    y = 0.0
    for label, values in rows:
        y -= cell * 0.62
        out.append(f"\\node[anchor=east,font=\\scriptsize] at ({label_w - 0.1:.2f},{y:.3f}) {{{label}}};\n")
        for j, v in enumerate(values):
            fill, txt = ramp_color(v, vmax)
            out.append(f"\\fill[{fill}] ({label_w + j * cell + 0.03:.3f},{y - cell * 0.31 + 0.02:.3f}) rectangle ({label_w + (j + 1) * cell - 0.03:.3f},{y + cell * 0.31 - 0.02:.3f});\n")
            out.append(f"\\node[font=\\scriptsize,text={txt}] at ({label_w + (j + 0.5) * cell:.3f},{y:.3f}) {{{v}}};\n")
    if total_row:
        y -= cell * 0.7
        out.append(f"\\draw[axisc,line width=0.5pt] ({label_w:.2f},{y + cell * 0.38:.2f}) -- ({label_w + 4 * cell:.2f},{y + cell * 0.38:.2f});\n")
        out.append(f"\\node[anchor=east,font=\\scriptsize\\bfseries] at ({label_w - 0.1:.2f},{y:.3f}) {{total}};\n")
        for j in range(4):
            out.append(f"\\node[font=\\scriptsize\\bfseries] at ({label_w + (j + 0.5) * cell:.3f},{y:.3f}) {{{sum(r[1][j] for r in rows)}}};\n")
    out.append("\\end{tikzpicture}\n")
    return "".join(out)


def fig_origin(err: dict, lang: str) -> str:
    t = T[lang]
    by = err["aggregates"]["events_by_origin"]
    order = sorted(t["origins"], key=lambda k: -sum(by[c].get(k, 0) for c in "ABCD"))
    rows = [(t["origins"][k], [by[c].get(k, 0) for c in "ABCD"]) for k in order if sum(by[c].get(k, 0) for c in "ABCD")]
    return heatmap(rows, t["origin_title"], lang, label_w=5.4)


def fig_fields(res: dict, lang: str) -> str:
    t = T[lang]
    cells = res["per_field"]["cells"]
    rows = []
    for f in res["per_field"]["fields"]:
        vals = [cells[f][c]["invented"] + cells[f][c]["incorrect"] + cells[f][c]["omitted"] for c in "ABCD"]
        rows.append((f.replace("_", "\\_"), vals))
    rows.sort(key=lambda r: -sum(r[1]))
    return heatmap(rows, t["field_title"], lang, label_w=4.3)


def fig_latency(res: dict, lang: str) -> str:
    t = T[lang]
    W, H, ymax = 6.0, 3.2, 40
    s = H / ymax
    xs = {c: 0.8 + k * 1.4 for k, c in enumerate("ABCD")}
    out = ["\\begin{tikzpicture}[x=1cm,y=1cm]\n"]
    for v in (0, 10, 20, 30, 40):
        out.append(f"\\draw[gridc,line width=0.4pt] (0,{v * s:.3f}) -- ({W},{v * s:.3f});\\node[anchor=east,font=\\scriptsize,text=inktwo] at (-0.08,{v * s:.3f}) {{{v}}};\n")
    out.append(f"\\draw[axisc,line width=0.6pt] (0,0) -- ({W},0);\n")
    out.append(f"\\node[rotate=90,anchor=south,font=\\scriptsize,text=inktwo] at (-0.62,{H / 2:.2f}) {{{t['latency_axis']}}};\n")
    for c in "ABCD":
        mean_s = res["main_table"][c]["latency_total_ms"]["mean"] / 1000
        out.append(bar(xs[c] - 0.34, xs[c] + 0.34, mean_s * s, f"cond{c}"))
        out.append(f"\\node[anchor=south,font=\\footnotesize\\bfseries] at ({xs[c]:.2f},{mean_s * s + 0.03:.3f}) {{{mean_s:.1f}}};\n")
        out.append(f"\\node[anchor=north,font=\\footnotesize\\bfseries] at ({xs[c]:.2f},-0.1) {{{c}}};\n")
    out.append("\\end{tikzpicture}\n")
    return "".join(out)


FIGURES = {
    "fig_em_by_condition": lambda res, err, lang: fig_em(res, lang),
    "fig_discordant_pairs": lambda res, err, lang: fig_pairs(res, lang),
    "fig_error_kinds": lambda res, err, lang: fig_kinds(res, lang),
    "fig_origin_heatmap": lambda res, err, lang: fig_origin(err, lang),
    "fig_field_heatmap": lambda res, err, lang: fig_fields(res, lang),
    "fig_latency": lambda res, err, lang: fig_latency(res, lang),
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--lang", choices=("en", "fr"), required=True)
    parser.add_argument("--only", nargs="*")
    args = parser.parse_args()
    res = json.loads((HERE / "results_comparison.json").read_text(encoding="utf-8"))
    err = json.loads((HERE / "error_analysis.json").read_text(encoding="utf-8"))
    out_dir = HERE / "figures" / args.lang
    out_dir.mkdir(parents=True, exist_ok=True)
    status = {}
    for name, build in FIGURES.items():
        if args.only and name not in args.only:
            continue
        tex = out_dir / f"{name}.tex"
        tex.write_text(PREAMBLE + build(res, err, args.lang) + POSTAMBLE, encoding="utf-8")
        proc = subprocess.run([TECTONIC, "-X", "compile", "--outdir", str(out_dir), str(tex)], capture_output=True, text=True, timeout=300)
        status[name] = "ok" if proc.returncode == 0 else proc.stderr[-800:]
        if proc.returncode == 0:  # PNG preview for Markdown viewers (macOS sips); the PDF stays the reference figure
            png_dir = out_dir / "png"
            png_dir.mkdir(exist_ok=True)
            subprocess.run(["/usr/bin/sips", "-s", "format", "png", "--resampleWidth", "1500", str(out_dir / f"{name}.pdf"), "--out", str(png_dir / f"{name}.png")],
                           capture_output=True, text=True, timeout=120)
    print(json.dumps(status, indent=1, ensure_ascii=False))
    return 0 if all(v == "ok" for v in status.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
